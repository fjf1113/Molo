import AppIntents
import Foundation

// MARK: - 方案 B：Molo 原生系统快捷指令动作（支持离线落盘手机队列，无需开 Tailscale，回家连 Wi-Fi 自动同步 M1）

private struct ActiveWorkoutSession: Codable {
    var startMs: Int
    var name: String
    var location: String
}

private enum MoloWorkoutSessionStore {
    static let key = "molo_active_workout_session_v1"
    private static let lock = NSLock()

    static func saveStart(nowMs: Int, name: String, location: String) {
        let s = ActiveWorkoutSession(startMs: nowMs, name: name, location: location)
        guard let d = try? JSONEncoder().encode(s) else { return }
        lock.lock()
        UserDefaults.standard.set(d, forKey: key)
        lock.unlock()
    }

    static func consumeIfValid(nowMs: Int, maxAgeMs: Int = 6 * 3_600_000) -> ActiveWorkoutSession? {
        lock.lock()
        defer { lock.unlock() }
        guard let d = UserDefaults.standard.data(forKey: key),
              let s = try? JSONDecoder().decode(ActiveWorkoutSession.self, from: d) else {
            return nil
        }
        UserDefaults.standard.removeObject(forKey: key)
        guard s.startMs <= nowMs, nowMs - s.startMs <= maxAgeMs else { return nil }
        return s
    }

    /// 跨午夜时段自动按本地 00:00 拆分为同日片段，确保每条标记都落在对应日期的 [00:00, 23:59:59.999] 内
    static func splitByLocalDay(startMs: Int, endMs: Int) -> [(date: String, startMs: Int, endMs: Int)] {
        let lo = min(startMs, endMs)
        let hi = max(startMs, endMs)
        let cal = Calendar.current
        var curStart = lo
        var out: [(String, Int, Int)] = []
        while curStart <= hi && out.count < 3 {
            let curDate = Date(timeIntervalSince1970: Double(curStart) / 1000.0)
            let dKey = MoloMeta.dateKey(curDate)
            let nextMidnight = cal.date(byAdding: .day, value: 1, to: cal.startOfDay(for: curDate))
            let dayEndMs = nextMidnight.map { Int($0.timeIntervalSince1970 * 1000) - 1 } ?? hi
            let segEnd = min(hi, dayEndMs)
            out.append((dKey, curStart, max(curStart, segEnd)))
            if segEnd >= hi { break }
            curStart = dayEndMs + 1
        }
        return out
    }
}

enum MoloShortcutTagOption: String, AppEnum {
    case workout
    case meeting
    case oneOnOne = "one_on_one"
    case overtime
    case businessTrip = "business_trip"
    case relationship
    case social
    case vacation
    case idea
    case entertainment
    case custom

    static var typeDisplayRepresentation: TypeDisplayRepresentation { "Molo 场景标签" }

    static var caseDisplayRepresentations: [MoloShortcutTagOption: DisplayRepresentation] {
        [
            .workout: "健身 / 运动",
            .meeting: "开会 / 评审",
            .oneOnOne: "1对1 沟通 / 汇报",
            .overtime: "加班",
            .businessTrip: "出差",
            .relationship: "亲密关系 / 深聊",
            .social: "社交 / 饭局",
            .vacation: "休假",
            .idea: "灵感 / 备忘",
            .entertainment: "娱乐 / 刷视频（过滤）",
            .custom: "自定义标签",
        ]
    }
}

struct MoloStartWorkoutIntent: AppIntent {
    static var title: LocalizedStringResource { "开始 Molo 健身计时" }
    static var description: IntentDescription { IntentDescription("配合「Apple Watch 体能训练开始时」个人自动化使用：静默记下开始时间，结束训练时自动生成精准时间段标记。") }
    static var openAppWhenRun: Bool { false }

    @Parameter(title: "训练名称", default: "健身")
    var workoutName: String

    @Parameter(title: "地点（选填）", default: "")
    var location: String

    static var parameterSummary: some ParameterSummary {
        Summary("开始 Molo 健身计时（\(\.$workoutName)）") {
            \.$location
        }
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let nowMs = Int(Date().timeIntervalSince1970 * 1000)
        let cleanName = workoutName.trimmingCharacters(in: .whitespacesAndNewlines)
        let finalName = cleanName.isEmpty ? "健身" : String(cleanName.prefix(40))
        let cleanLoc = String(location.trimmingCharacters(in: .whitespacesAndNewlines).prefix(40))
        MoloWorkoutSessionStore.saveStart(nowMs: nowMs, name: finalName, location: cleanLoc)
        return .result(dialog: "已记下 Molo「\(finalName)」开始时间，训练结束时将自动记录标记。")
    }
}

struct MoloFinishWorkoutIntent: AppIntent {
    static var title: LocalizedStringResource { "结束并记录 Molo 健身" }
    static var description: IntentDescription { IntentDescription("配合「Apple Watch 体能训练结束时」个人自动化使用：离线先落盘手机队列，连上家里 Wi-Fi 自动同步 M1 复盘。") }
    static var openAppWhenRun: Bool { false }

    @Parameter(title: "训练名称（留空沿用开始时名称）", default: "")
    var workoutName: String

    @Parameter(title: "地点（选填）", default: "")
    var location: String

    @Parameter(title: "未配开始自动化时的默认时长（分钟）", default: 45)
    var fallbackMinutes: Int

    static var parameterSummary: some ParameterSummary {
        Summary("结束并记录 Molo 健身") {
            \.$workoutName
            \.$location
            \.$fallbackMinutes
        }
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let now = Date()
        let endMs = Int(now.timeIntervalSince1970 * 1000)
        let session = MoloWorkoutSessionStore.consumeIfValid(nowMs: endMs)
        let clampedMin = max(5, min(360, fallbackMinutes))
        let startMs = session?.startMs ?? (endMs - clampedMin * 60_000)

        let overrideName = workoutName.trimmingCharacters(in: .whitespacesAndNewlines)
        let title = !overrideName.isEmpty ? String(overrideName.prefix(40)) : (session?.name.isEmpty == false ? session!.name : "健身")
        let overrideLoc = location.trimmingCharacters(in: .whitespacesAndNewlines)
        let loc = !overrideLoc.isEmpty ? String(overrideLoc.prefix(40)) : (session?.location ?? "")
        let durMin = max(1, (endMs - startMs) / 60_000)
        let noteText = "由 Apple Watch 体能训练自动化记录（约 \(durMin) 分钟）"
        let segments = MoloWorkoutSessionStore.splitByLocalDay(startMs: startMs, endMs: endMs)
        let batch = segments.map { seg in
            (date: seg.date, startMs: seg.startMs, endMs: Optional(seg.endMs), tag: "workout", location: loc, title: title, note: noteText, exclude: false)
        }

        let synced = await MoloMarkQueue.shared.enqueueForShortcutBatch(batch)
        let stateMsg = synced ? "已同步到 M1" : "已存手机离线队列，回家自动同步"
        return .result(dialog: "Molo 已记录「\(title)」（\(durMin) 分钟），\(stateMsg)。")
    }
}

struct MoloAddSceneMarkIntent: AppIntent {
    static var title: LocalizedStringResource { "添加 Molo 场景标记" }
    static var description: IntentDescription { IntentDescription("快速往 Molo 添加一条场景标记或快捷打点（支持离线排队，回家自动同步 M1）。") }
    static var openAppWhenRun: Bool { false }

    @Parameter(title: "场景标签", default: .workout)
    var tag: MoloShortcutTagOption

    @Parameter(title: "自定义标签名（仅标签选自定义时有效）", default: "")
    var customTagName: String

    @Parameter(title: "主题（选填）", default: "")
    var markTitle: String

    @Parameter(title: "地点（选填）", default: "")
    var location: String

    @Parameter(title: "持续分钟（0 表示只打当前时刻点）", default: 0)
    var durationMinutes: Int

    @Parameter(title: "备注（选填）", default: "")
    var note: String

    static var parameterSummary: some ParameterSummary {
        Summary("向 Molo 添加 \(\.$tag) 标记") {
            \.$customTagName
            \.$markTitle
            \.$location
            \.$durationMinutes
            \.$note
        }
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let now = Date()
        let nowMs = Int(now.timeIntervalSince1970 * 1000)
        let clampedDur = max(0, min(720, durationMinutes))
        let startMs = clampedDur > 0 ? (nowMs - clampedDur * 60_000) : nowMs
        let endMs: Int? = clampedDur > 0 ? nowMs : nil

        let resolvedTag: String = await MainActor.run {
            if tag == .custom {
                let clean = MoloCustomTagStore.sanitizeName(customTagName)
                if !clean.isEmpty {
                    return MoloCustomTagStore.shared.upsert(name: clean, icon: MoloCustomTagStore.cachedIcon(forCustomName: clean))
                }
                return "custom"
            }
            return tag.rawValue
        }
        let cleanTitle = String(markTitle.trimmingCharacters(in: .whitespacesAndNewlines).prefix(120))
        let cleanLoc = String(location.trimmingCharacters(in: .whitespacesAndNewlines).prefix(60))
        let cleanNote = String(note.trimmingCharacters(in: .whitespacesAndNewlines).prefix(400))
        let excl = (resolvedTag == "entertainment")

        let batch: [(date: String, startMs: Int, endMs: Int?, tag: String, location: String, title: String, note: String, exclude: Bool)]
        if let e = endMs {
            batch = MoloWorkoutSessionStore.splitByLocalDay(startMs: startMs, endMs: e).map { seg in
                (date: seg.date, startMs: seg.startMs, endMs: Optional(seg.endMs), tag: resolvedTag, location: cleanLoc, title: cleanTitle, note: cleanNote, exclude: excl)
            }
        } else {
            batch = [(date: MoloMeta.dateKey(now), startMs: startMs, endMs: nil, tag: resolvedTag, location: cleanLoc, title: cleanTitle, note: cleanNote, exclude: excl)]
        }

        let synced = await MoloMarkQueue.shared.enqueueForShortcutBatch(batch)
        let label = MoloMeta.tagLabel(resolvedTag)
        let stateMsg = synced ? "已同步到 M1" : "已存手机离线队列，回家自动同步"
        return .result(dialog: "已添加 Molo「\(label)」标记，\(stateMsg)。")
    }
}

struct MoloAppShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: MoloStartWorkoutIntent(),
            phrases: [
                "用 \(.applicationName) 开始健身计时",
                "开始 \(.applicationName) 健身",
            ],
            shortTitle: "开始健身计时",
            systemImageName: "figure.run"
        )
        AppShortcut(
            intent: MoloFinishWorkoutIntent(),
            phrases: [
                "用 \(.applicationName) 记录健身",
                "结束 \(.applicationName) 健身",
            ],
            shortTitle: "结束并记录健身",
            systemImageName: "checkmark.circle.fill"
        )
        AppShortcut(
            intent: MoloAddSceneMarkIntent(),
            phrases: [
                "在 \(.applicationName) 添加场景标记",
                "用 \(.applicationName) 打点",
            ],
            shortTitle: "添加场景标记",
            systemImageName: "bookmark.fill"
        )
    }
}
