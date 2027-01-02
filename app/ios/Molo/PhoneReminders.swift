import Foundation
import Combine
import CryptoKit
import EventKit

/// The Mac resolves holidays, explicit reschedules and the two alarm times before caching.
struct PhoneReminderPlan: Codable, Equatable {
    let key, list, account, due, notes: String
    let zone_minutes, early_minutes: Int
    var tag: String { "[molo:\(key)]" }

    func choosing(_ time: String) -> Self {
        Self(key: key, list: list, account: account, due: time, notes: notes,
             zone_minutes: zone_minutes, early_minutes: 0)
    }

    func date() throws -> Date {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = Calendar(identifier: .gregorian)
        f.dateFormat = "yyyy-MM-dd HH:mm"
        guard (-840...840).contains(zone_minutes), (0...1440).contains(early_minutes),
              key.range(of: "^[0-9a-f]{16}$", options: .regularExpression) != nil,
              notes.hasSuffix(tag), !list.isEmpty else { throw PhoneReminderError("提醒配置无效，请重新同步复盘") }
        f.timeZone = TimeZone(secondsFromGMT: zone_minutes * 60)
        guard let date = f.date(from: due), f.string(from: date) == due else {
            throw PhoneReminderError("提醒时间无效")
        }
        return date
    }
}

extension MoloTodoItem {
    var offlinePlan: PhoneReminderPlan? { phone_plan ?? phone_choice }

    var needsPhoneDate: Bool {
        guard pending_op == nil else { return false }
        if phone_choice != nil { return true }
        guard ["candidate", "failed", "revoked"].contains(status) else { return false }
        if due_kind == "unknown" { return true }
        guard let date = try? phone_plan?.date() else { return false }
        return date <= Date()
    }
}

struct PhoneReminderError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

enum ReminderMatch: Equatable { case missing, unchanged, edited, completed, duplicate }

@MainActor protocol PhoneReminderStore {
    var canReadWithoutPrompt: Bool { get }
    var localID: String? { get }
    func inspect(_ plan: PhoneReminderPlan, title: String) async throws -> ReminderMatch
    func create(_ plan: PhoneReminderPlan, title: String, date: Date) throws
    func prepareDuplicateRemoval(_ own: PhoneReceipt, keeping plan: PhoneReminderPlan, title: String) throws -> String?
    func remove() throws
}

@MainActor final class NativeReminderStore: PhoneReminderStore {
    var canReadWithoutPrompt: Bool { EKEventStore.authorizationStatus(for: .reminder) == .fullAccess }
    private let store = EKEventStore()
    private var list: EKCalendar?
    private var found: EKReminder?
    private var duplicates: [EKReminder] = []
    var localID: String? { found?.calendarItemIdentifier }

    func inspect(_ plan: PhoneReminderPlan, title: String) async throws -> ReminderMatch {
        guard try await store.requestFullAccessToReminders() else {
            throw PhoneReminderError("请在系统设置中允许 Molo 访问提醒事项")
        }
        let calendars = store.calendars(for: .reminder).filter { calendar in
            guard calendar.title == plan.list, calendar.source.sourceType == .calDAV else { return false }
            let account = plan.account.isEmpty ? "iCloud" : plan.account
            return calendar.source.title.caseInsensitiveCompare(account) == .orderedSame
        }
        guard let calendar = calendars.first else {
            throw PhoneReminderError("手机未找到「\(plan.list)」列表，请在苹果提醒事项中检查账户和列表同步")
        }
        guard calendars.count == 1 else { throw PhoneReminderError("有多个「\(plan.list)」列表，请先核对") }
        guard calendar.allowsContentModifications else { throw PhoneReminderError("「\(plan.list)」列表只读，无法修改") }
        list = calendar
        let predicate = store.predicateForReminders(in: [calendar])
        let reminders: [EKReminder]? = await withCheckedContinuation { continuation in
            _ = store.fetchReminders(matching: predicate) { values in continuation.resume(returning: values) }
        }
        guard let reminders else { throw PhoneReminderError("暂时无法核对提醒，请稍后重试") }
        // Include completed items and renamed reminders. A matching tag always prevents another insert.
        let hits = reminders.filter { ($0.notes ?? "").contains(plan.tag) }
        guard hits.count <= 1 else { duplicates = hits; return .duplicate }
        guard let item = hits.first else { return .missing }
        let result = try compare(item, plan: plan, title: title)
        if result == .unchanged { found = item }
        return result
    }

    private func compare(_ item: EKReminder, plan: PhoneReminderPlan, title: String) throws -> ReminderMatch {
        if item.isCompleted { return .completed }
        let due = try plan.date()
        let alarms = item.alarms ?? []
        let hasDue = alarms.contains { $0.absoluteDate == due || ($0.absoluteDate == nil && $0.relativeOffset == 0) }
        let hasEarly = alarms.contains { $0.absoluteDate == nil && $0.relativeOffset == -Double(plan.early_minutes * 60) }
        guard item.title == title, item.notes == plan.notes, item.dueDateComponents?.date == due,
              !item.hasRecurrenceRules, item.priority == 0, item.url == nil, (item.location ?? "").isEmpty,
              hasDue, alarms.count == (plan.early_minutes > 0 ? 2 : 1),
              plan.early_minutes == 0 || hasEarly else { return .edited }
        return .unchanged
    }

    // Only the exact pair can be offered for a user-confirmed cleanup. The survivor must
    // match the live Mac plan and the other ID must be the one this iPhone actually created.
    func prepareDuplicateRemoval(_ own: PhoneReceipt, keeping plan: PhoneReminderPlan, title: String) throws -> String? {
        guard duplicates.count == 2, let id = own.localID, !id.isEmpty,
              let local = duplicates.first(where: { $0.calendarItemIdentifier == id }),
              let survivor = duplicates.first(where: { $0.calendarItemIdentifier != id }),
              try compare(local, plan: own.plan, title: own.title) == .unchanged,
              try compare(survivor, plan: plan, title: title) == .unchanged else { return nil }
        found = local
        return survivor.calendarItemIdentifier
    }

    func create(_ plan: PhoneReminderPlan, title: String, date: Date) throws {
        guard let list else { throw PhoneReminderError("找不到提醒列表") }
        let reminder = EKReminder(eventStore: store)
        reminder.calendar = list
        reminder.title = title
        reminder.notes = plan.notes
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(secondsFromGMT: plan.zone_minutes * 60)!
        reminder.dueDateComponents = cal.dateComponents([.calendar, .timeZone, .year, .month, .day, .hour, .minute, .second], from: date)
        reminder.addAlarm(EKAlarm(absoluteDate: date))
        if plan.early_minutes > 0 { reminder.addAlarm(EKAlarm(relativeOffset: -Double(plan.early_minutes * 60))) }
        try store.save(reminder, commit: true)
        found = reminder
    }

    func remove() throws {
        guard let found, !found.isCompleted else { throw PhoneReminderError("提醒已变化，请核对") }
        try store.remove(found, commit: true)
    }
}

/// A prepared entry is durable before EventKit changes anything. Recovery only reads, never replays a write.
struct PhoneReceipt: Codable {
    enum Phase: String, Codable { case prepared, pending, confirmed, conflict }
    let id, todo, title: String
    let plan: PhoneReminderPlan
    let version: Int
    let removed: Bool
    let previous: String?
    var phase: Phase
    var confirmedVersion: Int?
    var localID: String?
    // Preserve the cached plan for preflight on retry or revoke, even across relaunch.
    struct Selection: Codable {
        let source: PhoneReminderPlan
        let originalDay: String
    }
    var selection: Selection? = nil
    var createdHere: Bool? = nil
    var payload: [String: Any] {
        var data: [String: Any] = ["todo_id": todo, "version": version, "dedup_key": plan.key, "due": plan.due,
         "action": removed ? "phone_revoked" : "phone_added", "idempotency_key": id, "previous": previous ?? "",
         "early_minutes": plan.early_minutes, "list": plan.list, "account": plan.account]
        if let selection { data["original_day"] = selection.originalDay }
        return data
    }
}

struct PhoneReceiptConflict: Error {}

struct PhoneDuplicate: Error, Identifiable {
    let id: String
    let item: MoloTodoItem
    let localDue, survivorID, survivorDue: String
}

struct PhoneReply: Decodable {
    let ok: Bool
    let status: String?
    let version: Int?
}

@MainActor final class PhoneReminders: ObservableObject {
    static let shared = PhoneReminders()
    @Published private(set) var entries: [String: PhoneReceipt] = [:]
    @Published private(set) var busy: Set<String> = []
    @Published private(set) var revision = 0
    private let summaryStore = EKEventStore()

    struct CardSummary: Equatable {
        let readable: Bool
        let upcomingIncomplete: Int
        let todayTotal: Int
        let todayCompleted: Int
    }

    /// 静默读取苹果提醒事项 iCloud「Molo」列表摘要（仅已获 .fullAccess 权限时查询，绝不主动弹权限框）。
    func fetchCardSummary(listName: String = "Molo", account: String = "iCloud") async -> CardSummary {
        guard !DemoV5.on, EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else {
            return CardSummary(readable: false, upcomingIncomplete: 0, todayTotal: 0, todayCompleted: 0)
        }
        let targets = summaryStore.calendars(for: .reminder).filter { calendar in
            guard calendar.title == listName, calendar.source.sourceType == .calDAV else { return false }
            let acc = account.isEmpty ? "iCloud" : account
            return calendar.source.title.caseInsensitiveCompare(acc) == .orderedSame
        }
        guard targets.count == 1 else {
            return CardSummary(readable: false, upcomingIncomplete: 0, todayTotal: 0, todayCompleted: 0)
        }
        let predicate = summaryStore.predicateForReminders(in: targets)
        let fetched: [EKReminder]? = await withCheckedContinuation { continuation in
            _ = summaryStore.fetchReminders(matching: predicate) { values in
                continuation.resume(returning: values)
            }
        }
        guard let items = fetched else {
            return CardSummary(readable: false, upcomingIncomplete: 0, todayTotal: 0, todayCompleted: 0)
        }
        let cal = Calendar.current
        let todayStart = cal.startOfDay(for: Date())
        var upcoming = 0
        var todayTotal = 0
        var todayDone = 0
        for r in items {
            let due = r.dueDateComponents?.date
            if let due, cal.isDateInToday(due) {
                todayTotal += 1
                if r.isCompleted { todayDone += 1 }
            }
            if !r.isCompleted {
                if due == nil || due! >= todayStart {
                    upcoming += 1
                }
            }
        }
        return CardSummary(readable: true, upcomingIncomplete: upcoming, todayTotal: todayTotal, todayCompleted: todayDone)
    }
    private var sending = false
    private var generation: UInt64 = 0
    private var token = ""
    private var url: URL?
    private let folder: URL
    private let makeStore: () -> PhoneReminderStore

    init(folder: URL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("MoloPhoneReceipts"), makeStore: @escaping @MainActor () -> PhoneReminderStore = { NativeReminderStore() }) {
        self.folder = folder
        self.makeStore = makeStore
        reload()
    }

    func reload() {
        generation &+= 1
        token = Config.token
        entries = [:]
        url = nil
        guard !token.isEmpty else { return }
        do {
            var dir = folder
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try dir.setResourceValues(values)
            let scope = SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
            let file = dir.appendingPathComponent(scope + ".json")
            if FileManager.default.fileExists(atPath: file.path) {
                entries = try JSONDecoder().decode([String: PhoneReceipt].self, from: Data(contentsOf: file))
            }
            url = file
        } catch { url = nil } // Never overwrite an unreadable journal.
    }

    private func put(_ receipt: PhoneReceipt?, for id: String) throws {
        guard let url, token == Config.token, !DemoV5.on else { throw PhoneReminderError("请解锁手机并检查配对后重试") }
        var copy = entries
        copy[id] = receipt
        try JSONEncoder().encode(copy).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        entries = copy
    }

    func receipt(for item: MoloTodoItem) -> PhoneReceipt? {
        guard !DemoV5.on, token == Config.token, let entry = entries[item.todo_id] else { return nil }
        if let version = entry.confirmedVersion, item.version >= version { return nil }
        return entry
    }

    private func preflight(_ item: MoloTodoItem, old: PhoneReceipt?, plan: PhoneReminderPlan) async throws -> Bool {
        guard let day = item.date, ServerLink.shared.active != nil else { return false }
        let latest: MoloReviewDetailResp
        do {
            latest = try await MoloAPI.get("/v1/molo/review?date=\(day)", as: MoloReviewDetailResp.self,
                                            timeout: 4, allowDemo: false, cacheResponse: false)
        } catch let error as URLError where [.timedOut, .networkConnectionLost, .notConnectedToInternet,
                                              .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed,
                                              .dataNotAllowed, .internationalRoamingOff, .cannotLoadFromNetwork].contains(error.code) {
            return false // The link probe can lag behind a Mac shutdown.
        }
        let changed = PhoneReminderError("待办已更新，请刷新复盘后核对")
        guard let fresh = latest.todos?.first(where: { $0.todo_id == item.todo_id }) else { throw changed }
        if let old, let previous = old.removed ? old.previous : old.id,
           fresh.op_token == "phone_added:" + previous, ["phone_added", "synced"].contains(fresh.status),
           fresh.version == old.version + 1 || fresh.version == old.version + 2 { return true }
        guard fresh.version == (old?.version ?? item.version), fresh.offlinePlan == plan,
              fresh.status == item.status, fresh.op_token == item.op_token, fresh.pending_op == nil else { throw changed }
        return true
    }

    private func current(_ session: UInt64, _ epoch: UInt64) -> Bool {
        session == generation && epoch == MoloReviewCache.epoch && !DemoV5.on && token == Config.token
    }

    /// A late receipt can conflict after a subsequent web action. Unlock only a
    /// newer, stable review that agrees with both the live Mac and this phone.
    /// Retain the block for older cached reviews. Cleanup needs a separate confirmation.
    func recheck(_ item: MoloTodoItem, confirming choice: PhoneDuplicate? = nil) async throws -> String {
        let id = item.todo_id
        guard !busy.contains(id), var record = receipt(for: item), record.phase == .conflict,
              item.version > record.version, item.pending_op == nil, ["synced", "revoked"].contains(item.status),
              let plan = item.phone_plan, plan.key == record.plan.key,
              plan.list == record.plan.list, plan.account == record.plan.account else {
            throw PhoneReminderError("请刷新复盘并核对苹果提醒事项")
        }
        busy.insert(id)
        defer { busy.remove(id) }
        let session = generation, epoch = MoloReviewCache.epoch
        guard try await preflight(item, old: nil, plan: plan) else {
            throw PhoneReminderError("请连接 Mac 后重新核对")
        }
        guard current(session, epoch) else { throw CancellationError() }
        let native = makeStore()
        let match = try await native.inspect(plan, title: item.title)
        guard current(session, epoch), entries[id]?.id == record.id else { throw CancellationError() }
        if match == .duplicate {
            guard item.status == "synced", !record.removed, record.createdHere == true,
                  let survivor = try native.prepareDuplicateRemoval(record, keeping: plan, title: item.title),
                  !survivor.isEmpty, survivor != record.localID, native.localID == record.localID else {
                throw PhoneReminderError("发现重复提醒，内容或身份无法确认，请在苹果提醒事项中核对")
            }
            guard let choice else {
                throw PhoneDuplicate(id: record.id, item: item, localDue: record.plan.due,
                                     survivorID: survivor, survivorDue: plan.due)
            }
            guard choice.id == record.id, choice.item.todo_id == id, choice.item.version == item.version,
                  choice.survivorID == survivor, choice.localDue == record.plan.due, choice.survivorDue == plan.due else {
                throw PhoneReminderError("提醒已变化，请重新核对")
            }
            try native.remove()
            record.confirmedVersion = item.version
            record.localID = survivor
            record.createdHere = false
            try put(record, for: id)
            return "已移除手机重复项，保留 Mac 提醒"
        }
        guard choice == nil else { throw PhoneReminderError("提醒已变化，请重新核对") }
        // A single identical local copy does not prove that the web copy has arrived.
        // Keep a conflicting add locked while iCloud may still be delivering a second item.
        if item.status == "synced", !record.removed, record.createdHere != false,
           item.op_token != "phone_added:" + record.id {
            throw PhoneReminderError("暂时无法确认两端是否为同一条，请等待 iCloud 同步后再核对")
        }
        guard (item.status == "revoked" && match == .missing) ||
              (item.status == "synced" && match == .unchanged &&
               (record.localID == nil || record.localID == native.localID)) else {
            throw PhoneReminderError("两端记录仍不一致，请检查苹果提醒事项或等待 iCloud 同步")
        }
        record.confirmedVersion = item.version
        record.localID = native.localID
        try put(record, for: id)
        return "已核对，待办状态已更新"
    }

    func perform(_ item: MoloTodoItem, remove: Bool, chosenDue: String = "") async throws -> String {
        let id = item.todo_id
        if token.isEmpty || url == nil { reload() }
        guard !DemoV5.on, !token.isEmpty, token == Config.token, !busy.contains(id) else { throw CancellationError() }
        busy.insert(id)
        defer { busy.remove(id) }
        let session = generation, epoch = MoloReviewCache.epoch
        let old = receipt(for: item)
        if let old, old.phase == .prepared && remove != old.removed { throw PhoneReminderError("请先核对上次操作") }
        if let old, old.phase == .conflict { throw PhoneReminderError("记录已变化，请在苹果提醒事项中核对") }
        if let old, old.phase != .prepared, (!remove || old.removed) {
            return old.removed ? "已撤销，等待核对" : "已加入提醒，无需重复添加"
        }
        guard let source = old?.selection?.source ?? old?.plan ?? item.offlinePlan else {
            throw PhoneReminderError("请先连接 Mac 更新待办")
        }
        let canAdd = ["candidate", "failed", "revoked"].contains(item.status)
            || (item.status == "skipped_past" && item.phone_choice != nil)
        guard old != nil || (item.pending_op == nil && (remove ? item.status == "synced" : canAdd)) else {
            throw PhoneReminderError("待办状态已变化，请刷新复盘")
        }
        var plan = old?.plan ?? source
        var selection = old?.selection
        if old == nil && !remove && item.needsPhoneDate {
            guard !chosenDue.isEmpty else { throw PhoneReminderError("请重新选择未来的提醒时间") }
            plan = source.choosing(chosenDue)
            selection = .init(source: source, originalDay: item.due_date ?? "")
        } else if !chosenDue.isEmpty {
            throw PhoneReminderError("待办状态已变化，请重新核对时间")
        }
        let due = try plan.date()
        let title = old?.title ?? item.title
        let checked = try await preflight(item, old: old, plan: source)
        guard current(session, epoch) else { throw CancellationError() }
        let native = makeStore()
        let match = try await native.inspect(plan, title: title)
        guard current(session, epoch) else { throw CancellationError() }
        if match == .duplicate {
            // A second iCloud copy can arrive after a same-time web add looked reconciled.
            if old == nil, remove, var earlier = entries[id], earlier.createdHere == true,
               earlier.phase == .conflict, earlier.confirmedVersion == item.version {
                earlier.confirmedVersion = nil
                try put(earlier, for: id)
                throw PhoneReminderError("发现两条提醒，请点核对后选择保留项")
            }
            throw PhoneReminderError("存在多条同标识提醒，请手动核对")
        }
        if !remove && selection != nil && (match == .edited || match == .completed) {
            throw PhoneReminderError("苹果提醒事项中已有不同时间、已修改或已完成的记录，请核对，未重复添加")
        }
        if !remove && match == .missing && old?.phase == .prepared && !checked {
            throw PhoneReminderError("上次写入结果不确定，请连接 Mac 核对后重试")
        }
        // EventKit IDs are local to this device. Never use one as the Mac's identifier.
        let earlier = entries[id]
        let expectedID = old?.localID ?? (earlier?.confirmedVersion == item.version ? earlier?.localID : nil)
        if remove && match == .unchanged && expectedID != nil && expectedID != native.localID {
            throw PhoneReminderError("这条提醒已被替换，已保留新提醒")
        }
        if remove && match != .unchanged && !(old?.phase == .prepared && old?.removed == true && match == .missing) {
            throw PhoneReminderError(match == .missing ? "手机尚未找到这条提醒，请等待 iCloud 同步" : "提醒已完成或修改，已保留")
        }
        if !remove && match == .missing && due <= Date() {
            // A failed save can leave a prepared receipt. Release it only after both
            // the live Mac and EventKit confirm that no write is visible.
            if let old, old.phase == .prepared, checked, old.version == item.version,
               item.offlinePlan == source, item.pending_op == nil, canAdd {
                try put(nil, for: id)
            }
            throw PhoneReminderError("提醒时间已过，请重新选择时间")
        }
        var record = PhoneReceipt(id: UUID().uuidString, todo: id, title: title, plan: plan,
                                  version: old?.version ?? item.version, removed: remove,
                                  previous: old?.removed == true ? old?.previous : old?.id, phase: .prepared,
                                  localID: native.localID, selection: selection)
        try put(record, for: id)
        if remove && match == .unchanged {
            try native.remove()
        } else if !remove && match == .missing {
            try native.create(plan, title: title, date: due)
            record.createdHere = true
        } else if !remove && old == nil {
            record.createdHere = false // Matched an existing item before any attempted write.
        }
        record.localID = native.localID
        record.phase = .pending
        try put(record, for: id)
        Task { await flush() }
        if remove { return "已从苹果提醒事项撤销" }
        if match == .completed { return "这条提醒已完成，没有重复添加" }
        return match == .missing ? "已加入苹果提醒事项" : "已有这条提醒，没有重复添加"
    }

    func flush() async {
        if !DemoV5.on && (token.isEmpty || url == nil) { reload() }
        guard !sending, !DemoV5.on, !token.isEmpty, token == Config.token else { return }
        sending = true
        defer { sending = false }
        let session = generation, epoch = MoloReviewCache.epoch
        for var record in Array(entries.values) {
            let id = record.todo
            guard current(session, epoch) else { return }
            guard !busy.contains(id), entries[id]?.id == record.id else { continue }
            if record.phase == .prepared {
                // A crash between committing the OS write and persisting the receipt is recoverable by tag.
                let native = makeStore()
                guard native.canReadWithoutPrompt,
                      let match = try? await native.inspect(record.plan, title: record.title),
                      current(session, epoch), !busy.contains(id), entries[id]?.id == record.id,
                      record.selection == nil || match == .unchanged || match == .missing,
                      match != .duplicate, (match == .missing) == record.removed else { continue }
                record.localID = native.localID
                record.phase = .pending
                do { try put(record, for: id) } catch { continue }
            }
            guard record.phase == .pending, ServerLink.shared.active != nil else { continue }
            do {
                let reply = try await MoloAPI.post("/v1/molo/todos/action", json: record.payload,
                    as: PhoneReply.self, timeout: 12, allowDemo: false, markEpoch: epoch)
                guard current(session, epoch), !busy.contains(id), entries[id]?.id == record.id else { continue }
                if reply.status == "phone_conflict" || !reply.ok {
                    record.phase = .conflict
                } else if reply.status == (record.removed ? "revoked" : "synced"), let version = reply.version {
                    record.phase = .confirmed
                    record.confirmedVersion = version
                } else { continue }
                try put(record, for: id)
                revision += 1
            } catch is PhoneReceiptConflict {
                guard current(session, epoch), entries[id]?.id == record.id, !busy.contains(id) else { continue }
                record.phase = .conflict
                try? put(record, for: id)
                revision += 1
            } catch { continue } // Network loss is only a reason to retry the receipt.
        }
    }
}
