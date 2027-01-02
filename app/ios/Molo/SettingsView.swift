import AVFoundation
import EventKit
import SwiftUI
import UserNotifications

/// 第四栏：设置 v5（用户 12-08 定稿，原型 design/v5-settings）：顶部「系统观测与运行态」主卡（点开全量观测台），
/// 下面三组瓷白卡片：专注与 AI / 采集与识别 / 硬件、传输与外观。0.16 的功能一样不少（14 项数据来源、推送、声纹、引擎、测速、流量、留存、外观、演示）；
/// 旧的「AI 总结」（5 张卡片、次日清空）换成「AI 与专注规则」。
struct SettingsView: View {
    @EnvironmentObject var app: AppModel
    @EnvironmentObject var link: ServerLink
    @EnvironmentObject var context: ContextCollector
    @EnvironmentObject var pendant: Pendant
    @ObservedObject private var remPrefs = MoloReminderPrefsStore.shared
    @AppStorage("finish") private var finish = "white"
    @AppStorage("pendantMode") private var pendantMode = "lanyard"
    @AppStorage("pendantName") private var pendantName = ""
    @AppStorage("appAppearance") private var appAppearance = "system"
    @State private var showTitleEditor = false

    private var pendantDisplayName: String {
        let s = pendantName.trimmingCharacters(in: .whitespacesAndNewlines)
        return s.isEmpty ? "Molo" : s
    }
    @AppStorage("push_dev") private var pushDev = true
    @AppStorage("push_quiet") private var pushQuiet = true
    @StateObject private var obs = ObsModel()
    @State private var showObs = Config.argText("-open") == "obs"
    /// 截图、调试用：启动参数 -open src | push | display | voice | asr | home | keep | about | hw | lang | obs 直接进那一页。
    @State private var path: [String] = {
        let a = ProcessInfo.processInfo.arguments
        guard let i = a.firstIndex(of: "-open"), i + 1 < a.count, a[i + 1] != "obs" else { return [] }
        return [["svc": "home", "eng": "asr"][a[i + 1]] ?? a[i + 1]]
    }()
    static let finishes: [(String, String, Color)] = [("white", String(localized: "陶瓷白"), Color(red: 0.95, green: 0.945, blue: 0.925)), ("titanium", String(localized: "原色钛"), Color(red: 0.72, green: 0.69, blue: 0.65)),
                                                     ("silver", String(localized: "银色铝"), Color(red: 0.84, green: 0.86, blue: 0.89)), ("black", String(localized: "深空黑"), Color(red: 0.17, green: 0.18, blue: 0.22)),
                                                     ("midnight", String(localized: "午夜蓝"), Color(red: 0.15, green: 0.21, blue: 0.33)), ("ceramicblack", String(localized: "陶瓷黑"), Color(red: 0.27, green: 0.26, blue: 0.26))]

    private var voiceText: String {
        switch link.voiceEnrolled { case true?: return String(localized: "已认识"); case false?: return String(localized: "还没教"); default: return "" }
    }
    private var sourcesOn: Int {
        SourcesView.visibleItems(nativeHealth: context.nativeHealthSupported)
            .filter { $0.key == "audio" || !ContextCollector.off($0.key) }.count
    }
    private var appearanceLabel: String {
        appAppearance == "dark" ? String(localized: "深色") : appAppearance == "light" ? String(localized: "浅色") : String(localized: "跟随系统")
    }
    private var pushSummaryLabel: String {
        if !pushDev { return String(localized: "已关闭") }
        return pushQuiet ? String(localized: "设备异常与静音") : String(localized: "已开启")
    }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    ObservabilityCard(m: obs) { showObs = true }
                        .listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
                }
                Section("专注与显示") {
                    NavigationLink(value: "reminders") { SettingRow(icon: "checklist.checked", color: .orange, title: "提醒事项时间", value: remPrefs.summaryLabel) }
                    NavigationLink(value: "push") { SettingRow(icon: "bell.fill", color: .red, title: "通知", value: pushSummaryLabel) }
                    NavigationLink(value: "display") { SettingRow(icon: "circle.lefthalf.filled", color: .indigo, title: "显示与外观", value: appearanceLabel) }
                }.listRowBackground(V5.card)
                Section("采集与识别") {
                    NavigationLink(value: "healthSync") { SettingRow(icon: "heart.fill", color: .red, title: "健康数据", value: "同步方式与状态") }
                    NavigationLink(value: "src") { SettingRow(icon: "square.stack.3d.up.fill", color: V5.blue, title: "数据来源", value: String(localized: "\(sourcesOn) 项在记")) }
                    NavigationLink(value: "voice") { SettingRow(icon: "person.wave.2", color: V5.green, title: "我的声音", value: voiceText) }
                    NavigationLink(value: "personas") { SettingRow(icon: "person.2.wave.2.fill", color: V5.accent, title: "人物画像与声纹", value: "伴侣 · 领导 · 同事") }
                    NavigationLink(value: "asr") { SettingRow(icon: "waveform", color: .purple, title: "转录引擎", value: link.engine == "fast" ? String(localized: "SenseVoice · 快") : String(localized: "Qwen3 · 更准")) }
                }.listRowBackground(V5.card)
                Section {
                    NavigationLink(value: "hw") { SettingRow(icon: "dot.radiowaves.left.and.right", color: V5.accent, title: "硬件", value: String(localized: "Molo 吊坠")) }
                    Button {
                        showTitleEditor = true
                    } label: {
                        SettingRow(icon: "tag.fill", color: V5.accent, title: "吊坠名称与字体", value: pendantDisplayName)
                    }
                    .buttonStyle(.plain)
                    NavigationLink(value: "home") { SettingRow(icon: "house.fill", color: .gray, title: "家里的电脑", value: link.summary.0, dot: [Color.green, .orange, .red][link.summary.1]) }
                    Toggle(isOn: $link.cellularOK) { SettingRow(icon: "antenna.radiowaves.left.and.right", color: .green, title: "用流量上传") }
                    NavigationLink(value: "keep") { SettingRow(icon: "archivebox.fill", color: .brown, title: "原始声音留多久", value: link.retainDays.map { String(localized: "\($0) 天") } ?? String(localized: "一直留着")) }
                    VStack(alignment: .leading, spacing: 10) {
                        SettingRow(icon: "cube.transparent", color: V5.accent, title: "吊坠佩戴形态", value: pendantMode == "magnetic" ? "磁吸" : pendantMode == "clip" ? "领夹" : "挂绳")
                        Picker("佩戴形态", selection: $pendantMode) {
                            Text("挂绳").tag("lanyard")
                            Text("磁吸").tag("magnetic")
                            Text("领夹").tag("clip")
                        }
                        .pickerStyle(.segmented)
                    }.padding(.vertical, 4)
                    VStack(alignment: .leading, spacing: 10) {
                        SettingRow(icon: "paintbrush.fill", color: .cyan, title: "3D 吊坠外观", value: Self.finishes.first { $0.0 == finish }?.1 ?? "")
                        HStack(spacing: 0) {
                            ForEach(Self.finishes, id: \.0) { f in
                                Button { finish = f.0; UIImpactFeedbackGenerator(style: .light).impactOccurred() } label: {
                                    Circle().fill(f.2).frame(width: 30, height: 30)
                                        .overlay(Circle().strokeBorder(Color.black.opacity(0.12), lineWidth: 0.5))
                                        .padding(3).overlay(Circle().strokeBorder(finish == f.0 ? V5.accent : .clear, lineWidth: 2))
                                }.buttonStyle(.plain).frame(maxWidth: .infinity)
                            }
                        }
                    }.padding(.vertical, 4)
                    NavigationLink(value: "lang") { SettingRow(icon: "globe", color: V5.blue, title: "语言", value: AppLanguage.name(AppLanguage.choice)) }
                    NavigationLink(value: "about") { SettingRow(icon: "info", color: .gray, title: "关于与演示", value: AboutView.version) }
                } header: { Text("硬件、传输与外观") } footer: { VStack(spacing: 8) { PendingFooter(); Text("所有数据只传给你家里的电脑。").frame(maxWidth: .infinity) } }
                .listRowBackground(V5.card)
            }
            .scrollContentBackground(.hidden)
            .background(V5Background())
            .navigationTitle("设置")
            .sheet(isPresented: $showTitleEditor) {
                MoloTitleStyleEditorSheet()
                    .presentationDetents([.large])
            }
            .navigationDestination(for: String.self) { p in
                Group {
                    switch p {
                    case "src": SourcesView()
                    case "push": PushView()
                    case "display": DisplaySettingsView()
                    case "healthSync": HealthSyncView()
                    case "reminders": ReminderPrefsView()
                    case "voice": VoiceView()
                    case "personas": MoloPersonasView()
                    case "asr": EngineView()
                    case "home": ServiceView()
                    case "keep": KeepView()
                    case "hw": HardwareView()
                    case "lang": LanguageView()
                    default: AboutView()
                    }
                }.scrollContentBackground(.hidden).background(V5Background())
            }
            .sheet(isPresented: $showObs) { ObservabilitySheet(m: obs).presentationDetents([.large]) }
            .task {
                await link.refreshConfig()
                await remPrefs.refresh()
            }
            .onChange(of: app.daySession) { _, _ in
                obs.resetForSession()
                Task { await obs.load() }
            }
            .task { while !Task.isCancelled { if app.tab == 3 { await obs.load() }; try? await Task.sleep(nanoseconds: 60_000_000_000) } }
        }
    }
}

// MARK: 显示与外观（合并原「界面外观」与原「AI 与专注规则」中的两个有效显示偏好）

struct DisplaySettingsView: View {
    @AppStorage("appAppearance") private var appAppearance = "system"
    @AppStorage("todayFocusOnly") private var focusOnly = true
    @AppStorage("xrayMode") private var xray = false
    @AppStorage("pendantName") private var pendantName = ""
    @AppStorage("titleFontStyle") private var titleFontStyle = MoloTitleFont.serif.rawValue
    @AppStorage("titleFontSize") private var titleFontSize = MoloTitleSize.medium.rawValue
    @State private var showTitleEditor = false

    private var titleSummary: String {
        let name = pendantName.trimmingCharacters(in: .whitespacesAndNewlines)
        let shown = name.isEmpty ? "Molo" : name
        let font = MoloTitleFont.resolve(titleFontStyle).shortName
        let sz = MoloTitleSize.resolve(titleFontSize).label
        return "\(shown) · \(font) · \(sz)"
    }

    var body: some View {
        List {
            Section {
                Picker("界面外观", selection: $appAppearance) {
                    Text("跟随系统").tag("system")
                    Text("浅色").tag("light")
                    Text("深色").tag("dark")
                }
                .pickerStyle(.segmented)
                .padding(.vertical, 4)
            } header: { Text("界面外观") }

            Section {
                Button {
                    showTitleEditor = true
                } label: {
                    HStack {
                        Label("左上角名称与字体", systemImage: "textformat")
                            .foregroundStyle(V5.ink)
                        Spacer()
                        Text(titleSummary)
                            .font(.system(size: 13))
                            .foregroundStyle(V5.sub)
                            .lineLimit(1)
                        Image(systemName: "chevron.right")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(V5.faint)
                    }
                }
                .buttonStyle(.plain)
            } header: { Text("设备页左上角标题") } footer: {
                Text("仅自定义设备页左上角名称的字体、字号与字效；App 其余文字保持系统默认。")
            }

            Section {
                Toggle("今日页默认只看重点", isOn: $focusOnly)
                Toggle("默认开启 X-Ray 透视", isOn: $xray)
            } header: { Text("今日页默认显示") } footer: {
                Text("只看重点：路上和短暂片段自动折叠。X-Ray 透视：卡片显示采集覆盖、外设音频与充电信息；你仍可在「今日」右上角随时临时切换。")
            }
        }
        .navigationTitle("显示与外观").navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $showTitleEditor) {
            MoloTitleStyleEditorSheet()
                .presentationDetents([.large])
        }
    }
}

// MARK: 数据来源（v1.4.1 精简：移除 Wi-Fi 名字；自签无原生 HealthKit 时隐藏 Watch 8 项并引导至「健康数据」）

struct SourcesView: View {
    struct Item { let group: String, key: String, icon: String, color: Color, title: String, sub: String }
    static let items: [Item] = [
        Item(group: "Molo 吊坠", key: "audio", icon: "mic.fill", color: .tint, title: String(localized: "声音"), sub: String(localized: "一直在录，转成文字、认出是谁说的")),
        Item(group: "手机", key: "loc", icon: "location.fill", color: .green, title: String(localized: "位置和路线"), sub: String(localized: "走过的路、在哪停留；停下时省电")),
        Item(group: "手机", key: "motion", icon: "figure.walk", color: .green, title: String(localized: "移动方式"), sub: String(localized: "静止、走路、驾乘、骑车")),
        Item(group: "手机", key: "conn", icon: "headphones", color: .green, title: String(localized: "音频输出与充电状态"), sub: String(localized: "蓝牙耳机、车载蓝牙与充电状态（开 X-Ray 时展示）")),
        Item(group: "手机", key: "cal", icon: "calendar", color: .green, title: String(localized: "日历"), sub: String(localized: "只读同步给复盘作会议/日程参考（私密时段自动过滤）")),
        Item(group: "Apple Watch", key: "hr", icon: "heart.fill", color: .red, title: String(localized: "心率"), sub: String(localized: "压力和身体状态")),
        Item(group: "Apple Watch", key: "hrv", icon: "waveform.path.ecg", color: .red, title: String(localized: "心率变异性"), sub: String(localized: "压力和恢复")),
        Item(group: "Apple Watch", key: "sleep", icon: "bed.double.fill", color: .indigo, title: String(localized: "睡眠"), sub: String(localized: "入睡、起床、各阶段（要戴着睡）")),
        Item(group: "Apple Watch", key: "work", icon: "figure.run", color: .orange, title: String(localized: "锻炼"), sub: String(localized: "攀岩、跑步、打球自动成一段")),
        Item(group: "Apple Watch", key: "noise", icon: "ear.fill", color: Color(red: 0.96, green: 0.62, blue: 0.04), title: String(localized: "环境噪音"), sub: String(localized: "吵不吵，解释哪段转写不准")),
        Item(group: "Apple Watch", key: "temp", icon: "thermometer.medium", color: .pink, title: String(localized: "手腕温度"), sub: String(localized: "睡觉时测，看身体变化")),
        Item(group: "Apple Watch", key: "sun", icon: "sun.max.fill", color: .yellow, title: String(localized: "日照时间"), sub: String(localized: "在户外待了多久")),
        Item(group: "Apple Watch", key: "spo2", icon: "drop.fill", color: .cyan, title: String(localized: "血氧"), sub: String(localized: "睡觉时的血氧")),
    ]
    static func visibleItems(nativeHealth: Bool) -> [Item] {
        nativeHealth ? items : items.filter { $0.group != "Apple Watch" }
    }
    @EnvironmentObject var context: ContextCollector
    @AppStorage("trackSaver") private var trackSaver = true
    @State private var tick = 0                       // 开关存在 UserDefaults 里：改了让界面重画
    @State private var calDenied = EKEventStore.authorizationStatus(for: .event) == .denied

    private var groups: [String] {
        context.nativeHealthSupported ? ["Molo 吊坠", "手机", "Apple Watch"] : ["Molo 吊坠", "手机"]
    }

    var body: some View {
        List {
            Section {} footer: { Text("打开的会记下来，传回你家里的电脑，用来切场景、画路线、补全上下文。").font(.system(size: 14)) }
            ForEach(groups, id: \.self) { g in
                Section(Self.groupName(g)) {
                    ForEach(Self.items.filter { $0.group == g }, id: \.key) { x in
                        row(x)
                        if x.key == "loc" && !ContextCollector.off("loc") {
                            Toggle(isOn: Binding(get: { trackSaver }, set: { trackSaver = $0; context.refreshLocation() })) { TwoLine(title: "停下时省电", sub: "原地停 3 分钟后少用 GPS，重新出发的头几十米会粗一些") }.padding(.leading, 44)
                        }
                    }
                }
            }
            Section {} footer: {
                Text(context.nativeHealthSupported
                     ? "这里的 Apple Watch 开关用于原生健康直读；iCloud JSON 与快捷指令同步由「设置 → 健康数据」控制。日历连标题一起传。"
                     : "Apple Watch 的心率、睡眠与体能训练数据通过「设置 → 健康数据」（iCloud JSON / 快捷指令）同步。日历连标题一起传。")
            }
        }
        .id(tick)
        .navigationTitle("数据来源").navigationBarTitleDisplayMode(.inline)
    }

    /// 分组名：items 里的 group 是固定的中文，只在显示时翻译
    static func groupName(_ g: String) -> String {
        switch g {
        case "Molo 吊坠": return String(localized: "Molo 吊坠")
        case "手机": return String(localized: "手机")
        default: return g
        }
    }

    private func status(_ k: String) -> String? {
        switch k {
        case "audio": return String(localized: "在设备页暂停")
        case "loc": return context.locationDenied ? String(localized: "权限被关了") : context.place
        case "motion": return context.motionNow.map { displayName(moveName($0) ?? "静止") }
        case "conn": return context.connNow
        case "cal": return calDenied ? String(localized: "权限被关了，去 iPhone 设置打开") : context.calToday.map { String(localized: "今天 \($0) 件") }
        case "hr": return context.heart.map { String(localized: "\($0) 次/分") }
        default: return context.latest[k].map { String(localized: "最新 \(Self.ago($0))") }
        }
    }
    static func ago(_ d: Date) -> String {
        let m = Int(Date().timeIntervalSince(d) / 60)
        if m < 2 { return String(localized: "刚刚") }
        if m < 60 { return String(localized: "\(m) 分钟前") }
        let hm = clock(Int(d.timeIntervalSince1970 * 1000))
        if Calendar.current.isDateInToday(d) { return String(localized: "今天 \(hm)") }
        if Calendar.current.isDateInYesterday(d) { return String(localized: "昨天 \(hm)") }
        return L10n.date(d, zh: "M月d日", en: "MMMd")
    }

    @ViewBuilder private func row(_ x: Item) -> some View {
        let on = x.key == "audio" || !ContextCollector.off(x.key)
        HStack(spacing: 12) {
            Image(systemName: x.icon).font(.system(size: 14, weight: .semibold)).foregroundStyle(.white).frame(width: 30, height: 30).background(x.color, in: RoundedRectangle(cornerRadius: 7))
            VStack(alignment: .leading, spacing: 2) {
                Text(x.title)
                Text(x.sub).font(.footnote).foregroundStyle(Color.secondary)
                if on, let st = status(x.key) { Text(st).font(.system(size: 12, weight: .medium)).foregroundStyle(warn(x.key) ? Color.orange : Color.tint) }
            }
            Spacer(minLength: 6)
            if x.key == "audio" { EmptyView() }
            else { Toggle("", isOn: Binding(get: { on }, set: { set(x.key, $0) })).labelsHidden() }
        }
    }

    /// 状态那行要不要标橙色：权限被关了（以前按字里有没有「权限」判断，换成英文就不灵了）
    private func warn(_ k: String) -> Bool {
        switch k {
        case "loc": return context.locationDenied
        case "cal": return calDenied
        default: return false
        }
    }

    private func set(_ k: String, _ on: Bool) {
        UserDefaults.standard.set(!on, forKey: k + "Off")
        tick += 1
        switch k {
        case "loc": if on { context.askLocation() } else { context.refreshLocation() }
        case "motion": if on { context.pullMotion() }
        case "conn": if on { context.pullConn() } else { context.clearConn() }
        case "cal": if on { Task { await context.askCalendar(); calDenied = EKEventStore.authorizationStatus(for: .event) == .denied; tick += 1 } } else { context.clearCalendarQueue() }
        default: if on { context.askHealth() }
        }
    }
}

// MARK: 通知（v1.4.1 精简：仅留真实生效的手机本地设备/同步告警与夜间静音；复盘完成由 Mac 端 Bark 推送）

struct PushView: View {
    @AppStorage("push_dev") private var dev = true
    @AppStorage("push_quiet") private var quiet = true
    @State private var denied = false
    @State private var sent: String?

    var body: some View {
        List {
            if denied {
                Section {
                    Button { if let u = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(u) } } label: {
                        Label("iPhone 设置里关了 Molo 的通知，点这里去打开", systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    }
                }
            }
            Section {
                Toggle(isOn: $dev) { TwoLine(title: "设备异常与同步通知", sub: "吊坠断连、停流、低电量、写盘异常与录音同步完成") }
                Toggle(isOn: $quiet) { TwoLine(title: "夜间静音", sub: "23:00 – 7:30 不推（仅控制手机本地通知）") }
            } header: { Text("手机本地通知") } footer: {
                Text("自签版本通过手机本地通知提醒吊坠异常与同步状态；晚间复盘完成通知由家里 Mac 通过 Bark 推送。")
            }
            Section {
                Button("发一条试试") { Notifier.shared.test(); sent = String(localized: "发了。锁屏或回到桌面才看得到横幅。") }
            } footer: { Text(sent ?? String(localized: "测试通知不受夜间静音限制。")) }
        }
        .navigationTitle("通知").navigationBarTitleDisplayMode(.inline)
        .task { denied = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus == .denied }
    }
}

// MARK: 原始声音留多久

struct KeepView: View {
    @EnvironmentObject var link: ServerLink
    @State private var ask: Int?
    @State private var saving = false
    @State private var statusMsg: String?
    @State private var isError = false

    var body: some View {
        List {
            Section {
                ForEach([7, 30, 0], id: \.self) { v in
                    Button {
                        guard !saving else { return }
                        if v == 0 || v > (link.retainDays ?? .max) { set(v) }
                        else if v != link.retainDays { ask = v }
                    } label: {
                        HStack {
                            Text(v == 0 ? "一直留着" : "\(v) 天").foregroundStyle(Color.primary)
                            Spacer()
                            if (link.retainDays ?? 0) == v { Image(systemName: "checkmark").fontWeight(.semibold) }
                        }
                    }
                    .disabled(saving)
                }
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    if let statusMsg {
                        Text(statusMsg).foregroundStyle(isError ? Color.red : V5.green)
                    }
                    Text("原始声音保存在家里的 Mac 电脑上（手机上传完会自动清掉）。文字一直都在；保留原始声音可以以后重转写或补教声纹。")
                }
            }
        }
        .navigationTitle("原始声音留多久").navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("家里电脑上超过 \(ask ?? 0) 天的原始声音会被删掉，文字还在。删了就不能重转、重听。", isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }), titleVisibility: .visible) {
            Button("只留 \(ask ?? 0) 天", role: .destructive) { if let v = ask { set(v) } }
            Button("取消", role: .cancel) {}
        }
    }

    private func set(_ v: Int) {
        guard link.active != nil else {
            statusMsg = "当前未连上家里电脑，回家连 Wi-Fi（或开启 Tailscale）后再修改"
            isError = true
            return
        }
        let old = link.retainDays
        let next: Int? = v == 0 ? nil : v
        saving = true
        statusMsg = nil
        isError = false
        link.retainDays = next
        Task {
            defer { saving = false }
            do {
                try await Server.call("/v1/settings", method: "POST", json: ["retain_days": v == 0 ? NSNull() : v as Any])
                link.cacheRetainDays(next)
                UINotificationFeedbackGenerator().notificationOccurred(.success)
                statusMsg = next.map { "已保存到家里电脑：保留 \($0) 天" } ?? "已保存到家里电脑：一直留着"
                isError = false
            } catch {
                link.retainDays = old
                statusMsg = "保存失败：\(error.localizedDescription)"
                isError = true
            }
        }
    }
}

// MARK: 语言：跟随系统 / 简体中文 / English（重新打开 App 后生效）

struct LanguageView: View {
    @State private var choice = AppLanguage.choice
    @State private var ask = false
    var body: some View {
        List {
            Section {
                ForEach(AppLanguage.options, id: \.self) { c in
                    Button { if c != choice { AppLanguage.set(c); choice = c; ask = true } } label: {
                        HStack { Text(verbatim: AppLanguage.name(c)).foregroundStyle(Color.primary); Spacer(); if choice == c { Image(systemName: "checkmark").fontWeight(.semibold) } }
                    }
                }
            } footer: { Text("换了之后要重新打开 Molo 才生效。日期和星期跟着界面语言走；家里的电脑写的内容（转写、总结）不变。") }
        }
        .navigationTitle("语言").navigationBarTitleDisplayMode(.inline)
        .alert("重新打开 Molo 后生效", isPresented: $ask) {
            Button("现在关掉") { AppLanguage.closeToApply() }
            Button("稍后", role: .cancel) {}
        } message: { Text("现在关掉 Molo，再点开一次。关着的时候不录。") }
    }
}

// MARK: 关于

struct AboutView: View {
    @EnvironmentObject var app: AppModel
    static var version: String {
        let i = Bundle.main.infoDictionary
        let v = i?["CFBundleShortVersionString"] as? String ?? "", b = i?["CFBundleVersion"] as? String ?? ""
        return String(localized: "\(v)（\(b)）")
    }
    var body: some View {
        List {
            Section {
                LabeledContent("版本", value: Self.version)
                LabeledContent("这台手机", value: String(Config.deviceID.prefix(8)))
            }
            Section {
                Toggle("用演示数据", isOn: Binding(get: { app.demoDay }, set: { app.demoDay = $0; app.day = nil; Task { await app.refresh() } }))
            } footer: { Text("给别人看界面时用：记录页换成一天编好的数据，不读你家里的电脑。") }
        }
        .navigationTitle("关于").navigationBarTitleDisplayMode(.inline)
    }
}

struct SettingRow: View {
    let icon: String, color: Color, title: LocalizedStringKey
    var value = ""
    var dot: Color?
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon).font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
                .frame(width: 30, height: 30).background(color, in: RoundedRectangle(cornerRadius: 7))
            Text(title).lineLimit(1).layoutPriority(1)
            Spacer(minLength: 4)
            if let dot { Circle().fill(dot).frame(width: 8, height: 8) }
            Text(value).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.7)
        }
    }
}

struct TwoLine: View {
    let title: LocalizedStringKey, sub: LocalizedStringKey
    var body: some View {
        VStack(alignment: .leading, spacing: 2) { Text(title).foregroundStyle(Color.primary); Text(sub).font(.footnote).foregroundStyle(Color.secondary) }
    }
}

/// 一块状态：大图标 + 一句话 + 一行说明。
struct StatusHero: View {
    let ok: Bool?, title: String, sub: String
    var chain: [(String, Bool)] = []
    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: ok == true ? "checkmark" : ok == false ? "clock" : "person")
                .font(.system(size: 20, weight: .semibold)).foregroundStyle(ok == true ? Color.green : ok == false ? .orange : .secondary)
                .frame(width: 44, height: 44).background((ok == true ? Color.green : ok == false ? .orange : .gray).opacity(0.16), in: Circle())
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(sub).font(.subheadline).foregroundStyle(.secondary)
                if !chain.isEmpty {
                    HStack(spacing: 5) {
                        ForEach(Array(chain.enumerated()), id: \.offset) { i, c in
                            if i > 0 { Image(systemName: "arrow.right").font(.system(size: 9)).foregroundStyle(.secondary) }
                            Text(c.0).font(.system(size: 12)).lineLimit(1).minimumScaleFactor(0.6).padding(.horizontal, L10n.zh ? 7 : 5).padding(.vertical, 3)
                                .background(Color.soft, in: RoundedRectangle(cornerRadius: 6)).opacity(c.1 ? 1 : 0.4).strikethrough(!c.1)
                        }
                    }.padding(.top, 4)
                }
            }
        }.padding(.vertical, 4)
    }
}

// MARK: 转录服务

struct ServiceView: View {
    @EnvironmentObject var link: ServerLink
    @EnvironmentObject var store: ChunkStore
    @State private var adding = false
    @State private var msg: String?
    @State private var editing = EditMode.inactive

    private var blockedByCellular: Bool { link.active != nil && link.expensive && !link.cellularOK && link.active?.kind != "lan" }

    private var hero: StatusHero {
        let engine = link.engine == "fast" ? "SenseVoice" : "Qwen3-ASR"
        let pend = String(localized: "吊坠"), phone = String(localized: "手机"), net = String(localized: "网络"), home = String(localized: "家里的电脑")
        if !link.paired {
            return StatusHero(ok: false, title: String(localized: "还没配对"), sub: String(localized: "点家里的电脑给的配对链接，或者复制后在下面粘贴。在这之前声音先存在手机里。"),
                              chain: [(pend, true), (phone, true), (net, false), (home, false)])
        }
        guard let a = link.active else {
            return StatusHero(ok: false, title: String(localized: "现在连不上"), sub: (link.online ? String(localized: "表里的地址都没回应。") : String(localized: "没有网络。")) + String(localized: "声音先存在手机里，能连上时自动接着传。"),
                              chain: [(pend, true), (phone, true), (net, false), (home, false)])
        }
        let via = a.kind == "lan" ? "Wi-Fi" : String(localized: "公网")
        if blockedByCellular {
            return StatusHero(ok: false, title: String(localized: "能连上，但没开流量上传"), sub: String(localized: "声音先存在手机里，连上 Wi-Fi 再传。想现在传，回上一页打开「用流量上传」。"),
                              chain: [(pend, true), (phone, true), (via, false), (home, false)])
        }
        var ms = ""
        if case .ok(let v) = link.probes[a.id] { ms = " · " + String(localized: "\(v) 毫秒") }
        let host = URL(string: a.url)?.host ?? a.url
        return StatusHero(ok: true, title: a.kind == "lan" ? String(localized: "正在用：家里 Wi-Fi 直连") : String(localized: "正在用：公网"),
                          sub: String(localized: "\(host)\(ms) · 引擎 \(engine)"), chain: [(pend, true), (phone, true), (via, true), (home, true)])
    }

    var body: some View {
        List {
            Section { hero }
            Section("怎么连") {
                choice("auto", "自动", "在家走 Wi-Fi，出门走公网，不用手动切")
                choice("lan", "只在家里 Wi-Fi 传", "出门先存手机，回家再传")
                choice("wan", "只走公网", nil)
            }
            Section {
                ForEach(link.endpoints) { e in row(e) }
                    .onDelete { link.endpoints.remove(atOffsets: $0) }
                    .onMove { link.endpoints.move(fromOffsets: $0, toOffset: $1) }
                Button("添加地址…") { adding = true }
            } header: { Text("地址（从上往下试，哪个先通用哪个）") } footer: { Text("换网络时自动重新试一遍。左滑删除；点右上角「编辑」拖动改顺序。") }
            Section {
                LabeledContent("钥匙", value: link.paired ? String(localized: "已保存在钥匙串") : String(localized: "还没有"))
                Button("粘贴配对链接") {
                    guard let s = UIPasteboard.general.string, (s.contains("molo://pair") || s.contains("yuyin://pair")) else { msg = String(localized: "剪贴板里没有配对链接。"); return }
                    msg = String(localized: "在配对…")
                    Task { let r = await link.pair(link: s); msg = String(localized: "\(r)。") }
                }
            } footer: { Text(msg ?? String(localized: "配对链接由家里的电脑给出，一次有效。每台手机有自己的钥匙，丢了可以单独作废。")) }
            Section {
                Toggle(isOn: $link.follow) { TwoLine(title: "跟着家里的电脑更新", sub: "电脑换了地址，手机下次连上时自动改这张表") }
            }
            Section {
                Button(link.testing ? "在试…" : "全部测试一遍") { Task { await link.probeAll(); store.kick() } }.disabled(link.testing)
            }
        }
        .navigationTitle("转录服务").navigationBarTitleDisplayMode(.inline)
        .toolbar { Button(editing.isEditing ? "完成" : "编辑") { withAnimation { editing = editing.isEditing ? .inactive : .active } } }
        .environment(\.editMode, $editing)
        .sheet(isPresented: $adding) { AddEndpointSheet() }
    }

    private func choice(_ v: String, _ title: LocalizedStringKey, _ sub: LocalizedStringKey?) -> some View {
        Button { link.policy = v } label: {
            HStack {
                if let sub { TwoLine(title: title, sub: sub) } else { Text(title).foregroundStyle(Color.primary) }
                Spacer()
                if link.policy == v { Image(systemName: "checkmark").fontWeight(.semibold) }
            }
        }
    }

    private func row(_ e: Endpoint) -> some View {
        let p = link.probes[e.id] ?? .unknown
        let (text, color): (String, Color?) = {
            if !link.allowed(e) { return (String(localized: "没在用"), nil) }
            switch p {
            case .trying: return (String(localized: "在试…"), .gray)
            case .ok(let ms): return (String(localized: "\(ms) 毫秒"), .green)
            case .down: return (e.kind == "lan" ? String(localized: "不在这个网络") : String(localized: "连不上"), .red)
            case .unknown: return ("", nil)
            }
        }()
        return HStack {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(e.name)
                    if link.active?.id == e.id { Text("正在用").font(.system(size: 11)).foregroundStyle(.green).padding(.horizontal, 6).padding(.vertical, 1).background(Color.green.opacity(0.15), in: RoundedRectangle(cornerRadius: 5)) }
                    if e.custom == true { Text("手动加的").font(.system(size: 11)).foregroundStyle(.secondary) }
                }
                Text(e.url).font(.system(size: 12, design: .monospaced)).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
            Spacer()
            if let color { Circle().fill(color).frame(width: 8, height: 8) }
            Text(text).font(.subheadline).foregroundStyle(.secondary)
        }
    }
}

struct AddEndpointSheet: View {
    @EnvironmentObject var link: ServerLink
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var url = ""
    @State private var key = ""
    @State private var saveError: String?
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("名字，比如 公司的电脑", text: $name)
                    TextField("https://… 或 http://192.168.…", text: $url).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                    SecureField("钥匙（留空 = 用现在的）", text: $key)
                } footer: { Text("一般不用手填：点配对链接，地址和钥匙会一次填好。") }
                if let saveError {
                    Section { Text(saveError).foregroundStyle(.red).font(.footnote) }
                }
                Section {
                    Button("保存并测试") {
                        let trimmedKey = key.trimmingCharacters(in: .whitespaces)
                        if !trimmedKey.isEmpty, !link.setToken(trimmedKey) {
                            saveError = String(localized: "保存钥匙失败，请解锁手机后重试")
                            return
                        }
                        saveError = nil
                        link.add(name: name.trimmingCharacters(in: .whitespaces), url: url)
                        dismiss()
                    }.disabled(URL(string: url.trimmingCharacters(in: .whitespaces))?.host == nil)
                }
            }
            .navigationTitle("添加地址").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } } }
        }
    }
}

// MARK: 转录引擎

struct EngineView: View {
    @EnvironmentObject var link: ServerLink
    @State private var note: String?
    @State private var redo: String?
    @State private var redoing = false

    var body: some View {
        List {
            Section {
                pick("accurate", "更准", "Qwen3-ASR：中英混说更准，带标点。10 秒的话约 1 秒转完")
                pick("fast", "快", "SenseVoice：几乎立刻出字，错字多一些，没有标点")
            } footer: { Text(note ?? String(localized: "引擎跑在家里的电脑上，这里只是告诉它用哪一个。只管之后新录的。")) }
            Section {
                Button("用现在的引擎重新转一遍") { retranscribe() }.disabled(redoing)
            } header: { Text("以前的记录") } footer: { Text(redo ?? String(localized: "原始声音还留着的日子都能重转。")) }
        }
        .navigationTitle("转录引擎").navigationBarTitleDisplayMode(.inline)
        .task { await link.refreshConfig() }
    }

    private func pick(_ v: String, _ title: LocalizedStringKey, _ sub: LocalizedStringKey) -> some View {
        Button {
            let old = link.engine
            link.engine = v
            Task {
                do { try await Server.call("/v1/settings", method: "POST", json: ["engine": v]); note = nil }
                catch { link.engine = old; note = String(localized: "没改成：\(error.localizedDescription)。") }
            }
        } label: {
            HStack { TwoLine(title: title, sub: sub); Spacer(); if link.engine == v { Image(systemName: "checkmark").fontWeight(.semibold) } }
        }
    }

    private func retranscribe() {
        redoing = true
        Task {
            defer { redoing = false }
            do {
                try await Server.call("/v1/retranscribe?all=1", method: "POST")
                redo = String(localized: "已交给家里的电脑，在转…")
                for _ in 0..<200 {
                    try await Task.sleep(nanoseconds: 3_000_000_000)
                    guard let r = try await Server.call("/v1/status")["rebuild"] as? [String: Any] else { continue }
                    if r["running"] as? Bool == true { let done = r["done"] as? Int ?? 0, total = r["total"] as? Int ?? 0
                        redo = String(localized: "在转：第 \(done) / \(total) 段…") }
                    else { let n = r["sentences"] as? Int ?? 0; redo = String(localized: "转完了，共 \(n) 句。时间轴下拉刷新就是新的文字。"); break }
                }
            } catch { redo = String(localized: "没转成：\(error.localizedDescription)。") }
        }
    }
}

// MARK: 我的声音

struct VoiceView: View {
    enum Sheet: String, Identifiable { case teach, test, pick; var id: String { rawValue } }
    @EnvironmentObject var link: ServerLink
    @AppStorage("onlyMe") private var onlyMe = false
    @State private var enrolled: Bool?
    @State private var samples = 0
    @State private var seconds = 0.0
    @State private var today: [String: Int] = [:]
    @State private var err: String?
    @State private var sheet: Sheet? = {                      // 截图、调试用：-sheet pick | teach | test
        let a = ProcessInfo.processInfo.arguments
        guard let i = a.firstIndex(of: "-sheet"), i + 1 < a.count else { return nil }
        return Sheet(rawValue: a[i + 1])
    }()
    @State private var askForget = false

    var body: some View {
        List {
            Section {
                if enrolled == true {
                    let all = today.values.reduce(0, +)
                    let mine = today["me"] ?? 0, secs = Int(seconds)
                    StatusHero(ok: true, title: String(localized: "认得你了"), sub: String(localized: "教过 \(samples) 次，共 \(secs) 秒。") + (all > 0 ? String(localized: "今天 \(all) 句里，\(mine) 句是你说的。") : ""))
                } else if enrolled == false {
                    StatusHero(ok: nil, title: String(localized: "还不认识你的声音"), sub: String(localized: "教一次，时间轴里就能分出哪句是你说的、哪句是别人说的。"))
                } else {
                    StatusHero(ok: false, title: err == nil ? String(localized: "在问家里的电脑…") : String(localized: "现在问不到"), sub: err ?? "")
                }
            }
            Section {
                Button { sheet = .teach } label: { HStack { TwoLine(title: "现在教", sub: "戴着吊坠念一段话，约 20 秒"); Spacer(); Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary) } }
                Button { sheet = .pick } label: { HStack { TwoLine(title: "从最近的话里挑", sub: "听一听，勾出是你说的那几句"); Spacer(); Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary) } }
            } header: { Text(enrolled == true ? "再教几句（更准）" : "教它认识你") } footer: { Text("用吊坠的麦克风教，认得最准。多教几次、在不同地方教，会更稳。") }
            if enrolled == true {
                Section {
                    Button("试一下：说一句话，看认不认得") { sheet = .test }
                    Toggle("时间轴只看我说的", isOn: $onlyMe)
                } footer: { Text("一句话里换了人说，会自动拆成两句。") }
                Section { Button("忘掉我的声音", role: .destructive) { askForget = true } }
            }
            Section {} footer: { Text("只保存你自己的声音特征，存在家里的电脑上。别人的声音特征不保存，所以它只分「我」和「别人」，不会去认别人是谁。") }
        }
        .navigationTitle("我的声音").navigationBarTitleDisplayMode(.inline)
        .task(id: link.active?.id) { await load() }               // 换了地址（或刚连上）就重新问一次
        .refreshable { await load() }
        .sheet(item: $sheet, onDismiss: { Task { await load() } }) { s in
            if s == .pick { PickSheet() } else { ListenSheet(test: s == .test) }
        }
        .confirmationDialog("忘掉之后，所有句子上的「我 / 别人」都会清掉。", isPresented: $askForget, titleVisibility: .visible) {
            Button("忘掉我的声音", role: .destructive) { Task { _ = try? await Server.call("/v1/voice", method: "DELETE"); await load() } }
            Button("取消", role: .cancel) {}
        }
    }

    private func load() async {
        for _ in 0..<12 where apiBase.value == nil { try? await Task.sleep(nanoseconds: 250_000_000) }      // 刚打开时地址还在试：等一下
        do {
            let o = try await Server.call("/v1/voice")
            enrolled = o["enrolled"] as? Bool ?? false
            samples = o["samples"] as? Int ?? 0
            seconds = o["seconds"] as? Double ?? 0
            today = o["today"] as? [String: Int] ?? [:]
            link.voiceEnrolled = enrolled
            err = nil
        } catch { enrolled = nil; err = error.localizedDescription }
    }
}

/// 现在教（20 秒）/ 试一下（5 秒）：记下开始和结束的时刻，让吊坠的声音先传回家，再告诉家里「这一段是我」。
struct ListenSheet: View {
    let test: Bool
    @EnvironmentObject var store: ChunkStore
    @EnvironmentObject var pendant: Pendant
    @Environment(\.dismiss) private var dismiss
    @State private var n = 0
    @State private var stage = 0                 // 0 还没开始 · 1 在听 · 2 在传、在认 · 3 完了
    @State private var result = ""
    @State private var good = false
    @State private var job: Task<Void, Never>?

    private var total: Int { test ? 5 : 20 }
    private var blocker: String? {
        if pendant.link != .connected { return String(localized: "吊坠没连上，连上再来。") }
        if pendant.paused { return String(localized: "吊坠暂停着，先回第一栏继续聆听。") }
        if uploadBase.value == nil { let r = holdReason.value ?? String(localized: "现在连不上家里"); return String(localized: "\(r)。") }
        return nil
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 18) {
                    if !test {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("戴好吊坠，用平时说话的声音念").font(.footnote).foregroundStyle(.secondary)
                            Text("今天天气不错，我打算下午出门走一走。路上先去买杯咖啡，再顺便看看有没有新到的书。晚上回来把这周的事情理一理，早点休息。念完可以接着随便说几句，说到圈走完为止。")
                                .font(.system(size: 18)).lineSpacing(6).padding(16).frame(maxWidth: .infinity, alignment: .leading)
                                .background(Color.card, in: RoundedRectangle(cornerRadius: 14))
                        }
                    } else {
                        Text("戴着吊坠随便说一句话，说满 5 秒。").font(.subheadline).foregroundStyle(.secondary).padding(.top, 8)
                    }
                    ZStack {
                        Circle().stroke(Color.soft, lineWidth: 9)
                        Circle().trim(from: 0, to: CGFloat(n) / CGFloat(total)).stroke(Color.tint, style: StrokeStyle(lineWidth: 9, lineCap: .round))
                            .rotationEffect(.degrees(-90)).animation(.linear(duration: 0.3), value: n)
                        VStack(spacing: 0) { Text(verbatim: "\(n)").font(.system(size: 30, weight: .bold)); Text("/ \(total) 秒").font(.caption).foregroundStyle(.secondary) }
                    }.frame(width: 132, height: 132).padding(.top, 4)
                    Group {
                        switch stage {
                        case 0: Text(blocker ?? String(localized: "点「开始」后就说。")).foregroundStyle(blocker == nil ? Color.secondary : Color.orange)
                        case 1: Text("正在听吊坠…").foregroundStyle(.secondary)
                        case 2: HStack(spacing: 8) { ProgressView(); Text("正在把这段声音传回家…").foregroundStyle(.secondary) }
                        default: Label(result, systemImage: good ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundStyle(good ? Color.green : .orange)
                        }
                    }.font(.subheadline).multilineTextAlignment(.center)
                    if stage == 0 || stage == 3 {
                        Button(stage == 0 ? "开始" : "再来一次") { job = Task { await run() } }
                            .buttonStyle(.borderedProminent).controlSize(.large).disabled(blocker != nil)
                    }
                }.padding(16)
            }
            .background(Color(uiColor: .systemGroupedBackground))
            .navigationTitle(test ? "试一下" : "教它认识你").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(stage == 3 && good ? "完成" : "取消") { dismiss() } } }
            .onDisappear { job?.cancel() }
        }
    }

    private func finish(_ text: String, _ ok: Bool) { result = text; good = ok; stage = 3 }

    private func run() async {
        n = 0
        guard let t0 = await store.position() else { finish(String(localized: "吊坠现在没在传声音。"), false); return }
        stage = 1
        for i in 1...total {
            try? await Task.sleep(nanoseconds: 1_000_000_000)
            if Task.isCancelled { return }
            n = i
        }
        guard let t1 = await store.position(), t1 - t0 > (total - 2) * 1000 else { finish(String(localized: "中间吊坠断过，声音不全，再来一次。"), false); return }
        stage = 2
        store.flushNow()
        try? await Task.sleep(nanoseconds: 1_500_000_000)
        var waited = 0.0
        while (store.pendingMs > 0 || store.uploading) && waited < 45 && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 500_000_000)
            waited += 0.5
        }
        if Task.isCancelled { return }
        if store.pendingMs > 0 { let why = store.lastError ?? String(localized: "网络慢"); finish(String(localized: "这段声音还没传回家（\(why)），等传完再来。"), false); return }
        let body: [String: Any] = ["start_ms": t0, "end_ms": t1, "device": Config.deviceID]
        do {
            if test {
                let o = try await Server.call("/v1/voice/test", method: "POST", json: body, timeout: 25)
                let score = (o["score"] as? Double).map { v in let x = String(format: "%.2f", v); return String(localized: "（像 \(x)，过线是 0.38）") } ?? ""
                if o["me"] as? Bool == true { finish(String(localized: "是你\(score)"), true) } else { finish(String(localized: "没认出是你\(score)。多教几句会更准。"), false) }
            } else {
                let o = try await Server.call("/v1/voice/enroll", method: "POST", json: body, timeout: 40)
                let added = Int(o["added_s"] as? Double ?? 0), times = o["samples"] as? Int ?? 1
                finish(String(localized: "记住了：这次听到 \(added) 秒人声，一共教了 \(times) 次。以前的句子正在重新认一遍。"), true)
            }
        } catch { finish("\(error.localizedDescription)", false) }
    }
}

/// 从最近两天的话里勾出「这几句是我说的」。
struct PickSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var lines: [Line] = []
    @State private var picked = Set<Int>()
    @State private var msg: String?
    @State private var busy = false
    @State private var loaded = false
    @State private var playing: Int?
    @State private var player: AVAudioPlayer?

    private var seconds: Int { lines.filter { picked.contains($0.id) }.reduce(0) { $0 + ($1.dur ?? 0) } / 1000 }
    private var hint: String {
        if let msg { return msg }
        if loaded && lines.isEmpty { return String(localized: "最近两天还没有够长的句子。先用「现在教」。") }
        if seconds == 0 { return String(localized: "至少挑够 10 秒。只挑你一个人在说的句子。") }
        let s = seconds
        return s < 10 ? String(localized: "已挑 \(s) 秒，再挑几句（至少 10 秒）。") : String(localized: "已挑 \(s) 秒，够了。")
    }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(lines) { l in
                        HStack(spacing: 12) {
                            Button { play(l) } label: {
                                Image(systemName: playing == l.id ? "speaker.wave.2.fill" : "play.fill").font(.system(size: 12))
                                    .frame(width: 30, height: 30).background(Color.soft, in: Circle())
                            }.buttonStyle(.borderless)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(l.text).font(.system(size: 15))
                                Text("\(day(l.t)) \(clock(l.t)) · \(max(1, (l.dur ?? 0) / 1000)) 秒").font(.footnote).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Image(systemName: picked.contains(l.id) ? "checkmark.circle.fill" : "circle").font(.system(size: 22))
                                .foregroundStyle(picked.contains(l.id) ? Color.tint : Color(uiColor: .tertiaryLabel))
                        }
                        .contentShape(Rectangle())
                        .onTapGesture { if picked.contains(l.id) { picked.remove(l.id) } else { picked.insert(l.id) }; msg = nil }
                    }
                } header: { Text("最近两天 · 点左边听一听") } footer: { Text(hint) }
            }
            .overlay { if !loaded { ProgressView() } }
            .navigationTitle("哪几句是你说的").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button(busy ? "在教…" : "完成") { submit() }.disabled(seconds < 10 || busy) }
            }
            .task { await load() }
            .onDisappear { player?.stop() }
        }
    }

    private func day(_ ms: Int) -> String { Calendar.current.isDateInToday(Date(timeIntervalSince1970: Double(ms) / 1000)) ? String(localized: "今天") : String(localized: "昨天") }

    private func load() async {
        for _ in 0..<12 where apiBase.value == nil { try? await Task.sleep(nanoseconds: 250_000_000) }
        let from = Int((Calendar.current.startOfDay(for: Date()).timeIntervalSince1970 - 86_400) * 1000)     // 今天和昨天
        let all = (try? await Server.recentLines(from: from, to: nowMs() + 60_000, minDur: 1500, limit: 80)) ?? []
        lines = all.sorted { $0.t > $1.t }
        loaded = true
    }

    private func play(_ l: Line) {
        Task {
            do {
                let data = try await Server.audio(lineID: l.id)
                try AVAudioSession.sharedInstance().setCategory(.playback, options: [.mixWithOthers])
                try AVAudioSession.sharedInstance().setActive(true)
                player = try AVAudioPlayer(data: data)
                player?.play()
                playing = l.id
            } catch { msg = String(localized: "放不了：\(error.localizedDescription)。") }
        }
    }

    private func submit() {
        busy = true
        Task {
            defer { busy = false }
            do {
                try await Server.call("/v1/voice/enroll", method: "POST", json: ["ids": Array(picked)], timeout: 40)
                dismiss()
            } catch { msg = String(localized: "没教成：\(error.localizedDescription)。") }
        }
    }
}

/// 「传输和存储」下面那行字：单独看着 ChunkStore（它每秒都变，别让整个设置页跟着重画）
struct PendingFooter: View {
    @EnvironmentObject var store: ChunkStore
    var body: some View {
        Text((store.pendingMs > 0 ? String(localized: "手机里还有 \(dur(store.pendingMs)) 声音没传。") : "") + String(localized: "关着「用流量上传」时，出门先存在手机里，连上 Wi-Fi 再传。"))
    }
}

/// 自定义次日提醒时间（支持工作日 / 周末策略切换 + Apple 原生「到期 + 提前提醒」双响）
struct ReminderPrefsView: View {
    @ObservedObject private var store = MoloReminderPrefsStore.shared
    @State private var firstTime: Date = Self.makeDate(hour: 7, minute: 30)
    @State private var secondEnabled: Bool = true
    @State private var secondTime: Date = Self.makeDate(hour: 8, minute: 0)
    @State private var weekendMode: String = "off"
    @State private var weekendFirstTime: Date = Self.makeDate(hour: 9, minute: 30)
    @State private var weekendSecondEnabled: Bool = false
    @State private var weekendSecondTime: Date = Self.makeDate(hour: 10, minute: 0)
    @State private var statusMsg: String?
    @State private var isError = false

    private static func makeDate(hour: Int, minute: Int) -> Date {
        var comps = Calendar.current.dateComponents([.year, .month, .day], from: Date())
        comps.hour = hour
        comps.minute = minute
        comps.second = 0
        return Calendar.current.date(from: comps) ?? Date()
    }

    private func hm(_ d: Date) -> (Int, Int) {
        let c = Calendar.current.dateComponents([.hour, .minute], from: d)
        return (c.hour ?? 7, c.minute ?? 30)
    }

    private var diffMinutes: Int {
        let (h1, m1) = hm(firstTime)
        let (h2, m2) = hm(secondTime)
        return (h2 * 60 + m2) - (h1 * 60 + m1)
    }

    private var wkDiffMinutes: Int {
        let (h1, m1) = hm(weekendFirstTime)
        let (h2, m2) = hm(weekendSecondTime)
        return (h2 * 60 + m2) - (h1 * 60 + m1)
    }

    private var workdayValid: Bool { !secondEnabled || diffMinutes >= 5 }
    private var weekendValid: Bool { weekendMode != "custom" || !weekendSecondEnabled || wkDiffMinutes >= 5 }
    private var canSave: Bool { workdayValid && weekendValid }

    private var workdayPreview: String {
        let (h1, m1) = hm(firstTime)
        let (h2, m2) = hm(secondTime)
        let s1 = String(format: "%02d:%02d", h1, m1)
        let s2 = String(format: "%02d:%02d", h2, m2)
        if !secondEnabled { return "Apple 提醒事项：到期 \(s1)（单次提醒）" }
        if diffMinutes < 5 { return "第二次提醒需至少晚于第一次 5 分钟" }
        return "Apple 提醒事项：到期 \(s2) · 提前 \(diffMinutes) 分钟（\(s1)）提醒"
    }

    private var weekendPreview: String {
        switch weekendMode {
        case "off":
            return "周末及节假日不自动写入提醒事项（待办仍会保留在候选列表，需要时可手动加入）。"
        case "same":
            return "周末及节假日沿用工作日提醒时间。"
        default:
            let (h1, m1) = hm(weekendFirstTime)
            let (h2, m2) = hm(weekendSecondTime)
            let s1 = String(format: "%02d:%02d", h1, m1)
            let s2 = String(format: "%02d:%02d", h2, m2)
            if !weekendSecondEnabled { return "周末写入：到期 \(s1)（单次提醒）" }
            if wkDiffMinutes < 5 { return "周末第二次提醒需至少晚于第一次 5 分钟" }
            return "周末写入：到期 \(s2) · 提前 \(wkDiffMinutes) 分钟（\(s1)）提醒"
        }
    }

    var body: some View {
        List {
            Section {
                DatePicker("第一次提醒", selection: $firstTime, displayedComponents: .hourAndMinute)
                Toggle("开启二次提醒", isOn: $secondEnabled)
                if secondEnabled {
                    DatePicker("第二次提醒", selection: $secondTime, displayedComponents: .hourAndMinute)
                }
            } header: {
                Text("工作日提醒时间")
            } footer: {
                Text(workdayPreview)
                    .foregroundStyle(workdayValid ? Color.secondary : Color.red)
            }
            .listRowBackground(V5.card)

            Section {
                Picker("周末与节假日", selection: $weekendMode) {
                    Text("不提醒").tag("off")
                    Text("同工作日").tag("same")
                    Text("自定义").tag("custom")
                }
                .pickerStyle(.segmented)
                if weekendMode == "custom" {
                    DatePicker("第一次提醒", selection: $weekendFirstTime, displayedComponents: .hourAndMinute)
                    Toggle("开启二次提醒", isOn: $weekendSecondEnabled)
                    if weekendSecondEnabled {
                        DatePicker("第二次提醒", selection: $weekendSecondTime, displayedComponents: .hourAndMinute)
                    }
                }
            } header: {
                Text("周末与节假日")
            } footer: {
                Text(weekendPreview)
                    .foregroundStyle(weekendValid ? Color.secondary : Color.red)
            }
            .listRowBackground(V5.card)

            Section {
                HStack(spacing: 8) {
                    presetChip("07:30 · 08:00") {
                        firstTime = Self.makeDate(hour: 7, minute: 30)
                        secondEnabled = true
                        secondTime = Self.makeDate(hour: 8, minute: 0)
                    }
                    presetChip("08:00 单次") {
                        firstTime = Self.makeDate(hour: 8, minute: 0)
                        secondEnabled = false
                    }
                    presetChip("09:00 单次") {
                        firstTime = Self.makeDate(hour: 9, minute: 0)
                        secondEnabled = false
                    }
                }
                .padding(.vertical, 2)
            } header: {
                Text("快捷预设（次日临时变动可一键切换）")
            }
            .listRowBackground(V5.card)

            Section {
                Button {
                    save()
                } label: {
                    HStack {
                        Spacer()
                        if store.saving { ProgressView().controlSize(.small) }
                        Text(store.saving ? "保存中…" : "保存提醒设置")
                            .fontWeight(.semibold)
                        Spacer()
                    }
                }
                .disabled(!canSave || store.saving)
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    if let statusMsg {
                        Text(statusMsg).foregroundStyle(isError ? Color.red : V5.green)
                    }
                    Text("仅对新生成或新加入的提醒生效，不会改动之前已经同步好的历史提醒。")
                }
            }
            .listRowBackground(V5.card)
        }
        .navigationTitle("提醒事项时间")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            await store.refresh()
            let p = store.prefs
            firstTime = Self.makeDate(hour: p.default_hour, minute: p.default_minute)
            secondEnabled = p.second_enabled
            secondTime = Self.makeDate(hour: p.second_hour, minute: p.second_minute)
            weekendMode = p.weekend_mode ?? "same"
            weekendFirstTime = Self.makeDate(hour: p.weekend_hour ?? 9, minute: p.weekend_minute ?? 30)
            weekendSecondEnabled = p.weekend_second_enabled ?? false
            weekendSecondTime = Self.makeDate(hour: p.weekend_second_hour ?? 10, minute: p.weekend_second_minute ?? 0)
        }
    }

    private func presetChip(_ title: String, action: @escaping () -> Void) -> some View {
        Button {
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            action()
            statusMsg = nil
            isError = false
        } label: {
            Text(title)
                .font(.system(size: 12, weight: .semibold).monospacedDigit())
                .foregroundStyle(V5.accent)
                .padding(.horizontal, 10).padding(.vertical, 6)
                .background(V5.accentSoft, in: Capsule())
        }
        .buttonStyle(.plain)
    }

    private func save() {
        guard canSave else { return }
        let (h1, m1) = hm(firstTime)
        let (h2, m2) = hm(secondTime)
        let (wh1, wm1) = hm(weekendFirstTime)
        let (wh2, wm2) = hm(weekendSecondTime)
        statusMsg = nil
        isError = false
        Task {
            do {
                try await store.save(
                    defaultHour: h1,
                    defaultMinute: m1,
                    secondEnabled: secondEnabled,
                    secondHour: h2,
                    secondMinute: m2,
                    weekendMode: weekendMode,
                    weekendHour: wh1,
                    weekendMinute: wm1,
                    weekendSecondEnabled: weekendSecondEnabled,
                    weekendSecondHour: wh2,
                    weekendSecondMinute: wm2
                )
                UINotificationFeedbackGenerator().notificationOccurred(.success)
                statusMsg = "已保存到家里的 Mac（\(store.summaryLabel)）"
                isError = false
            } catch {
                statusMsg = error.localizedDescription
                isError = true
            }
        }
    }
}
