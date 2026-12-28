// Standalone Swift tests. No real calendars, reminders, user defaults, servers or credentials.
import Foundation

enum Config { static var token = "fake" }
enum DemoV5 { static var on = false }
enum MoloReviewCache {
    static var epoch: UInt64 = 0
    static var files: [String: Data] = [:]
    static func cachedDailyDates() -> Set<String> { Set(files.keys.map { String($0.suffix(10)) }) }
    static func loadRaw(_ path: String) -> Data? { files[path] }
}
struct MoloReviewDetailResp: Decodable { let todos: [MoloTodoItem]? }
@MainActor final class ServerLink {
    static let shared = ServerLink()
    var active: String?
}
@MainActor enum MoloAPI {
    static var posted = [[String: Any]]()
    static var response = "{}"
    static var disconnected = false
    static var latest = [MoloTodoItem]()
    static var upgraded: [String] = []
    static func get<T: Decodable>(_ path: String, as: T.Type, timeout: TimeInterval, allowDemo: Bool, replacing old: Data) async throws -> T {
        precondition(!allowDemo && MoloReviewCache.files[path] == old)
        if disconnected { throw URLError(.notConnectedToInternet) }
        upgraded.append(path)
        return MoloReviewDetailResp(todos: latest) as! T
    }
    static func get<T: Decodable>(_ path: String, as: T.Type, timeout: TimeInterval, allowDemo: Bool, cacheResponse: Bool) async throws -> T {
        if disconnected { throw URLError(.cannotConnectToHost) }
        return MoloReviewDetailResp(todos: latest) as! T
    }
    static func post<T: Decodable>(_ path: String, json: [String: Any], as: T.Type, timeout: TimeInterval,
                                   allowDemo: Bool, markEpoch: UInt64?) async throws -> T {
        precondition(!allowDemo && markEpoch == MoloReviewCache.epoch)
        precondition(["phone_added", "phone_revoked"].contains(json["action"] as! String))
        posted.append(json)
        if response == "conflict" { throw PhoneReceiptConflict() }
        return try JSONDecoder().decode(T.self, from: Data(response.utf8))
    }
}

@MainActor final class FakeStore: PhoneReminderStore {
    var canReadWithoutPrompt = true
    var localID: String? = "a"
    var match: ReminderMatch = .missing
    var saves = 0, deletes = 0
    var interrupted = false
    var reject = false
    var duringInspection: (() -> Void)?
    func inspect(_ plan: PhoneReminderPlan, title: String) async throws -> ReminderMatch {
        try await Task.sleep(nanoseconds: 5_000_000)
        duringInspection?()
        return match
    }
    func create(_ plan: PhoneReminderPlan, title: String, date: Date) throws {
        if reject { throw PhoneReminderError("save failed") }
        saves += 1
        match = .unchanged
        if interrupted { throw CancellationError() }
    }
    var verifiedSurvivor: String?
    func prepareDuplicateRemoval(_ own: PhoneReceipt, keeping plan: PhoneReminderPlan, title: String) throws -> String? {
        verifiedSurvivor
    }
    func remove() throws {
        deletes += 1
        match = .missing
    }
}

@main struct PhoneTests {
    @MainActor static func main() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let native = FakeStore()
        func open() -> PhoneReminders { PhoneReminders(folder: root, makeStore: { native }) }
        func item(_ n: Int, version: Int = 1, status: String = "candidate") -> MoloTodoItem {
            let id = String(format: "%016x", n)
            let plan = PhoneReminderPlan(key: id, list: "Molo", account: "", due: "2099-01-02 08:00",
                notes: "[molo:\(id)]", zone_minutes: 480, early_minutes: 30)
            return MoloTodoItem(phone_plan: plan, op_token: nil, pending_op: nil, todo_id: id, date: "2099-01-01", category: nil,
                title: "交报告", due_date: "2099-01-02", due_time: "08:00", status: status, version: version,
                source_quote: nil, conflict_reason: nil)
        }
        let t = item(1)
        let app = open()
        let tasks = (0..<20).map { _ in Task { try? await app.perform(t, remove: false) } }
        for task in tasks { _ = await task.value }
        precondition(native.saves == 1 && MoloAPI.posted.isEmpty)
        let restarted = open()
        _ = try await restarted.perform(t, remove: false)
        precondition(native.saves == 1 && restarted.receipt(for: t)?.phase == .pending)
        ServerLink.shared.active = "mac"
        await restarted.flush() // lost response
        let firstKey = MoloAPI.posted.last!["idempotency_key"] as! String
        MoloAPI.response = #"{"ok":true,"status":"phone_added","version":2}"#
        await restarted.flush()
        precondition(MoloAPI.posted.last!["idempotency_key"] as! String == firstKey)
        ServerLink.shared.active = nil
        _ = try await restarted.perform(t, remove: true)
        precondition(native.deletes == 1)
        let reloaded = open()
        ServerLink.shared.active = "mac"
        MoloAPI.response = #"{"ok":true,"status":"revoked","version":4}"#
        await reloaded.flush()
        precondition(MoloAPI.posted.last!["previous"] as! String == firstKey)
        precondition(reloaded.receipt(for: item(1, version: 4, status: "revoked")) == nil)
        print("PASS 20 taps, relaunch, lost response, delayed iCloud, offline revoke")
        MoloAPI.latest = [item(2, version: 2, status: "synced")]
        do { _ = try await reloaded.perform(item(2), remove: false); fatalError() } catch {}
        precondition(native.saves == 1)
        ServerLink.shared.active = nil
        for (i, state) in [ReminderMatch.completed, .edited, .duplicate, .missing].enumerated() {
            native.match = state
            do { _ = try await reloaded.perform(item(i + 3, status: "synced"), remove: true); fatalError() } catch {}
            if state != .missing { _ = try? await reloaded.perform(item(i + 7), remove: false) }
        }
        precondition(native.saves == 1 && native.deletes == 1)
        print("PASS stale Mac version, completed/edited items, duplicate tags and missing item protection")
        native.interrupted = true
        native.match = .missing
        _ = try? await reloaded.perform(item(12), remove: false)
        let recovered = open()
        await recovered.flush()
        precondition(native.saves == 2 && recovered.receipt(for: item(12))?.phase == .pending)
        let pending = recovered.entries.count
        DemoV5.on = true
        _ = try? await recovered.perform(item(13), remove: false)
        precondition(recovered.receipt(for: item(12)) == nil)
        DemoV5.on = false
        Config.token = "different"
        MoloReviewCache.epoch += 1
        recovered.reload()
        precondition(recovered.entries.isEmpty)
        Config.token = "fake"
        recovered.reload()
        precondition(recovered.entries.count == pending && native.saves == 2)
        ServerLink.shared.active = "mac"
        MoloAPI.response = "conflict"
        await recovered.flush()
        precondition(recovered.receipt(for: item(12))?.phase == .conflict)
        let total = MoloAPI.posted.count
        await recovered.flush()
        precondition(MoloAPI.posted.count == total)
        print("PASS post-commit crash recovery, demo, pairing isolation and conflict handling")

        let trial = item(18)
        MoloAPI.latest = [trial]
        MoloAPI.response = "{}"
        native.match = .missing
        native.reject = true
        native.interrupted = false
        do { _ = try await recovered.perform(trial, remove: false); fatalError() } catch {}
        native.reject = false
        MoloAPI.latest = [item(18, version: 3, status: "synced")]
        do { _ = try await recovered.perform(trial, remove: false); fatalError() } catch {}
        precondition(native.saves == 2)
        MoloAPI.disconnected = true
        do { _ = try await recovered.perform(trial, remove: false); fatalError() } catch {}
        let offline = item(19)
        _ = try await recovered.perform(offline, remove: false)
        precondition(native.saves == 3)
        MoloAPI.disconnected = false
        MoloAPI.latest = [item(19, version: 7, status: "synced")]
        do { _ = try await recovered.perform(offline, remove: true); fatalError() } catch {}
        ServerLink.shared.active = nil
        native.localID = "replacement"
        do { _ = try await recovered.perform(offline, remove: true); fatalError() } catch {}
        precondition(native.deletes == 1)
        print("PASS failed save + web promotion, stale connectivity, replacement guarded online and offline")

        // An old review may still show "add" after the Mac has acknowledged the
        // receipt. Even an empty local iCloud result must not trigger a second write.
        Config.token = "acknowledged"
        MoloReviewCache.epoch += 1
        let freshApp = open()
        let cached = item(20)
        native.match = .missing
        _ = try await freshApp.perform(cached, remove: false)
        let saves = native.saves
        ServerLink.shared.active = "mac"
        MoloAPI.response = #"{"ok":true,"status":"synced","version":3}"#
        await freshApp.flush()
        precondition(freshApp.receipt(for: cached)?.phase == .confirmed)
        ServerLink.shared.active = nil
        native.match = .missing
        let afterAck = open()
        _ = try await afterAck.perform(cached, remove: false)
        precondition(native.saves == saves && afterAck.receipt(for: cached)?.phase == .confirmed)
        precondition(afterAck.receipt(for: item(20, version: 3, status: "synced")) == nil)
        print("PASS confirmed receipt blocks duplicate from stale review after relaunch")

        native.duringInspection = {
            Config.token = "repaired"
            afterAck.reload() // The journal must also be safe independently of the review cache.
        }
        do { _ = try await afterAck.perform(item(21), remove: false); fatalError() } catch {}
        native.duringInspection = nil
        precondition(native.saves == saves && open().entries.isEmpty)
        print("PASS pairing change during suspended Apple lookup")

        _ = try await afterAck.perform(item(22), remove: false)
        ServerLink.shared.active = "mac"
        MoloAPI.response = "conflict"
        await afterAck.flush()
        let revoked = item(22, version: 6, status: "revoked")
        MoloAPI.latest = [revoked]
        let writes = (native.saves, native.deletes, MoloAPI.posted.count)
        do { _ = try await afterAck.recheck(revoked); fatalError() } catch {}
        precondition(afterAck.receipt(for: revoked)?.phase == .conflict)
        native.match = .missing
        ServerLink.shared.active = nil
        do { _ = try await afterAck.recheck(revoked); fatalError() } catch {}
        ServerLink.shared.active = "mac"
        _ = try await afterAck.recheck(revoked)
        let verified = open()
        precondition(verified.receipt(for: revoked) == nil && verified.receipt(for: item(22))?.phase == .conflict)
        precondition(writes == (native.saves, native.deletes, MoloAPI.posted.count))
        print("PASS late 409 after web revoke, safe read-only recovery, stale cache still blocked")

        ServerLink.shared.active = nil
        native.match = .unchanged // Adopted a pre-existing item; this device did not create it.
        _ = try await verified.perform(item(23), remove: false)
        ServerLink.shared.active = "mac"
        await verified.flush()
        let rescheduled = item(23, version: 7, status: "synced")
        MoloAPI.latest = [rescheduled]
        let counts = (native.saves, native.deletes, MoloAPI.posted.count)
        for state in [ReminderMatch.edited, .completed, .duplicate, .missing] {
            native.match = state
            do { _ = try await verified.recheck(rescheduled); fatalError() } catch {}
            precondition(verified.receipt(for: rescheduled)?.phase == .conflict)
        }
        native.match = .unchanged
        _ = try await verified.recheck(rescheduled)
        precondition(open().receipt(for: rescheduled) == nil)
        precondition(counts == (native.saves, native.deletes, MoloAPI.posted.count))
        print("PASS newer synced version requires exact Apple match and performs no writes")
        Config.token = "race"
        let race = open()
        ServerLink.shared.active = nil
        native.match = .missing
        let candidate = item(30)
        _ = try await race.perform(candidate, remove: false)
        ServerLink.shared.active = "mac"
        MoloAPI.response = "conflict"
        await race.flush()
        let web = item(30, version: 4, status: "synced")
        MoloAPI.latest = [web]
        let deletions = native.deletes
        do { _ = try await race.recheck(web); fatalError() } catch is PhoneReminderError {}
        precondition(open().receipt(for: web)?.phase == .conflict)
        do { _ = try await race.perform(web, remove: true); fatalError() } catch is PhoneReminderError {}
        precondition(native.deletes == deletions)
        print("PASS a single identical local copy cannot unlock a conflicting web add or allow revoke")
        native.match = .duplicate
        do { _ = try await race.perform(web, remove: true); fatalError() } catch is PhoneReminderError {}
        precondition(race.receipt(for: web)?.phase == .conflict)
        do { _ = try await race.recheck(web); fatalError() } catch is PhoneReminderError {}
        native.verifiedSurvivor = "mac-copy"
        let prompt: PhoneDuplicate
        do { _ = try await race.recheck(web); fatalError() } catch let pair as PhoneDuplicate { prompt = pair }
        native.verifiedSurvivor = "other"
        do { _ = try await race.recheck(web, confirming: prompt); fatalError() } catch is PhoneReminderError {}
        native.verifiedSurvivor = "mac-copy"
        native.match = .edited
        do { _ = try await race.recheck(web, confirming: prompt); fatalError() } catch is PhoneReminderError {}
        precondition(native.deletes == deletions)
        native.match = .duplicate
        _ = try await race.recheck(web, confirming: prompt)
        precondition(native.deletes == deletions + 1 && open().receipt(for: web) == nil)
        precondition(open().receipt(for: candidate)?.phase == .conflict)
        print("PASS simultaneous offline + web adds: explicit confirmation, survivor and edit guards")

        try await testChoosingTime(root)
        try await testUpgrade()
    }

    @MainActor static func testUpgrade() async throws {
        let path = "/v1/molo/review?date=2000-01-0"
        let rows = [
            #"{"status":"candidate"}"#,
            #"{"status":"candidate","phone_plan":null,"due_kind":"unknown"}"#,
            #"{"status":"skipped_past","phone_plan":null}"#,
            #"{"status":"candidate","phone_plan":{}}"#,
            #"{"status":"candidate","phone_plan":null,"phone_choice":null}"#,
            #"{"status":"candidate","pending_op":"create"}"#,
            #"{"status":"synced"}"#,
            #"{"status":"synced","phone_plan":null,"phone_choice":null}"#
        ]
        for (index, row) in rows.enumerated() {
            MoloReviewCache.files[path + String(index)] = Data("{\"todos\":[\(row)]}".utf8)
        }
        ServerLink.shared.active = nil
        await ReminderCacheUpgrade.run()
        ServerLink.shared.active = "mac"
        DemoV5.on = true
        await ReminderCacheUpgrade.run()
        DemoV5.on = false
        MoloAPI.disconnected = true
        await ReminderCacheUpgrade.run()
        precondition(MoloAPI.upgraded.isEmpty)
        MoloAPI.disconnected = false
        await ReminderCacheUpgrade.run()
        await ReminderCacheUpgrade.run()
        precondition(MoloAPI.upgraded == ["6", "2", "1", "0"].map { path + $0 })
        print("PASS old cache upgrade on reconnect, demo, connection failure, pending and disabled plans")
    }

    @MainActor static func testChoosingTime(_ root: URL) async throws {
        for kind in ["clock", "unknown", "skipped_past"] {
            let fake = FakeStore()
            func open() -> PhoneReminders {
                PhoneReminders(folder: root.appendingPathComponent(kind), makeStore: { fake })
            }
            let id = "0123456789abcdef"
            let day = kind == "unknown" ? "" : "2000-01-02"
            let plan = PhoneReminderPlan(key: id, list: "Molo", account: "iCloud",
                due: kind == "clock" ? day + " 08:00" : "", notes: "[molo:\(id)]",
                zone_minutes: 480, early_minutes: kind == "clock" ? 30 : 0)
            let todo = MoloTodoItem(due_kind: kind == "unknown" ? kind : "clock",
                phone_choice: kind == "clock" ? nil : plan, phone_plan: kind == "clock" ? plan : nil,
                op_token: nil, pending_op: nil, todo_id: id, date: "2000-01-01", category: nil, title: "交报告",
                due_date: day, due_time: nil, status: kind == "skipped_past" ? kind : "candidate",
                version: 1, source_quote: nil, conflict_reason: nil)
            let chosen = "2099-02-03 11:30"
            let app = open()
            ServerLink.shared.active = nil
            precondition(todo.needsPhoneDate)
            for invalid in ["", "2000-01-01 10:00", "2099-02-31 10:00"] {
                do { _ = try await app.perform(todo, remove: false, chosenDue: invalid); fatalError() } catch {}
            }
            for state in [ReminderMatch.edited, .completed, .duplicate] {
                fake.match = state
                do { _ = try await app.perform(todo, remove: false, chosenDue: chosen); fatalError() } catch {}
            }
            precondition(fake.saves == 0 && app.entries.isEmpty)
            fake.match = .missing
            if kind == "unknown" {
                fake.reject = true
                do { _ = try await app.perform(todo, remove: false, chosenDue: chosen); fatalError() } catch {}
                fake.reject = false
                // Simulate the selected time expiring on disk after a rejected save.
                let dir = root.appendingPathComponent(kind)
                let file = try FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil).first!
                let journal = try String(contentsOf: file, encoding: .utf8)
                try journal.replacingOccurrences(of: chosen, with: "2001-02-03 11:30").write(to: file, atomically: true, encoding: .utf8)
                app.reload()
                do { _ = try await app.perform(todo, remove: false); fatalError() } catch {}
                precondition(app.receipt(for: todo)?.phase == .prepared)
                ServerLink.shared.active = "mac"
                MoloAPI.latest = [todo]
                do { _ = try await app.perform(todo, remove: false); fatalError() } catch {}
                precondition(open().receipt(for: todo) == nil && todo.needsPhoneDate && fake.saves == 0)
                ServerLink.shared.active = nil
                print("PASS rejected, expired save releases date picker after verified absence")
            }
            let taps = (0..<20).map { _ in Task { try? await app.perform(todo, remove: false, chosenDue: chosen) } }
            for tap in taps { _ = await tap.value }
            let restarted = open()
            _ = try await restarted.perform(todo, remove: false, chosenDue: chosen)
            let receipt = restarted.receipt(for: todo)!
            precondition(fake.saves == 1 && receipt.phase == .pending)
            precondition(receipt.plan.due == chosen && receipt.plan.early_minutes == 0)
            precondition(receipt.payload["original_day"] as? String == day)
            ServerLink.shared.active = "mac"
            MoloAPI.latest = [todo]
            MoloAPI.response = "{}"
            await restarted.flush()
            precondition(MoloAPI.posted.last!["due"] as? String == chosen)
            _ = try await restarted.perform(todo, remove: true)
            let revoke = open().receipt(for: todo)!
            precondition(revoke.previous == receipt.id && revoke.removed && fake.deletes == 1)
            precondition(revoke.payload["original_day"] as? String == day)
            print("PASS \(kind) offline date choice, 20 taps, relaunch, lost ACK and revoke")
        }
    }
}
