import MapKit
import SwiftUI

/// 第二栏「记录」。0.13 换成精简版（原型 /p/yuyin-trust-0293ce/，用户 12-03 定的）：
/// 一天 = 一句话 + 「比平时…」+ 两行入口（要处理的、缺数据的）+ 时间条 + 几行（DayLite.swift）；
/// 一段 = 一句话 + 最多两件值得注意的 + 建议 + 一行依据（点了才看心率、地图、谁说了多少）。地图回放挪进右上角菜单。
struct RecordView: View {
    @EnvironmentObject var app: AppModel
    @EnvironmentObject private var link: ServerLink
    private var requestKey: [String] { [app.dateKey, app.daySession.uuidString, link.active?.id ?? ""] }
    @State private var path: [Int] = []
    @State private var picking = Config.arg("-cal") != nil
    @State private var gap: GapItem?
    @State private var showMarkEditor = false
    @State private var editingMark: MoloContextMark? = nil
    @State private var dayMarks: [MoloContextMark] = []
    @State private var markToast: String? = nil
    @ObservedObject private var markQ = MoloMarkQueue.shared
    struct GapItem: Identifiable { let a: Int, b: Int; var id: Int { a } }
    @AppStorage("todayFocusOnly") private var defaultFocusOnly = true
    @AppStorage("xrayMode") private var defaultXray = false
    @State private var lens: Lens = UserDefaults.standard.object(forKey: "todayFocusOnly") as? Bool == false ? .all : .focus
    @State private var xray: Bool = UserDefaults.standard.bool(forKey: "xrayMode")

    var isToday: Bool { Calendar.current.isDateInToday(app.date) }
    var day: DayData? { app.day.flatMap { $0.date == app.dateKey ? $0 : nil } }
    var scenes: [DayScene] { day == nil ? [] : app.scenes }          // 在 AppModel 里算好的，不在这里每次重算
    private var combinedMarks: [MoloContextMark] { app.demoDay ? dayMarks : markQ.merged(server: dayMarks, for: app.dateKey) }

    var body: some View {
        let _ = Config.arg("-perf") != nil ? Self._printChanges() : ()
        NavigationStack(path: $path) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    header
                    if let t = markToast {
                        Text(t).font(.system(size: 12.5, weight: .medium)).foregroundStyle(V5.amber)
                            .padding(.horizontal, 12).padding(.vertical, 8)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(V5.amberSoft, in: RoundedRectangle(cornerRadius: 12))
                    }
                    PendingBanner()
                    if let at = app.dayStale, day != nil {
                        if link.active == nil {
                            Label("离线浏览 · 更新于 \(L10n.date(at, zh: "MM-dd HH:mm", en: "MMM d HH:mm"))", systemImage: "icloud.slash")
                                .font(.system(size: 12, weight: .medium)).foregroundStyle(V5.sub)
                                .lineLimit(1).minimumScaleFactor(0.85)
                        } else {
                            Label("刷新失败 · 暂显 \(L10n.date(at, zh: "MM-dd HH:mm", en: "MMM d HH:mm")) 缓存", systemImage: "exclamationmark.triangle")
                                .font(.system(size: 12, weight: .medium)).foregroundStyle(V5.amber)
                                .lineLimit(1).minimumScaleFactor(0.85)
                        }
                    } else if day == nil && app.dayError != nil && !combinedMarks.isEmpty {
                        Label(link.active == nil ? "离线浏览 · 仅显示已保存的标记" : "刷新失败 · 仅显示已保存的标记",
                              systemImage: link.active == nil ? "icloud.slash" : "exclamationmark.triangle")
                            .font(.footnote).foregroundStyle(link.active == nil ? V5.sub : V5.amber)
                    }
                    if let d = day, !scenes.isEmpty {
                        TodayStream(
                            day: d, scenes: scenes, isToday: isToday, lens: $lens, xray: xray,
                            marks: combinedMarks,
                            pendingDeletes: markQ.pendingDeletes,
                            open: { a in path.append(a) },
                            fillGap: { a, b in gap = GapItem(a: a, b: b) },
                            onTapMark: { mk in editingMark = mk },
                            onDeleteMark: { mk in Task { await deleteMark(mk) } }
                        )
                    } else {
                        if !combinedMarks.isEmpty {
                            MoloMarksOnlyTimeline(
                                marks: combinedMarks,
                                onTapMark: { mk in editingMark = mk },
                                onDeleteMark: { mk in Task { await deleteMark(mk) } }
                            )
                        } else {
                            EmptyDay(loading: day == nil && app.dayError == nil, error: day == nil ? app.dayError : nil, isToday: isToday)
                        }
                    }
                }.padding(.horizontal, 18).padding(.bottom, isToday ? 40 : 84)
            }
            .id(app.dateKey)
            .refreshable {
                if !app.demoDay && link.active == nil { await link.probeAll() }
                await app.refresh()
                await loadDayMarks()
            }
            .overlay(alignment: .bottomTrailing) {
                if !isToday {
                    Button { pick(Date()) } label: {
                        Image(systemName: "calendar")
                            .overlay(alignment: .bottomTrailing) {
                                Image(systemName: "arrow.uturn.backward.circle.fill")
                                    .font(.system(size: 13)).background(V5.card, in: Circle()).offset(x: 5, y: 4)
                            }
                            .font(.system(size: 20, weight: .semibold))
                            .foregroundStyle(V5.accent).frame(width: 48, height: 48)
                            .background(.regularMaterial, in: Circle())
                            .shadow(color: .black.opacity(0.13), radius: 5, y: 2)
                    }
                    .accessibilityLabel("回到今天")
                    .padding(18)
                }
            }
            .background(V5Background())
            .navigationDestination(for: Int.self) { a in
                EpisodeView(date: app.dateKey, a: a, dayMarks: combinedMarks) {
                    Task { await loadDayMarks() }
                }
            }
            .toolbar(.hidden, for: .navigationBar)
        }
        .task(id: requestKey) { await loadDayMarks() }
        .task(id: requestKey + [String(app.tab)]) {
            while !Task.isCancelled && app.tab == 1 {
                await app.refresh()
                if link.active == nil && !app.demoDay { break }
                try? await Task.sleep(nanoseconds: isToday || day == nil ? 3_000_000_000 : 20_000_000_000)
            }
        }
        .sheet(isPresented: $picking) { MonthCalendarSheet(selected: app.date) { pick($0) }.presentationDetents([.fraction(0.64), .large]) }
        .sheet(item: $gap) { g in GapSheet(date: app.dateKey, a: g.a, b: g.b) { Task { await app.refresh() } }.presentationDetents([.medium, .large]) }
        .sheet(isPresented: $showMarkEditor) { MoloMarkEditorSheet(defaultDate: app.date) { Task { await loadDayMarks(); await app.refresh() } }.presentationDetents([.large]) }
        .sheet(item: $editingMark) { mk in MoloMarkEditorSheet(editingMark: mk) { Task { await loadDayMarks(); await app.refresh() } }.presentationDetents([.large]) }
        .onAppear { openPending() }
        .onChange(of: app.openScene) { _, _ in openPending() }
        .onChange(of: scenes.count) { _, n in      // 截图用：-ep 4 打开第 5 段的详情
            if let i = Config.arg("-ep"), path.isEmpty, n > Int(i) { path = [scenes[Int(i)].a] }
            openPending()
        }
        .onChange(of: xray) { _, on in UIImpactFeedbackGenerator(style: .light).impactOccurred(); _ = on }
        .onChange(of: defaultFocusOnly) { _, on in lens = on ? .focus : .all }
        .onChange(of: defaultXray) { _, on in xray = on }
        .onChange(of: markQ.syncNonce) { _, _ in Task { await loadDayMarks(); await app.refresh() } }
        .onChange(of: app.daySession) { _, _ in path = []; editingMark = nil; gap = nil }
    }

    /// 设备页点了曲线上的一段 / 标记：等这一天的场景到了就打开那一段
    private func openPending() {
        guard let a = app.openScene, !scenes.isEmpty, app.dateKey == AppModel.key(Date()) else { return }
        let hit = scenes.first { $0.a == a } ?? scenes.first { $0.a <= a && a < $0.b } ?? scenes.min { abs($0.a - a) < abs($1.a - a) }
        app.openScene = nil
        if let s = hit { path = [s.a] }
    }

    private var title: String {
        if isToday { return String(localized: "今天") }
        if Calendar.current.isDateInYesterday(app.date) { return String(localized: "昨天") }
        return L10n.date(app.date, zh: "EEEE", en: "EEEE")
    }
    private var pill: String { L10n.date(app.date, zh: "M月d日", en: "MMMd") }

    /// 顶栏：今天 · 日历胶囊 · 轻量新增标记 · ◎ X-Ray（长按「今天」1 秒切演示数据，录屏用）
    private var header: some View {
        HStack(alignment: .center, spacing: 8) {
            Text(title).font(.system(size: 30, weight: .bold)).foregroundStyle(V5.ink)
                .onLongPressGesture(minimumDuration: 1.2) { app.demoDay.toggle(); app.day = nil; Task { await app.refresh() } }
            Button { picking = true } label: {
                HStack(spacing: 5) {
                    Image(systemName: "calendar").font(.system(size: 12, weight: .semibold))
                    Text(pill).font(.system(size: 13, weight: .semibold))
                    Image(systemName: "chevron.down").font(.system(size: 8.5, weight: .bold)).opacity(0.5)
                }.foregroundStyle(V5.ink).padding(.horizontal, 11).padding(.vertical, 6).porcelain(14)
            }.buttonStyle(.plain)
            Spacer()
            Button { showMarkEditor = true } label: {
                Image(systemName: "plus")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(V5.accent)
                    .frame(width: 30, height: 30)
                    .background(V5.accentSoft, in: Circle())
            }.buttonStyle(.plain)
            Button { withAnimation(.easeInOut(duration: 0.2)) { xray.toggle() } } label: {
                Text(xray ? "◉ 透视" : "◎ X-Ray").font(.system(size: 12.5, weight: .bold)).foregroundStyle(xray ? .white : V5.xray)
                    .padding(.horizontal, 11).padding(.vertical, 6)
                    .background(xray ? AnyShapeStyle(V5.xray) : AnyShapeStyle(V5.xraySoft), in: Capsule())
            }.buttonStyle(.plain)
        }.padding(.top, 8)
    }

    private func deleteMark(_ mk: MoloContextMark) async {
        let synced = await MoloMarkQueue.shared.deleteMark(mk)
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        dayMarks.removeAll { $0.mark_id == mk.mark_id }
        if synced {
            markToast = nil
            await loadDayMarks()
            await app.refresh()
        } else {
            markToast = "已从列表移除，回家连 Wi-Fi 后会自动同步删除 M1 记录"
            try? await Task.sleep(nanoseconds: 2_500_000_000)
            markToast = nil
        }
    }

    private func loadDayMarks() async {
        let key = requestKey, date = app.dateKey
        dayMarks = DayArchive.shared.marks(date) ?? []
        if let marks = await DayArchive.shared.fetchMarks(date), key == requestKey { dayMarks = marks }
    }

    func pick(_ d: Date) {
        guard !Calendar.current.isDate(d, inSameDayAs: app.date) else { return }
        app.date = d
        app.restoreDay()
        dayMarks = DayArchive.shared.marks(app.dateKey) ?? []
        path = []
    }
}

struct Mine: View { var body: some View { Text("你改的").font(.system(size: 10.5, weight: .semibold)).foregroundStyle(Color.orange).padding(.horizontal, 6).padding(.vertical, 1).background(Color.orange.opacity(0.14), in: Capsule()) } }

struct TipBox: View {
    var title: LocalizedStringKey, text: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label(title, systemImage: "lightbulb").font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Color.indigo)
            Text(text).font(.system(size: 15, weight: .semibold))
        }.padding(14).frame(maxWidth: .infinity, alignment: .leading)
        .background(LinearGradient(colors: [Color.indigo.opacity(0.08), Color.purple.opacity(0.08)], startPoint: .topLeading, endPoint: .bottomTrailing), in: RoundedRectangle(cornerRadius: 16))
    }
}

/// 心率小线：x 是 0–1，红点是比平时静坐高 15 以上
struct Spark: View {
    let points: [(Double, Double)], base: Double
    var band = false
    var body: some View {
        GeometryReader { g in
            let W = g.size.width, H = g.size.height
            let Y: (Double) -> Double = { H - 3 - (min(115, max(45, $0)) - 45) / 70 * (H - 6) }
            ZStack(alignment: .topLeading) {
                if band {
                    Rectangle().fill(Color.red.opacity(0.07)).frame(height: max(0, Y(base + 15) - Y(115))).offset(y: Y(115))
                    Path { p in p.move(to: CGPoint(x: 0, y: Y(base))); p.addLine(to: CGPoint(x: W, y: Y(base))) }.stroke(Color.sub.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    Text("平时静坐 \(Int(base))").font(.system(size: 9.5)).foregroundStyle(Color.sub).offset(x: W - 70, y: Y(base) - 13)
                }
                Path { p in
                    for (i, pt) in points.enumerated() { let c = CGPoint(x: pt.0 * W, y: Y(pt.1)); if i == 0 { p.move(to: c) } else { p.addLine(to: c) } }
                }.stroke(Color.red, style: StrokeStyle(lineWidth: band ? 2 : 1.4, lineJoin: .round))
                ForEach(Array(points.filter { $0.1 - base >= 15 }.enumerated()), id: \.offset) { _, pt in
                    Circle().fill(Color.red).frame(width: band ? 6 : 4, height: band ? 6 : 4).offset(x: pt.0 * W - (band ? 3 : 2), y: Y(pt.1) - (band ? 3 : 2))
                }
            }
        }
    }
}

// MARK: 一段的详情

struct SceneDetail: Decodable {
    struct Signals: Decodable {
        struct Talk: Decodable { let n: Int; let unclear: Int; let min: Int; let share: [String: Int] }
        struct HR: Decodable { let pts: [[Double]]; let avg: Int?; let min: Int?; let max: Int?; let high: [[AnyCodable]] }
        let talk: Talk; let hr: HR; let hrv: [[AnyCodable]]; let base_hr: Int
        let move: [String: Int]; let km: Double; let places: [[String]]; let route: [[Double]]
        // 0.14：手表的睡眠 / 锻炼 / 噪音 / 日照 / 血氧 / 手腕温度，手机的 Wi-Fi / 连着什么，日历（没有就没有这个字段）
        struct Sleep: Decodable { let from: String; let to: String; let asleep_min: Int; let stages: [String: Int]; let wake_n: Int? }
        struct Work: Decodable {
            let name: String; let from: String; let to: String; let min: Int; let kcal: Int?; let km: Double?
            enum CodingKeys: String, CodingKey { case name, from, to, min, kcal, km }
            init(from decoder: Decoder) throws {
                let c = try decoder.container(keyedBy: CodingKeys.self)
                name = try c.decode(String.self, forKey: .name)
                from = try c.decode(String.self, forKey: .from)
                to = try c.decode(String.self, forKey: .to)
                min = try c.decode(Int.self, forKey: .min)
                if let i = try? c.decode(Int.self, forKey: .kcal) {
                    kcal = i
                } else if let d = try? c.decode(Double.self, forKey: .kcal), d.isFinite, abs(d) < 1e15 {
                    kcal = Int(d.rounded(.toNearestOrEven))
                } else {
                    kcal = nil
                }
                km = try c.decodeIfPresent(Double.self, forKey: .km)
            }
        }
        struct Cal: Decodable { let title: String; let from: String; let to: String; let people: Int; let place: String? }
        struct Lvl: Decodable { let avg: Double; let max: Double?; let min: Double? }
        let sleep: [Sleep]?; let workout: [Work]?; let cal: [Cal]?
        let noise: Lvl?; let spo2: Lvl?; let sun_min: Int?; let temp: Double?
        let wifi: [String: Int]?; let audio: [String: Int]?; let charging_min: Int?
        var hasMore: Bool { cal != nil || wifi != nil || audio != nil || noise != nil || sun_min != nil || charging_min != nil }
    }
    let a: Int, b: Int, title: String
    let signals: Signals
    let judge: Judge?, summ: SummBody?, fb: Feedback?
    var place: String? = nil
    // 0.15：依据够不够、缺的原因、这段的卡片、是不是你补的
    var cov: Cov? = nil
    var trust: String? = nil
    var why: String? = nil
    var cards: [InsightCard]? = nil
    var filled: Bool? = nil
    var v5: SceneV5? = nil
    var mark_id: String? = nil
    var mark_tag: String? = nil
    var mark_title: String? = nil
    var mark_note: String? = nil
}

/// JSON 里一个位置可能是字也可能是数（["12:50", 75]）
struct AnyCodable: Decodable {
    let s: String
    init(from d: Decoder) throws {
        let c = try d.singleValueContainer()
        if let v = try? c.decode(Double.self) { s = v == v.rounded() ? String(Int(v)) : String(v) } else { s = (try? c.decode(String.self)) ?? "" }
    }
}

struct EpisodeView: View {
    let date: String, a: Int
    var startFixing = false
    var dayMarks: [MoloContextMark] = []
    var onMarksChanged: () -> Void = {}
    @EnvironmentObject var app: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var d: SceneDetail?
    @State private var err: String?
    @State private var fixing = false
    @State private var reading = false
    @State private var evOpen = Config.arg("-evopen") != nil      // 「依据」那一行展开了没有
    @State private var noteOpen: Set<Int> = []
    @State private var editingMarkSheet: MoloContextMark? = nil
    @State private var activeA: Int? = nil
    @State private var loadGeneration = 0
    @State private var relocating = false
    @ObservedObject private var markQ = MoloMarkQueue.shared
    static let options = ["睡觉", "在家休息", "上班", "开会", "吃饭", "开车", "坐车", "走路", "运动", "购物", "见朋友", "看视频"]

    private var effA: Int { activeA ?? a }
    var scene: DayScene? { app.scenes.first { $0.a == effA } }
    private var linkedMarkId: String? { d?.mark_id ?? scene?.markId }
    private var linkedMark: MoloContextMark? {
        // 场景可能是被后台标签切下的片段，地点也可能是推断值。只用原始标记编辑。
        guard let mid = linkedMarkId, !mid.isEmpty, !markQ.pendingDeletes.contains(mid),
              let base = dayMarks.first(where: { $0.mark_id == mid }) else { return nil }
        return base
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let d {
                    let effV5 = d.v5
                    lite(d)                                      // 0.13：一句话 + 最多两件事 + 建议 + 一行依据（点了才看下面这些）
                    if let v = effV5, v.good != nil || v.improve != nil || v.quote != nil {
                        v5Box(v)                                 // 0.18：做得好 / 可改进 / 代表性原话
                    } else if linkedMarkId != nil && d.signals.talk.n > 0 {
                        HStack(spacing: 7) {
                            Image(systemName: "sparkles").font(.system(size: 12)).foregroundStyle(V5.accent)
                            Text("工作 / 晚间复盘完成后自动补全 AI 总结、代表原话与做得好 / 可改进")
                                .font(.system(size: 12)).foregroundStyle(V5.sub)
                        }
                        .padding(.horizontal, 12).padding(.vertical, 9)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(V5.accentSoft.opacity(0.6), in: RoundedRectangle(cornerRadius: 14))
                    }
                    if evOpen {
                        let isBody = d.signals.sleep != nil || d.signals.workout != nil      // 睡觉、锻炼的段：没说话就不放「和谁」「录音总结」
                        if let w = d.judge?.why, !w.isEmpty { whyBox(w, d.judge?.sure) }
                        if let sl = d.signals.sleep { sleepSection(sl, d.signals) }
                        if let w = d.signals.workout { workSection(w) }
                        if !(isBody && d.signals.talk.n == 0) { whoSection(d) }
                        heartSection(d)
                        if !(isBody && d.signals.km < 0.5 && d.signals.places.isEmpty) { placeSection(d) }
                        if !(isBody && d.signals.talk.n == 0) { talkSection(d) }
                        if d.signals.hasMore { moreSection(d.signals) }
                    }
                    if d.signals.talk.n > 0 {
                        SceneLinesV5(a: d.a, b: d.b)
                            .id("\(date)-\(d.a)-\(d.b)")
                            .padding(.top, 4)
                    }
                } else if err != nil, let s = scene {
                    offline(s)                                   // 连不上家里：先用这一天存着的判断和总结
                } else if let err {
                    Text(err).foregroundStyle(Color.sub).padding(.top, 60).frame(maxWidth: .infinity)
                } else { ProgressView().frame(maxWidth: .infinity).padding(.top, 80) }
            }.padding(.horizontal, 20).padding(.vertical, 12).padding(.bottom, 30)
        }
        .background(V5Background())
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        .toolbar {
            if let mk = linkedMark {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        editingMarkSheet = mk
                    } label: {
                        Label("编辑标记", systemImage: "slider.horizontal.3")
                            .font(.system(size: 13, weight: .semibold))
                    }
                }
            }
        }
        .sheet(item: $editingMarkSheet) { mk in
            MoloMarkEditorSheet(editingMark: mk) {
                let previousA = effA
                d = nil
                err = nil
                relocating = true
                loadGeneration += 1
                onMarksChanged()
                Task {
                    await app.refresh()
                    let fragments = app.scenes.filter { $0.markId == mk.mark_id }
                    guard app.dateKey == date, app.dayError == nil,
                          !markQ.pendingDeletes.contains(mk.mark_id),
                          let moved = fragments.min(by: { abs($0.a - previousA) < abs($1.a - previousA) }) else {
                        dismiss()
                        return
                    }
                    activeA = moved.a
                    relocating = false
                    await load(expectedMarkId: mk.mark_id)
                }
            }.presentationDetents([.large])
        }
        .task {
            fixing = startFixing
            while d == nil && !Task.isCancelled {               // 连不上就每 5 秒再试，连上了自动换成完整的
                await load()
                if d == nil { try? await Task.sleep(nanoseconds: 5_000_000_000) }
            }
        }
    }

    private func load(expectedMarkId: String? = nil) async {
        guard !relocating else { return }
        loadGeneration += 1
        let generation = loadGeneration
        let requestedA = effA
        let expected = expectedMarkId ?? linkedMarkId
        do {
            let o = try await Server.call("/v1/scene?date=\(date)&a=\(requestedA)", timeout: 20)
            guard generation == loadGeneration, requestedA == effA else { return }
            var detail = try JSONDecoder().decode(SceneDetail.self, from: JSONSerialization.data(withJSONObject: o))
            // 只有旧服务缺字段时可用同一段的缓存。显式 null 表示服务端已屏蔽该卡。
            if o["v5"] == nil, scene?.b == detail.b, scene?.markId == detail.mark_id { detail.v5 = scene?.v5 }
            guard detail.a == requestedA, expected == nil || detail.mark_id == expected else {
                dismiss()
                return
            }
            d = detail
            err = nil
        } catch {
            guard generation == loadGeneration else { return }
            if d?.a != effA { d = nil }
            err = (error as? Server.Failure)?.errorDescription ?? String(localized: "读不到这一段")
        }
    }
    private func send(_ body: [String: Any]) async {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        _ = try? await Server.call("/v1/feedback", method: "POST", json: body.merging(["date": date, "a": effA, "mark_id": linkedMarkId ?? ""]) { $1 })
        fixing = false
        await load(); await app.refresh()
    }

    private func box<C: View>(_ title: LocalizedStringKey, _ icon: String, _ color: Color = .primary, trailing: String? = nil, @ViewBuilder _ c: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack { Label(title, systemImage: icon).font(.system(size: 13, weight: .semibold)).foregroundStyle(color == .primary ? Color.sub : color); Spacer(); if let trailing { Text(trailing).font(.system(size: 12)).foregroundStyle(Color.sub) } }
            c()
        }.padding(14).frame(maxWidth: .infinity, alignment: .leading).background(Color.card, in: RoundedRectangle(cornerRadius: 18))
    }

    @ViewBuilder private func judgeSection(_ d: SceneDetail) -> some View {
        box("AI 判断", "sparkles", .purple, trailing: d.judge?.sure.map { String(localized: "把握 \($0)") }) {
            ForEach(d.judge?.why ?? [], id: \.self) { w in
                HStack(alignment: .firstTextBaseline, spacing: 8) { Text("·").foregroundStyle(Color.purple).bold(); Text(w).font(.system(size: 14)) }
            }
            if let f = d.fb, !fixing {
                HStack {
                    Text(f.fix != nil ? String(localized: "✎ 你改成「\(displayName(f.fix!))」，以后在这里、这个时间会照这个猜") : String(localized: "✓ 你确认了")).font(.system(size: 13, weight: .semibold)).foregroundStyle(f.fix != nil ? Color.orange : Color.green)
                    Spacer()
                    Button("改") { fixing = true }.font(.system(size: 13))
                }
            } else if fixing {
                Text("那你在干什么？").font(.system(size: 13)).foregroundStyle(Color.sub)
                FlowChips(items: Self.options) { o in Task { await send(["fix": o]) } }
            } else if d.judge != nil {
                HStack(spacing: 8) {
                    Button { Task { await send(["ok": true]) } } label: { Text("对").frame(maxWidth: .infinity).padding(.vertical, 9).background(Color.tint, in: RoundedRectangle(cornerRadius: 12)).foregroundStyle(.white) }
                    Button { fixing = true } label: { Text("不对，我在…").frame(maxWidth: .infinity).padding(.vertical, 9).background(Color.soft, in: RoundedRectangle(cornerRadius: 12)).foregroundStyle(.primary) }
                }.font(.system(size: 14, weight: .semibold)).buttonStyle(.plain)
            } else {
                Text("AI 还没读到这一段，段结束几分钟后会有").font(.system(size: 13)).foregroundStyle(Color.sub)
            }
        }
    }

    @ViewBuilder private func whoSection(_ d: SceneDetail) -> some View {
        let t = d.signals.talk
        box("和谁", "person.2") {
            if t.n == 0 { Text("这段没有人说话").font(.system(size: 14)).foregroundStyle(Color.sub) }
            else {
                HStack(spacing: 22) {
                    big(String(localized: "\(t.min) 分"), "有人说话"); big("\(t.n)", "句听得清")
                    if t.unclear > 0 { big("\(t.unclear)", "句听不清", faint: true) }
                }
                let sp = t.share.sorted { ($0.key == "我" ? 1000 : $0.value) > ($1.key == "我" ? 1000 : $1.value) }
                let colors: [Color] = [.blue, .orange, .green, .purple, .gray]
                GeometryReader { g in
                    HStack(spacing: 0) { ForEach(Array(sp.enumerated()), id: \.offset) { i, x in Rectangle().fill(colors[min(i, 4)]).frame(width: g.size.width * CGFloat(x.value) / 100) } }
                }.frame(height: 10).clipShape(Capsule())
                HStack(spacing: 12) { ForEach(Array(sp.prefix(5).enumerated()), id: \.offset) { i, x in HStack(spacing: 4) { Circle().fill(colors[min(i, 4)]).frame(width: 8, height: 8); Text(verbatim: "\(Self.speaker(x.key)) \(x.value)%").font(.system(size: 12.5)) } } }
            }
        }
    }

    // MARK: 0.18 v5 复盘
    private func v5Box(_ v: SceneV5) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            if let q = v.quote {
                Text("「\(q.text)」").font(.system(size: 15)).foregroundStyle(V5.ink.opacity(0.85)).lineSpacing(3)
                    .padding(.leading, 11).overlay(alignment: .leading) { Capsule().fill(V5.accent.opacity(0.55)).frame(width: 3) }
            }
            if let g = v.good { v5Row("做得好", g, V5.green, V5.greenSoft) }
            if let i = v.improve { v5Row("可改进", i, V5.amber, V5.amberSoft) }
            if let st = v.stress { Text("压力 \(st) / 100 · 按这段心率比平时静坐高多少算").font(.system(size: 11.5)).foregroundStyle(V5.faint) }
        }.padding(14).frame(maxWidth: .infinity, alignment: .leading).porcelain(20)
    }
    private func v5Row(_ tag: LocalizedStringKey, _ text: String, _ c: Color, _ bg: Color) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(tag).font(.system(size: 11, weight: .bold)).foregroundStyle(c).padding(.horizontal, 7).padding(.vertical, 2.5).background(bg, in: RoundedRectangle(cornerRadius: 6))
            Text(text).font(.system(size: 14.5)).foregroundStyle(V5.ink).fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity, alignment: .leading).padding(11).background(bg.opacity(0.5), in: RoundedRectangle(cornerRadius: 14))
    }

    // MARK: 0.13 精简版的一段

    private var amber: Color { Color(red: 0.71, green: 0.33, blue: 0.04) }
    private func trustOf(_ d: SceneDetail) -> String { d.trust ?? scene?.trust ?? "full" }

    @ViewBuilder private func lite(_ d: SceneDetail) -> some View {
        let s = scene, trust = trustOf(d), fix = d.fb?.fix
        let title = fix ?? d.judge?.doing ?? d.mark_title ?? s?.markTitle ?? d.title
        let place = s.map { $0.name == "对话" ? ($0.place ?? $0.name) : $0.name } ?? d.place ?? d.title
        let placeExtra = (linkedMarkId != nil && d.place != nil && !(d.place ?? "").isEmpty && d.place != place) ? " · \(d.place!)" : ""
        Text(verbatim: "\(clock(d.a)) – \(clock(d.b)) · \(displayName(place))\(placeExtra)").font(.system(size: 13).monospacedDigit()).foregroundStyle(Color.sub)
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(displayName(title)).font(.system(size: 25, weight: .bold)).fixedSize(horizontal: false, vertical: true)
            if fix != nil || d.filled == true { Mine() } else if trust == "nopend" { Guess() }
        }
        // 一句话：缺录音就说缺了什么；不然是录音总结的一句话（尚未生成 AI 摘要时优先显示手动标记备注）
        let markNote = (d.mark_note ?? s?.markNote ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if trust == "nopend" || trust == "none" {
            Text(d.why.map { String(localized: "这段没有录音：\($0)。有没有说话、和谁说了什么，都不知道。") } ?? String(localized: "这段没有录音。有没有说话、和谁说了什么，都不知道。"))
                .font(.system(size: 15.5)).foregroundStyle(amber).lineSpacing(3)
        } else if let g = d.summ?.gist, !g.isEmpty {
            Text(g).font(.system(size: 15.5)).foregroundStyle(Color.primary.opacity(0.8)).lineSpacing(3).lineLimit(4)
            if !markNote.isEmpty && markNote != g {
                Text("标记备注：\(markNote)").font(.system(size: 13)).foregroundStyle(V5.sub).lineSpacing(2)
            }
        } else if !markNote.isEmpty {
            Text(markNote).font(.system(size: 15.5)).foregroundStyle(Color.primary.opacity(0.8)).lineSpacing(3)
        }
        // 值得注意的（这段的卡片，最多两件）：0.18 起有 v5 复盘的段不再列卡片（12-08 之前的老数据还是列）
        let notes = s?.v5 == nil ? Array((d.cards ?? []).prefix(2)) : []
        if !notes.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                Divider()
                ForEach(notes) { c in
                    Button { if noteOpen.contains(c.id) { noteOpen.remove(c.id) } else { noteOpen.insert(c.id) } } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Circle().fill(c.type == "stress" || c.urgent == true ? Color.red : Color.tint).frame(width: 8, height: 8).alignmentGuide(.firstTextBaseline) { $0[.bottom] - 1 }
                            Text(c.title).font(.system(size: 15.5, weight: .semibold)).foregroundStyle(c.type == "stress" ? Color.red.opacity(0.85) : Color.primary).multilineTextAlignment(.leading)
                            Spacer(minLength: 4)
                            Image(systemName: noteOpen.contains(c.id) ? "chevron.down" : "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(Color(uiColor: .tertiaryLabel))
                        }.padding(.vertical, 12).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                    if noteOpen.contains(c.id) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(c.body).font(.system(size: 14)).foregroundStyle(Color.sub)
                            if let q = c.quote, let t = q.text { Text("「\(t)」").font(.system(size: 14)).foregroundStyle(Color.primary.opacity(0.75)) }
                            if let a = c.action { Text("→ " + a).font(.system(size: 14, weight: .semibold)) }
                        }.padding(.leading, 18).padding(.bottom, 12)
                    }
                    Divider()
                }
            }.padding(.top, 4)
        } else if trust == "full" {
            Text("和平时差不多，没有要你注意的。").font(.system(size: 14.5)).foregroundStyle(Color(uiColor: .tertiaryLabel))
        }
        // 没录音：补一句你在干什么（等于「不对，我在…」）
        if trust == "nopend" && fix == nil {
            VStack(alignment: .leading, spacing: 8) {
                Text("那会儿你在干什么？").font(.system(size: 14, weight: .semibold))
                FlowChips(items: Self.options) { o in Task { await send(["fix": o]) } }
            }.padding(.top, 4)
        }
        if let t = d.judge?.tip {
            (Text("建议  ").font(.system(size: 12, weight: .bold)).foregroundColor(.indigo) + Text(t).font(.system(size: 15)).foregroundColor(Color(red: 0.19, green: 0.18, blue: 0.5)))
                .lineSpacing(3).padding(.top, 4)
        }
        evidenceRow(d, trust)
    }

    /// 一行依据：凭的是什么（绿点 = 齐全；半个 = 缺一样；空心 = 没数据），点了展开下面的心率、位置、谁说了多少
    private func evidenceRow(_ d: SceneDetail, _ trust: String) -> some View {
        let n = d.signals.talk.n
        var parts: [String] = []                       // 有的
        if d.signals.sleep != nil { parts.append(String(localized: "手表的睡眠记录")) }
        if d.signals.workout != nil { parts.append(String(localized: "手表的锻炼记录")) }
        if trust != "nopend" && trust != "none" && n > 0 { parts.append(String(localized: "录音 \(n) 句")) }
        if d.signals.hr.avg != nil { parts.append(String(localized: "心率")) }
        if !d.signals.places.isEmpty || d.signals.km >= 0.5 || !d.signals.move.isEmpty { parts.append(String(localized: "位置")) }
        if d.signals.cal != nil { parts.append(String(localized: "日历")) }
        let list = parts.joined(separator: " · ")
        let text = trust == "full" ? String(localized: "依据齐全 · \(list)")
            : trust == "nopend" ? String(localized: "没有录音，只凭\(parts.isEmpty ? String(localized: "位置") : parts.joined(separator: L10n.zh ? "、" : ", "))")
            : trust == "nowatch" ? String(localized: "没有心率 · \(list)")
            : String(localized: "没有数据")
        let dot: Color = trust == "full" ? .green : trust == "none" ? .gray : .orange
        return Button { withAnimation(.easeOut(duration: 0.2)) { evOpen.toggle() } } label: {
            HStack(spacing: 8) {
                Circle().fill(trust == "none" ? Color.clear : dot).overlay(Circle().stroke(dot, lineWidth: 1.5)).frame(width: 8, height: 8)
                Text(text).font(.system(size: 13)).foregroundStyle(trust == "nopend" ? amber : Color.sub).multilineTextAlignment(.leading)
                Spacer(minLength: 4)
                Image(systemName: evOpen ? "chevron.down" : "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(Color(uiColor: .tertiaryLabel))
            }.padding(.vertical, 11).contentShape(Rectangle())
        }.buttonStyle(.plain).overlay(alignment: .top) { Divider() }.padding(.top, 6)
    }

    private func whyBox(_ why: [String], _ sure: String?) -> some View {
        box("AI 为什么这么判断", "sparkles", .purple, trailing: sure.map { String(localized: "把握 \($0)") }) {
            ForEach(why, id: \.self) { w in HStack(alignment: .firstTextBaseline, spacing: 8) { Text("·").foregroundStyle(Color.purple).bold(); Text(w).font(.system(size: 14)) } }
        }
    }

    /// 最下面：读原文 · 说得对吗？对 / 不对
    @ViewBuilder private func footer(_ d: SceneDetail) -> some View {
        let trust = trustOf(d)
        VStack(alignment: .leading, spacing: 10) {
            Divider()
            HStack(spacing: 8) {
                Spacer()
                if let f = d.fb, !fixing {
                    Text(f.fix != nil ? String(localized: "你改成了「\(displayName(f.fix!))」") : String(localized: "✓ 你确认了")).font(.system(size: 13, weight: .semibold)).foregroundStyle(f.fix != nil ? Color.orange : Color.green)
                    Button("改") { fixing = true }.font(.system(size: 13))
                } else if d.judge != nil && trust != "nopend" && !fixing {
                    Text("说得对吗？").font(.system(size: 13)).foregroundStyle(Color.sub)
                    Button { Task { await send(["ok": true]) } } label: { Text("对").padding(.horizontal, 13).padding(.vertical, 5).background(Color.soft, in: Capsule()) }
                    Button { fixing = true } label: { Text("不对").padding(.horizontal, 13).padding(.vertical, 5).background(Color.soft, in: Capsule()) }
                }
            }.font(.system(size: 13.5, weight: .semibold)).buttonStyle(.plain)
            if fixing {
                Text("那你在干什么？").font(.system(size: 13)).foregroundStyle(Color.sub)
                FlowChips(items: Self.options) { o in Task { await send(["fix": o]) } }
            }
        }.padding(.top, 8)
    }

    /// 连不上家里时：一段里手机上已有的（AI 判断、录音总结、建议），细节等连上再看
    @ViewBuilder private func offline(_ s: DayScene) -> some View {
        StaleBanner(at: app.dayStale ?? Date(), segment: true) { Task { err = nil; await load() } }
        Text(verbatim: "\(clock(s.a)) – \(clock(s.b)) · \(span(s.b - s.a))").font(.system(size: 13).monospacedDigit()).foregroundStyle(Color.sub)
        HStack(spacing: 6) { Image(systemName: s.icon).foregroundStyle(s.tint); Text(displayName(s.name)).font(.system(size: 14, weight: .semibold)).foregroundStyle(s.tint) }
        Text(s.doing).font(.system(size: 25, weight: .bold))
        if let j = s.judge {
            box("AI 判断", "sparkles", .purple, trailing: j.sure.map { String(localized: "把握 \($0)") }) {
                ForEach(j.why ?? [], id: \.self) { w in HStack(alignment: .firstTextBaseline, spacing: 8) { Text("·").foregroundStyle(Color.purple).bold(); Text(w).font(.system(size: 14)) } }
                if let b = j.body { Text(b).font(.system(size: 13.5)).foregroundStyle(Color.sub) }
            }
        }
        if let sm = s.summ {
            box("录音总结", "mic") {
                Text(sm.title).font(.system(size: 16, weight: .bold))
                Text(sm.gist).font(.system(size: 14.5)).lineSpacing(3).foregroundStyle(Color.primary.opacity(0.85))
            }
        }
        Text("心率、在哪、和谁说了多少，连上家里后才看得到。").font(.system(size: 12.5)).foregroundStyle(Color.sub)
        if let t = s.judge?.tip { TipBox(title: "建议", text: t) }
    }

    @ViewBuilder private func heartSection(_ d: SceneDetail) -> some View {
        let h = d.signals.hr
        if h.avg == nil {                               // 没有心率：一行带过，不占一整块
            Label("这段没有心率 · 手表没戴或没测", systemImage: "heart.slash").font(.system(size: 13)).foregroundStyle(Color.sub).padding(.horizontal, 4)
        } else {
        box("心率和压力", "heart", .red) {
            if let avg = h.avg {
                HStack(spacing: 22) {
                    big("\(avg)", "平均"); big("\(h.min ?? 0)–\(h.max ?? 0)", "范围")
                    if !d.signals.hrv.isEmpty { big(d.signals.hrv.map { $0.last?.s ?? "" }.joined(separator: " / "), "HRV 毫秒") }
                }
                let dur = max(1, Double(d.b - d.a) / 60000)
                Spark(points: h.pts.map { ($0[0] / dur, $0[1]) }, base: Double(d.signals.base_hr), band: true).frame(height: 120)
                if let b = d.judge?.body { Text(b).font(.system(size: 13.5)) }
                Text(h.high.isEmpty ? String(localized: "静坐时没有明显偏高。") : String(localized: "静坐时偏高 \(h.high.count) 次（\(h.high.prefix(3).map { "\($0.first?.s ?? "") \($0.last?.s ?? "")" }.joined(separator: L10n.zh ? "、" : ", "))）。粉色区 = 比你平时静坐高 15 以上，可能是紧张、兴奋或刚吃完饭。"))
                    .font(.system(size: 12)).foregroundStyle(Color.sub)
            }
        }
        }
    }

    @ViewBuilder private func placeSection(_ d: SceneDetail) -> some View {
        let r = d.signals.route.map { gcj($0[0], $0[1]) }
        box("在哪", "mappin.and.ellipse", .green, trailing: d.signals.km >= 0.5 ? String(localized: "走了 \(String(format: "%.1f", d.signals.km)) 公里") : nil) {
            if r.count > 2 && d.signals.km >= 0.5 {
                Map(initialPosition: .automatic, interactionModes: []) {
                    MapPolyline(coordinates: r).stroke(.green, lineWidth: 4)
                    if let e = r.last { Annotation("", coordinate: e) { Circle().fill(.green).frame(width: 12, height: 12).overlay(Circle().stroke(.white, lineWidth: 2)) } }
                }.frame(height: 140).clipShape(RoundedRectangle(cornerRadius: 12))
            }
            if d.signals.places.isEmpty { Text("一直在 \(displayName(scene?.place ?? scene?.name ?? d.title))").font(.system(size: 14)).foregroundStyle(Color.sub) }
            ForEach(Array(d.signals.places.enumerated()), id: \.offset) { _, p in
                HStack(spacing: 10) { Text(p.first ?? "").font(.system(size: 12.5, weight: .semibold).monospacedDigit()).foregroundStyle(Color.sub).frame(width: 42, alignment: .leading); Text(displayName(p.last ?? "")).font(.system(size: 14)) }
            }
            let mv = d.signals.move.filter { $0.value > 0 }.sorted { $0.value > $1.value }
            if !mv.isEmpty { Text(mv.map { String(localized: "\(displayName(moveName($0.key) ?? "静止")) \($0.value) 分") }.joined(separator: " · ")).font(.system(size: 12.5)).foregroundStyle(Color.sub) }
        }
    }

    @ViewBuilder private func talkSection(_ d: SceneDetail) -> some View {
        box("录音总结", "mic") {
            if let s = d.summ {
                Text(s.title).font(.system(size: 16, weight: .bold))
                Text(s.gist).font(.system(size: 14.5)).lineSpacing(3).foregroundStyle(Color.primary.opacity(0.85))
                ForEach(s.points ?? [], id: \.self) { p in HStack(alignment: .firstTextBaseline, spacing: 8) { Circle().fill(Color.sub).frame(width: 5, height: 5); Text(p).font(.system(size: 14)) } }
                if let td = s.todos, !td.isEmpty {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("提到要做的").font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.sub)
                        ForEach(td, id: \.self) { Label($0, systemImage: "circle").font(.system(size: 14)) }
                    }.padding(10).frame(maxWidth: .infinity, alignment: .leading).background(Color.soft, in: RoundedRectangle(cornerRadius: 10))
                }
            } else { Text(d.signals.talk.n > 0 ? "只录到零碎几句" : "这段没录到说话").font(.system(size: 14)).foregroundStyle(Color.sub) }
        }
    }

    private func hm(_ m: Int) -> String { m >= 60 ? (m % 60 > 0 ? String(localized: "\(m / 60) 小时 \(m % 60) 分") : String(localized: "\(m / 60) 小时")) : String(localized: "\(m) 分") }

    @ViewBuilder private func sleepSection(_ list: [SceneDetail.Signals.Sleep], _ sig: SceneDetail.Signals) -> some View {
        let order: [(String, Color)] = [("深睡", Color(red: 0.24, green: 0.2, blue: 0.7)), ("核心", Color(red: 0.4, green: 0.45, blue: 0.95)), ("快速眼动", Color(red: 0.45, green: 0.75, blue: 0.98)), ("醒着", Color(red: 1, green: 0.55, blue: 0.4)), ("睡着", Color(red: 0.4, green: 0.45, blue: 0.95))]
        ForEach(Array(list.enumerated()), id: \.offset) { _, x in
            box("睡眠", "bed.double.fill", .indigo, trailing: "\(x.from) – \(x.to)") {
                HStack(spacing: 22) {
                    big(hm(x.asleep_min), "睡着")
                    if let d = x.stages["深睡"] { big(hm(d), "深睡") }
                    if let w = x.wake_n, w > 0 { big(String(localized: "\(w) 次"), "醒来") }
                }
                let tot = max(1, order.compactMap { x.stages[$0.0] }.reduce(0, +))
                GeometryReader { g in
                    HStack(spacing: 2) { ForEach(order.filter { x.stages[$0.0] != nil }, id: \.0) { p in RoundedRectangle(cornerRadius: 3).fill(p.1).frame(width: max(2, (g.size.width - 8) * CGFloat(x.stages[p.0]!) / CGFloat(tot))) } }
                }.frame(height: 12)
                HStack(spacing: 12) { ForEach(order.filter { x.stages[$0.0] != nil }, id: \.0) { p in HStack(spacing: 4) { Circle().fill(p.1).frame(width: 8, height: 8); Text(String(localized: "\(displayName(p.0)) \(x.stages[p.0]!) 分")).font(.system(size: 12)) } } }
                let extra = [sig.spo2.map { String(localized: "血氧平均 \(Int($0.avg.rounded()))%，最低 \(Int(($0.min ?? $0.avg).rounded()))%") }, sig.temp.map { String(localized: "手腕温度 \(String(format: "%.1f", $0))℃") }].compactMap { $0 }
                if !extra.isEmpty { Text(extra.joined(separator: " · ")).font(.system(size: 12.5)).foregroundStyle(Color.sub) }
            }
        }
    }

    @ViewBuilder private func workSection(_ list: [SceneDetail.Signals.Work]) -> some View {
        box("锻炼", "figure.mixed.cardio", .orange) {
            ForEach(Array(list.enumerated()), id: \.offset) { _, w in
                HStack(spacing: 22) {
                    big(displayName(w.name), "\(w.from) – \(w.to)")
                    big(hm(w.min), "时长")
                    if let k = w.kcal { big("\(k)", "千卡") }
                    if let km = w.km, km >= 0.1 { big(String(format: "%.1f", km), "公里") }
                }
            }
        }
    }

    @ViewBuilder private func moreSection(_ sig: SceneDetail.Signals) -> some View {
        box("也记下了", "square.stack.3d.up", .tint) {
            ForEach(sig.cal ?? [], id: \.title) { e in
                info("calendar", "日历", "\(e.from)–\(e.to) \(e.title)" + (e.people > 0 ? " · " + String(localized: "\(e.people) 人") : "") + (e.place.map { " · " + $0 } ?? ""))
            }
            if let w = sig.wifi { info("wifi", "Wi-Fi", w.sorted { $0.value > $1.value }.map { "\($0.key) \(hm($0.value))" }.joined(separator: L10n.zh ? "、" : ", ")) }
            if let a = sig.audio { info("headphones", "连着", a.sorted { $0.value > $1.value }.map { "\($0.key) \(hm($0.value))" }.joined(separator: L10n.zh ? "、" : ", ")) }
            if let c = sig.charging_min { info("battery.100.bolt", "充电", hm(c)) }
            if let n = sig.noise { info("ear", "环境噪音", String(localized: "平均 \(Int(n.avg.rounded())) 分贝") + (n.avg >= 70 ? String(localized: "，偏吵") : n.avg < 45 ? String(localized: "，很安静") : "")) }
            if let m = sig.sun_min { info("sun.max", "日照", hm(m)) }
        }
    }

    private func info(_ icon: String, _ k: LocalizedStringKey, _ v: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: icon).font(.system(size: 13)).foregroundStyle(Color.sub).frame(width: 18)
            Text(k).font(.system(size: 13, weight: .semibold)).foregroundStyle(Color.sub).frame(width: L10n.zh ? 58 : 76, alignment: .leading)
            Text(v).font(.system(size: 14))
        }
    }

    /// 家里给的说话人：我 / 人1 / 有人
    static func speaker(_ k: String) -> String {
        if k == "我" { return String(localized: "我") }
        if k == "有人" { return String(localized: "有人") }
        if k.hasPrefix("人"), let n = Int(k.dropFirst()) { return String(localized: "人\(n)") }
        return k
    }

    private func big(_ v: String, _ l: LocalizedStringKey, faint: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 1) { Text(v).font(.system(size: 21, weight: .bold).monospacedDigit()).foregroundStyle(faint ? Color.sub : .primary); Text(l).font(.system(size: 11.5)).foregroundStyle(Color.sub) }
    }
}

/// 一排排可以点的小胶囊（改正「在干什么」用）
struct FlowChips: View {
    let items: [String]
    var pick: (String) -> Void
    var body: some View {
        let rows = stride(from: 0, to: items.count, by: 4).map { Array(items[$0..<min($0 + 4, items.count)]) }
        VStack(alignment: .leading, spacing: 8) {
            ForEach(rows, id: \.self) { r in
                HStack(spacing: 8) {
                    ForEach(r, id: \.self) { o in
                        Button(displayName(o)) { pick(o) }.font(.system(size: 14, weight: .semibold)).padding(.horizontal, 13).padding(.vertical, 7)
                            .background(Color(uiColor: .tertiarySystemFill), in: Capsule()).buttonStyle(.plain)
                    }
                }
            }
        }
    }
}

// MARK: 0.11：几种「不正常」的时候怎么显示

/// 手机里还有没传回家的声音：单独一个小视图看着 ChunkStore（它每秒都在变，别让整页跟着重画）
struct PendingBanner: View {
    @EnvironmentObject var store: ChunkStore
    var body: some View {
        if store.pendingMs >= 60_000 {
            Label("还有 \(dur(store.pendingMs)) 在手机里，传回家才会转成文字", systemImage: "clock")
                .font(.footnote).padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
        }
    }
}

/// 连不上家里：先显示手机里存的那份，告诉你是什么时候的
struct StaleBanner: View {
    let at: Date
    var segment = false                         // 连不上时显示的是这一段（不然是这一天的记录）
    var retry: () -> Void
    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "wifi.exclamationmark").foregroundStyle(.orange)
            Text(segment ? String(localized: "连不上家里的电脑 · 先显示\(HomeView.ago(at).trimmingCharacters(in: .whitespaces))存的这一段") : String(localized: "连不上家里的电脑 · 先显示\(HomeView.ago(at).trimmingCharacters(in: .whitespaces))存的记录")).font(.system(size: 13)).lineLimit(2)
            Spacer(minLength: 4)
            Button("重试", action: retry).font(.system(size: 13, weight: .semibold))
        }
        .padding(.horizontal, 12).padding(.vertical, 9).frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.orange.opacity(0.1), in: RoundedRectangle(cornerRadius: 12))
    }
}

/// 这一天没有可显示的：在读 / 连不上（手机里也没存过）/ 今天还没录到（吊坠连着吗）/ 那天没记录
struct EmptyDay: View {
    let loading: Bool, error: String?, isToday: Bool
    @EnvironmentObject var pendant: Pendant
    @EnvironmentObject var app: AppModel

    var body: some View {
        VStack(spacing: 10) {
            if loading {
                ProgressView().padding(.top, 60)
            } else if let error {
                big("icloud.slash", "当天暂无缓存", error == "Mac 暂未连接" ? "连接 Mac 后自动更新" : error)
            } else if isToday && pendant.link != .connected {
                big("antenna.radiowaves.left.and.right.slash", Watchdog.night ? String(localized: "夜里吊坠没戴") : String(localized: "吊坠没连着，今天还没录到"),
                    Watchdog.night ? String(localized: "白天戴上就会开始记。") : (pendant.lastSeen.map { String(localized: "上次连着是\(HomeView.ago($0).trimmingCharacters(in: .whitespaces))。") } ?? "") + String(localized: "连上后说的话会出现在这里。"))
                if !Watchdog.night { Button("去连接") { pendant.connect(); app.tab = 0 }.buttonStyle(.borderedProminent).padding(.top, 4) }
            } else if isToday {
                big("ear", String(localized: "在听，今天还没有记录"), String(localized: "说几句话，几分钟后就会出现在这里。"))
            } else {
                big("moon.zzz", String(localized: "这一天没有记录"), String(localized: "吊坠那天没戴，或者没连上手机。"))
            }
        }.frame(maxWidth: .infinity).padding(.top, 40).padding(.horizontal, 20)
    }
    private func big(_ icon: String, _ title: String, _ sub: String) -> some View {
        VStack(spacing: 8) {
            Image(systemName: icon).font(.system(size: 34, weight: .light)).foregroundStyle(Color.sub).padding(.bottom, 4)
            Text(title).font(.system(size: 17, weight: .semibold))
            Text(sub).font(.system(size: 13.5)).foregroundStyle(Color.sub).multilineTextAlignment(.center)
        }
    }
}
