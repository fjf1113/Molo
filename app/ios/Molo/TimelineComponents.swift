import MapKit
import SwiftUI

struct PressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.scaleEffect(configuration.isPressed ? 0.98 : 1).opacity(configuration.isPressed ? 0.85 : 1)
            .animation(.easeOut(duration: 0.15), value: configuration.isPressed)
    }
}

/// 日历：一个月一页，有记录的日子下面有点。点一下就去那天。
struct CalendarSheet: View {
    let selected: Date
    var allowFuture: Bool = false
    let onPick: (Date) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var month: Date
    @State private var marks: [String: Mark] = [:]
    @State private var failed = false
    struct Mark { var sentences = 0, recorded = 0, track = 0, hr = 0 }

    private static var cal: Calendar { var c = Calendar(identifier: .gregorian); c.firstWeekday = 2; return c }      // 周一打头
    private static func key(_ d: Date) -> String { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; return f.string(from: d) }

    init(selected: Date, allowFuture: Bool = false, onPick: @escaping (Date) -> Void) {
        self.selected = selected; self.allowFuture = allowFuture; self.onPick = onPick
        _month = State(initialValue: Self.cal.date(from: Self.cal.dateComponents([.year, .month], from: selected)) ?? selected)
    }

    /// 这个月的格子：前面空几格，后面是每一天。
    private var cells: [Date?] {
        let c = Self.cal, n = c.range(of: .day, in: .month, for: month)?.count ?? 30
        let lead = (c.component(.weekday, from: month) - c.firstWeekday + 7) % 7
        return Array(repeating: nil, count: lead) + (0..<n).map { c.date(byAdding: .day, value: $0, to: month) }
    }
    private var monthTitle: String { L10n.date(month, zh: "yyyy 年 M 月", en: "yMMMM") }
    private var isThisMonth: Bool { Self.cal.isDate(month, equalTo: Date(), toGranularity: .month) }
    private var monthTotal: (days: Int, sentences: Int, ms: Int) {
        let p = String(Self.key(month).prefix(7)), ms = marks.filter { $0.key.hasPrefix(p) }.values
        return (ms.filter { $0.sentences > 0 || $0.recorded > 0 }.count, ms.reduce(0) { $0 + $1.sentences }, ms.reduce(0) { $0 + $1.recorded })
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 14) {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 0), count: 7), spacing: 6) {
                    ForEach(Array(weekdayLetters().enumerated()), id: \.offset) { Text($0.element).font(.system(size: 12)).foregroundStyle(Color.sub) }
                    ForEach(Array(cells.enumerated()), id: \.offset) { _, d in
                        if let d { cell(d) } else { Color.clear.frame(height: 46) }
                    }
                }
                let t = monthTotal
                Text(failed ? String(localized: "现在连不上家里，哪些天有记录看不到；日子照样能点。") : t.days == 0 ? String(localized: "这个月还没有录音。") : String(localized: "这个月 \(t.days) 天有录音 · 共 \(dur(t.ms)) · \(t.sentences) 句"))
                    .font(.footnote).foregroundStyle(Color.sub).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 6)
                HStack(spacing: 14) {
                    HStack(spacing: 5) { Circle().fill(Color.tint).frame(width: 6, height: 6); Text("有转出来的话") }
                    HStack(spacing: 5) { Circle().fill(Color.sub.opacity(0.55)).frame(width: 6, height: 6); Text("只有轨迹或心率") }
                    Spacer()
                }.font(.system(size: 12)).foregroundStyle(Color.sub).padding(.horizontal, 6)
                Spacer(minLength: 0)
            }
            .padding(16)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    HStack(spacing: 6) {
                        Button { shift(-1) } label: { Image(systemName: "chevron.left").font(.system(size: 14, weight: .semibold)).frame(width: 30, height: 30) }
                        Text(monthTitle).font(.system(size: 17, weight: .bold)).monospacedDigit().frame(minWidth: 112)
                        Button { shift(1) } label: { Image(systemName: "chevron.right").font(.system(size: 14, weight: .semibold)).frame(width: 30, height: 30) }.disabled(!allowFuture && isThisMonth)
                    }
                }
                ToolbarItem(placement: .topBarLeading) { Button("今天") { onPick(Date()); dismiss() } }
                ToolbarItem(placement: .topBarTrailing) { Button("完成") { dismiss() } }
            }
        }
        .task {
            for _ in 0..<5 {                                          // 刚打开 App 时地址还在试，多问几次
                if let o = try? await Server.call("/v1/days"), let days = o["days"] as? [String: [String: Any]] {
                    marks = days.mapValues { Mark(sentences: $0["sentences"] as? Int ?? 0, recorded: $0["recorded_ms"] as? Int ?? 0, track: $0["track"] as? Int ?? 0, hr: $0["hr"] as? Int ?? 0) }
                    failed = false
                    return
                }
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
            failed = !Config.demo
        }
    }

    private func cell(_ d: Date) -> some View {
        let c = Self.cal, mk = marks[Self.key(d)], future = d > Date()
        let on = c.isDate(d, inSameDayAs: selected), today = c.isDateInToday(d)
        let dot: Color = (mk?.sentences ?? 0) > 0 ? .tint : ((mk?.track ?? 0) + (mk?.hr ?? 0) + (mk?.recorded ?? 0)) > 0 ? Color.sub.opacity(0.55) : .clear
        return Button { onPick(d); dismiss() } label: {
            VStack(spacing: 3) {
                Text("\(c.component(.day, from: d))").font(.system(size: 17, weight: on || today || (mk?.sentences ?? 0) > 0 ? .semibold : .regular))
                    .foregroundStyle(on ? Color.white : (!allowFuture && future) ? Color.sub.opacity(0.4) : today ? Color.tint : future ? Color.sub : Color.primary)
                    .frame(width: 36, height: 36).background(on ? Color.tint : Color.clear, in: Circle())
                Circle().fill(dot).frame(width: 5, height: 5)
            }.frame(maxWidth: .infinity).frame(height: 46).contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(!allowFuture && future)
    }
    private func shift(_ n: Int) { month = Self.cal.date(byAdding: .month, value: n, to: month) ?? month }
}

/// 一句话前面的小标签：我 / 人物画像名 / 别人。没标过就不占地方。
struct WhoTag: View {
    let who: String?
    @ObservedObject private var personaStore = MoloPersonaStore.shared
    var body: some View {
        if let who, let label = personaStore.displayName(for: who) {
            let isMe = who == "me"
            let isNamed = !isMe && who != "other"
            Text(label).font(.system(size: 11, weight: .semibold))
                .foregroundStyle(isMe ? Color.white : isNamed ? V5.accent : Color.sub)
                .padding(.horizontal, 6).padding(.vertical, 2)
                .background(isMe ? Color.tint : isNamed ? V5.accentSoft : Color.soft, in: Capsule())
                .padding(.top, 2)
        }
    }
}

/// 一周七天的单字（周一打头）：中文「一 二 … 日」，英文「M T W …」，跟着界面语言。
func weekdayLetters() -> [String] {
    if L10n.zh { return ["一", "二", "三", "四", "五", "六", "日"] }
    var c = Calendar(identifier: .gregorian); c.locale = L10n.locale
    let s = c.veryShortStandaloneWeekdaySymbols        // 周日打头
    return Array(s[1...]) + [s[0]]
}

/// WGS-84 → GCJ-02（只在中国境内换算）。
func gcj(_ lat: Double, _ lon: Double) -> CLLocationCoordinate2D {
    guard lon > 72.004, lon < 137.8347, lat > 0.8293, lat < 55.8271 else { return .init(latitude: lat, longitude: lon) }
    let a = 6378245.0, ee = 0.00669342162296594323, x = lon - 105, y = lat - 35
    var dLat = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * sqrt(abs(x))
    dLat += (20 * sin(6 * x * .pi) + 20 * sin(2 * x * .pi)) * 2 / 3
    dLat += (20 * sin(y * .pi) + 40 * sin(y / 3 * .pi)) * 2 / 3
    dLat += (160 * sin(y / 12 * .pi) + 320 * sin(y * .pi / 30)) * 2 / 3
    var dLon = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * sqrt(abs(x))
    dLon += (20 * sin(6 * x * .pi) + 20 * sin(2 * x * .pi)) * 2 / 3
    dLon += (20 * sin(x * .pi) + 40 * sin(x / 3 * .pi)) * 2 / 3
    dLon += (150 * sin(x / 12 * .pi) + 300 * sin(x / 30 * .pi)) * 2 / 3
    let rad = lat / 180 * .pi, magic = 1 - ee * sin(rad) * sin(rad), sq = sqrt(magic)
    dLat = dLat * 180 / ((a * (1 - ee)) / (magic * sq) * .pi)
    dLon = dLon * 180 / (a / sq * cos(rad) * .pi)
    return .init(latitude: lat + dLat, longitude: lon + dLon)
}
