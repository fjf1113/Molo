import Foundation

/// 时间轴与标记按本地日历日保留，独立于普通接口的 30 文件缓存。不存原音。
@MainActor
final class DayArchive {
    static let shared = DayArchive(root: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("MoloDays", isDirectory: true))

    private let root: URL
    var onMarkChange: ((String) -> Void)?
    // 记录最近一次标记变更。时间轴可能比标记列表更旧，断网重启后也要过滤旧场景。
    private var changed: [String: Date] = [:]
    private var changesURL: URL { root.appendingPathComponent("changes.json") }

    private func saveChanges() {
        guard let bytes = try? JSONEncoder().encode(changed) else { return }
        try? bytes.write(to: changesURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
    private var today = ""
    private var oldest = ""
    private var latest: [String: UUID] = [:]
    private var lastPrefetch: Date?
    private var prefetch: Task<Void, Never>?

    init(root: URL) { self.root = root }

    func reset() {
        changed = [:]
        latest.removeAll()
        lastPrefetch = nil
        prefetch?.cancel()
        prefetch = nil
        today = ""
        try? FileManager.default.removeItem(at: root)
    }

    private func prepare() {
        let now = Date(), key = MoloMeta.dateKey(now)
        guard today != key else { return }
        let fm = FileManager.default
        var dir = root
        do {
            try fm.createDirectory(at: dir, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try dir.setResourceValues(values)
            oldest = MoloMeta.dateKey(Calendar.current.date(byAdding: .day, value: -29, to: now) ?? now)
            for file in try fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) {
                guard file.lastPathComponent != changesURL.lastPathComponent else { continue }
                let date = String(file.lastPathComponent.prefix(10))
                if date < oldest || date > key { try? fm.removeItem(at: file) }
            }
            if let bytes = try? Data(contentsOf: changesURL),
               let previous = try? JSONDecoder().decode([String: Date].self, from: bytes) {
                let cutoff = Calendar.current.date(byAdding: .day, value: -31, to: now) ?? now
                changed = previous.filter { $0.value > cutoff }
                if changed.count != previous.count { saveChanges() }
            }
            today = key
        } catch { log("今日缓存目录不可用") }
    }

    private func file(_ date: String, _ kind: String) -> URL? {
        prepare()
        guard date.count == 10, date >= oldest, date <= today,
              date.allSatisfy({ $0.isNumber || $0 == "-" }) else { return nil }
        return root.appendingPathComponent("\(date)-\(kind).json")
    }

    private func write(_ data: Data, date: String, kind: String) {
        guard let url = file(date, kind) else { return }
        do { try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]) }
        catch { log("今日缓存写入失败：\(date) \(kind)") }
    }

    func day(_ date: String) -> (DayData, Date)? {
        guard !DemoV5.on, !Config.token.isEmpty, let url = file(date, "day"),
              let data = try? Data(contentsOf: url),
              var day = try? JSONDecoder().decode(DayData.self, from: data), day.date == date else { return nil }
        let at = try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
        let count = day.scenes?.count
        day.scenes?.removeAll { scene in
            guard let id = scene.mark_id, let time = changed[id] else { return false }
            return time >= (at ?? .distantPast)
        }
        if day.scenes?.count != count { day.rev = nil }
        return (day, at ?? Date())
    }

    func marks(_ date: String) -> [MoloContextMark]? {
        guard !DemoV5.on, !Config.token.isEmpty, let url = file(date, "marks"),
              let data = try? Data(contentsOf: url),
              let list = try? JSONDecoder().decode([MoloContextMark].self, from: data) else { return nil }
        return list.filter { $0.date == date }
    }

    private func saveMarks(_ list: [MoloContextMark], date: String) {
        if let data = try? JSONEncoder().encode(list) { write(data, date: date, kind: "marks") }
    }

    /// 写入确认先于队列移除。删除回执只含 ID，编辑也可能跨日，旧列表响应不能复活旧标记。
    func confirmed(_ id: String, replacement: MoloContextMark? = nil) {
        guard !DemoV5.on, !Config.token.isEmpty else { return }
        latest.removeAll()
        prepare()
        changed[id] = Date()
        saveChanges()
        onMarkChange?(id)
        let files = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
        for name in files where name.hasSuffix("-marks.json") {
            let date = String(name.prefix(10))
            guard date != replacement?.date, let old = marks(date), old.contains(where: { $0.mark_id == id }) else { continue }
            saveMarks(old.filter { $0.mark_id != id }, date: date)
        }
        if let mark = replacement {
            var list = (marks(mark.date) ?? []).filter { $0.mark_id != id }
            list.append(mark)
            saveMarks(list, date: mark.date)
        }
    }

    func fetchDay(_ date: String, rev: String?) async throws -> DayData? {
        let key = date + "-day", ticket = UUID()
        latest[key] = ticket
        defer { if latest[key] == ticket { latest[key] = nil } }
        let response = try await Server.day(date, rev: rev)
        guard !Task.isCancelled, !DemoV5.on, latest[key] == ticket else { throw CancellationError() }
        guard let (day, bytes) = response else { return nil }
        guard day.date == date else { throw Server.Failure(errorDescription: "返回的记录日期不匹配") }
        write(bytes, date: date, kind: "day")
        return day
    }

    func fetchMarks(_ date: String) async -> [MoloContextMark]? {
        let mode = DemoV5.on
        guard mode || ServerLink.shared.active != nil else { return nil }
        let key = date + "-marks", ticket = UUID()
        latest[key] = ticket
        defer { if latest[key] == ticket { latest[key] = nil } }
        guard let response = try? await MoloAPI.get("/v1/molo/marks?date=\(date)", as: MoloMarksResp.self, timeout: 8),
              !Task.isCancelled, mode == DemoV5.on, latest[key] == ticket,
              response.ok != false, let list = response.marks, list.allSatisfy({ $0.date == date }) else { return nil }
        if !mode { saveMarks(list, date: date) }
        return list
    }

    /// 当天由前台刷新。只在低成本局域网上串行补齐前六天，跳过正在查看的日期。
    func warmIfNeeded(excluding selected: String = "") {
        let link = ServerLink.shared
        guard !DemoV5.on, !link.expensive, link.active?.kind == "lan", link.paired,
              lastPrefetch.map({ Date().timeIntervalSince($0) >= 600 }) ?? true else { return }
        let now = Date()
        lastPrefetch = now
        prefetch?.cancel()
        prefetch = Task(priority: .utility) {
            for offset in 1...6 {
                guard !Task.isCancelled, !DemoV5.on, !link.expensive, link.active?.kind == "lan",
                      let dt = Calendar.current.date(byAdding: .day, value: -offset, to: now) else { return }
                let key = MoloMeta.dateKey(dt)
                guard key != selected, self.latest[key + "-day"] == nil, self.latest[key + "-marks"] == nil else { continue }
                _ = try? await self.fetchDay(key, rev: self.day(key)?.0.rev)
                guard !Task.isCancelled, !DemoV5.on, !link.expensive, link.active?.kind == "lan" else { return }
                if self.latest[key + "-marks"] == nil { _ = await self.fetchMarks(key) }
            }
        }
    }
}
