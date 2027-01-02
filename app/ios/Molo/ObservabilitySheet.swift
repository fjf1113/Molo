import EventKit
import SwiftUI

// MARK: 设置页顶部「运行态主卡」+ 点开的全量观测台（v1.4.1 离线优先重构）
// 主卡：今日已录（本地实时）· 手机待传（本地实时）· Mac 待转写（在线实时 / 离线显「离线」）；
// 底部四轨：吊坠 % · 手表 % · 定位 % · 提醒 N 条（EventKit 静默本地实时）。
// 观测台：醒着以来四轨泳道 + 空窗原因 + 今日采集与转写漏斗 + 家里电脑状态（已移除废弃的 48h 打捞池）。

@MainActor
final class ObsModel: ObservableObject {
    @Published var data: Observability?
    @Published var cachedAt: Date?
    @Published var liveLoaded = false
    @Published var error: String?
    private var loadGen: UInt64 = 0

    init() {
        loadCachedForCurrentMode()
    }

    static func todayKey() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: Date())
    }

    /// 统一校验当日有效性：Demo 模式下直接放行；真实模式严格要求缓存/返回属于今天，避免跨日错显昨天数据。
    var sameDayData: Observability? {
        guard let d = data else { return nil }
        if DemoV5.on { return d }
        return d.date == Self.todayKey() ? d : nil
    }

    private func loadCachedForCurrentMode() {
        if let pair = V5API.cachedWithDate("/v1/observability/today", as: Observability.self),
           DemoV5.on || pair.0.date == Self.todayKey() {
            data = pair.0
            cachedAt = pair.1
        } else {
            data = nil
            cachedAt = nil
        }
    }

    /// 切换演示模式或重新配对 Mac 时立即作废在途请求并重置内存态。
    func resetForSession() {
        loadGen &+= 1
        liveLoaded = false
        error = nil
        loadCachedForCurrentMode()
    }

    func load() async {
        loadGen &+= 1
        let gen = loadGen
        let startedDemo = DemoV5.on
        do {
            let fetched = try await V5API.get("/v1/observability/today", as: Observability.self)
            guard gen == loadGen, startedDemo == DemoV5.on else { return }
            data = fetched
            cachedAt = Date()
            liveLoaded = true
            error = nil
        } catch {
            guard gen == loadGen, startedDemo == DemoV5.on else { return }
            self.liveLoaded = false
            self.error = error.localizedDescription
            if sameDayData == nil {
                loadCachedForCurrentMode()
            }
        }
    }
}

struct ObservabilityCard: View {
    @ObservedObject var m: ObsModel
    @EnvironmentObject var app: AppModel
    @EnvironmentObject var link: ServerLink
    @EnvironmentObject private var pendant: Pendant
    @EnvironmentObject private var store: ChunkStore
    @Environment(\.scenePhase) private var scenePhase
    @ObservedObject private var phoneRem = PhoneReminders.shared
    @State private var remSummary: PhoneReminders.CardSummary?
    @State private var remGen: UInt64 = 0
    var open: () -> Void

    private static func compactDur(_ ms: Int) -> String {
        let totalMin = ms / 60_000
        if ms <= 0 { return String(localized: "0 分") }
        if totalMin < 1 { return String(localized: "<1 分") }
        if totalMin < 60 { return String(localized: "\(totalMin) 分") }
        let hours = Double(ms) / 3_600_000.0
        return String(format: "%.1f h", hours)
    }

    private func refreshReminders() {
        if DemoV5.on {
            remGen &+= 1
            remSummary = nil
            return
        }
        remGen &+= 1
        let gen = remGen
        Task {
            let s = await phoneRem.fetchCardSummary()
            guard gen == remGen, !DemoV5.on else { return }
            remSummary = s
        }
    }

    var body: some View {
        let d = m.sameDayData
        let ok = link.active != nil || DemoV5.on
        let live = DemoV5.on || (link.active != nil && m.liveLoaded && d != nil)
        let running = DemoV5.on || (pendant.link == .connected && !pendant.paused && link.summary.1 == 0)
        let titleText: String = {
            if DemoV5.on { return String(localized: "Molo 运行正常") }
            if ok { return running ? String(localized: "Molo 运行正常") : String(localized: "Mac 已连接") }
            if pendant.link == .connected && !pendant.paused { return String(localized: "本地记录中") }
            if pendant.paused { return String(localized: "录音已暂停") }
            return String(localized: "Mac 暂未连接")
        }()
        let status: String = {
            if DemoV5.on { return "12 ms" }
            if pendant.paused { return String(localized: "已暂停") }
            if pendant.link != .connected { return String(localized: "吊坠未连接") }
            if !link.paired { return String(localized: "尚未配对 Mac") }
            if !ok { return String(localized: "离线缓存中") }
            return link.summary.0
        }()

        let recordedMs: Int = {
            if DemoV5.on { return d?.funnel.recorded_ms ?? 11_520_000 }
            let macRec = d?.funnel.recorded_ms ?? 0
            return max(store.todayRecordedMs, macRec)
        }()
        let recordedText = recordedMs > 0 ? Self.compactDur(recordedMs) : String(localized: "0 分")

        let phonePendingText: String = {
            if DemoV5.on { return String(localized: "已清空") }
            if !store.indexReady { return "—" }
            return store.pendingMs == 0 ? String(localized: "已清空") : Self.compactDur(store.pendingMs)
        }()
        let phonePendingColor: Color = {
            if DemoV5.on || !store.indexReady { return V5.ink }
            return store.pendingMs == 0 ? V5.green : V5.amber
        }()

        let macTranscribeText: String = {
            if DemoV5.on { return String(localized: "已清") }
            guard ok else { return String(localized: "离线") }
            guard live, let pt = d?.pending_transcribe_ms else { return "—" }
            return pt == 0 ? String(localized: "已清") : Self.compactDur(pt)
        }()
        let macTranscribeColor: Color = {
            if DemoV5.on { return V5.green }
            guard ok else { return V5.faint }
            guard live, let pt = d?.pending_transcribe_ms else { return V5.sub }
            return pt == 0 ? V5.green : V5.accent
        }()

        let remValueText: String = {
            if DemoV5.on { return String(localized: "3 条") }
            guard let s = remSummary, s.readable else { return "—" }
            return String(localized: "\(s.upcomingIncomplete) 条")
        }()
        let remBarRatio: CGFloat = {
            if DemoV5.on { return 0.6 }
            guard let s = remSummary, s.readable, s.todayTotal > 0 else { return 0 }
            return CGFloat(s.todayCompleted) / CGFloat(s.todayTotal)
        }()

        return Button(action: open) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 12) {
                    Image("MoloLogo").resizable().scaledToFit().frame(width: 44, height: 44).accessibilityHidden(true)
                        .background(LinearGradient(colors: [V5.accentSoft, V5.cardSoft], startPoint: .top, endPoint: .bottom), in: RoundedRectangle(cornerRadius: 12))
                    VStack(alignment: .leading, spacing: 3) {
                        Text(titleText).font(.system(size: 16, weight: .bold)).foregroundStyle(V5.ink)
                        HStack(spacing: 5) {
                            Circle().fill(running ? V5.green : (pendant.link == .connected && !pendant.paused ? V5.blue : V5.amber)).frame(width: 6, height: 6)
                            Text("Molo · \(status)").lineLimit(1)
                        }.font(.system(size: 12)).foregroundStyle(V5.sub)
                    }
                    Spacer(minLength: 4)
                    Image(systemName: "chevron.right").font(.footnote.weight(.semibold))
                        .foregroundStyle(V5.faint).accessibilityLabel("打开观测台")
                }
                HStack(spacing: 0) {
                    cell(recordedText, String(localized: "今日已录"), V5.ink)
                    cell(phonePendingText, String(localized: "手机待传"), phonePendingColor)
                    cell(macTranscribeText, String(localized: "Mac 待转写"), macTranscribeColor)
                }.padding(.vertical, 10).background(V5.bg.opacity(0.7), in: RoundedRectangle(cornerRadius: 14))
                HStack(spacing: 10) {
                    mini(String(localized: "吊坠"), d?.coverage.pend, V5.accent)
                    mini(String(localized: "手表"), d?.coverage.watch, V5.green)
                    mini(String(localized: "定位"), d?.coverage.phone, V5.blue)
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 2) {
                            Text("提醒").font(.system(size: 10.5, weight: .bold)).lineLimit(1).minimumScaleFactor(0.7)
                            Spacer(minLength: 0)
                            Text(remValueText).font(.system(size: 10.5).monospacedDigit()).lineLimit(1).minimumScaleFactor(0.7)
                        }.foregroundStyle(V5.sub)
                        GeometryReader { g in
                            ZStack(alignment: .leading) {
                                Capsule().fill(V5.cardSoft)
                                if remBarRatio > 0 {
                                    Capsule().fill(V5.amber.opacity(0.85)).frame(width: max(3, g.size.width * min(1, remBarRatio)))
                                }
                            }
                        }.frame(height: 3.5)
                    }
                }
                if !DemoV5.on && !live, let at = m.cachedAt, d != nil {
                    HStack {
                        Spacer()
                        Text("覆盖率更新于 \(clock(Int(at.timeIntervalSince1970 * 1000)))")
                            .font(.system(size: 10.5)).foregroundStyle(V5.faint)
                    }
                }
            }.padding(15).porcelain(24)
        }
        .buttonStyle(PressStyle())
        .onAppear { refreshReminders() }
        .onChange(of: phoneRem.revision) { _, _ in refreshReminders() }
        .onChange(of: app.daySession) { _, _ in refreshReminders() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { refreshReminders() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .EKEventStoreChanged)) { _ in
            refreshReminders()
        }
    }

    private func cell(_ v: String, _ k: String, _ c: Color) -> some View {
        VStack(spacing: 3) {
            Text(v).font(.system(size: 18, weight: .bold).monospacedDigit()).foregroundStyle(c).lineLimit(1).minimumScaleFactor(0.75)
            Text(k).font(.system(size: 10.5)).foregroundStyle(V5.faint)
        }.frame(maxWidth: .infinity)
    }

    private func mini(_ name: String, _ pct: Int?, _ c: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 2) { Text(name).font(.system(size: 10.5, weight: .bold)).lineLimit(1).minimumScaleFactor(0.7); Spacer(minLength: 0); Text(pct.map { "\($0)%" } ?? "—").font(.system(size: 10.5).monospacedDigit()).lineLimit(1).minimumScaleFactor(0.7) }.foregroundStyle(V5.sub)
            GeometryReader { g in ZStack(alignment: .leading) { Capsule().fill(V5.cardSoft); Capsule().fill(c).frame(width: g.size.width * CGFloat(pct ?? 0) / 100) } }.frame(height: 3.5)
        }
    }
}

struct ObservabilitySheet: View {
    @ObservedObject var m: ObsModel
    @EnvironmentObject var link: ServerLink
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let live = DemoV5.on || (link.active != nil && m.liveLoaded)
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if let d = m.sameDayData {
                        lanes(d)
                        funnel(d)
                        server(d, live: live)
                    } else {
                        Text(m.error.map { String(localized: "暂未连上家里电脑：\($0)") } ?? String(localized: "暂未连上家里电脑，连接后可查看今日详细覆盖与转写统计。"))
                            .foregroundStyle(V5.sub).padding(.top, 40).frame(maxWidth: .infinity)
                    }
                }.padding(16)
            }
            .background(V5Background())
            .navigationTitle("◎ 全量观测台").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .topBarLeading) { Button("完成") { dismiss() } } }
            .refreshable { await m.load() }
            .task { await m.load() }
        }
    }

    // MARK: 四轨泳道
    private func lanes(_ d: Observability) -> some View {
        let a = d.from, b = max(d.to, d.from + 1)
        let total = d.gaps.reduce(0) { $0 + $1.min }
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("醒着以来的多源覆盖").font(.system(size: 15, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                if !d.gaps.isEmpty { V5Chip(text: String(localized: "\(d.gaps.count) 处空窗 \(total)m"), color: V5.amber, bg: V5.amberSoft) }
            }
            lane(String(localized: "吊坠"), d.coverage.pend, d.lanes.pend, a, b, V5.accent)
            lane(String(localized: "手表"), d.coverage.watch, d.lanes.watch, a, b, V5.green)
            lane(String(localized: "定位"), d.coverage.phone, d.lanes.phone, a, b, V5.blue)
            lane(String(localized: "日历"), nil, d.cal.map { [$0.a, $0.b] }, a, b, V5.amber, label: String(localized: "\(d.coverage.cal) 场"))
            HStack { Text(clock(a)); Spacer(); Text(clock(b)) }.font(.system(size: 10).monospacedDigit()).foregroundStyle(V5.faint).padding(.leading, L10n.zh ? 44 : 64)
            ForEach(d.gaps) { g in
                Text(String(localized: "\(clock(g.a))–\(g.open == true ? String(localized: "现在") : clock(g.b)) 吊坠\(L10n.zh && g.why.hasPrefix("吊坠") ? String(g.why.dropFirst(2)) : g.why)，今日页这段如实留白。"))
                    .font(.system(size: 12)).foregroundStyle(V5.sub).fixedSize(horizontal: false, vertical: true)
            }
        }.padding(15).porcelain(22)
    }

    private func lane(_ name: String, _ pct: Int?, _ runs: [[Int]], _ a: Int, _ b: Int, _ c: Color, label: String? = nil) -> some View {
        HStack(spacing: 8) {
            Text(name).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(V5.sub).lineLimit(1).minimumScaleFactor(0.8).frame(width: L10n.zh ? 36 : 56, alignment: .leading)
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 3).fill(V5.cardSoft)
                    ForEach(Array(runs.enumerated()), id: \.offset) { _, r in
                        let x0 = CGFloat(max(0, r[0] - a)) / CGFloat(b - a), x1 = CGFloat(min(b, r[1]) - a) / CGFloat(b - a)
                        if x1 > x0 { RoundedRectangle(cornerRadius: 3).fill(c).frame(width: max(2, (x1 - x0) * g.size.width)).offset(x: x0 * g.size.width) }
                    }
                }
            }.frame(height: 10)
            Text(label ?? pct.map { "\($0)%" } ?? "—").font(.system(size: 11, weight: .bold).monospacedDigit()).foregroundStyle(V5.ink).lineLimit(1).minimumScaleFactor(0.7).frame(width: L10n.zh ? 40 : 52, alignment: .trailing)
        }
    }

    // MARK: 今日采集与转写漏斗
    private func funnel(_ d: Observability) -> some View {
        let f = d.funnel
        let rec = max(1, f.recorded_ms)
        let h = { (ms: Int) in String(format: "%.1f h", Double(ms) / 3_600_000) }
        let rows: [(String, String, Double, Color)] = [
            (String(localized: "原始录音"), h(f.recorded_ms), 1, V5.faint),
            (String(localized: "有效人声"), h(f.speech_ms), Double(f.speech_ms) / Double(rec), V5.blue),
            (String(localized: "叙事切分"), String(localized: "\(f.scenes) 段"), 0.2, V5.accent),
        ]
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("今日采集与转写漏斗").font(.system(size: 15, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                Text(f.noise_pct.map { String(localized: "降噪率 \($0)%") } ?? "").font(.system(size: 11.5)).foregroundStyle(V5.sub)
            }
            ForEach(rows, id: \.0) { r in
                HStack(spacing: 8) {
                    Text(r.0).font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.sub).frame(width: 60, alignment: .leading)
                    GeometryReader { g in ZStack(alignment: .leading) { Capsule().fill(V5.cardSoft); Capsule().fill(r.3).frame(width: max(4, g.size.width * CGFloat(min(1, r.2)))) } }.frame(height: 8)
                    Text(r.1).font(.system(size: 11.5, weight: .bold).monospacedDigit()).foregroundStyle(V5.ink).frame(width: 104, alignment: .trailing).lineLimit(1).minimumScaleFactor(0.8)
                }
            }
            Text("降噪率 = 录到的声音里非清晰人声的部分（安静、杂音、环境音等），不计入有效对话。").font(.system(size: 11)).foregroundStyle(V5.faint).fixedSize(horizontal: false, vertical: true)
        }.padding(15).porcelain(22)
    }

    private func server(_ d: Observability, live: Bool) -> some View {
        let s = d.server
        let engineName = s.engine == "fast" ? String(localized: "SenseVoice（快）") : String(localized: "Qwen3-ASR（更准）")
        let retainText = s.retain_days.map { String(localized: "\($0) 天") } ?? String(localized: "一直")
        let backlogNote: String = {
            guard live, let pt = d.pending_transcribe_ms else { return "" }
            return pt > 0 ? String(localized: " · 队列待转写 \(dur(pt))") : String(localized: " · 转写队列已清空")
        }()
        let chipText = live
            ? String(localized: "运行正常")
            : m.cachedAt.map { String(localized: "离线缓存 · \(clock(Int($0.timeIntervalSince1970 * 1000)))") } ?? String(localized: "离线缓存")
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("家里电脑与隐私存储").font(.system(size: 15, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                V5Chip(text: chipText, color: live ? V5.green : V5.amber, bg: live ? V5.greenSoft : V5.amberSoft)
            }
            Text(String(localized: "家里的电脑 · 服务 \(s.version) · 转写 \(engineName) · 原始声音留 \(retainText)\(backlogNote)。"))
                .font(.system(size: 12.5)).foregroundStyle(V5.sub).fixedSize(horizontal: false, vertical: true)
        }.padding(15).porcelain(22)
    }
}
