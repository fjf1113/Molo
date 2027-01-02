import SwiftUI
import UIKit

// MARK: - v1.4.4「AI 眼里的你」每月一篇人物志 + 近 30 天试看快照

struct MoloMirrorReadiness: Codable, Equatable {
    let active_days_30d: Int
    let snapshot_start_date: String
    let snapshot_end_date: String
    let min_snapshot_days: Int
    let can_generate_snapshot: Bool
    let prev_month_key: String
    let prev_month_active_days: Int
    let has_prev_monthly: Bool
    let min_monthly_manual_days: Int
    let min_monthly_auto_days: Int
    let can_generate_prev_monthly: Bool
    let current_month_key: String
    let current_month_active_days: Int
}

struct MoloMirrorDeltas: Codable, Equatable {
    let work_ratio_pct: Int?
    let avg_daily_speech_min: Double?
    let weekly_explicit_todos: Double?
}

struct MoloMirrorMetrics: Codable, Equatable {
    let work_ratio_pct: Int?
    let avg_daily_speech_min: Double?
    let weekly_explicit_todos: Double?
    let explicit_todos_count: Int?
    let speech_days: Int?
    let active_days: Int?
    let deltas: MoloMirrorDeltas?
}

struct MoloMirrorSection: Codable, Identifiable, Equatable {
    let key: String
    let title: String
    let body: String
    var id: String { key }
}

struct MoloMirrorEvidence: Codable, Identifiable, Equatable {
    let section: String
    let date: String
    let fact: String
    let counter: String?
    var id: String { "\(section)|\(date)|\(fact.prefix(24))" }
}

struct MoloMirrorPortrait: Codable, Equatable {
    let rhythm_tag: String
    let rhythm_note: String?
    let one_liner: String
    let sections: [MoloMirrorSection]
    let evidences: [MoloMirrorEvidence]
    let share_summary: String
}

struct MoloMirrorRecord: Codable, Identifiable, Equatable {
    let mirror_key: String
    let kind: String
    let month_key: String
    let start_date: String
    let end_date: String
    let active_days: Int
    let status: String
    let provider: String
    let model: String
    let metrics: MoloMirrorMetrics?
    let portrait: MoloMirrorPortrait?
    let alt_provider: String?
    let alt_model: String?
    let alt_portrait: MoloMirrorPortrait?
    let updated_ms: Int?

    var id: String { mirror_key }
    var isMonthly: Bool { kind == "monthly" }
    var displayTitle: String { isMonthly ? "\(month_key) 人物志" : "近 30 天试看快照" }
    var shortBadge: String { isMonthly ? month_key : "试看快照" }
}

struct MoloMirrorsListResp: Codable {
    let ok: Bool?
    let readiness: MoloMirrorReadiness?
    let snapshot: MoloMirrorRecord?
    let monthly: [MoloMirrorRecord]?
}

struct MoloMirrorGenResp: Codable {
    let ok: Bool?
    let already_running: Bool?
    let job: MoloJobItem?
    let job_id: String?
    let message: String?
}

@MainActor
final class MoloMirrorVM: ObservableObject {
    @Published var readiness: MoloMirrorReadiness?
    @Published var snapshot: MoloMirrorRecord?
    @Published var monthly: [MoloMirrorRecord] = []
    @Published var loading = false
    @Published var generating = false
    @Published var statusNote: String?
    @Published var errorMsg: String?

    private let listPath = "/v1/molo/mirrors"
    private var loadGen: UInt64 = 0
    private var pollTask: Task<Void, Never>?

    var allRecords: [MoloMirrorRecord] {
        var out: [MoloMirrorRecord] = []
        if let snap = snapshot, snap.portrait != nil { out.append(snap) }
        out.append(contentsOf: monthly.filter { $0.portrait != nil })
        return out
    }

    /// 封面默认优先展示最新归档的自然月正式篇；尚无正式篇时展示试看快照。
    var featuredRecord: MoloMirrorRecord? {
        monthly.first(where: { $0.portrait != nil }) ?? (snapshot?.portrait != nil ? snapshot : nil)
    }

    init() {
        if let cached = MoloAPI.cached(listPath, as: MoloMirrorsListResp.self) {
            apply(cached)
        }
    }

    deinit {
        pollTask?.cancel()
    }

    func resetForModeChange() {
        loadGen &+= 1
        pollTask?.cancel()
        pollTask = nil
        readiness = nil
        snapshot = nil
        monthly = []
        generating = false
        statusNote = nil
        errorMsg = nil
        if let cached = MoloAPI.cached(listPath, as: MoloMirrorsListResp.self) {
            apply(cached)
        }
    }

    private func apply(_ r: MoloMirrorsListResp) {
        readiness = r.readiness
        snapshot = r.snapshot
        monthly = r.monthly ?? []
    }

    func load() async {
        loadGen &+= 1
        let gen = loadGen
        let startEpoch = MoloReviewCache.epoch
        let startToken = Config.token
        loading = true
        defer { if gen == loadGen { loading = false } }
        do {
            let r = try await MoloAPI.get(listPath, as: MoloMirrorsListResp.self, timeout: 15, allowDemo: true, cacheResponse: false)
            guard gen == loadGen, startEpoch == MoloReviewCache.epoch else { return }
            if !DemoV5.on && !startToken.isEmpty && Config.token == startToken,
               let encoded = try? JSONEncoder().encode(r) {
                MoloReviewCache.save(listPath, data: encoded)
            }
            apply(r)
            errorMsg = nil
        } catch {
            guard gen == loadGen, startEpoch == MoloReviewCache.epoch else { return }
            if allRecords.isEmpty, let cached = MoloAPI.cached(listPath, as: MoloMirrorsListResp.self) {
                apply(cached)
            }
        }
    }

    func generate(kind: String, month: String? = nil, provider: String = "codex", altView: Bool = false) async {
        guard !generating else { return }
        if !DemoV5.on && ServerLink.shared.active == nil {
            errorMsg = "家里 Mac 暂未连接，连上后再生成人物志"
            return
        }
        errorMsg = nil
        generating = true
        let startEpoch = MoloReviewCache.epoch
        var body: [String: Any] = ["kind": kind, "provider": provider, "alt_view": altView]
        if let month, !month.isEmpty { body["month"] = month }
        do {
            let resp = try await MoloAPI.post(
                "/v1/molo/mirrors/generate",
                json: body,
                as: MoloMirrorGenResp.self,
                timeout: 15,
                allowDemo: true,
                markEpoch: DemoV5.on ? nil : startEpoch
            )
            guard startEpoch == MoloReviewCache.epoch else { generating = false; return }
            if DemoV5.on {
                generating = false
                statusNote = resp.message ?? "演示模式：人物志已更新"
                await load()
                return
            }
            let modelLabel = provider == "gemini" ? "Gemini" : "Codex"
            statusNote = altView
                ? "家里 Mac 正在用 \(modelLabel) 生成第二视角，约需 30–60 秒…"
                : "家里 Mac 正在用 \(modelLabel) 整理你的人物志，约需 30–60 秒…"
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            startJobPolling(targetJobID: resp.job?.job_id ?? resp.job_id)
        } catch {
            guard startEpoch == MoloReviewCache.epoch else { return }
            generating = false
            errorMsg = friendlyError(error.localizedDescription)
        }
    }

    private func startJobPolling(targetJobID: String?) {
        pollTask?.cancel()
        let startEpoch = MoloReviewCache.epoch
        pollTask = Task { @MainActor [weak self] in
            var ticks = 0
            while let self, !Task.isCancelled, startEpoch == MoloReviewCache.epoch, !DemoV5.on, ticks < 135 {
                ticks += 1
                try? await Task.sleep(nanoseconds: 2_500_000_000)
                guard !Task.isCancelled, startEpoch == MoloReviewCache.epoch else { return }
                if let resp = try? await MoloAPI.get("/v1/molo/jobs", as: MoloJobsResp.self, timeout: 8, allowDemo: false, cacheResponse: false),
                   let jobs = resp.jobs {
                    let match: MoloJobItem? = {
                        if let jid = targetJobID {
                            return jobs.first(where: { $0.job_id == jid })
                        }
                        return jobs.first(where: { $0.kind == "self_mirror" })
                    }()
                    if let job = match {
                        if job.status == "done" {
                            self.generating = false
                            self.statusNote = nil
                            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
                            await self.load()
                            return
                        } else if job.status != "running" {
                            self.generating = false
                            self.statusNote = nil
                            self.errorMsg = self.friendlyError(job.error ?? "人物志未能完成，请稍后重试")
                            return
                        }
                    } else if ticks > 4 {
                        self.generating = false
                        self.statusNote = nil
                        await self.load()
                        return
                    }
                } else if ServerLink.shared.active == nil {
                    self.generating = false
                    self.statusNote = "连接已断开，重连后自动同步最新人物志"
                    return
                }
            }
            if let self {
                self.generating = false
                await self.load()
            }
        }
    }

    private func friendlyError(_ raw: String) -> String {
        switch raw {
        case "insufficient_data": return "有效复盘天数还不够，积累满 7 天即可试看，满 15 天可手动生成上月正式篇"
        case "month_not_finished": return "该自然月尚未结束，当月请使用「试看近 30 天快照」"
        case "base_mirror_missing": return "请先生成主视角人物志，再切换第二视角"
        case "gemini_disabled": return "家里 Mac 未启用 Gemini 第二视角，请先在服务端开启后再试"
        case "quota_exhausted", "deferred_quota": return "今日模型配额已用完，明天再生成人物志"
        case "alt_view_stale", "conflict_or_fenced": return "主视角人物志已更新，请重新点击「换个视角读我」"
        case "privacy_changed", "superseded_privacy_changed": return "期间隐私或排除标记发生了变更，请重试生成"
        default: return raw
        }
    }
}

// MARK: - 「总结 → 周期」顶部独立入口卡片

@MainActor
struct MoloMirrorEntryCard: View {
    @ObservedObject var vm: MoloMirrorVM
    let onOpen: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "person.crop.circle.badge.sparkles")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(V5.accent)
                Text("AI 眼里的你")
                    .font(.system(size: 16, weight: .bold))
                    .foregroundStyle(V5.ink)
                if let rec = vm.featuredRecord, let p = rec.portrait {
                    Text(p.rhythm_tag)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(V5.accent)
                        .padding(.horizontal, 8).padding(.vertical, 2.5)
                        .background(V5.accentSoft, in: Capsule())
                }
                Spacer()
                if let rec = vm.featuredRecord {
                    Text(rec.shortBadge)
                        .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                        .foregroundStyle(V5.sub)
                }
            }

            if vm.generating, let note = vm.statusNote {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(note).font(.system(size: 12.5)).foregroundStyle(V5.sub)
                }
                .padding(.vertical, 4)
            } else if let rec = vm.featuredRecord, let p = rec.portrait {
                Button(action: onOpen) {
                    VStack(alignment: .leading, spacing: 9) {
                        Text(p.one_liner)
                            .font(.system(size: 13.5))
                            .foregroundStyle(V5.ink.opacity(0.9))
                            .lineSpacing(3)
                            .lineLimit(3)
                            .multilineTextAlignment(.leading)

                        if let m = rec.metrics {
                            HStack(spacing: 12) {
                                miniMetric(label: "工作占比", val: m.work_ratio_pct.map { "\($0)%" } ?? "—")
                                miniMetric(label: "日均发言", val: m.avg_daily_speech_min.map { "\(Int($0.rounded()))分" } ?? "—")
                                miniMetric(label: "周均承诺", val: m.weekly_explicit_todos.map { String(format: "%.1f项", $0) } ?? "—")
                                Spacer()
                                HStack(spacing: 2) {
                                    Text("阅读人物志")
                                    Image(systemName: "chevron.right").font(.system(size: 10.5, weight: .semibold))
                                }
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(V5.accent)
                            }
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            } else {
                let rd = vm.readiness
                let active30 = rd?.active_days_30d ?? 0
                let autoNeed = rd?.min_monthly_auto_days ?? 20
                let canSnap = rd?.can_generate_snapshot ?? false
                let canPrev = rd?.can_generate_prev_monthly ?? false
                VStack(alignment: .leading, spacing: 9) {
                    Button(action: onOpen) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("每月一篇以「人」为中心的人物志：不打总分、不写工作流水账，连贯读完再展开日期原话核验。")
                                .font(.system(size: 13)).foregroundStyle(V5.sub).lineSpacing(2.5)
                                .multilineTextAlignment(.leading)
                            HStack(spacing: 4) {
                                Text("近 30 天已累计 \(active30)/\(autoNeed) 个有效复盘日")
                                    .font(.system(size: 12, weight: .medium).monospacedDigit())
                                    .foregroundStyle(V5.sub)
                                Spacer()
                                Text("详情")
                                    .font(.system(size: 11.5, weight: .medium))
                                    .foregroundStyle(V5.accent)
                                Image(systemName: "chevron.right")
                                    .font(.system(size: 10, weight: .semibold))
                                    .foregroundStyle(V5.accent)
                            }
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)

                    if canPrev || canSnap {
                        HStack(spacing: 8) {
                            if canPrev, let prevKey = rd?.prev_month_key {
                                Button {
                                    Task { await vm.generate(kind: "monthly", month: prevKey, provider: "codex") }
                                } label: {
                                    Text("生成上月正式篇")
                                        .font(.system(size: 12.5, weight: .semibold))
                                        .foregroundStyle(.white)
                                        .padding(.horizontal, 12).padding(.vertical, 6)
                                        .background(V5.accent, in: Capsule())
                                }
                                .buttonStyle(.plain)
                            }
                            if canSnap {
                                Button {
                                    Task { await vm.generate(kind: "snapshot", provider: "codex") }
                                } label: {
                                    Text("试看人物志")
                                        .font(.system(size: 12.5, weight: .semibold))
                                        .foregroundStyle(canPrev ? V5.accent : .white)
                                        .padding(.horizontal, 12).padding(.vertical, 6)
                                        .background(canPrev ? V5.accentSoft : V5.accent, in: Capsule())
                                }
                                .buttonStyle(.plain)
                            }
                            Spacer()
                        }
                    } else {
                        Text("满 \(rd?.min_snapshot_days ?? 7) 天解锁试看")
                            .font(.system(size: 11.5)).foregroundStyle(V5.faint)
                    }
                }
            }

            if let err = vm.errorMsg {
                Text(err).font(.system(size: 12)).foregroundStyle(V5.red)
            }
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(20)
    }

    private func miniMetric(label: String, val: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(val).font(.system(size: 13, weight: .bold).monospacedDigit()).foregroundStyle(V5.ink)
            Text(label).font(.system(size: 10.5)).foregroundStyle(V5.faint)
        }
    }
}

// MARK: - 人物志完整阅读页（封面 + 三客观刻度 + 连贯四段正文 + 底部统一折叠佐证）

@MainActor
struct MoloMirrorSheet: View {
    @ObservedObject var vm: MoloMirrorVM
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var app: AppModel

    @State private var selectedKey: String = ""
    @State private var showAltView: Bool = false
    @State private var evidenceExpanded: Bool = false
    @State private var copiedShare: Bool = false

    private var currentRecord: MoloMirrorRecord? {
        if !selectedKey.isEmpty, let hit = vm.allRecords.first(where: { $0.mirror_key == selectedKey }) {
            return hit
        }
        return vm.featuredRecord
    }

    private var activePortrait: MoloMirrorPortrait? {
        guard let rec = currentRecord else { return nil }
        if showAltView, let alt = rec.alt_portrait { return alt }
        return rec.portrait
    }

    private var activeProviderName: String {
        guard let rec = currentRecord else { return "Codex" }
        let p = (showAltView && rec.alt_portrait != nil) ? (rec.alt_provider ?? "gemini") : rec.provider
        return p == "gemini" ? "Gemini" : "Codex"
    }

    private var alternateProviderCode: String {
        guard let rec = currentRecord else { return "gemini" }
        return rec.provider == "codex" ? "gemini" : "codex"
    }

    private var alternateProviderLabel: String {
        alternateProviderCode == "gemini" ? "Gemini" : "Codex"
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if vm.allRecords.count > 1 {
                        periodSwitcher
                    }
                    if vm.generating, let note = vm.statusNote {
                        HStack(spacing: 8) {
                            ProgressView().controlSize(.small)
                            Text(note).font(.system(size: 13)).foregroundStyle(V5.sub)
                        }
                        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .porcelain(16)
                    }
                    if let err = vm.errorMsg {
                        Button { vm.errorMsg = nil } label: {
                            HStack {
                                Text(err).font(.system(size: 12.5)).foregroundStyle(V5.red)
                                Spacer()
                                Image(systemName: "xmark").font(.system(size: 10.5, weight: .bold)).foregroundStyle(V5.red.opacity(0.7))
                            }
                            .padding(11).frame(maxWidth: .infinity, alignment: .leading)
                            .background(V5.redSoft, in: RoundedRectangle(cornerRadius: 12))
                        }
                        .buttonStyle(.plain)
                    }

                    if let rec = currentRecord, let portrait = activePortrait {
                        coverCard(rec: rec, portrait: portrait)
                        if rec.alt_portrait != nil {
                            Picker("观察视角", selection: $showAltView) {
                                Text("\(rec.provider == "gemini" ? "Gemini" : "Codex") 主视角").tag(false)
                                Text("\((rec.alt_provider ?? "gemini") == "gemini" ? "Gemini" : "Codex") 另一视角").tag(true)
                            }
                            .pickerStyle(.segmented)
                        }
                        proseCard(portrait: portrait)
                        if !portrait.evidences.isEmpty {
                            evidenceDrawer(portrait: portrait)
                        }
                        footerFootnote(rec: rec)
                    } else {
                        emptyCard
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
            }
            .background(V5Background())
            .navigationTitle("AI 眼里的你")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("完成") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        if let rec = currentRecord, rec.portrait != nil {
                            Button {
                                Task {
                                    await vm.generate(
                                        kind: rec.kind,
                                        month: rec.isMonthly ? rec.month_key : nil,
                                        provider: alternateProviderCode,
                                        altView: true
                                    )
                                }
                            } label: {
                                Label("换个视角读我（\(alternateProviderLabel)）", systemImage: "sparkles.rectangle.stack")
                            }
                        }
                        if vm.readiness?.can_generate_snapshot == true {
                            Button {
                                Task { await vm.generate(kind: "snapshot", provider: "codex") }
                            } label: {
                                Label("刷新近 30 天试看快照", systemImage: "arrow.clockwise")
                            }
                        }
                        if let rd = vm.readiness, rd.can_generate_prev_monthly {
                            Button {
                                Task { await vm.generate(kind: "monthly", month: rd.prev_month_key, provider: "codex") }
                            } label: {
                                Label("生成 \(rd.prev_month_key) 正式人物志", systemImage: "calendar.badge.plus")
                            }
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                    .disabled(vm.generating)
                }
            }
            .onAppear {
                if selectedKey.isEmpty, let first = vm.featuredRecord {
                    selectedKey = first.mirror_key
                }
                Task { await vm.load() }
            }
            .onChange(of: app.daySession) { _, _ in
                dismiss()
            }
            .onChange(of: selectedKey) { _, _ in
                showAltView = false
                evidenceExpanded = false
            }
        }
    }

    private var periodSwitcher: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(vm.allRecords) { rec in
                    let active = rec.mirror_key == currentRecord?.mirror_key
                    Button {
                        selectedKey = rec.mirror_key
                    } label: {
                        Text(rec.shortBadge)
                            .font(.system(size: 12.5, weight: active ? .semibold : .medium).monospacedDigit())
                            .foregroundStyle(active ? .white : V5.ink)
                            .padding(.horizontal, 12).padding(.vertical, 6)
                            .background(active ? V5.accent : V5.card, in: Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private func coverCard(rec: MoloMirrorRecord, portrait: MoloMirrorPortrait) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                Text(portrait.rhythm_tag)
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(V5.accent)
                    .padding(.horizontal, 10).padding(.vertical, 4)
                    .background(V5.accentSoft, in: Capsule())
                Text(rec.isMonthly ? "\(rec.month_key) 正式归档" : "试看快照 · 不计环比")
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(V5.sub)
                Spacer()
                Text(activeProviderName)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(activeProviderName == "Gemini" ? V5.green : V5.sub)
                    .padding(.horizontal, 7).padding(.vertical, 2.5)
                    .background(activeProviderName == "Gemini" ? V5.greenSoft : V5.cardSoft, in: Capsule())
            }

            if let note = portrait.rhythm_note, !note.isEmpty {
                Text(note)
                    .font(.system(size: 12.5)).foregroundStyle(V5.sub)
            }

            Text(portrait.one_liner)
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(V5.ink)
                .lineSpacing(4.5)
                .fixedSize(horizontal: false, vertical: true)

            if let m = rec.metrics {
                Divider().opacity(0.45)
                HStack(spacing: 10) {
                    metricTile(
                        title: "精力投向",
                        value: m.work_ratio_pct.map { "\($0)%" } ?? "不足",
                        sub: "工作发言占比",
                        delta: rec.isMonthly ? formatIntDelta(m.deltas?.work_ratio_pct, unit: "%") : nil
                    )
                    metricTile(
                        title: "表达强度",
                        value: m.avg_daily_speech_min.map { "\(Int($0.rounded()))分" } ?? "不足",
                        sub: "日均开口时长",
                        delta: rec.isMonthly ? formatDoubleDelta(m.deltas?.avg_daily_speech_min, unit: "分") : nil
                    )
                    metricTile(
                        title: "承诺密度",
                        value: m.weekly_explicit_todos.map { String(format: "%.1f项", $0) } ?? "不足",
                        sub: "周均显式承诺",
                        delta: rec.isMonthly ? formatDoubleDelta(m.deltas?.weekly_explicit_todos, unit: "项") : nil
                    )
                }
            }

            HStack(spacing: 10) {
                let trimmedShare = portrait.share_summary.trimmingCharacters(in: .whitespacesAndNewlines)
                if !trimmedShare.isEmpty {
                    Button {
                        UIPasteboard.general.string = trimmedShare
                        UIImpactFeedbackGenerator(style: .light).impactOccurred()
                        copiedShare = true
                        Task { @MainActor in
                            try? await Task.sleep(nanoseconds: 2_000_000_000)
                            copiedShare = false
                        }
                    } label: {
                        Label(copiedShare ? "已复制脱敏侧写" : "复制给其他 AI",
                              systemImage: copiedShare ? "checkmark" : "doc.on.doc")
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(copiedShare ? V5.green : V5.accent)
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(copiedShare ? V5.greenSoft : V5.accentSoft, in: Capsule())
                    }
                    .buttonStyle(.plain)
                }

                Spacer()
                Text("\(rec.start_date) ~ \(rec.end_date) · \(rec.active_days) 天")
                    .font(.system(size: 11).monospacedDigit())
                    .foregroundStyle(V5.faint)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(22)
    }

    private func metricTile(title: String, value: String, sub: String, delta: String?) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.system(size: 11, weight: .medium)).foregroundStyle(V5.sub)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.system(size: 17, weight: .bold).monospacedDigit()).foregroundStyle(V5.ink)
                if let delta {
                    Text(delta).font(.system(size: 10.5, weight: .semibold).monospacedDigit()).foregroundStyle(V5.sub)
                }
            }
            Text(sub).font(.system(size: 10)).foregroundStyle(V5.faint)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12))
    }

    private func proseCard(portrait: MoloMirrorPortrait) -> some View {
        VStack(alignment: .leading, spacing: 18) {
            ForEach(Array(portrait.sections.enumerated()), id: \.element.id) { idx, sec in
                VStack(alignment: .leading, spacing: 6) {
                    Text("\(chineseOrdinal(idx))、\(sec.title)")
                        .font(.system(size: 14.5, weight: .bold))
                        .foregroundStyle(V5.ink)
                    Text(sec.body)
                        .font(.system(size: 15))
                        .foregroundStyle(V5.ink.opacity(0.9))
                        .lineSpacing(5)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if idx < portrait.sections.count - 1 {
                    Divider().opacity(0.4)
                }
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(22)
    }

    private func evidenceDrawer(portrait: MoloMirrorPortrait) -> some View {
        let titleMap = Dictionary(uniqueKeysWithValues: portrait.sections.map { ($0.key, $0.title) })
        return DisclosureGroup(isExpanded: $evidenceExpanded) {
            VStack(alignment: .leading, spacing: 10) {
                ForEach(portrait.evidences) { ev in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 6) {
                            if !ev.date.isEmpty {
                                Text(ev.date)
                                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
                                    .foregroundStyle(V5.accent)
                            }
                            if let secTitle = titleMap[ev.section] {
                                Text(secTitle)
                                    .font(.system(size: 11))
                                    .foregroundStyle(V5.sub)
                            }
                        }
                        Text(ev.fact)
                            .font(.system(size: 13.5))
                            .foregroundStyle(V5.ink.opacity(0.9))
                            .lineSpacing(3)
                            .fixedSize(horizontal: false, vertical: true)
                        if let c = ev.counter, !c.isEmpty {
                            Text("反例：\(c)")
                                .font(.system(size: 12.5))
                                .foregroundStyle(V5.sub)
                                .padding(.top, 1)
                        }
                    }
                    .padding(.vertical, 4)
                    if ev.id != portrait.evidences.last?.id {
                        Divider().opacity(0.35)
                    }
                }
            }
            .padding(.top, 8)
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "text.quote").font(.system(size: 13)).foregroundStyle(V5.accent)
                Text("佐证依据与反例（\(portrait.evidences.count) 条）")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(V5.ink)
            }
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(18)
    }

    private func footerFootnote(rec: MoloMirrorRecord) -> some View {
        Text(rec.isMonthly
             ? "本篇为独立自然月归档，生成时仅读取当月原始复盘与客观行为统计，绝不回流往期推断，也不作为下期输入。"
             : "本篇为近 30 天试看快照（不占月度归档、不参与环比）；每逢自然月满 20 个有效复盘日后，次月初自动生成正式月度人物志。")
            .font(.system(size: 11.5))
            .foregroundStyle(V5.faint)
            .lineSpacing(3)
            .padding(.horizontal, 4)
    }

    private var emptyCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("还没有生成「AI 眼里的你」").font(.system(size: 16, weight: .bold)).foregroundStyle(V5.ink)
            Text("满 7 个有效复盘日即可先试看近 30 天快照；满 20 个有效日后，每月初自动生成上个完整自然月的正式人物志。")
                .font(.system(size: 13.5)).foregroundStyle(V5.sub).lineSpacing(3)
            if let rd = vm.readiness, rd.can_generate_prev_monthly {
                Button {
                    Task { await vm.generate(kind: "monthly", month: rd.prev_month_key, provider: "codex") }
                } label: {
                    Text("生成 \(rd.prev_month_key) 正式人物志")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(maxWidth: .infinity).padding(.vertical, 11)
                        .background(V5.accent, in: RoundedRectangle(cornerRadius: 13))
                }
                .buttonStyle(.plain)
            }
            if vm.readiness?.can_generate_snapshot == true {
                Button {
                    Task { await vm.generate(kind: "snapshot", provider: "codex") }
                } label: {
                    let hasPrev = vm.readiness?.can_generate_prev_monthly == true
                    Text("立即生成近 30 天试看快照")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(hasPrev ? V5.accent : .white)
                        .frame(maxWidth: .infinity).padding(.vertical, 11)
                        .background(hasPrev ? V5.accentSoft : V5.accent, in: RoundedRectangle(cornerRadius: 13))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(18).frame(maxWidth: .infinity, alignment: .leading).porcelain(20)
    }

    private func chineseOrdinal(_ i: Int) -> String {
        ["一", "二", "三", "四", "五", "六"][safe: i] ?? "\(i + 1)"
    }

    private func formatIntDelta(_ v: Int?, unit: String) -> String? {
        guard let v else { return nil }
        return v == 0 ? "持平" : (v > 0 ? "+\(v)\(unit)" : "\(v)\(unit)")
    }

    private func formatDoubleDelta(_ v: Double?, unit: String) -> String? {
        guard let v else { return nil }
        if abs(v) < 0.05 { return "持平" }
        let s = String(format: "%.1f", abs(v))
        return v > 0 ? "+\(s)\(unit)" : "-\(s)\(unit)"
    }
}

private extension Array {
    subscript(safe index: Int) -> Element? {
        indices.contains(index) ? self[index] : nil
    }
}
