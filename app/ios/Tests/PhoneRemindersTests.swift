// Standalone Swift tests. No real calendars, reminders, user defaults, servers or credentials.
import Foundation

enum Config { static var token = "fake" }
enum DemoV5 { static var on = false }
enum MoloReviewCache { static var epoch: UInt64 = 0 }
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
    }
}
