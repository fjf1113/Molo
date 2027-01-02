import Foundation
import CryptoKit
import SwiftUI
import Combine

// MARK: - Molo Phase 1C 数据模型

struct MoloQuotaSide: Codable {
    let logical_used: Int?
    let logical_limit: Int?
    let physical_attempted: Int?
    let physical_limit: Int?
}

struct MoloQuotas: Codable {
    let codex: MoloQuotaSide?
    let gemini: MoloQuotaSide?
}

struct MoloReviewListItem: Codable, Identifiable {
    let date: String
    let work_status: String?
    let evening_status: String?
    let has_gemini: Bool?
    let synced_todos: Int?
    let candidate_todos: Int?
    let pending_inbox: Int?
    var id: String { date }
}

struct MoloReviewsListResp: Codable {
    let ok: Bool?
    let reviews: [MoloReviewListItem]?
    let pending_inbox_total: Int?
    let quotas: MoloQuotas?
}

struct MoloCoachItem: Codable, Identifiable {
    let scene: String?
    let quote: String?
    let needs: String?
    let better_phrasing: String?
    var id: String { (scene ?? "") + (quote ?? "") + (better_phrasing ?? "") }
}

struct MoloPrimaryStageData: Codable {
    let headline: String?
    let life_headline: String?
    let highlights: [String]?
    let tech_and_project: [String]?
    let communication_and_org: [String]?
    let work_supplement: [String]?
    let relationship_coach: [MoloCoachItem]?
    let social_playbook: [String]?
    let growth_insights: [String]?
    let _model: String?
    let _failover_from: String?
}

struct MoloPhrasingItem: Codable, Identifiable {
    let original: String?
    let suggested: String?
    let why: String?
    var id: String { (original ?? "") + (suggested ?? "") }
}

struct MoloSecondOpinion: Codable {
    let status: String?
    let note: String?
    let blind_spots: [String]?
    let better_phrasings: [MoloPhrasingItem]?
    let long_term_takeaway: String?
    let _model: String?
}

struct MoloStageRun: Codable {
    let status: String?
    let tail_confidence: String?
    let primary: MoloPrimaryStageData?
    let second_opinion: MoloSecondOpinion?
}

struct MoloTodoItem: Codable, Identifiable {
    var due_kind: String? = nil
    var phone_choice: PhoneReminderPlan? = nil
    let phone_plan: PhoneReminderPlan?
    let op_token: String?
    let pending_op: String?
    let todo_id: String
    let date: String?
    let category: String?
    let title: String
    let due_date: String?
    let due_time: String?
    let status: String
    let version: Int
    let source_quote: String?
    let conflict_reason: String?
    var id: String { todo_id }
}

struct MoloContextMark: Codable, Identifiable, Equatable {
    let mark_id: String
    let date: String
    let start_ms: Int
    let end_ms: Int?
    let tag: String
    let location: String?
    let title: String
    let note: String
    let exclude_from_review: Int?
    let source: String?
    var id: String { mark_id }
    var isExcluded: Bool { (exclude_from_review ?? 0) != 0 }
}

struct MoloSpeakerPersona: Codable, Identifiable, Equatable {
    let speaker_id: String
    let display_name: String
    let relation: String
    let persona_note: String?
    let aliases: [String]
    let voice_enrolled: Bool?
    let voice_samples: Int?
    let voice_seconds: Double?
    var id: String { speaker_id }

    static func nameKey(_ name: String) -> String {
        name.trimmingCharacters(in: .whitespacesAndNewlines)
            .precomposedStringWithCompatibilityMapping.folding(options: .caseInsensitive, locale: nil)
    }

    static func parseAliases(_ text: String, primary: String) -> [String] {
        var seen = Set([nameKey(primary)])
        return text.components(separatedBy: CharacterSet(charactersIn: "、，,；;").union(.newlines))
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty && seen.insert(nameKey($0)).inserted }
    }

    enum CodingKeys: String, CodingKey {
        case speaker_id, display_name, relation, persona_note, aliases, voice_enrolled, voice_samples, voice_seconds
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        speaker_id = try c.decode(String.self, forKey: .speaker_id)
        display_name = try c.decode(String.self, forKey: .display_name)
        relation = (try? c.decode(String.self, forKey: .relation)) ?? "other"
        persona_note = try? c.decodeIfPresent(String.self, forKey: .persona_note)
        aliases = try c.decodeIfPresent([String].self, forKey: .aliases) ?? []
        if let b = try? c.decodeIfPresent(Bool.self, forKey: .voice_enrolled) {
            voice_enrolled = b
        } else if let i = try? c.decodeIfPresent(Int.self, forKey: .voice_enrolled) {
            voice_enrolled = (i != 0)
        } else {
            voice_enrolled = nil
        }
        voice_samples = try? c.decodeIfPresent(Int.self, forKey: .voice_samples)
        voice_seconds = try? c.decodeIfPresent(Double.self, forKey: .voice_seconds)
    }
}

struct MoloReviewDetailResp: Codable {
    let ok: Bool?
    let date: String
    let stages: [String: MoloStageRun]?
    let todos: [MoloTodoItem]?
    let context_marks: [MoloContextMark]?
    let speaker_personas: [MoloSpeakerPersona]?
}

struct MoloPlaybookEvidence: Codable, Identifiable {
    let card_id: String
    let date: String
    let title: String
    let source_quote: String?
    let insight: String?
    var id: String { "\(card_id)_\(date)" }
}

struct MoloPlaybookCard: Codable, Identifiable {
    let card_id: String
    let display_category: String
    let date: String
    let topic: String?
    let title: String
    let insight: String
    let actionable_rule: String?
    let source_quote: String?
    let status: String
    let version: Int
    let manual_edited: Int?
    let is_principle: Int?
    let evidence_count: Int?
    let evidence: [MoloPlaybookEvidence]?
    var id: String { card_id }
    var isPrincipleCard: Bool { (is_principle ?? 0) != 0 }
    var confirmCount: Int { max(1, evidence_count ?? max(1, evidence?.count ?? 1)) }
}

struct MoloPlaybookBuckets: Codable {
    let work: [MoloPlaybookCard]?
    let social: [MoloPlaybookCard]?
    let relationship: [MoloPlaybookCard]?
    let relationship_inbox: [MoloPlaybookCard]?
}

struct MoloPlaybooksResp: Codable {
    let ok: Bool?
    let playbooks: MoloPlaybookBuckets?
}

struct MoloJobItem: Codable, Identifiable {
    let job_id: String
    let kind: String?
    let label: String
    let status: String
    let started_ms: Int?
    let finished_ms: Int?
    let error: String?
    var id: String { job_id }
}

struct MoloJobsResp: Codable {
    let ok: Bool?
    let jobs: [MoloJobItem]?
}

struct MoloMarksResp: Codable {
    let ok: Bool?
    let marks: [MoloContextMark]?
}

struct MoloSpeakersResp: Codable {
    let supports_aliases: Bool?
    let ok: Bool?
    let personas: [MoloSpeakerPersona]?
}

struct MoloPeriodicSummary: Codable {
    let title: String?
    let focus_topic: String?
    let headline: String?
    let work_summary: [String]?
    let life_and_social: [String]?
    let recurring_patterns: [String]?
    let growth_wins: [String]?
    let next_period_focus: [String]?
}

struct MoloPeriodicItem: Codable, Identifiable {
    let period_key: String
    let period_type: String
    let start_date: String
    let end_date: String
    let status: String?
    let provider: String?
    let model: String?
    let summary: MoloPeriodicSummary?
    var id: String { period_key }
}

struct MoloPeriodicResp: Codable {
    let ok: Bool?
    let periodic: [MoloPeriodicItem]?
}

struct MoloServerStatusResp: Codable {
    let ok: Bool?
    let pending_chunks: Int?
    let pending_ms: Int?
    let processing_chunks: Int?
    let buffered_chunks: Int?
    let failed_chunks: Int?
    let sentences: Int?
}

struct MoloSimpleResp: Codable {
    let ok: Bool?
    let message: String?
    let error: String?
    let already_running: Bool?
    let seconds: Double?
    let mirror_synced: Bool?
}

// MARK: - 用户自定义场景标签（支持自定义名称 + 可选图标，持久化于本机）

struct MoloCustomTag: Codable, Identifiable, Equatable {
    var id: String
    var name: String
    var icon: String
}

/// 线程安全且无 @MainActor 隔离的自定义标签图标缓存，供 SwiftUI 视图与后台 AppIntents 共享读取
private final class MoloCustomTagIconCache: @unchecked Sendable {
    static let shared = MoloCustomTagIconCache()
    private let lock = NSLock()
    private var map: [String: String]

    private init() {
        if let d = UserDefaults.standard.data(forKey: "molo_custom_tags_v1"),
           let arr = try? JSONDecoder().decode([MoloCustomTag].self, from: d) {
            map = Dictionary(uniqueKeysWithValues: arr.map { ($0.name, $0.icon) })
        } else {
            map = [:]
        }
    }

    func icon(for key: String) -> String? {
        lock.lock()
        let hit = map[key]
        lock.unlock()
        return hit
    }

    func replaceAll(_ next: [String: String]) {
        lock.lock()
        map = next
        lock.unlock()
    }
}

@MainActor
final class MoloCustomTagStore: ObservableObject {
    static let shared = MoloCustomTagStore()
    nonisolated static let storeKey = "molo_custom_tags_v1"

    static let iconPalette: [String] = [
        "bookmark.fill",
        "tag.fill",
        "star.fill",
        "book.fill",
        "graduationcap.fill",
        "cup.and.saucer.fill",
        "fork.knife",
        "car.fill",
        "cross.case.fill",
        "wrench.and.screwdriver.fill",
        "music.note",
        "gamecontroller.fill",
    ]

    @Published private(set) var items: [MoloCustomTag] = []

    private init() {
        if let d = UserDefaults.standard.data(forKey: Self.storeKey),
           let arr = try? JSONDecoder().decode([MoloCustomTag].self, from: d) {
            items = arr
            MoloCustomTagIconCache.shared.replaceAll(Dictionary(uniqueKeysWithValues: arr.map { ($0.name, $0.icon) }))
        }
    }

    nonisolated static func cachedIcon(forCustomName name: String) -> String {
        let key = sanitizeName(name)
        guard !key.isEmpty else { return "bookmark.fill" }
        return MoloCustomTagIconCache.shared.icon(for: key) ?? "bookmark.fill"
    }

    nonisolated static func sanitizeName(_ raw: String) -> String {
        var scalars: [UnicodeScalar] = []
        scalars.reserveCapacity(raw.unicodeScalars.count)
        for sc in raw.unicodeScalars {
            if CharacterSet.controlCharacters.contains(sc) || sc.properties.isDefaultIgnorableCodePoint {
                continue
            }
            if CharacterSet.whitespacesAndNewlines.contains(sc) {
                scalars.append(" ")
            } else {
                scalars.append(sc)
            }
        }
        let collapsed = String(String.UnicodeScalarView(scalars))
            .split(separator: " ", omittingEmptySubsequences: true)
            .joined(separator: " ")
        var out = ""
        var count = 0
        for ch in collapsed {
            let scLen = ch.unicodeScalars.count
            if count + scLen > 16 { break }
            out.append(ch)
            count += scLen
        }
        return out.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func save() {
        MoloCustomTagIconCache.shared.replaceAll(Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.icon) }))
        if let d = try? JSONEncoder().encode(items) {
            UserDefaults.standard.set(d, forKey: Self.storeKey)
        }
    }

    @discardableResult
    func upsert(name: String, icon: String) -> String {
        let clean = Self.sanitizeName(name)
        guard !clean.isEmpty else { return "custom" }
        let safeIcon = icon.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "bookmark.fill" : icon
        if let idx = items.firstIndex(where: { $0.name == clean }) {
            items[idx].icon = safeIcon
        } else {
            items.insert(MoloCustomTag(id: UUID().uuidString, name: clean, icon: safeIcon), at: 0)
            if items.count > 24 { items = Array(items.prefix(24)) }
        }
        save()
        return "custom:\(clean)"
    }

    func delete(id: String) {
        items.removeAll { $0.id == id }
        save()
    }

    func icon(forCustomName name: String) -> String {
        Self.cachedIcon(forCustomName: name)
    }
}

// MARK: - 场景标签与人物关系常量

enum MoloMeta {
    static let markTags: [(String, String, String)] = [
        ("meeting", "开会 / 评审", "person.3.fill"),
        ("one_on_one", "1对1 沟通 / 汇报", "person.2.fill"),
        ("overtime", "加班", "clock.badge.exclamationmark"),
        ("business_trip", "出差", "suitcase.fill"),
        ("relationship", "亲密关系 / 深聊", "heart.fill"),
        ("social", "社交 / 饭局", "sparkles"),
        ("workout", "健身 / 运动", "figure.run"),
        ("vacation", "休假", "sun.max.fill"),
        ("idea", "灵感 / 备忘", "lightbulb.fill"),
        ("entertainment", "娱乐 / 刷视频（过滤）", "play.tv.fill"),
        ("custom", "自定义标签…", "bookmark.fill"),
    ]

    static func tagLabel(_ key: String) -> String {
        if key.hasPrefix("custom:") {
            let name = String(key.dropFirst(7)).trimmingCharacters(in: .whitespacesAndNewlines)
            return name.isEmpty ? "自定义标记" : name
        }
        if key == "custom" { return "自定义标记" }
        if key == "travel" { return "出差 / 休假 / 加班" }
        return markTags.first { $0.0 == key }?.1 ?? key
    }

    static func tagIcon(_ key: String) -> String {
        if key.hasPrefix("custom:") {
            let name = String(key.dropFirst(7)).trimmingCharacters(in: .whitespacesAndNewlines)
            return name.isEmpty ? "bookmark.fill" : MoloCustomTagStore.cachedIcon(forCustomName: name)
        }
        if key == "travel" { return "airplane" }
        return markTags.first { $0.0 == key }?.2 ?? "bookmark.fill"
    }

    static func isAllDayMark(_ mk: MoloContextMark) -> Bool {
        guard let endMs = mk.end_ms, endMs > mk.start_ms else { return false }
        let cal = Calendar.current
        let s = cal.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: Double(mk.start_ms) / 1000.0))
        let e = cal.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: Double(endMs) / 1000.0))
        return s.hour == 0 && s.minute == 0 && e.hour == 23 && e.minute == 59
    }

    static func allDayBounds(for dateStr: String) -> (startMs: Int, endMs: Int) {
        let base = date(from: dateStr)
        let cal = Calendar.current
        let s = cal.startOfDay(for: base)
        let e = cal.date(bySettingHour: 23, minute: 59, second: 59, of: s) ?? s
        return (Int(s.timeIntervalSince1970 * 1000), Int(e.timeIntervalSince1970 * 1000) + 999)
    }

    static let presetLocations: [String] = ["办公室", "会议室", "家里", "健身房", "餐厅", "外出"]

    static let speakerRelations: [(String, String)] = [
        ("partner", "亲密伴侣"),
        ("direct_boss", "直系领导"),
        ("exec_boss", "公司高层"),
        ("colleague", "同事"),
        ("client", "客户 / 供应商"),
        ("friend", "朋友"),
        ("family", "家人"),
        ("other", "其他"),
    ]

    static func relationLabel(_ key: String) -> String {
        if key == "self" { return "本人" }
        return speakerRelations.first { $0.0 == key }?.1 ?? key
    }

    static func dateKey(_ d: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: d)
    }

    static func date(from dateStr: String) -> Date {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.date(from: dateStr) ?? Date()
    }

    static func combineDate(_ dateStr: String, time: Date) -> Int {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        let base = f.date(from: dateStr) ?? Date()
        let cal = Calendar.current
        let dComp = cal.dateComponents([.year, .month, .day], from: base)
        let tComp = cal.dateComponents([.hour, .minute], from: time)
        var out = DateComponents()
        out.year = dComp.year; out.month = dComp.month; out.day = dComp.day
        out.hour = tComp.hour; out.minute = tComp.minute; out.second = 0
        let dt = cal.date(from: out) ?? time
        return Int(dt.timeIntervalSince1970 * 1000)
    }
}

// MARK: - 独立持久化离线复盘缓存（Application Support/MoloReviewCache，脱离 30 文件共享缓存）

enum MoloReviewCache {
    private static let q = DispatchQueue(label: "molo.review.cache")
    private static let lastSyncKey = "molo.review.cache.lastSyncAt"
    private static let epochBox = Atomic<UInt64>(0)

    static var epoch: UInt64 { epochBox.value }

    private static var dir: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        var u = base.appendingPathComponent("MoloReviewCache", isDirectory: true)
        try? FileManager.default.createDirectory(at: u, withIntermediateDirectories: true)
        var rv = URLResourceValues()
        rv.isExcludedFromBackup = true
        try? u.setResourceValues(rv)
        return u
    }()

    static func fileName(for path: String) -> String {
        let safe = path.replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "?", with: "_")
            .replacingOccurrences(of: "=", with: "_")
            .replacingOccurrences(of: "&", with: "_")
        return "rev_" + safe + ".json"
    }

    static func save(_ path: String, data: Data, replacing old: Data? = nil) {
        let u = dir.appendingPathComponent(fileName(for: path))
        q.sync {
            // Never let a slow cache upgrade replace a newer foreground response.
            if let old, (try? Data(contentsOf: u)) != old { return }
            try? data.write(to: u, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }

    static func load<T: Decodable>(_ path: String, as type: T.Type) -> (T, Date)? {
        let u = dir.appendingPathComponent(fileName(for: path))
        var raw: (Data, Date)?
        q.sync {
            guard let data = try? Data(contentsOf: u) else { return }
            let attrs = try? FileManager.default.attributesOfItem(atPath: u.path)
            let dt = (attrs?[.modificationDate] as? Date) ?? Date()
            raw = (data, dt)
        }
        guard let (data, dt) = raw, let obj = try? JSONDecoder().decode(type, from: data) else { return nil }
        return (obj, dt)
    }

    static func saveRaw(_ key: String, data: Data) {
        let u = dir.appendingPathComponent(fileName(for: key))
        q.sync {
            try? data.write(to: u, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }

    static func loadRaw(_ key: String) -> Data? {
        let u = dir.appendingPathComponent(fileName(for: key))
        return q.sync { try? Data(contentsOf: u) }
    }

    static func remove(_ keyOrPath: String) {
        let u = dir.appendingPathComponent(fileName(for: keyOrPath))
        q.sync { try? FileManager.default.removeItem(at: u) }
    }

    static func cachedDailyDates() -> Set<String> {
        q.sync {
            guard let files = try? FileManager.default.contentsOfDirectory(atPath: dir.path) else { return [] }
            let prefix = "rev__v1_molo_review_date_"
            var out: Set<String> = []
            for f in files where f.hasPrefix(prefix) && f.hasSuffix(".json") {
                let d = String(f.dropFirst(prefix.count).dropLast(5))
                if d.count == 10 { out.insert(d) }
            }
            return out
        }
    }

    static func markSyncedNow() {
        UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: lastSyncKey)
    }

    static var lastSyncedAt: Date? {
        let t = UserDefaults.standard.double(forKey: lastSyncKey)
        return t > 0 ? Date(timeIntervalSince1970: t) : nil
    }

    static func clearAll() {
        epochBox.value &+= 1
        q.sync {
            if let files = try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) {
                for f in files { try? FileManager.default.removeItem(at: f) }
            }
        }
        UserDefaults.standard.removeObject(forKey: lastSyncKey)
    }
}

// MARK: - MoloAPI 客户端（支持 200 & 202 响应 + 解码校验后落盘的独立离线缓存）

enum MoloAPI {
    private static func isReviewCachePath(_ path: String) -> Bool {
        path.hasPrefix("/v1/molo/review")
            || path.hasPrefix("/v1/molo/chat/session")
            || path.hasPrefix("/v1/molo/mirrors")
            || path.hasPrefix("/v1/molo/playbooks")
            || path.hasPrefix("/v1/molo/periodic")
            || path.hasPrefix("/v1/molo/reminder_prefs")
            || path == "/v1/molo/speakers"
    }

    private static func cacheKey(_ path: String) -> String {
        "molo_" + path.replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "?", with: "_").replacingOccurrences(of: "=", with: "_")
    }

    static func cached<T: Decodable>(_ path: String, as: T.Type) -> T? {
        if DemoV5.on, let d = DemoV5.response(path, method: "GET") {
            return try? JSONDecoder().decode(T.self, from: d)
        }
        // 复盘/提醒配置严格隔离在独立 MoloReviewCache，绝不回退到旧共享 Cache（防换绑后泄露旧账户缓存）
        if isReviewCachePath(path) {
            return MoloReviewCache.load(path, as: T.self)?.0
        }
        return Cache.load(cacheKey(path), as: T.self)?.0
    }

    static func cachedWithDate<T: Decodable>(_ path: String, as: T.Type) -> (T, Date)? {
        if isReviewCachePath(path) {
            return MoloReviewCache.load(path, as: T.self)
        }
        return Cache.load(cacheKey(path), as: T.self)
    }

    static func get<T: Decodable>(_ path: String, as: T.Type, timeout: TimeInterval = 15, allowDemo: Bool = true, cacheResponse: Bool = true, replacing old: Data? = nil) async throws -> T {
        if DemoV5.on {
            guard allowDemo, let d = DemoV5.response(path, method: "GET") else {
                throw Server.Failure(errorDescription: "演示模式不连接真实服务")
            }
            return try JSONDecoder().decode(T.self, from: d)
        }
        let startToken = Config.token
        let startEpoch = MoloReviewCache.epoch
        await Server.ready()
        if old != nil && (DemoV5.on || startToken != Config.token || startEpoch != MoloReviewCache.epoch) {
            throw CancellationError()
        }
        let request: URLRequest
        do { request = try Server.request(path) }
        catch where !allowDemo && apiBase.value == nil { throw URLError(.notConnectedToInternet) }
        var r = request
        r.timeoutInterval = timeout
        let (data, resp) = try await URLSession.shared.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200...299).contains(code) else {
            let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            let msg = o?["error"] as? String ?? "服务返回错误（\(code)）"
            throw Server.Failure(errorDescription: msg)
        }
        // 先严格解码校验成功再落盘，且校验发起时的配对会话与缓存代次未变，避免换绑前在途请求回写旧账户数据
        let decoded = try JSONDecoder().decode(T.self, from: data)
        if cacheResponse && !DemoV5.on && !startToken.isEmpty && Config.token == startToken && MoloReviewCache.epoch == startEpoch {
            if isReviewCachePath(path) {
                MoloReviewCache.save(path, data: data, replacing: old)
            } else if !path.hasPrefix("/v1/molo/marks?") {
                Cache.save(cacheKey(path), data)
            }
        }
        return decoded
    }

    static func post<T: Decodable>(_ path: String, json: [String: Any], as: T.Type, timeout: TimeInterval = 40, allowDemo: Bool = true, markEpoch: UInt64? = nil) async throws -> T {
        if DemoV5.on {
            guard allowDemo, let d = DemoV5.response(path, method: "POST", json: json) else {
                throw Server.Failure(errorDescription: "演示模式不连接真实服务")
            }
            return try JSONDecoder().decode(T.self, from: d)
        }
        await Server.ready()
        var r = try Server.request(path)
        if let markEpoch {
            try Task.checkCancellation()
            guard markEpoch == MoloReviewCache.epoch, !DemoV5.on else { throw CancellationError() }
        }
        r.httpMethod = "POST"
        r.timeoutInterval = timeout
        r.httpBody = try JSONSerialization.data(withJSONObject: json)
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (data, resp) = try await URLSession.shared.data(for: r)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        if code == 409, T.self == PhoneReply.self { throw PhoneReceiptConflict() }
        guard (200...299).contains(code) else {
            let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            let msg = o?["error"] as? String ?? "请求失败（\(code)）"
            throw Server.Failure(errorDescription: msg)
        }
        return try JSONDecoder().decode(T.self, from: data)
    }
}

/// Backfill old daily files on connection, even when the user never opens Summary.
/// Use the paired Mac's plan and key. A missing plan is not permission to guess an account.
@MainActor enum ReminderCacheUpgrade {
    static let upgradedDay = PassthroughSubject<String, Never>()
    private static var running = false
    private static var completedEpoch: UInt64?

    static func run() async {
        let epoch = MoloReviewCache.epoch
        let token = Config.token
        func active() -> Bool {
            !Task.isCancelled && !DemoV5.on && !token.isEmpty && token == Config.token
                && epoch == MoloReviewCache.epoch && ServerLink.shared.active != nil
        }
        guard !running, completedEpoch != epoch, active() else { return }
        running = true
        defer { running = false }
        var failed = false
        let days = MoloReviewCache.cachedDailyDates().sorted(by: >)
        for day in days {
            guard active() else { return }
            let path = "/v1/molo/review?date=\(day)"
            guard let old = await readLegacy(path), active() else { continue }
            do {
                _ = try await MoloAPI.get(path, as: MoloReviewDetailResp.self, timeout: 10,
                                          allowDemo: false, replacing: old)
                guard active() else { return }
                upgradedDay.send(day)
            } catch {
                if error is URLError { return }
                failed = true
            }
        }
        if active() && !failed { completedEpoch = epoch }
    }

    nonisolated private static func readLegacy(_ path: String) async -> Data? {
        guard let data = MoloReviewCache.loadRaw(path),
              let review = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let todos = review["todos"] as? [[String: Any]] else { return nil }
        // New responses include phone_choice even when explicitly null (disabled or ineligible).
        let missing = todos.contains { row in
            guard let state = row["status"] as? String,
                  ["candidate", "revoked", "failed", "skipped_past", "synced"].contains(state) else { return false }
            return row["phone_choice"] == nil && !(row["phone_plan"] is [String: Any])
                && !(row["pending_op"] is String)
        }
        return missing ? data : nil
    }
}

// MARK: - 自定义提醒时间配置（支持原生到期 + 提前提醒双响）

struct MoloReminderPrefs: Codable, Equatable {
    var enabled: Bool
    var default_hour: Int
    var default_minute: Int
    var first_time: String?
    var second_enabled: Bool
    var second_hour: Int
    var second_minute: Int
    var second_time: String?
    var weekend_mode: String?
    var weekend_hour: Int?
    var weekend_minute: Int?
    var weekend_second_enabled: Bool?
    var weekend_second_hour: Int?
    var weekend_second_minute: Int?
    var weekend_summary_label: String?
    var apple_due_time: String?
    var early_offset_min: Int?
    var summary_label: String?

    static let fallback = MoloReminderPrefs(
        enabled: true,
        default_hour: 7,
        default_minute: 30,
        first_time: "07:30",
        second_enabled: true,
        second_hour: 8,
        second_minute: 0,
        second_time: "08:00",
        weekend_mode: "off",
        weekend_hour: 9,
        weekend_minute: 30,
        weekend_second_enabled: false,
        weekend_second_hour: 10,
        weekend_second_minute: 0,
        weekend_summary_label: "不提醒",
        apple_due_time: "08:00",
        early_offset_min: 30,
        summary_label: "工作日 07:30 · 08:00"
    )

    var computedSummary: String {
        let f = String(format: "%02d:%02d", default_hour, default_minute)
        let s = String(format: "%02d:%02d", second_hour, second_minute)
        let wd = (second_enabled && ((second_hour * 60 + second_minute) - (default_hour * 60 + default_minute) >= 5)) ? "\(f) · \(s)" : f
        switch weekend_mode ?? "same" {
        case "off": return "工作日 \(wd)"
        case "custom":
            let wh = weekend_hour ?? 9, wm = weekend_minute ?? 30
            let wf = String(format: "%02d:%02d", wh, wm)
            let wsec = weekend_second_enabled ?? false
            let wh2 = weekend_second_hour ?? 10, wm2 = weekend_second_minute ?? 0
            let ws = String(format: "%02d:%02d", wh2, wm2)
            let wk = (wsec && ((wh2 * 60 + wm2) - (wh * 60 + wm) >= 5)) ? "\(wf) · \(ws)" : wf
            return "\(wd) / 周末 \(wk)"
        default: return wd
        }
    }
}

struct MoloReminderPrefsResp: Codable {
    let ok: Bool?
    let reminders: MoloReminderPrefs?
}

@MainActor
final class MoloReminderPrefsStore: ObservableObject {
    static let shared = MoloReminderPrefsStore()

    @Published var prefs: MoloReminderPrefs = MoloAPI.cached("/v1/molo/reminder_prefs", as: MoloReminderPrefsResp.self)?.reminders ?? .fallback
    @Published var saving = false

    var summaryLabel: String { prefs.summary_label ?? prefs.computedSummary }

    func reset() {
        prefs = .fallback
    }

    func refresh() async {
        guard ServerLink.shared.active != nil else { return }
        if let r = try? await MoloAPI.get("/v1/molo/reminder_prefs", as: MoloReminderPrefsResp.self, timeout: 10),
           let p = r.reminders {
            prefs = p
        }
    }

    func save(
        defaultHour: Int,
        defaultMinute: Int,
        secondEnabled: Bool,
        secondHour: Int,
        secondMinute: Int,
        weekendMode: String,
        weekendHour: Int,
        weekendMinute: Int,
        weekendSecondEnabled: Bool,
        weekendSecondHour: Int,
        weekendSecondMinute: Int
    ) async throws {
        guard ServerLink.shared.active != nil else {
            throw Server.Failure(errorDescription: "当前处于离线模式，回家连 Wi-Fi（或开启 Tailscale）后再修改")
        }
        saving = true
        defer { saving = false }
        let body: [String: Any] = [
            "default_hour": defaultHour,
            "default_minute": defaultMinute,
            "second_enabled": secondEnabled,
            "second_hour": secondHour,
            "second_minute": secondMinute,
            "weekend_mode": weekendMode,
            "weekend_hour": weekendHour,
            "weekend_minute": weekendMinute,
            "weekend_second_enabled": weekendSecondEnabled,
            "weekend_second_hour": weekendSecondHour,
            "weekend_second_minute": weekendSecondMinute,
        ]
        let resp = try await MoloAPI.post("/v1/molo/reminder_prefs", json: body, as: MoloReminderPrefsResp.self, timeout: 12)
        if let updated = resp.reminders {
            prefs = updated
            if let raw = try? JSONEncoder().encode(resp) {
                MoloReviewCache.save("/v1/molo/reminder_prefs", data: raw)
            }
        }
    }
}

// MARK: - 离线优先场景标记队列（白天公司随时标，回家自动同步给 M1）

struct MoloMarkUpsertResp: Decodable {
    let ok: Bool?
    let mark: MoloContextMark?
}

struct PendingContextMark: Codable, Identifiable, Equatable {
    let local_id: String
    let date: String
    let start_ms: Int
    let end_ms: Int?
    let tag: String
    let location: String
    let title: String
    let note: String
    let exclude_from_review: Bool
    let rev: Int
    let not_before_ms: Int
    var id: String { local_id }

    init(
        local_id: String,
        date: String,
        start_ms: Int,
        end_ms: Int?,
        tag: String,
        location: String,
        title: String,
        note: String,
        exclude_from_review: Bool,
        rev: Int = 1,
        not_before_ms: Int = 0
    ) {
        self.local_id = local_id
        self.date = date
        self.start_ms = start_ms
        self.end_ms = end_ms
        self.tag = tag
        self.location = location
        self.title = title
        self.note = note
        self.exclude_from_review = exclude_from_review
        self.rev = rev
        self.not_before_ms = not_before_ms
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        local_id = try c.decode(String.self, forKey: .local_id)
        date = try c.decode(String.self, forKey: .date)
        start_ms = try c.decode(Int.self, forKey: .start_ms)
        end_ms = try c.decodeIfPresent(Int.self, forKey: .end_ms)
        tag = try c.decode(String.self, forKey: .tag)
        location = try c.decodeIfPresent(String.self, forKey: .location) ?? ""
        title = try c.decode(String.self, forKey: .title)
        note = try c.decode(String.self, forKey: .note)
        exclude_from_review = try c.decode(Bool.self, forKey: .exclude_from_review)
        rev = try c.decodeIfPresent(Int.self, forKey: .rev) ?? 1
        not_before_ms = try c.decodeIfPresent(Int.self, forKey: .not_before_ms) ?? 0
    }

    func toDisplayMark(source: String = "ios_pending") -> MoloContextMark {
        MoloContextMark(
            mark_id: local_id,
            date: date,
            start_ms: start_ms,
            end_ms: end_ms,
            tag: tag,
            location: location.isEmpty ? nil : location,
            title: title,
            note: note,
            exclude_from_review: exclude_from_review ? 1 : 0,
            source: source
        )
    }
}

@MainActor
final class MoloMarkQueue: ObservableObject {
    static let shared = MoloMarkQueue()
    @Published private(set) var pending: [PendingContextMark] = []
    @Published private(set) var pendingDeletes: Set<String> = []
    @Published private(set) var flushing = false
    /// 每次有上行/删除远端确认成功后自增，驱动今日/设备/总结视图刷新
    @Published private(set) var syncNonce: Int = 0

    private static let legacyStore = "molo_pending_context_marks_v1"
    private static let legacyDeletes = "molo_pending_mark_deletes_v1"
    private var scope = ""
    private var storeKey: String { Self.legacyStore + scope }
    private var deleteStoreKey: String { Self.legacyDeletes + scope }

    /// 刚同步成功的短暂内存镜像（12 秒自动过期），防止 flush 清除 pending 后、页面下次 GET 返回前的短暂闪烁，也不遮蔽网页端后续删除
    private var recentlySynced: [String: (mark: MoloContextMark, atMs: Int)] = [:]
    private var inFlightId: String? = nil
    private var flushTask: Task<Void, Never>? = nil
    private var wakeupTask: Task<Void, Never>? = nil
    private var needsAnotherPass = false
    private var revCounter: [String: Int] = [:]

    private init() { loadPairing() }

    /// 各配对独立保留未发送队列。仅首次升级/首次配对接管未分区的旧队列。
    func loadPairing() {
        let token = Config.token
        let next = token.isEmpty ? "" : "." + SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
        flushTask?.cancel()
        wakeupTask?.cancel()
        flushTask = nil
        wakeupTask = nil
        flushing = false
        needsAnotherPass = false
        inFlightId = nil
        recentlySynced.removeAll()
        revCounter.removeAll()
        pending = []
        pendingDeletes = []
        scope = next
        if let d = UserDefaults.standard.data(forKey: storeKey),
           let arr = try? JSONDecoder().decode([PendingContextMark].self, from: d) {
            pending = arr
            for item in arr { revCounter[item.local_id] = max(revCounter[item.local_id] ?? 0, item.rev) }
        }
        if let d = UserDefaults.standard.data(forKey: deleteStoreKey),
           let arr = try? JSONDecoder().decode([String].self, from: d) {
            pendingDeletes = Set(arr)
        }
        guard !scope.isEmpty else { return }
        let defaults = UserDefaults.standard
        if let data = defaults.data(forKey: Self.legacyStore),
           let old = try? JSONDecoder().decode([PendingContextMark].self, from: data) {
            for item in old where !pendingDeletes.contains(item.local_id) && revCounter[item.local_id] == nil {
                pending.append(item)
                revCounter[item.local_id] = item.rev
            }
            save()
            defaults.removeObject(forKey: Self.legacyStore)
        }
        if let data = defaults.data(forKey: Self.legacyDeletes),
           let old = try? JSONDecoder().decode([String].self, from: data) {
            pendingDeletes.formUnion(old)
            pending.removeAll { pendingDeletes.contains($0.local_id) }
            save()
            defaults.removeObject(forKey: Self.legacyDeletes)
        }
    }

    private func save() {
        if let d = try? JSONEncoder().encode(pending) {
            UserDefaults.standard.set(d, forKey: storeKey)
        }
        if let d = try? JSONEncoder().encode(Array(pendingDeletes)) {
            UserDefaults.standard.set(d, forKey: deleteStoreKey)
        }
    }

    private func nextRev(for id: String) -> Int {
        let existing = pending.first(where: { $0.local_id == id })?.rev ?? 0
        let v = max(revCounter[id] ?? 0, existing) + 1
        revCounter[id] = v
        return v
    }

    private func locationPersisted(_ expected: String, resp: MoloMarkUpsertResp) -> Bool {
        let want = expected.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !want.isEmpty else { return resp.ok ?? true }
        let got = (resp.mark?.location ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return (resp.ok ?? true) && got == want
    }

    func marks(for dateStr: String) -> [MoloContextMark] {
        pending.filter { $0.date == dateStr && !pendingDeletes.contains($0.local_id) }.map { $0.toDisplayMark() }
    }

    /// 合并 M1 远端标记、刚同步镜像与手机本地队列：严格按 dateStr 过滤，待删项立即隐藏，本地编辑优先
    func merged(server: [MoloContextMark], for dateStr: String) -> [MoloContextMark] {
        var byId: [String: MoloContextMark] = [:]
        for m in server where m.date == dateStr && !pendingDeletes.contains(m.mark_id) {
            byId[m.mark_id] = m
        }
        let cutoff = nowMs() - 12_000
        for entry in recentlySynced.values where entry.atMs >= cutoff && entry.mark.date == dateStr && !pendingDeletes.contains(entry.mark.mark_id) {
            if byId[entry.mark.mark_id] == nil { byId[entry.mark.mark_id] = entry.mark }
        }
        for m in marks(for: dateStr) {
            byId[m.mark_id] = m
        }
        return byId.values.sorted {
            if $0.start_ms != $1.start_ms { return $0.start_ms < $1.start_ms }
            return $0.mark_id < $1.mark_id
        }
    }

    /// 极简无感一键打点：0ms 落盘本地，逐条保护 5 秒撤销窗口（严格长于 4.5s 撤销提示）后再静默上行
    @discardableResult
    func quickPinNow() -> PendingContextMark {
        let now = Date()
        let tMs = Int(now.timeIntervalSince1970 * 1000)
        let stableId = (DemoV5.on ? "demo-pin-" : "mk-") + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12).lowercased()
        let item = PendingContextMark(
            local_id: stableId,
            date: MoloMeta.dateKey(now),
            start_ms: tMs,
            end_ms: nil,
            tag: "custom",
            location: "",
            title: "",
            note: "",
            exclude_from_review: false,
            rev: DemoV5.on ? 1 : nextRev(for: stableId),
            not_before_ms: tMs + 5_000
        )
        if DemoV5.on {
            _ = DemoV5.response("/v1/molo/marks", method: "POST", json: [
                "mark_id": stableId,
                "date": item.date,
                "start_ms": tMs,
                "tag": "custom",
                "location": "",
                "title": "",
                "note": "",
                "exclude_from_review": false,
            ])
            syncNonce += 1
            return item
        }
        pendingDeletes.remove(stableId)
        recentlySynced.removeValue(forKey: stableId)
        pending.append(item)
        save()
        scheduleWakeupIfNeeded()
        return item
    }

    /// 统一撤销/删除入口：持久化待删墓碑，无论本地待同步、在途上传还是已同步远端（含离线删除）均最终一致
    @discardableResult
    func deleteMark(id: String) async -> Bool {
        if DemoV5.on {
            _ = DemoV5.response("/v1/molo/marks/delete", method: "POST", json: ["mark_id": id])
            syncNonce += 1
            return true
        }
        let localItem = pending.first(where: { $0.local_id == id })
        let notYetSent = (localItem != nil) && (inFlightId != id) && (recentlySynced[id] == nil) && ((localItem?.not_before_ms ?? 0) > nowMs())
        pending.removeAll { $0.local_id == id }
        recentlySynced.removeValue(forKey: id)
        if notYetSent {
            // 仍在保护窗口内且从未发往 M1：直接纯本地撤销即可
            pendingDeletes.remove(id)
            save()
            return true
        }
        // 持久化待删墓碑：立即从 UI 消失；若当前离线，回家恢复连网时 flush 自动补删远端
        pendingDeletes.insert(id)
        save()
        let epoch = MoloReviewCache.epoch
        await flushAndWait()
        guard epoch == MoloReviewCache.epoch else { return false }
        return !pendingDeletes.contains(id)
    }

    @discardableResult
    func deleteMark(_ mark: MoloContextMark) async -> Bool {
        await deleteMark(id: mark.mark_id)
    }

    /// 新建或按 markId 原地编辑：先原子更新本地持久化队列并绑定递增 rev，再经由单写串行队列提交 M1
    @discardableResult
    func submit(
        markId: String? = nil,
        date: String,
        startMs: Int,
        endMs: Int?,
        tag: String,
        location: String = "",
        title: String,
        note: String,
        exclude: Bool
    ) async -> Bool {
        if DemoV5.on {
            var payload: [String: Any] = [
                "date": date,
                "start_ms": startMs,
                "tag": tag,
                "location": location,
                "title": title,
                "note": note,
                "exclude_from_review": exclude,
            ]
            if let mid = markId { payload["mark_id"] = mid }
            if let e = endMs { payload["end_ms"] = e }
            _ = DemoV5.response("/v1/molo/marks", method: "POST", json: payload)
            syncNonce += 1
            return true
        }
        let stableId = markId ?? ("mk-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12).lowercased())
        let rev = nextRev(for: stableId)
        let item = PendingContextMark(
            local_id: stableId,
            date: date,
            start_ms: startMs,
            end_ms: endMs,
            tag: tag,
            location: location,
            title: title,
            note: note,
            exclude_from_review: exclude,
            rev: rev,
            not_before_ms: 0
        )
        pendingDeletes.remove(stableId)
        recentlySynced.removeValue(forKey: stableId)
        if let idx = pending.firstIndex(where: { $0.local_id == stableId }) {
            pending[idx] = item
        } else {
            pending.append(item)
        }
        save()
        let epoch = MoloReviewCache.epoch
        await flushAndWait()
        guard epoch == MoloReviewCache.epoch else { return false }
        return !pending.contains(where: { $0.local_id == stableId })
    }

    /// 批量原子落盘多日/多条标记，再统一发起单次 flush，避免离线保存跨多天时重复重试或中途丢失
    @discardableResult
    func submitBatch(_ batch: [(markId: String?, date: String, startMs: Int, endMs: Int?, tag: String, location: String, title: String, note: String, exclude: Bool)]) async -> Bool {
        guard !batch.isEmpty else { return true }
        if DemoV5.on {
            for entry in batch {
                var payload: [String: Any] = [
                    "date": entry.date,
                    "start_ms": entry.startMs,
                    "tag": entry.tag,
                    "location": entry.location,
                    "title": entry.title,
                    "note": entry.note,
                    "exclude_from_review": entry.exclude,
                ]
                if let mid = entry.markId { payload["mark_id"] = mid }
                if let e = entry.endMs { payload["end_ms"] = e }
                _ = DemoV5.response("/v1/molo/marks", method: "POST", json: payload)
            }
            syncNonce += 1
            return true
        }
        var ids: [String] = []
        ids.reserveCapacity(batch.count)
        for entry in batch {
            let stableId = entry.markId ?? ("mk-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12).lowercased())
            ids.append(stableId)
            let rev = nextRev(for: stableId)
            let item = PendingContextMark(
                local_id: stableId,
                date: entry.date,
                start_ms: entry.startMs,
                end_ms: entry.endMs,
                tag: entry.tag,
                location: entry.location,
                title: entry.title,
                note: entry.note,
                exclude_from_review: entry.exclude,
                rev: rev,
                not_before_ms: 0
            )
            pendingDeletes.remove(stableId)
            recentlySynced.removeValue(forKey: stableId)
            if let idx = pending.firstIndex(where: { $0.local_id == stableId }) {
                pending[idx] = item
            } else {
                pending.append(item)
            }
        }
        save()
        let epoch = MoloReviewCache.epoch
        await flushAndWait()
        guard epoch == MoloReviewCache.epoch else { return false }
        let pendingIds = Set(pending.map { $0.local_id })
        return ids.allSatisfy { !pendingIds.contains($0) }
    }

    /// 供系统快捷指令（AppIntents）调用：0ms 先原子持久化落盘手机离线队列，再以严格有界超时尝试同步 M1（离线不阻塞自动化）
    @discardableResult
    func enqueueForShortcutBatch(
        _ batch: [(date: String, startMs: Int, endMs: Int?, tag: String, location: String, title: String, note: String, exclude: Bool)],
        timeoutSec: Double = 2.5
    ) async -> Bool {
        guard !batch.isEmpty else { return true }
        if DemoV5.on {
            return await submitBatch(batch.map { (nil, $0.date, $0.startMs, $0.endMs, $0.tag, $0.location, $0.title, $0.note, $0.exclude) })
        }
        var ids: [String] = []
        ids.reserveCapacity(batch.count)
        for entry in batch {
            let stableId = "mk-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12).lowercased()
            ids.append(stableId)
            let rev = nextRev(for: stableId)
            let item = PendingContextMark(
                local_id: stableId,
                date: entry.date,
                start_ms: entry.startMs,
                end_ms: entry.endMs,
                tag: entry.tag,
                location: entry.location,
                title: entry.title,
                note: entry.note,
                exclude_from_review: entry.exclude,
                rev: rev,
                not_before_ms: 0
            )
            pendingDeletes.remove(stableId)
            recentlySynced.removeValue(forKey: stableId)
            pending.append(item)
        }
        save()
        flush()
        let deadline = UInt64(max(0.3, timeoutSec) * 1_000_000_000)
        let epoch = MoloReviewCache.epoch
        let currentFlush = self.flushTask
        await withCheckedContinuation { (cont: CheckedContinuation<Void, Never>) in
            var resumed = false
            let finish: @MainActor () -> Void = {
                guard !resumed else { return }
                resumed = true
                cont.resume()
            }
            Task { @MainActor in
                await currentFlush?.value
                finish()
            }
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: deadline)
                finish()
            }
        }
        guard epoch == MoloReviewCache.epoch else { return false }
        let pendingIds = Set(pending.map { $0.local_id })
        return ids.allSatisfy { !pendingIds.contains($0) }
    }

    @discardableResult
    func enqueueForShortcut(
        date: String,
        startMs: Int,
        endMs: Int?,
        tag: String,
        location: String = "",
        title: String,
        note: String = "",
        exclude: Bool = false,
        timeoutSec: Double = 2.5
    ) async -> Bool {
        await enqueueForShortcutBatch([(date, startMs, endMs, tag, location, title, note, exclude)], timeoutSec: timeoutSec)
    }

    func flush() {
        if scope.isEmpty && !Config.token.isEmpty { loadPairing() }
        needsAnotherPass = true
        if flushTask != nil { return }
        startFlushLoop()
    }

    private func flushAndWait() async {
        needsAnotherPass = true
        if flushTask == nil { startFlushLoop() }
        await flushTask?.value
    }

    private func startFlushLoop() {
        flushing = true
        let epoch = MoloReviewCache.epoch
        flushTask = Task { [weak self] in
            guard let self, !Task.isCancelled, epoch == MoloReviewCache.epoch else { return }
            defer {
                if epoch == MoloReviewCache.epoch && !Task.isCancelled {
                    self.flushing = false
                    self.flushTask = nil
                    self.scheduleWakeupIfNeeded()
                }
            }
            while self.needsAnotherPass && !Task.isCancelled && epoch == MoloReviewCache.epoch {
                self.needsAnotherPass = false
                await self.runOnePass()
            }
        }
    }

    private func runOnePass() async {
        // 演示模式下绝不拿真实待同步队列去消费 DemoV5 假响应，避免误清真实离线数据
        guard !DemoV5.on else { return }
        let epoch = MoloReviewCache.epoch
        // 1. 先串行清空持久化待删墓碑（远端确认 2xx 才清除，离线自动保留待下次重试）
        let delIds = Array(pendingDeletes)
        for id in delIds {
            guard !DemoV5.on else { return }
            guard pendingDeletes.contains(id) else { continue }
            inFlightId = id
            let resp = try? await MoloAPI.post("/v1/molo/marks/delete", json: ["mark_id": id], as: MoloSimpleResp.self, timeout: 10, allowDemo: false, markEpoch: epoch)
            guard !Task.isCancelled, epoch == MoloReviewCache.epoch else { return }
            inFlightId = nil
            guard !DemoV5.on else { return }
            if resp != nil {
                DayArchive.shared.confirmed(id)
                pendingDeletes.remove(id)
                recentlySynced.removeValue(forKey: id)
                save()
                syncNonce += 1
            }
        }

        // 2. 再串行上行已到期的待同步标记（每次发送前读取最新快照与 rev，确保单 mark_id 严格有序且新编辑不被旧快照覆盖）
        let candidateIds = pending.map(\.local_id)
        for id in candidateIds {
            guard !DemoV5.on else { return }
            guard !pendingDeletes.contains(id),
                  let item = pending.first(where: { $0.local_id == id }) else {
                continue
            }
            if item.not_before_ms > nowMs() { continue }
            let sentRev = item.rev
            var payload: [String: Any] = [
                "mark_id": item.local_id,
                "date": item.date,
                "start_ms": item.start_ms,
                "tag": item.tag,
                "location": item.location,
                "title": item.title,
                "note": item.note,
                "exclude_from_review": item.exclude_from_review,
                "source": "ios",
            ]
            if let e = item.end_ms { payload["end_ms"] = e }

            inFlightId = id
            let resp = try? await MoloAPI.post("/v1/molo/marks", json: payload, as: MoloMarkUpsertResp.self, timeout: 10, allowDemo: false, markEpoch: epoch)
            guard !Task.isCancelled, epoch == MoloReviewCache.epoch else { return }
            inFlightId = nil
            guard !DemoV5.on else { return }

            if pendingDeletes.contains(id) {
                // 在途期间被用户删除：立刻再来一轮走阶段 1 删远端
                needsAnotherPass = true
                continue
            }
            guard let resp, locationPersisted(item.location, resp: resp) else { continue }

            if let cur = pending.first(where: { $0.local_id == id }), cur.rev == sentRev {
                let syncedMark = resp.mark ?? item.toDisplayMark(source: "ios")
                DayArchive.shared.confirmed(id, replacement: syncedMark)
                recentlySynced[id] = (syncedMark, nowMs())
                let pruneCutoff = nowMs() - 15_000
                recentlySynced = recentlySynced.filter { $0.value.atMs >= pruneCutoff }
                pending.removeAll { $0.local_id == id }
                save()
                syncNonce += 1
            } else if pending.contains(where: { $0.local_id == id }) {
                // 在途期间用户又编辑了更高版本：继续发最新 rev
                needsAnotherPass = true
            }
        }
    }

    private func scheduleWakeupIfNeeded() {
        wakeupTask?.cancel()
        wakeupTask = nil
        let now = nowMs()
        let futureTimes = pending.filter { !pendingDeletes.contains($0.local_id) && $0.not_before_ms > now }.map(\.not_before_ms)
        guard let earliest = futureTimes.min() else { return }
        let waitMs = max(100, earliest - now + 80)
        wakeupTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(waitMs) * 1_000_000)
            guard !Task.isCancelled else { return }
            self?.flush()
        }
    }
}

// MARK: - 全局人物画像缓存（供对话流 WhoTag 实时显示人名 + 认领声纹）

@MainActor
final class MoloPersonaStore: ObservableObject {
    static let shared = MoloPersonaStore()
    private static let path = "/v1/molo/speakers"
    @Published private(set) var personas = MoloAPI.cached(MoloPersonaStore.path, as: MoloSpeakersResp.self)?.personas ?? []
    @Published private(set) var supportsAliases = false
    @Published private(set) var session = UUID()
    private var requestID = UUID()

    // 切换演示或换绑时立即丢弃旧画像。换绑回调发生在旧磁盘缓存清理之前。
    func reset() {
        session = UUID()
        requestID = UUID()
        let demo = DemoV5.on ? MoloAPI.cached(Self.path, as: MoloSpeakersResp.self) : nil
        supportsAliases = demo?.supports_aliases == true
        personas = demo?.personas ?? []
    }

    func refresh() async {
        let id = UUID(), epoch = MoloReviewCache.epoch, demo = DemoV5.on
        let token = Config.token
        requestID = id
        let response = try? await MoloAPI.get(Self.path, as: MoloSpeakersResp.self, timeout: 10, cacheResponse: false)
        guard id == requestID, epoch == MoloReviewCache.epoch, demo == DemoV5.on, token == Config.token else { return }
        // 仅最新一次刷新可以同时替换界面和离线副本。
        if !demo, !token.isEmpty, let response, let data = try? JSONEncoder().encode(response) {
            MoloReviewCache.save(Self.path, data: data)
        }
        supportsAliases = response?.supports_aliases == true
        let result = response ?? MoloAPI.cached(Self.path, as: MoloSpeakersResp.self)
        personas = result?.personas ?? []
    }

    func submit(_ action: String, json: [String: Any], session expected: UUID) async throws -> MoloSimpleResp {
        guard session == expected else { throw CancellationError() }
        let path = Self.path + action
        // 演示操作只在当前主线程会话内处理，绝不跨异步等待发送给真实 Mac。
        if DemoV5.on {
            guard let data = DemoV5.response(path, method: "POST", json: json) else {
                throw Server.Failure(errorDescription: "演示模式暂不支持此操作")
            }
            return try JSONDecoder().decode(MoloSimpleResp.self, from: data)
        }
        let response = try await MoloAPI.post(path, json: json, as: MoloSimpleResp.self,
                                              allowDemo: false, markEpoch: MoloReviewCache.epoch)
        guard session == expected else { throw CancellationError() }
        return response
    }

    func displayName(for speakerId: String?) -> String? {
        guard let sid = speakerId, !sid.isEmpty else { return nil }
        if sid == "me" { return "我" }
        if let found = personas.first(where: { $0.speaker_id == sid }) {
            return found.display_name
        }
        return sid == "other" ? "别人" : sid
    }

    var otherPersonas: [MoloSpeakerPersona] {
        personas.filter { $0.speaker_id != "me" }
    }
}
