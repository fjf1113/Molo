import EventKit
import Foundation

func fail(_ msg: String) -> Never {
    fputs("ERR:\(msg)\n", stderr)
    exit(1)
}

func requestAccess(_ store: EKEventStore) -> Bool {
    let sem = DispatchSemaphore(value: 0)
    var granted = false
    if #available(macOS 14.0, *) {
        store.requestFullAccessToReminders { ok, _ in
            granted = ok
            sem.signal()
        }
    } else {
        store.requestAccess(to: .reminder) { ok, _ in
            granted = ok
            sem.signal()
        }
    }
    _ = sem.wait(timeout: .now() + 10)
    return granted
}

func findOrCreateCalendar(
    _ store: EKEventStore,
    listName: String,
    acctId: String,
    acctName: String,
    createIfMissing: Bool
) -> EKCalendar? {
    let all = store.calendars(for: .reminder)
    let matchedSource: [EKCalendar]
    if !acctId.isEmpty {
        let byId = all.filter { $0.source.sourceIdentifier == acctId }
        matchedSource = byId.isEmpty && !acctName.isEmpty
            ? all.filter { $0.source.title == acctName }
            : byId
    } else if !acctName.isEmpty {
        matchedSource = all.filter { $0.source.title == acctName }
    } else {
        matchedSource = all
    }

    let cands = matchedSource.filter { $0.title == listName }
    if cands.count == 1 {
        return cands[0]
    }
    if cands.count > 1 {
        fail("duplicate_list_name")
    }
    if !createIfMissing {
        return nil
    }
    let cal = EKCalendar(for: .reminder, eventStore: store)
    cal.title = listName
    let hasExplicitAcct = !acctId.isEmpty || !acctName.isEmpty
    if let src = matchedSource.first?.source {
        cal.source = src
    } else if hasExplicitAcct {
        fail("account_not_found")
    } else if let defSrc = store.defaultCalendarForNewReminders()?.source {
        cal.source = defSrc
    } else if let anySrc = store.sources.first(where: { $0.sourceType == .calDAV || $0.sourceType == .local }) {
        cal.source = anySrc
    } else {
        fail("no_reminder_source")
    }
    do {
        try store.saveCalendar(cal, commit: true)
        return cal
    } catch {
        fail("save_calendar_failed:\(error.localizedDescription)")
    }
}

func fetchAllReminders(_ store: EKEventStore, in cal: EKCalendar) -> [EKReminder] {
    let pred = store.predicateForReminders(in: [cal])
    let sem = DispatchSemaphore(value: 0)
    var out: [EKReminder]? = nil
    store.fetchReminders(matching: pred) { rems in
        out = rems
        sem.signal()
    }
    if sem.wait(timeout: .now() + 15) == .timedOut {
        fail("fetch_reminders_timeout")
    }
    guard let unwrapped = out else {
        fail("fetch_reminders_nil")
    }
    return unwrapped
}

func formatDue(_ comps: DateComponents?) -> String {
    guard let c = comps, let y = c.year, let mo = c.month, let d = c.day else {
        return ""
    }
    let h = c.hour ?? 0
    let mi = c.minute ?? 0
    return String(format: "%04d-%02d-%02d %02d:%02d", y, mo, d, h, mi)
}

func makeDueComponents(y: Int, mo: Int, d: Int, h: Int, mi: Int) -> (DateComponents, Date?) {
    var gregorian = Calendar(identifier: .gregorian)
    gregorian.timeZone = TimeZone.current
    var comps = DateComponents()
    comps.calendar = gregorian
    comps.timeZone = TimeZone.current
    comps.year = y
    comps.month = mo
    comps.day = d
    comps.hour = h
    comps.minute = mi
    comps.second = 0
    let date = gregorian.date(from: comps)
    return (comps, date)
}

func attachReminderAlarms(_ rem: EKReminder, dueDate: Date?, earlyOffsetMin: Int) {
    if let existingAlarms = rem.alarms {
        for a in existingAlarms { rem.removeAlarm(a) }
    }
    if let dt = dueDate {
        // 必须先加到期闹钟、再加负 relativeOffset，iOS 原生「提醒事项 → 提前提醒」才能准确识别并触发两次
        rem.addAlarm(EKAlarm(absoluteDate: dt))
    }
    if earlyOffsetMin > 0 {
        rem.addAlarm(EKAlarm(relativeOffset: -Double(earlyOffsetMin * 60)))
    }
}

func checkDetails(_ target: EKReminder, expectedNotes: String, expectedEarly: String) {
    guard (expectedNotes.isEmpty || expectedNotes == target.notes),
          !target.hasRecurrenceRules, target.priority == 0,
          target.url == nil, (target.location ?? "").isEmpty else {
        print("CONFLICT_EDITED:details")
        exit(0)
    }
    if let early = Int(expectedEarly) {
        let alarms = target.alarms ?? []
        let due = target.dueDateComponents?.date
        let hasDue = alarms.contains { ($0.absoluteDate != nil && $0.absoluteDate == due) ||
            ($0.absoluteDate == nil && $0.relativeOffset == 0) }
        let hasEarly = alarms.contains { $0.absoluteDate == nil && $0.relativeOffset == -Double(early * 60) }
        if !hasDue || alarms.count != (early > 0 ? 2 : 1) || (early > 0 && !hasEarly) {
            print("CONFLICT_EDITED:alarms")
            exit(0)
        }
    }
}

let args = CommandLine.arguments
if args.count < 2 {
    fail("usage: molo_ek_reminders <probe|lookup|create|revoke|reschedule> ...")
}

let cmd = args[1]
let store = EKEventStore()
if !requestAccess(store) {
    fail("reminders_access_denied")
}

switch cmd {
case "probe":
    let names = store.calendars(for: .reminder).map { "\($0.source.title)/\($0.title)" }
    print("OK:\(names.joined(separator: ","))")

// A phone receipt is evidence of an existing operation. Never create a list or a reminder here.
case "lookup":
    guard args.count == 6 else { fail("lookup_bad_args") }
    guard let cal = findOrCreateCalendar(store, listName: args[2], acctId: args[4], acctName: args[5],
                                         createIfMissing: false) else { fail("calendar_not_found") }
    let hits = fetchAllReminders(store, in: cal).filter { ($0.notes ?? "").contains(args[3]) }
    if hits.count > 1 { print("DUPLICATE") }
    else if let item = hits.first { print("FOUND:\(item.calendarItemIdentifier)") }
    else { print("MISSING") }

case "create":
    guard args.count >= 13 else { fail("create_bad_args") }
    let listName = args[2]
    let title = args[3]
    let body = args[4]
    let tag = args[5]
    guard let y = Int(args[6]), let mo = Int(args[7]), let d = Int(args[8]),
          let h = Int(args[9]), let mi = Int(args[10]) else {
        fail("create_bad_date")
    }
    let acctId = args[11]
    let acctName = args[12]
    let earlyOffsetMin = args.count >= 14 ? (Int(args[13]) ?? 0) : 0
    guard let cal = findOrCreateCalendar(store, listName: listName, acctId: acctId, acctName: acctName, createIfMissing: true) else {
        fail("calendar_not_found")
    }
    let all = fetchAllReminders(store, in: cal)
    let matches = all.filter { ($0.notes ?? "").contains(tag) }
    if matches.count > 1 {
        print("CONFLICT_DUP:\(matches.count)")
        exit(0)
    }
    if matches.count == 1 {
        print("ADOPTED:\(matches[0].calendarItemIdentifier)")
        exit(0)
    }
    let rem = EKReminder(eventStore: store)
    rem.calendar = cal
    rem.title = title
    rem.notes = body
    let (comps, dueDt) = makeDueComponents(y: y, mo: mo, d: d, h: h, mi: mi)
    rem.dueDateComponents = comps
    attachReminderAlarms(rem, dueDate: dueDt, earlyOffsetMin: earlyOffsetMin)
    do {
        try store.save(rem, commit: true)
        print("CREATED:\(rem.calendarItemIdentifier)")
    } catch {
        fail("save_failed:\(error.localizedDescription)")
    }

case "revoke":
    guard args.count >= 10 else { fail("revoke_bad_args") }
    let listName = args[2]
    let remId = args[3]
    let tag = args[4]
    let expectedTitle = args[5]
    let expectedDue = args[6]
    let forceManual = args[7] == "1"
    let acctId = args[8]
    let acctName = args[9]
    guard let cal = findOrCreateCalendar(store, listName: listName, acctId: acctId, acctName: acctName, createIfMissing: false) else {
        print("NOT_FOUND")
        exit(0)
    }
    let all = fetchAllReminders(store, in: cal)
    let tagMatches = all.filter { ($0.notes ?? "").contains(tag) }
    if tagMatches.count > 1 {
        print("CONFLICT_DUP_TAG:\(tagMatches.count)")
        exit(0)
    }
    guard let target = all.first(where: { $0.calendarItemIdentifier == remId }) else {
        print("NOT_FOUND")
        exit(0)
    }
    if !(target.notes ?? "").contains(tag) {
        print("CONFLICT_TAG")
        exit(0)
    }
    if !forceManual {
        if target.isCompleted {
            print("CONFLICT_EDITED:completed")
            exit(0)
        }
        if args.count >= 12 {
            checkDetails(target, expectedNotes: args[10], expectedEarly: args[11])
        }
        let curTitle = target.title ?? ""
        let curDue = formatDue(target.dueDateComponents)
        if !expectedTitle.isEmpty && curTitle != expectedTitle {
            print("CONFLICT_EDITED:title:\(curTitle)")
            exit(0)
        }
        if !expectedDue.isEmpty && curDue != expectedDue {
            print("CONFLICT_EDITED:due:\(curDue)")
            exit(0)
        }
    }
    do {
        try store.remove(target, commit: true)
        print("DELETED")
    } catch {
        fail("remove_failed:\(error.localizedDescription)")
    }

case "reschedule":
    guard args.count >= 14 else { fail("reschedule_bad_args") }
    let listName = args[2]
    let remId = args[3]
    let tag = args[4]
    let expectedTitle = args[5]
    let expectedDue = args[6]
    guard let y = Int(args[7]), let mo = Int(args[8]), let d = Int(args[9]),
          let h = Int(args[10]), let mi = Int(args[11]) else {
        fail("reschedule_bad_date")
    }
    let acctId = args[12]
    let acctName = args[13]
    let earlyOffsetMin = args.count >= 15 ? (Int(args[14]) ?? 0) : 0
    guard let cal = findOrCreateCalendar(store, listName: listName, acctId: acctId, acctName: acctName, createIfMissing: false) else {
        print("NOT_FOUND")
        exit(0)
    }
    let all = fetchAllReminders(store, in: cal)
    let tagMatches = all.filter { ($0.notes ?? "").contains(tag) }
    if tagMatches.count > 1 {
        print("CONFLICT_DUP_TAG:\(tagMatches.count)")
        exit(0)
    }
    guard let target = all.first(where: { $0.calendarItemIdentifier == remId }) else {
        print("NOT_FOUND")
        exit(0)
    }
    if !(target.notes ?? "").contains(tag) {
        print("CONFLICT_TAG")
        exit(0)
    }
    if target.isCompleted {
        print("CONFLICT_EDITED:completed")
        exit(0)
    }
    if args.count >= 17 {
        checkDetails(target, expectedNotes: args[15], expectedEarly: args[16])
    }
    let curTitle = target.title ?? ""
    let curDue = formatDue(target.dueDateComponents)
    if !expectedTitle.isEmpty && curTitle != expectedTitle {
        print("CONFLICT_EDITED:title:\(curTitle)")
        exit(0)
    }
    if !expectedDue.isEmpty && curDue != expectedDue {
        print("CONFLICT_EDITED:due:\(curDue)")
        exit(0)
    }
    let (comps, dueDt) = makeDueComponents(y: y, mo: mo, d: d, h: h, mi: mi)
    target.dueDateComponents = comps
    attachReminderAlarms(target, dueDate: dueDt, earlyOffsetMin: earlyOffsetMin)
    do {
        try store.save(target, commit: true)
        print("RESCHEDULED")
    } catch {
        fail("update_failed:\(error.localizedDescription)")
    }

default:
    fail("unknown_cmd:\(cmd)")
}
