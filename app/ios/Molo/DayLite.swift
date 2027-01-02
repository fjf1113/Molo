import SwiftUI

// MARK: 记录页精简版（0.13，照原型 /p/yuyin-trust-0293ce/，用户 12-03 定的「开发吧，先出这个版本」）
// 规矩：每一行都得是结论；一天两句话（这一天 + 和平时不一样的）+ 一条时间条 + 几行；同一个地方连着的几段并成一行；
// 要处理的事只在「总结」展开，这里只留一行入口；设备不在线的那段说「没录音 / 没记录」，不猜，可以补一句。

/// 列表里的一行
enum DayRow: Identifiable {
    case main(DayScene)            // 睡觉、锻炼、单独一段
    case minor([DayScene])         // 路上、短的：并成一行灰字
    case group([DayScene])         // 同一处连着的几段：一行，点了展开
    case gap(Int, Int)             // 没有记录（醒着、三样都没数据）
    var id: Int {
        switch self {
        case .main(let s): return s.a
        case .minor(let l), .group(let l): return l[0].a
        case .gap(let a, _): return -a
        }
    }
}

func shortDur(_ ms: Int) -> String {
    let m = max(1, ms / 60000)
    return m < 60 ? String(localized: "\(m) 分钟") : m % 60 == 0 ? String(localized: "\(m / 60) 小时") : String(localized: "\(m / 60) 小时 \(m % 60) 分")
}
/// 「2.5 小时」「40 分钟」（缺了多久，不用那么细）
func roughDur(_ ms: Int) -> String {
    let m = ms / 60000
    if m < 60 { return String(localized: "\(max(1, m)) 分钟") }
    let h = (Double(m) / 30).rounded() / 2
    return h == h.rounded() ? String(localized: "\(Int(h)) 小时") : String(localized: "\(String(format: "%.1f", h)) 小时")
}

extension DayScene {
    var isSleep: Bool { name.contains("睡") }
    var isWorkout: Bool { ["figure.climbing", "figure.pool.swim", "figure.yoga", "dumbbell.fill", "figure.hiking", "figure.mixed.cardio"].contains(icon) }
    var isTravel: Bool { name.hasPrefix("路上") }
    var ms: Int { b - a }
    var missing: Bool { trust == "nopend" || trust == "none" }
    /// 灰字一行里的说法：「在车上 40 分钟」「在家 50 分钟」
    var minorText: String {
        let d = shortDur(ms)
        if let f = fb?.fix { return "\(displayName(f)) \(d)" }
        if name.contains("驾乘") { return String(localized: "在车上 \(d)") }
        if name.contains("走路") { return String(localized: "走路 \(d)") }
        if name.contains("骑车") { return String(localized: "骑车 \(d)") }
        if name.contains("跑步") { return String(localized: "跑步 \(d)") }
        if isTravel { return String(localized: "在路上 \(d)") }
        if name == "对话" { return String(localized: "说话 \(d)") }
        let place = name.hasPrefix("在") ? String(name.dropFirst()) : name
        return String(localized: "在\(L10n.zh ? place : displayName(name)) \(d)")
    }
}

enum DayRows {
    /// 场景 → 列表的行。空白（醒着、两段之间隔了 20 分钟以上）也算一行「没有记录」。
    static func build(_ scenes: [DayScene], wake: Int?, now: Int, isToday: Bool) -> [DayRow] {
        let ss = scenes.sorted { $0.a < $1.a }
        func awake(_ t: Int) -> Bool {
            let h = Calendar.current.component(.hour, from: Date(timeIntervalSince1970: Double(t) / 1000))
            return (wake.map { t >= $0 } ?? (h >= 7)) && h < 23
        }
        var seq: [(DayScene?, Int, Int)] = []
        for (i, s) in ss.enumerated() {
            if i > 0, s.a - ss[i - 1].b >= 20 * 60_000, awake(ss[i - 1].b) { seq.append((nil, ss[i - 1].b, s.a)) }
            seq.append((s, s.a, s.b))
        }
        if isToday, let l = ss.last, now - l.b >= 30 * 60_000, awake(l.b) { seq.append((nil, l.b, now)) }

        var out: [DayRow] = [], minor: [DayScene] = [], stay: [DayScene] = []
        func flushMinor() { if !minor.isEmpty { out.append(.minor(minor)); minor = [] } }
        func flushStay() { if stay.count == 1 { out.append(.main(stay[0])) } else if stay.count > 1 { out.append(.group(stay)) }; stay = [] }
        for (s, a, b) in seq {
            guard let s else { flushStay(); flushMinor(); out.append(.gap(a, b)); continue }
            if s.isSleep || s.isWorkout { flushStay(); flushMinor(); out.append(.main(s)) }
            else if s.cards == 0 && (s.isTravel || s.ms < 40 * 60_000) { flushStay(); minor.append(s) }      // 路上、短的、又没有值得说的：灰字
            else if s.isTravel { flushStay(); flushMinor(); out.append(.main(s)) }
            else {
                flushMinor()
                if let l = stay.last, s.a - l.b > 15 * 60_000 { flushStay() }
                stay.append(s)
            }
        }
        flushStay(); flushMinor()
        return out
    }
}

/// 「推测」小标签：没录音，判断只凭位置、心率、日历
struct Guess: View {
    var text = String(localized: "推测")
    var body: some View {
        Text(text).font(.system(size: 10.5, weight: .bold)).foregroundStyle(Color(red: 0.71, green: 0.33, blue: 0.04))
            .padding(.horizontal, 5).padding(.vertical, 1)
            .background(Color(red: 1, green: 0.95, blue: 0.78), in: RoundedRectangle(cornerRadius: 4))
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(Color.orange.opacity(0.8), style: StrokeStyle(lineWidth: 1, dash: [2.5, 2])))
    }
}

/// 没有记录的那段：补一句你在干什么（存成你标的场景）
struct GapSheet: View {
    let date: String, a: Int, b: Int
    var done: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var busy = false
    @State private var err: String?
    @State private var other = ""
    static let options = ["在家休息", "上班", "开会", "吃饭", "在路上", "开车", "运动", "购物", "见朋友", "睡觉"]
    var body: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 14) {
                Text("\(clock(a)) – \(clock(b)) · \(shortDur(b - a))").font(.system(size: 13).monospacedDigit()).foregroundStyle(Color.sub)
                Text("没有记录").font(.system(size: 25, weight: .bold))
                Text("这段吊坠、手表、手机都没有数据，所以不猜。补一句，以后同一个地方、同一个时间没数据时会先照这个猜。").font(.system(size: 14.5)).foregroundStyle(Color.sub)
                Text("那会儿你在干什么？").font(.system(size: 15, weight: .semibold)).padding(.top, 6)
                FlowChips(items: Self.options) { o in save(o) }
                HStack {
                    TextField("别的，自己写", text: $other).textFieldStyle(.roundedBorder)
                    Button("好") { save(other) }.disabled(other.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                if let err { Text(err).font(.footnote).foregroundStyle(.orange) }
                Spacer()
            }
            .padding(20).disabled(busy)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } } }
        }
    }
    private func save(_ what: String) {
        let w = what.trimmingCharacters(in: .whitespaces)
        guard !w.isEmpty else { return }
        busy = true
        Task {
            do { try await Server.call("/v1/fill", method: "POST", json: ["date": date, "a": a, "b": b, "what": w]); done(); dismiss() }
            catch { err = String(localized: "没存上：\(error.localizedDescription)"); busy = false }
        }
    }
}
