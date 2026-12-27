import SwiftUI

// MARK: - 场景标记编辑弹窗（支持新建、原地编辑快捷打点/已有标记、在线直发 & 离线排队、一键删除）

struct MoloMarkEditorSheet: View {
    var editingMark: MoloContextMark? = nil
    var defaultDate: Date = Date()
    var defaultStart: Date? = nil
    var defaultEnd: Date? = nil
    var onSaved: () -> Void = {}

    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var customTagStore = MoloCustomTagStore.shared
    @State private var selectedDate: Date
    @State private var endDate: Date
    @State private var isAllDay: Bool
    @State private var multiDay: Bool
    @State private var userToggledAllDay: Bool
    @State private var tag: String
    @State private var customTagName: String
    @State private var customTagIcon: String
    @State private var locationText: String
    @State private var startTime: Date
    @State private var endTime: Date
    @State private var useRange: Bool
    @State private var userEditedEnd: Bool
    @State private var lastAutoEnd: Date?
    @State private var title: String
    @State private var note: String
    @State private var excludeFromReview: Bool
    @State private var saving: Bool = false
    @State private var deleting: Bool = false
    @State private var notice: String?

    init(
        editingMark: MoloContextMark? = nil,
        defaultDate: Date = Date(),
        defaultStart: Date? = nil,
        defaultEnd: Date? = nil,
        onSaved: @escaping () -> Void = {}
    ) {
        self.editingMark = editingMark
        self.defaultDate = defaultDate
        self.defaultStart = defaultStart
        self.defaultEnd = defaultEnd
        self.onSaved = onSaved

        let cal = Calendar.current
        if let mk = editingMark {
            let baseDate = MoloMeta.date(from: mk.date)
            let sDate = Date(timeIntervalSince1970: Double(mk.start_ms) / 1000.0)
            let fallbackEnd = Self.smartDefaultEnd(for: baseDate, start: sDate)
            let eDate = mk.end_ms.map { Date(timeIntervalSince1970: Double($0) / 1000.0) } ?? fallbackEnd
            let allDayInit = MoloMeta.isAllDayMark(mk)
            let isCustomNamed = mk.tag.hasPrefix("custom:")
            let initCustomName = isCustomNamed ? String(mk.tag.dropFirst(7)).trimmingCharacters(in: .whitespacesAndNewlines) : ""
            _selectedDate = State(initialValue: baseDate)
            _endDate = State(initialValue: baseDate)
            _isAllDay = State(initialValue: allDayInit)
            _multiDay = State(initialValue: false)
            _userToggledAllDay = State(initialValue: true)
            _tag = State(initialValue: isCustomNamed ? "custom" : mk.tag)
            _customTagName = State(initialValue: initCustomName)
            _customTagIcon = State(initialValue: initCustomName.isEmpty ? "bookmark.fill" : MoloCustomTagStore.cachedIcon(forCustomName: initCustomName))
            _locationText = State(initialValue: mk.location ?? "")
            _startTime = State(initialValue: sDate)
            _endTime = State(initialValue: eDate)
            _useRange = State(initialValue: mk.end_ms != nil)
            _userEditedEnd = State(initialValue: mk.end_ms != nil)
            _lastAutoEnd = State(initialValue: mk.end_ms == nil ? eDate : nil)
            _title = State(initialValue: mk.title)
            _note = State(initialValue: mk.note)
            _excludeFromReview = State(initialValue: mk.isExcluded)
        } else {
            let now = Date()
            let dayStart = cal.startOfDay(for: now)
            let back45 = cal.date(byAdding: .minute, value: -45, to: now) ?? now
            let safeStart = max(dayStart, back45)
            let initEnd = defaultEnd ?? now
            _selectedDate = State(initialValue: defaultDate)
            _endDate = State(initialValue: defaultDate)
            _isAllDay = State(initialValue: false)
            _multiDay = State(initialValue: false)
            _userToggledAllDay = State(initialValue: false)
            _tag = State(initialValue: "meeting")
            _customTagName = State(initialValue: "")
            _customTagIcon = State(initialValue: "bookmark.fill")
            _locationText = State(initialValue: "")
            _startTime = State(initialValue: defaultStart ?? safeStart)
            _endTime = State(initialValue: initEnd)
            _useRange = State(initialValue: true)
            _userEditedEnd = State(initialValue: defaultEnd != nil)
            _lastAutoEnd = State(initialValue: defaultEnd == nil ? initEnd : nil)
            _title = State(initialValue: "")
            _note = State(initialValue: "")
            _excludeFromReview = State(initialValue: false)
        }
    }

    private var maxMultiDayEnd: Date {
        Calendar.current.date(byAdding: .day, value: 30, to: selectedDate) ?? selectedDate
    }

    private var selectedDaySpan: [Date] {
        let cal = Calendar.current
        let s = cal.startOfDay(for: selectedDate)
        guard editingMark == nil, isAllDay, multiDay else { return [s] }
        let e = cal.startOfDay(for: min(max(endDate, s), maxMultiDayEnd))
        var out: [Date] = []
        var cur = s
        while cur <= e && out.count < 31 {
            out.append(cur)
            guard let next = cal.date(byAdding: .day, value: 1, to: cur) else { break }
            cur = next
        }
        return out.isEmpty ? [s] : out
    }

    var body: some View {
        NavigationStack {
            Form {
                if let mk = editingMark, mk.title.isEmpty && mk.end_ms == nil && mk.tag == "custom" {
                    Section {
                        Label("这是快捷打点，补全主题、地点或开启结束时间，AI 复盘会按此精准切题。", systemImage: "mappin.and.ellipse")
                            .font(.footnote)
                            .foregroundStyle(V5.accent)
                    }
                }
                Section("场景类型与日期") {
                    DatePicker(
                        editingMark == nil && isAllDay && multiDay ? "开始日期" : "日期",
                        selection: $selectedDate,
                        displayedComponents: .date
                    )
                    .onChange(of: selectedDate) { _, newDate in
                        if endDate < newDate {
                            endDate = newDate
                        } else if endDate > maxMultiDayEnd {
                            endDate = maxMultiDayEnd
                        }
                        if !isAllDay, useRange, !userEditedEnd {
                            let autoEnd = Self.smartDefaultEnd(for: newDate, start: startTime)
                            lastAutoEnd = autoEnd
                            endTime = autoEnd
                        }
                    }
                    Picker("场景标签", selection: $tag) {
                        ForEach(MoloMeta.markTags, id: \.0) { item in
                            Label(item.1, systemImage: item.2).tag(item.0)
                        }
                        if tag == "travel" {
                            Label("出差 / 休假 / 加班（旧）", systemImage: "airplane").tag("travel")
                        }
                    }
                    .onChange(of: tag) { _, newTag in
                        excludeFromReview = (newTag == "entertainment")
                        if editingMark == nil && !userToggledAllDay {
                            let preferAllDay = (newTag == "business_trip" || newTag == "vacation")
                            isAllDay = preferAllDay
                            if !preferAllDay { multiDay = false }
                        }
                    }
                }
                if tag == "custom" {
                    Section("自定义标签与图标") {
                        if !customTagStore.items.isEmpty {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 8) {
                                    ForEach(customTagStore.items) { item in
                                        let sel = customTagName.trimmingCharacters(in: .whitespacesAndNewlines) == item.name
                                        HStack(spacing: 5) {
                                            Button {
                                                customTagName = item.name
                                                customTagIcon = item.icon
                                            } label: {
                                                HStack(spacing: 4) {
                                                    Image(systemName: item.icon).font(.system(size: 11.5, weight: .semibold))
                                                    Text(item.name).font(.system(size: 12.5, weight: sel ? .semibold : .regular))
                                                }
                                                .foregroundStyle(sel ? .white : V5.ink)
                                            }.buttonStyle(.plain)
                                            Button {
                                                if sel { customTagName = "" }
                                                customTagStore.delete(id: item.id)
                                            } label: {
                                                Image(systemName: "xmark")
                                                    .font(.system(size: 9.5, weight: .bold))
                                                    .foregroundStyle(sel ? .white.opacity(0.85) : V5.sub)
                                            }.buttonStyle(.plain)
                                        }
                                        .padding(.horizontal, 10).padding(.vertical, 5)
                                        .background(sel ? V5.accent : V5.cardSoft, in: Capsule())
                                    }
                                }
                                .padding(.vertical, 2)
                            }
                        }
                        HStack(spacing: 8) {
                            Image(systemName: customTagIcon)
                                .foregroundStyle(V5.accent)
                                .frame(width: 22)
                            TextField("输入自定义标签名（如：看诊 / 备课 / 面试）", text: $customTagName)
                                .onChange(of: customTagName) { _, newVal in
                                    if newVal.unicodeScalars.count > 16 {
                                        customTagName = MoloCustomTagStore.sanitizeName(newVal)
                                    }
                                }
                        }
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                ForEach(MoloCustomTagStore.iconPalette, id: \.self) { iconName in
                                    let sel = customTagIcon == iconName
                                    Button {
                                        customTagIcon = iconName
                                    } label: {
                                        Image(systemName: iconName)
                                            .font(.system(size: 15, weight: .semibold))
                                            .foregroundStyle(sel ? .white : V5.ink)
                                            .frame(width: 34, height: 34)
                                            .background(sel ? V5.accent : V5.cardSoft, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    }.buttonStyle(.plain)
                                }
                            }
                            .padding(.vertical, 2)
                        }
                    }
                }
                Section("地点（选填，将作为上下文发给 AI）") {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(MoloMeta.presetLocations, id: \.self) { loc in
                                let sel = locationText == loc
                                Button {
                                    locationText = sel ? "" : loc
                                } label: {
                                    Text(loc)
                                        .font(.system(size: 12.5, weight: sel ? .semibold : .regular))
                                        .foregroundStyle(sel ? .white : V5.ink)
                                        .padding(.horizontal, 10).padding(.vertical, 5)
                                        .background(sel ? V5.accent : V5.cardSoft, in: Capsule())
                                }.buttonStyle(.plain)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    TextField("或输入自定义地点（如：302 会议室 / 客户现场）", text: $locationText)
                }
                Section("时间范围") {
                    Toggle("全天标记（适合出差 / 休假）", isOn: Binding(
                        get: { isAllDay },
                        set: { on in
                            userToggledAllDay = true
                            isAllDay = on
                            if !on { multiDay = false }
                        }
                    ))
                    if isAllDay {
                        if editingMark == nil {
                            Toggle("跨多天（支持选未来日期）", isOn: $multiDay)
                                .onChange(of: multiDay) { _, on in
                                    if on && endDate < selectedDate {
                                        endDate = selectedDate
                                    }
                                }
                            if multiDay {
                                DatePicker(
                                    "结束日期",
                                    selection: $endDate,
                                    in: selectedDate...maxMultiDayEnd,
                                    displayedComponents: .date
                                )
                                let span = selectedDaySpan
                                if let first = span.first, let last = span.last {
                                    Text("将为 \(MoloMeta.dateKey(first)) 至 \(MoloMeta.dateKey(last))（共 \(span.count) 天）每天各生成一条全天标记，日报与区间复盘自动生效。")
                                        .font(.footnote)
                                        .foregroundStyle(V5.sub)
                                }
                            }
                        }
                    } else {
                        Toggle("标注起止时间段", isOn: $useRange)
                            .onChange(of: useRange) { _, on in
                                if on, !userEditedEnd {
                                    let autoEnd = Self.smartDefaultEnd(for: selectedDate, start: startTime)
                                    lastAutoEnd = autoEnd
                                    endTime = autoEnd
                                }
                            }
                        DatePicker(useRange ? "开始时间" : "打点时刻", selection: $startTime, displayedComponents: .hourAndMinute)
                            .onChange(of: startTime) { _, newStart in
                                if useRange, !userEditedEnd {
                                    let autoEnd = Self.smartDefaultEnd(for: selectedDate, start: newStart)
                                    lastAutoEnd = autoEnd
                                    endTime = autoEnd
                                }
                            }
                        if useRange {
                            DatePicker("结束时间", selection: $endTime, displayedComponents: .hourAndMinute)
                                .onChange(of: endTime) { _, newVal in
                                    if newVal != lastAutoEnd {
                                        userEditedEnd = true
                                    }
                                }
                        }
                    }
                }
                Section("主题与上下文（AI 复盘最高优先级依据）") {
                    TextField("主题（如：Q4 硬件续航方案评审 / 杭州出差）", text: $title)
                    TextField("补充背景：参会人、谈话要点或结论…", text: $note, axis: .vertical)
                        .lineLimit(3...6)
                    Toggle("复盘时忽略此段（省 Token，适合刷视频/娱乐）", isOn: $excludeFromReview)
                }
                if let msg = notice {
                    Section {
                        Text(msg).font(.footnote).foregroundStyle(.orange)
                    }
                }
                if let mk = editingMark {
                    Section {
                        Button(role: .destructive) { deleteExisting(mk) } label: {
                            HStack {
                                Spacer()
                                Label(deleting ? "删除中…" : "删除这条标记", systemImage: "trash")
                                Spacer()
                            }
                        }
                        .disabled(deleting || saving)
                    }
                }
            }
            .navigationTitle(editingMark == nil ? "标记场景上下文" : "编辑场景标记")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(saving ? "保存中…" : "保存") { save() }
                        .disabled(saving || deleting)
                        .fontWeight(.semibold)
                }
            }
        }
    }

    /// 未保存过结束时间时：当天且当前时刻晚于等于开始时刻则默认用“现在”（贴合开会结束补录场景），历史日期或未来开始时刻兜底用开始 + 45 分钟（不超过所选日期 23:59）
    private static func smartDefaultEnd(for selectedDate: Date, start: Date, now: Date = Date()) -> Date {
        let cal = Calendar.current
        let sComps = cal.dateComponents([.hour, .minute], from: start)
        let sH = sComps.hour ?? 0
        let sM = sComps.minute ?? 0
        let anchoredStart = cal.date(bySettingHour: sH, minute: sM, second: 0, of: selectedDate) ?? selectedDate
        let dayEnd = cal.date(bySettingHour: 23, minute: 59, second: 0, of: selectedDate) ?? anchoredStart
        if cal.isDateInToday(selectedDate) {
            let nComps = cal.dateComponents([.hour, .minute], from: now)
            let sMin = sH * 60 + sM
            let nMin = (nComps.hour ?? 0) * 60 + (nComps.minute ?? 0)
            if nMin >= sMin {
                return now
            }
        }
        return min(dayEnd, cal.date(byAdding: .minute, value: 45, to: anchoredStart) ?? anchoredStart)
    }

    private func hmPair(_ d: Date) -> (Int, Int) {
        let c = Calendar.current.dateComponents([.hour, .minute], from: d)
        return (c.hour ?? 0, c.minute ?? 0)
    }

    private func save() {
        saving = true
        let resolvedTag: String = {
            if tag == "custom" {
                let clean = MoloCustomTagStore.sanitizeName(customTagName)
                if !clean.isEmpty {
                    return customTagStore.upsert(name: clean, icon: customTagIcon)
                }
                return "custom"
            }
            return tag
        }()
        let locTrimmed = locationText.trimmingCharacters(in: .whitespacesAndNewlines)
        let titleTrimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        let noteTrimmed = note.trimmingCharacters(in: .whitespacesAndNewlines)

        if isAllDay {
            let days = selectedDaySpan
            let batch = days.map { d -> (markId: String?, date: String, startMs: Int, endMs: Int?, tag: String, location: String, title: String, note: String, exclude: Bool) in
                let dKey = MoloMeta.dateKey(d)
                let bounds = MoloMeta.allDayBounds(for: dKey)
                return (
                    markId: days.count == 1 ? editingMark?.mark_id : nil,
                    date: dKey,
                    startMs: bounds.startMs,
                    endMs: bounds.endMs,
                    tag: resolvedTag,
                    location: locTrimmed,
                    title: titleTrimmed,
                    note: noteTrimmed,
                    exclude: excludeFromReview
                )
            }
            Task {
                let allSynced = await MoloMarkQueue.shared.submitBatch(batch)
                saving = false
                UIImpactFeedbackGenerator(style: .medium).impactOccurred()
                if !allSynced {
                    notice = "当前未连上家里电脑，已暂存手机离线队列（共 \(days.count) 天），回家连 Wi-Fi 自动同步。"
                    onSaved()
                    try? await Task.sleep(nanoseconds: 850_000_000)
                    dismiss()
                } else {
                    onSaved()
                    dismiss()
                }
            }
            return
        }

        let dateStr = MoloMeta.dateKey(selectedDate)
        let sMs: Int = {
            if let mk = editingMark, mk.date == dateStr {
                let orig = Date(timeIntervalSince1970: Double(mk.start_ms) / 1000.0)
                if hmPair(orig) == hmPair(startTime) { return mk.start_ms }
            }
            return MoloMeta.combineDate(dateStr, time: startTime)
        }()
        let rawEMs: Int? = {
            guard useRange else { return nil }
            if let mk = editingMark, let origE = mk.end_ms, mk.date == dateStr {
                let orig = Date(timeIntervalSince1970: Double(origE) / 1000.0)
                if hmPair(orig) == hmPair(endTime) { return origE }
            }
            var ms = MoloMeta.combineDate(dateStr, time: endTime)
            if hmPair(startTime) == hmPair(endTime) && ms < sMs {
                let exactEndMs = Int(endTime.timeIntervalSince1970 * 1000.0)
                ms = (MoloMeta.dateKey(endTime) == dateStr && exactEndMs >= sMs) ? exactEndMs : sMs
            }
            return ms
        }()
        let finalS = rawEMs.map { min(sMs, $0) } ?? sMs
        let finalE = rawEMs.map { max(sMs, $0) }
        Task {
            let synced = await MoloMarkQueue.shared.submit(
                markId: editingMark?.mark_id,
                date: dateStr,
                startMs: finalS,
                endMs: finalE,
                tag: resolvedTag,
                location: locTrimmed,
                title: titleTrimmed,
                note: noteTrimmed,
                exclude: excludeFromReview
            )
            saving = false
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            if !synced {
                notice = "当前未连上家里电脑，已暂存手机离线队列，回家连 Wi-Fi 自动同步。"
                onSaved()
                try? await Task.sleep(nanoseconds: 850_000_000)
                dismiss()
            } else {
                onSaved()
                dismiss()
            }
        }
    }

    private func deleteExisting(_ mk: MoloContextMark) {
        deleting = true
        Task {
            let synced = await MoloMarkQueue.shared.deleteMark(mk)
            deleting = false
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            onSaved()
            if synced {
                dismiss()
            } else {
                notice = "已在本地移除，回家连 Wi-Fi 后会自动同步删除 M1 记录。"
                try? await Task.sleep(nanoseconds: 850_000_000)
                dismiss()
            }
        }
    }
}

// MARK: - 设备中心升级卡（三段式全链路同步进度 + 近 3 天复盘定稿状态 + 一键补跑）

struct MoloSyncOverviewCard: View {
    @EnvironmentObject var pendant: Pendant
    @EnvironmentObject var store: ChunkStore
    @ObservedObject private var markQ = MoloMarkQueue.shared

    @State private var srvStatus: MoloServerStatusResp?
    @State private var reviews: [MoloReviewListItem] = []
    @State private var loading = false
    @State private var toast: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Molo 全链路进度").font(.system(size: 16, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                Button { Task { await load() } } label: {
                    Image(systemName: "arrow.clockwise").font(.system(size: 13, weight: .semibold)).foregroundStyle(V5.accent)
                }.buttonStyle(.plain)
            }
            pipelineRow
            if !markQ.pending.isEmpty {
                HStack(spacing: 6) {
                    Image(systemName: "icloud.and.arrow.up").foregroundStyle(V5.amber)
                    Text("手机离线队列有 \(markQ.pending.count) 条场景标记待回家同步").font(.system(size: 12.5)).foregroundStyle(V5.amber)
                }
            }
            Divider().opacity(0.5)
            recentReviewsSection
            if let t = toast {
                Text(t).font(.system(size: 12)).foregroundStyle(V5.accent)
            }
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(20)
        .task { await load() }
    }

    private var pipelineRow: some View {
        let pendText = pendant.link == .connected ? (pendant.paused ? "已暂停" : "录播中") : "未连接"
        let phoneText = store.pendingMs > 0 ? "待传 \(dur(store.pendingMs))" : "已清空"
        let m1Text: String = {
            guard let st = srvStatus else { return "未连 M1" }
            let failed = st.failed_chunks ?? 0
            let q = st.pending_chunks ?? 0
            if failed > 0 { return "失败 \(failed) 包" }
            if q == 0 { return "转写已清零" }
            return "队列 \(q) 包"
        }()
        let m1Good = srvStatus != nil && (srvStatus?.pending_chunks ?? 1) == 0 && (srvStatus?.failed_chunks ?? 0) == 0
        return HStack(spacing: 8) {
            stageBadge(icon: "dot.radiowaves.left.and.right", title: "吊坠", value: pendText, good: pendant.link == .connected)
            stageBadge(icon: "iphone", title: "手机缓存", value: phoneText, good: store.pendingMs == 0)
            stageBadge(icon: "desktopcomputer", title: "M1 转写", value: m1Text, good: m1Good)
        }
    }

    private func stageBadge(icon: String, title: String, value: String, good: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 4) {
                Image(systemName: icon).font(.system(size: 11)).foregroundStyle(good ? V5.green : V5.amber)
                Text(title).font(.system(size: 11, weight: .semibold)).foregroundStyle(V5.sub)
            }
            Text(value).font(.system(size: 12.5, weight: .bold)).foregroundStyle(V5.ink).lineLimit(1).minimumScaleFactor(0.8)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    @ViewBuilder
    private var recentReviewsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("近 3 天复盘与提醒状态").font(.system(size: 13, weight: .semibold)).foregroundStyle(V5.sub)
            if reviews.isEmpty {
                Text(loading ? "正在读取 M1 复盘状态…" : "暂未读取到复盘记录（回家连 Wi-Fi 后自动刷新）")
                    .font(.system(size: 12.5)).foregroundStyle(V5.faint)
            } else {
                ForEach(reviews.prefix(3)) { item in
                    HStack(spacing: 8) {
                        Text(String(item.date.suffix(5))).font(.system(size: 13, weight: .bold).monospacedDigit()).foregroundStyle(V5.ink)
                        statusPill("工", item.work_status)
                        statusPill("活", item.evening_status)
                        if item.has_gemini == true {
                            Text("✦双视角").font(.system(size: 10.5, weight: .semibold)).foregroundStyle(V5.accent)
                        }
                        Spacer()
                        if item.work_status != "done" || item.evening_status != "done" {
                            Button("补跑") { rerun(item.date) }
                                .font(.system(size: 11.5, weight: .semibold))
                                .padding(.horizontal, 9).padding(.vertical, 4)
                                .background(V5.accentSoft, in: Capsule())
                                .foregroundStyle(V5.accent)
                                .buttonStyle(.plain)
                        }
                    }
                }
            }
        }
    }

    private func statusPill(_ prefix: String, _ st: String?) -> some View {
        let ok = st == "done" || st == "empty"
        let label = st == "done" ? "✓" : st == "empty" ? "空" : st == "deferred_quota" ? "顺延" : "待"
        return Text("\(prefix):\(label)")
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(ok ? V5.green : V5.amber)
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(ok ? V5.greenSoft : V5.amberSoft, in: Capsule())
    }

    private func load() async {
        loading = true
        defer { loading = false }
        async let st = try? MoloAPI.get("/v1/status", as: MoloServerStatusResp.self, timeout: 6)
        async let rv = try? MoloAPI.get("/v1/molo/reviews?limit=5", as: MoloReviewsListResp.self, timeout: 8)
        let (s, r) = await (st, rv)
        if let s { srvStatus = s }
        if let list = r?.reviews { reviews = list }
    }

    private func rerun(_ date: String) {
        Task {
            do {
                _ = try await MoloAPI.post("/v1/molo/reviews/rerun", json: ["date": date, "stage": "both"], as: MoloSimpleResp.self)
                toast = "已触发 \(date) 后台补跑"
            } catch {
                toast = "补跑失败：\(error.localizedDescription)"
            }
        }
    }
}

// MARK: - 人物画像与声纹管理页（供设置页与总结页复用）

struct MoloPersonasView: View {
    @ObservedObject private var store = MoloPersonaStore.shared
    @State private var editingSpeakerId: String? = nil
    @State private var name: String = ""
    @State private var aliasText = ""
    @State private var originalAliases: [String] = []
    @State private var relation: String = "partner"
    @State private var note: String = ""
    @State private var saving = false
    @State private var toast: String?

    private var aliases: [String] { MoloSpeakerPersona.parseAliases(aliasText, primary: name) }

    private var sharedNames: [String] {
        let otherNames = store.otherPersonas.filter { $0.speaker_id != editingSpeakerId }
            .flatMap { [$0.display_name] + $0.aliases }
        let taken = Set(otherNames.map(MoloSpeakerPersona.nameKey))
        return ([name] + aliases).filter { taken.contains(MoloSpeakerPersona.nameKey($0)) }
    }

    private func resetForm() {
        editingSpeakerId = nil
        name = ""
        aliasText = ""
        originalAliases = []
        relation = "partner"
        note = ""
    }

    var body: some View {
        List {
            Section(editingSpeakerId == nil ? "新增人物画像" : "更新人物画像（点击取消返回新增）") {
                TextField("主要称呼（如：周明）", text: $name)
                VStack(alignment: .leading, spacing: 6) {
                    TextField("其他称呼（选填）", text: $aliasText, axis: .vertical)
                        .lineLimit(1...4).autocorrectionDisabled()
                    Text("用顿号或逗号分隔，例如「周工、明哥」。共用同一份声纹。")
                        .font(.caption).foregroundStyle(.secondary)
                    if !sharedNames.isEmpty {
                        Text("「\(sharedNames.joined(separator: "、"))」也用于其他人。可保留重名，复盘时会结合语境判断。")
                            .font(.caption).foregroundStyle(V5.amber)
                    }
                }
                Picker("关系", selection: $relation) {
                    ForEach(MoloMeta.speakerRelations, id: \.0) { item in
                        Text(item.1).tag(item.0)
                    }
                }
                TextField("画像备注（性格、沟通偏好、关注点）", text: $note, axis: .vertical)
                    .lineLimit(2...5)
                HStack {
                    Button(saving ? "保存中…" : (editingSpeakerId == nil ? "新增人物画像" : "保存更新")) { savePersona() }
                        .disabled(saving || name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    if editingSpeakerId != nil {
                        Spacer()
                        Button("取消编辑") {
                            resetForm()
                        }.foregroundStyle(.secondary)
                    }
                }.buttonStyle(.borderless)
            }.disabled(saving)
            if let t = toast {
                Section { Text(t).font(.footnote).foregroundStyle(V5.accent) }
            }
            Section("已配置人物与声纹库（\(store.personas.count) · 点行可编辑）") {
                if store.personas.isEmpty {
                    Text("暂无人物画像。新增后可在「今日」原话里点击「别人」为其录入声纹。")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                ForEach(store.personas) { p in
                    Button {
                        if p.speaker_id != "me" {
                            editingSpeakerId = p.speaker_id
                            toast = nil
                            name = p.display_name
                            originalAliases = p.aliases
                            aliasText = p.aliases.joined(separator: "、")
                            relation = p.relation
                            note = p.persona_note ?? ""
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(p.display_name).font(.headline).foregroundStyle(.primary)
                                Text(MoloMeta.relationLabel(p.relation))
                                    .font(.caption).foregroundStyle(V5.sub)
                                    .padding(.horizontal, 7).padding(.vertical, 2)
                                    .background(V5.cardSoft, in: Capsule())
                                Spacer()
                                if p.voice_enrolled == true {
                                    Text(String(format: "声纹 %.1fs", p.voice_seconds ?? 0))
                                        .font(.caption.weight(.semibold)).foregroundStyle(V5.green)
                                } else {
                                    Text("待录声纹").font(.caption).foregroundStyle(V5.faint)
                                }
                            }
                            if !p.aliases.isEmpty {
                                Text("别名 · \(p.aliases.joined(separator: "、"))")
                                    .font(.subheadline).foregroundStyle(V5.sub)
                            }
                            if let n = p.persona_note, !n.isEmpty {
                                Text(n).font(.footnote).foregroundStyle(.secondary)
                            }
                        }
                        .padding(.vertical, 4)
                    }
                    .buttonStyle(.plain)
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        if p.speaker_id != "me" {
                            Button("删除", role: .destructive) { deletePersona(p.speaker_id) }
                        }
                    }
                }
            }.disabled(saving)
        }
        .navigationTitle("人物画像与声纹")
        .navigationBarTitleDisplayMode(.inline)
        .onChange(of: store.session) { _, _ in resetForm(); toast = nil }
        .refreshable { await store.refresh() }
        .task { await store.refresh() }
    }

    private func savePersona() {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let names = aliases
        guard names.count <= 12 && ([trimmed] + names).allSatisfy({ $0.unicodeScalars.count <= 40 }) else {
            toast = "最多可填 12 个别名，每个称呼不超过 40 个字符。"
            return
        }
        let changed = names != originalAliases
        let session = store.session
        saving = true
        let targetId = editingSpeakerId
        Task {
            defer { saving = false }
            do {
                var body: [String: Any] = [
                    "display_name": trimmed,
                    "relation": relation,
                    "persona_note": note.trimmingCharacters(in: .whitespacesAndNewlines),
                ]
                if let sid = targetId, !sid.isEmpty { body["speaker_id"] = sid }
                if changed {
                    if !store.supportsAliases { await store.refresh() }
                    guard store.session == session else { return }
                    guard store.supportsAliases else {
                        toast = "保存别名需要连接已更新到 v1.2.9 或更高版本的 Mac。"
                        return
                    }
                    body["aliases"] = names
                }
                _ = try await store.submit("", json: body, session: session)
                resetForm()
                toast = "已保存「\(trimmed)」画像，可在「今日」原话中点击「别人」录入声纹。"
                await store.refresh()
            } catch {
                guard store.session == session else { return }
                toast = "保存失败：\(error.localizedDescription)"
            }
        }
    }

    private func deletePersona(_ sid: String) {
        let session = store.session
        saving = true
        Task {
            defer { saving = false }
            do {
                _ = try await store.submit("/delete", json: ["speaker_id": sid], session: session)
                if editingSpeakerId == sid { resetForm() }
                toast = "已删除人物与声纹"
                await store.refresh()
            } catch {
                guard store.session == session else { return }
                toast = "删除失败：\(error.localizedDescription)"
            }
        }
    }
}

// MARK: - 对话流点名认领声纹弹窗（选一句原话 -> 录给女朋友/领导）

struct MoloSpeakerClaimSheet: View {
    let lineId: Int
    let lineText: String
    var onEnrolled: (String) -> Void = { _ in }

    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var store = MoloPersonaStore.shared
    @State private var busy = false
    @State private var message: String?

    var body: some View {
        NavigationStack {
            List {
                Section("选中的原话") {
                    Text("「\(lineText)」").font(.subheadline)
                }
                Section("认领并录入声纹（建议选 ≥2 秒清晰原声）") {
                    if store.otherPersonas.isEmpty {
                        Text("还没有添加其他人物画像，请先去「设置 → 人物画像与声纹」添加。")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    ForEach(store.otherPersonas) { p in
                        Button {
                            enroll(p)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(p.display_name).foregroundStyle(.primary).fontWeight(.semibold)
                                    if !p.aliases.isEmpty {
                                        Text(p.aliases.joined(separator: "、")).font(.caption).foregroundStyle(.secondary)
                                    }
                                    Text(MoloMeta.relationLabel(p.relation)).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                if p.voice_enrolled == true {
                                    Text(String(format: "已录 %.1fs", p.voice_seconds ?? 0)).font(.caption).foregroundStyle(V5.green)
                                }
                            }
                        }
                        .disabled(busy)
                    }
                }
                if let msg = message {
                    Section { Text(msg).font(.footnote).foregroundStyle(.orange) }
                }
            }
            .onChange(of: store.session) { _, _ in dismiss() }
            .navigationTitle("这是谁说的？")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("关闭") { dismiss() } }
            }
            .task { await store.refresh() }
        }
    }

    private func enroll(_ p: MoloSpeakerPersona) {
        let session = store.session
        busy = true
        message = nil
        Task {
            defer { busy = false }
            do {
                let r = try await store.submit("/enroll", json: [
                    "speaker_id": p.speaker_id,
                    "ids": [lineId],
                    "display_name": p.display_name,
                    "relation": p.relation,
                    "persona_note": p.persona_note ?? "",
                ], session: session)
                UIImpactFeedbackGenerator(style: .medium).impactOccurred()
                message = "已录入「\(p.display_name)」声纹（累计 \(String(format: "%.1f", r.seconds ?? 0))s），正在重标近 7 天对话！"
                await store.refresh()
                guard store.session == session else { return }
                onEnrolled(p.speaker_id)
                try? await Task.sleep(nanoseconds: 900_000_000)
                dismiss()
            } catch {
                guard store.session == session else { return }
                message = "录入失败：\(error.localizedDescription)（单句需 ≥2 秒清晰原声）"
            }
        }
    }
}
