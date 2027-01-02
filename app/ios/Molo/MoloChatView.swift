import SwiftUI
import UIKit

// MARK: - v1.4.2 单篇每日复盘追问（方案 C 无状态上下文重建 + Codex / Gemini 双模型可选）

struct MoloChatTarget: Identifiable, Equatable {
    let date: String
    let stage: String
    var id: String { "\(date):\(stage)" }
}

struct MoloChatQuota: Codable, Equatable {
    let date: String
    let used: Int
    let limit: Int
    let remaining: Int
    let codex_used: Int?
    let gemini_used: Int?
}

struct MoloChatMessage: Codable, Identifiable, Equatable {
    let msg_id: String
    let role: String
    let provider: String
    let content: String
    let job_id: String?
    let job_status: String?
    let created_ms: Int
    var id: String { msg_id }
}

struct MoloChatJob: Codable, Equatable {
    let job_id: String
    let session_id: String
    let date: String
    let stage: String
    let provider: String
    let status: String
    let error_code: String?
    let error_msg: String?
    let created_ms: Int
    let started_ms: Int?
    let finished_ms: Int?

    var isInFlight: Bool { status == "queued" || status == "running" }
}

struct MoloChatSessionResp: Codable {
    let ok: Bool?
    let session_id: String?
    let date: String?
    let stage: String?
    let has_review: Bool?
    let review_revision: String?
    let current_review_revision: String?
    let review_outdated: Bool?
    let messages: [MoloChatMessage]?
    let active_job: MoloChatJob?
    let quota: MoloChatQuota?
}

struct MoloChatSubmitResp: Codable {
    let ok: Bool?
    let deduped: Bool?
    let session_id: String?
    let job: MoloChatJob?
    let user_message: MoloChatMessage?
    let quota: MoloChatQuota?
}

struct MoloChatJobResp: Codable {
    let ok: Bool?
    let job: MoloChatJob?
    let reply_message: MoloChatMessage?
    let quota: MoloChatQuota?
}

struct MoloChatClearResp: Codable {
    let ok: Bool?
    let cleared: Bool?
}

private struct MoloChatDraftRecord: Codable {
    var text: String
    var pendingRequestID: String?
    var pendingRequestText: String?
    var pendingRequestProvider: String?
}

@MainActor
final class MoloChatVM: ObservableObject {
    let date: String
    let stage: String

    @Published var messages: [MoloChatMessage] = []
    @Published var activeJob: MoloChatJob?
    @Published var quota: MoloChatQuota?
    @Published var reviewOutdated = false
    @Published var hasReview = true
    @Published var loading = false
    @Published var submitting = false
    @Published var errorMsg: String?
    @Published var copiedMsgID: String?

    private var sessionPath: String { "/v1/molo/chat/session?date=\(date)&stage=\(stage)" }
    private var draftCacheKey: String { "chat_draft_\(date)_\(stage)" }
    private var pollTask: Task<Void, Never>?
    private var pendingRequestID: String?
    private var pendingRequestText: String?
    private var pendingRequestProvider: String?
    private var loadGen: UInt64 = 0

    init(date: String, stage: String) {
        self.date = date
        self.stage = stage
        if DemoV5.on {
            self.quota = MoloChatQuota(date: date, used: 1, limit: 10, remaining: 9, codex_used: 1, gemini_used: 0)
            self.hasReview = true
        } else if let cached = MoloAPI.cached(sessionPath, as: MoloChatSessionResp.self) {
            self.applySession(cached)
        }
    }

    deinit {
        pollTask?.cancel()
    }

    func loadDraft() -> String {
        guard !DemoV5.on, let raw = MoloReviewCache.loadRaw(draftCacheKey),
              let rec = try? JSONDecoder().decode(MoloChatDraftRecord.self, from: raw) else {
            return ""
        }
        pendingRequestID = rec.pendingRequestID
        pendingRequestText = rec.pendingRequestText
        pendingRequestProvider = rec.pendingRequestProvider
        return rec.text
    }

    func saveDraft(_ text: String) {
        guard !DemoV5.on else { return }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed != pendingRequestText {
            pendingRequestID = nil
            pendingRequestText = nil
            pendingRequestProvider = nil
        }
        persistDraftRecord(text: text)
    }

    private func persistDraftRecord(text: String) {
        guard !DemoV5.on else { return }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty && pendingRequestID == nil {
            MoloReviewCache.remove(draftCacheKey)
            return
        }
        let rec = MoloChatDraftRecord(
            text: text,
            pendingRequestID: pendingRequestID,
            pendingRequestText: pendingRequestText,
            pendingRequestProvider: pendingRequestProvider
        )
        if let data = try? JSONEncoder().encode(rec) {
            MoloReviewCache.saveRaw(draftCacheKey, data: data)
        }
    }

    func resetForSessionSwitch() {
        loadGen &+= 1
        pausePolling()
        messages = []
        activeJob = nil
        quota = nil
        reviewOutdated = false
        errorMsg = nil
        pendingRequestID = nil
        pendingRequestText = nil
        pendingRequestProvider = nil
    }

    private func applySession(_ r: MoloChatSessionResp) {
        if let msgs = r.messages { messages = msgs }
        activeJob = (r.active_job?.isInFlight == true) ? r.active_job : nil
        if let q = r.quota { quota = q }
        reviewOutdated = r.review_outdated ?? false
        hasReview = r.has_review ?? true
    }

    func loadSession(resumePolling: Bool = true) async {
        if DemoV5.on { return }
        loadGen &+= 1
        let gen = loadGen
        let startEpoch = MoloReviewCache.epoch
        let startToken = Config.token
        loading = true
        defer { if gen == loadGen { loading = false } }
        do {
            // 关闭自动落盘，待 loadGen / epoch / 配对 token 全部核验通过后再写入，防止清空或换绑后旧 GET 复活磁盘缓存
            let r = try await MoloAPI.get(sessionPath, as: MoloChatSessionResp.self, timeout: 12, allowDemo: false, cacheResponse: false)
            guard gen == loadGen, startEpoch == MoloReviewCache.epoch, !startToken.isEmpty, Config.token == startToken, !DemoV5.on else { return }
            if let encoded = try? JSONEncoder().encode(r) {
                MoloReviewCache.save(sessionPath, data: encoded)
            }
            applySession(r)
            errorMsg = nil
            if resumePolling, let j = activeJob, j.isInFlight {
                startPolling(jobID: j.job_id)
            }
        } catch {
            guard gen == loadGen, startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
            // 仅在首次空态加载失败时回退磁盘缓存，绝不在终态刷新失败时用旧缓存复活已结束的 running 任务
            if resumePolling && messages.isEmpty && activeJob == nil,
               let cached = MoloAPI.cached(sessionPath, as: MoloChatSessionResp.self) {
                applySession(cached)
            }
            if ServerLink.shared.active != nil {
                errorMsg = "加载追问历史失败：\(friendlyError(error.localizedDescription))"
            }
        }
    }

    func send(question rawQuestion: String, provider: String, currentDraft: () -> String) async -> Bool {
        let q = rawQuestion.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !submitting, activeJob == nil else { return false }
        errorMsg = nil

        if DemoV5.on {
            await sendDemo(question: q, provider: provider)
            return true
        }

        guard ServerLink.shared.active != nil else {
            errorMsg = "家里 Mac 暂未连接，已为你保留草稿，连上后再手动发送"
            return false
        }

        submitting = true
        defer { submitting = false }

        // 同一句 + 同模型弱网重试沿用同一个 request_id，切模型或改文本时换新 ID
        let reqID: String
        if pendingRequestText == q, pendingRequestProvider == provider, let existing = pendingRequestID {
            reqID = existing
        } else {
            reqID = "req-\(UUID().uuidString.prefix(16).lowercased())"
            pendingRequestID = reqID
            pendingRequestText = q
            pendingRequestProvider = provider
            persistDraftRecord(text: rawQuestion)
        }

        let startEpoch = MoloReviewCache.epoch
        do {
            let resp = try await MoloAPI.post(
                "/v1/molo/chat/messages",
                json: [
                    "date": date,
                    "stage": stage,
                    "provider": provider,
                    "question": q,
                    "request_id": reqID,
                ],
                as: MoloChatSubmitResp.self,
                timeout: 15,
                allowDemo: false,
                markEpoch: startEpoch
            )
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return false }
            pendingRequestID = nil
            pendingRequestText = nil
            pendingRequestProvider = nil
            if currentDraft() == rawQuestion {
                MoloReviewCache.remove(draftCacheKey)
            } else {
                persistDraftRecord(text: currentDraft())
            }
            if let msg = resp.user_message, !messages.contains(where: { $0.msg_id == msg.msg_id }) {
                messages.append(msg)
            }
            if let qInfo = resp.quota { quota = qInfo }
            if let job = resp.job {
                activeJob = job.isInFlight ? job : nil
                if job.isInFlight {
                    startPolling(jobID: job.job_id)
                } else {
                    await loadSession(resumePolling: false)
                }
            }
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            return true
        } catch {
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return false }
            let rawErr = error.localizedDescription
            if rawErr == "review_revision_changed" {
                reviewOutdated = true
                pendingRequestID = nil
                pendingRequestText = nil
                pendingRequestProvider = nil
                persistDraftRecord(text: currentDraft())
            } else if rawErr == "idempotency_conflict" {
                pendingRequestID = nil
                pendingRequestText = nil
                pendingRequestProvider = nil
                persistDraftRecord(text: currentDraft())
            }
            errorMsg = friendlyError(rawErr)
            return false
        }
    }

    private func sendDemo(question: String, provider: String) async {
        let now = nowMs()
        let jid = "demo_\(UUID().uuidString.prefix(8))"
        let uMsg = MoloChatMessage(msg_id: "u_\(now)", role: "user", provider: provider, content: question, job_id: jid, job_status: "running", created_ms: now)
        messages.append(uMsg)
        activeJob = MoloChatJob(
            job_id: jid, session_id: "demo", date: date, stage: stage, provider: provider,
            status: "running", error_code: nil, error_msg: nil, created_ms: now, started_ms: now, finished_ms: nil
        )
        try? await Task.sleep(nanoseconds: 900_000_000)
        guard activeJob?.job_id == jid else { return }
        let label = provider == "gemini" ? "Gemini" : "Codex"
        let replyText = stage == "work_base"
            ? "【演示 · \(label)】结合本篇工作复盘来看，建议明天先用 2 分钟复述对方的核心顾虑，再把交付日期拆成「确认标准 → 首样交付」两步，这样既保住排期又避免对方进入防守姿态。"
            : "【演示 · \(label)】结合本篇生活复盘来看，当时对方更在意的是被理解和陪伴，而不是立刻解决具体琐事；下次可以先接住情绪，再商量具体安排。"
        if let idx = messages.firstIndex(where: { $0.msg_id == uMsg.msg_id }) {
            messages[idx] = MoloChatMessage(msg_id: uMsg.msg_id, role: "user", provider: provider, content: question, job_id: jid, job_status: "done", created_ms: now)
        }
        let aMsg = MoloChatMessage(msg_id: "a_\(nowMs())", role: "assistant", provider: provider, content: replyText, job_id: jid, job_status: "done", created_ms: nowMs())
        messages.append(aMsg)
        activeJob = nil
        if let q = quota {
            quota = MoloChatQuota(date: q.date, used: q.used + 1, limit: q.limit, remaining: max(0, q.remaining - 1), codex_used: q.codex_used, gemini_used: q.gemini_used)
        }
    }

    func startPolling(jobID: String) {
        guard !DemoV5.on else { return }
        pollTask?.cancel()
        let startEpoch = MoloReviewCache.epoch
        pollTask = Task { @MainActor [weak self] in
            while let self, !Task.isCancelled, !DemoV5.on, startEpoch == MoloReviewCache.epoch {
                do {
                    let r = try await MoloAPI.get(
                        "/v1/molo/chat/job?job_id=\(jobID)",
                        as: MoloChatJobResp.self,
                        timeout: 10,
                        allowDemo: false,
                        cacheResponse: false
                    )
                    guard !Task.isCancelled, startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
                    if let qInfo = r.quota { self.quota = qInfo }
                    guard let j = r.job else {
                        self.activeJob = nil
                        return
                    }
                    if j.isInFlight {
                        self.activeJob = j
                    } else {
                        self.activeJob = nil
                        if j.status == "done" {
                            if let reply = r.reply_message, !self.messages.contains(where: { $0.msg_id == reply.msg_id }) {
                                self.messages.append(reply)
                            }
                            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
                            await self.loadSession(resumePolling: false)
                        } else if j.status == "canceled" {
                            self.errorMsg = "已取消本次追问"
                            await self.loadSession(resumePolling: false)
                        } else {
                            let code = j.error_code ?? ""
                            if code == "review_revision_changed" {
                                self.reviewOutdated = true
                            }
                            self.errorMsg = self.friendlyError(j.error_msg ?? (code.isEmpty ? "追问未完成" : code))
                            await self.loadSession(resumePolling: false)
                        }
                        return
                    }
                } catch is CancellationError {
                    return
                } catch let srvErr as Server.Failure {
                    // 仅对明确终态错误（404/403/401/400/业务终态）终止轮询；临时 500/502/503/504 继续重试
                    guard !Task.isCancelled, startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
                    let desc = srvErr.localizedDescription
                    let isTransient5xx = desc.contains("（500）") || desc.contains("（502）") || desc.contains("（503）") || desc.contains("（504）")
                    if !isTransient5xx {
                        self.activeJob = nil
                        self.errorMsg = self.friendlyError(desc)
                        return
                    }
                    if ServerLink.shared.active == nil { return }
                } catch {
                    // 弱网断连不判失败，等待恢复后继续轮询
                    if ServerLink.shared.active == nil {
                        return
                    }
                }
                try? await Task.sleep(nanoseconds: 1_500_000_000)
            }
        }
    }

    func pausePolling() {
        pollTask?.cancel()
        pollTask = nil
    }

    func resumeOnActive() {
        guard !DemoV5.on else { return }
        if let j = activeJob, j.isInFlight {
            startPolling(jobID: j.job_id)
        } else {
            Task { await loadSession(resumePolling: true) }
        }
    }

    func cancelActiveJob() async {
        guard let j = activeJob else { return }
        if DemoV5.on {
            activeJob = nil
            return
        }
        pausePolling()
        let startEpoch = MoloReviewCache.epoch
        do {
            let resp = try await MoloAPI.post(
                "/v1/molo/chat/cancel",
                json: ["job_id": j.job_id],
                as: MoloChatJobResp.self,
                timeout: 10,
                allowDemo: false,
                markEpoch: startEpoch
            )
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
            if let qInfo = resp.quota { quota = qInfo }
            if let srvJob = resp.job {
                if srvJob.isInFlight {
                    activeJob = srvJob
                    startPolling(jobID: srvJob.job_id)
                } else {
                    activeJob = nil
                    if srvJob.status == "done" {
                        errorMsg = nil
                    } else if srvJob.status == "canceled" {
                        errorMsg = "已取消本次追问"
                    } else {
                        errorMsg = friendlyError(srvJob.error_msg ?? srvJob.error_code ?? "追问未完成")
                    }
                    await loadSession(resumePolling: false)
                }
            } else {
                activeJob = nil
                await loadSession(resumePolling: false)
            }
        } catch {
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
            errorMsg = "取消请求失败：\(friendlyError(error.localizedDescription))"
            if activeJob?.isInFlight == true {
                startPolling(jobID: j.job_id)
            }
        }
    }

    func clearHistory() async {
        if DemoV5.on {
            messages = []
            activeJob = nil
            errorMsg = nil
            return
        }
        let hadJob = activeJob
        pausePolling()
        let startEpoch = MoloReviewCache.epoch
        do {
            _ = try await MoloAPI.post(
                "/v1/molo/chat/clear",
                json: ["date": date, "stage": stage],
                as: MoloChatClearResp.self,
                timeout: 12,
                allowDemo: false,
                markEpoch: startEpoch
            )
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
            // 立即使旧 GET 失效并删除本地会话缓存，防止后续弱网回退把已清空内容复活
            loadGen &+= 1
            MoloReviewCache.remove(sessionPath)
            pendingRequestID = nil
            pendingRequestText = nil
            pendingRequestProvider = nil
            messages = []
            activeJob = nil
            reviewOutdated = false
            errorMsg = nil
            await loadSession(resumePolling: false)
        } catch {
            guard startEpoch == MoloReviewCache.epoch, !DemoV5.on else { return }
            errorMsg = "清空失败：\(friendlyError(error.localizedDescription))"
            if let j = hadJob, j.isInFlight {
                activeJob = j
                startPolling(jobID: j.job_id)
            }
        }
    }

    func copyMessage(_ msg: MoloChatMessage) {
        UIPasteboard.general.string = msg.content
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        copiedMsgID = msg.msg_id
        let mid = msg.msg_id
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 1_800_000_000)
            if self?.copiedMsgID == mid { self?.copiedMsgID = nil }
        }
    }

    private func friendlyError(_ raw: String) -> String {
        switch raw {
        case "chat_quota_exceeded": return "今日追问次数已用完，明天自动恢复（不影响晚间自动复盘）"
        case "session_busy": return "上一条追问还在处理中，请稍候"
        case "review_stage_not_found": return "该篇复盘暂不存在，无法发起追问"
        case "review_revision_changed": return "原复盘已重新生成，请点右上角「清空本次对话」后基于新版继续追问"
        case "idempotency_conflict": return "请求状态已变化，请重新点击发送"
        case "job_not_found": return "该追问记录已不存在或已被清空"
        case "production_busy": return "家里 Mac 正在跑正式复盘，请几分钟后再试"
        default: return raw
        }
    }
}

@MainActor
struct MoloChatView: View {
    let date: String
    let stage: String

    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @EnvironmentObject private var app: AppModel
    @ObservedObject private var serverLink = ServerLink.shared
    @StateObject private var vm: MoloChatVM
    @AppStorage("moloChatProvider") private var provider = "codex"
    @State private var draft = ""
    @State private var confirmClear = false
    @FocusState private var inputFocused: Bool

    init(date: String, stage: String) {
        self.date = date
        self.stage = stage
        _vm = StateObject(wrappedValue: MoloChatVM(date: date, stage: stage))
    }

    private var isWork: Bool { stage == "work_base" }
    private var navTitle: String { isWork ? "追问工作复盘" : "追问生活复盘" }
    private var isOffline: Bool { !DemoV5.on && serverLink.active == nil }

    private var quickPrompts: [String] {
        if isWork {
            return [
                "今天哪些事其实还没真正推进落地？",
                "复盘里的沟通盲点，明天怎么说更稳妥？",
                "基于今天的内容，帮我列明天最优先的 3 件事",
            ]
        } else {
            return [
                "今天对话里有哪些表达容易引起误解？",
                "下次遇到类似场景，给我两句更舒服的替代表达",
                "把今天值得记住的细节提炼成 3 条要点",
            ]
        }
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                headerControls
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 12) {
                            statusBanners
                            if vm.messages.isEmpty && vm.activeJob == nil {
                                emptyStateCard
                            }
                            ForEach(vm.messages) { msg in
                                messageRow(msg).id(msg.id)
                            }
                            if let job = vm.activeJob {
                                activeJobBubble(job).id("active-job")
                            }
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                    }
                    .onChange(of: vm.messages.count) { _, _ in
                        if let last = vm.messages.last {
                            withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                        }
                    }
                    .onChange(of: vm.activeJob?.job_id) { _, jid in
                        if jid != nil {
                            withAnimation { proxy.scrollTo("active-job", anchor: .bottom) }
                        }
                    }
                }
            }
            .background(V5Background())
            .safeAreaInset(edge: .bottom) { inputBar }
            .navigationTitle(navTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("完成") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    if !vm.messages.isEmpty || vm.activeJob != nil {
                        Menu {
                            Button("清空本次对话", role: .destructive) { confirmClear = true }
                        } label: {
                            Image(systemName: "ellipsis.circle")
                        }
                    }
                }
            }
            .confirmationDialog("清空这条复盘下的全部追问记录？", isPresented: $confirmClear, titleVisibility: .visible) {
                Button("清空对话", role: .destructive) { Task { await vm.clearHistory() } }
                Button("取消", role: .cancel) {}
            } message: {
                Text("仅删除手机与 Mac 上的本次追问记录，不会改动原复盘、待办或经验库。")
            }
            .onAppear {
                draft = vm.loadDraft()
                Task { await vm.loadSession(resumePolling: true) }
            }
            .onDisappear {
                vm.pausePolling()
            }
            .onChange(of: draft) { _, val in
                vm.saveDraft(val)
            }
            .onChange(of: app.daySession) { _, _ in
                vm.resetForSessionSwitch()
                draft = ""
                dismiss()
            }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active {
                    vm.resumeOnActive()
                } else {
                    vm.pausePolling()
                }
            }
            .onChange(of: serverLink.active?.id) { _, newId in
                if newId != nil {
                    vm.resumeOnActive()
                }
            }
        }
    }

    private var headerControls: some View {
        VStack(spacing: 8) {
            Picker("模型", selection: $provider) {
                Text("Codex").tag("codex")
                Text("Gemini").tag("gemini")
            }
            .pickerStyle(.segmented)

            HStack(spacing: 6) {
                Text("\(date) · 仅基于本篇复盘（只读）")
                    .font(.system(size: 11.5)).foregroundStyle(V5.sub)
                    .lineLimit(1)
                Spacer()
                if let q = vm.quota {
                    Text("今日剩 \(q.remaining)/\(q.limit)")
                        .font(.system(size: 11, weight: .semibold).monospacedDigit())
                        .foregroundStyle(q.remaining > 0 ? V5.accent : V5.red)
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .background(q.remaining > 0 ? V5.accentSoft : V5.redSoft, in: Capsule())
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 10)
        .background(.ultraThinMaterial)
    }

    @ViewBuilder
    private var statusBanners: some View {
        if vm.reviewOutdated {
            HStack(spacing: 8) {
                Image(systemName: "clock.arrow.circlepath").font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.amber)
                Text("原复盘已重新生成，为防止新旧混用，请点右上角清空后基于新版继续追问")
                    .font(.system(size: 12)).foregroundStyle(V5.sub)
            }
            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(V5.amberSoft, in: RoundedRectangle(cornerRadius: 12))
        }
        if isOffline {
            HStack(spacing: 8) {
                Image(systemName: "icloud.slash").font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.sub)
                Text("Mac 暂未连接 · 可翻阅已缓存记录，输入内容会自动保存为草稿")
                    .font(.system(size: 12)).foregroundStyle(V5.sub)
            }
            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12))
        }
        if let err = vm.errorMsg {
            Button { vm.errorMsg = nil } label: {
                HStack(spacing: 8) {
                    Text(err).font(.system(size: 12.5, weight: .medium)).foregroundStyle(V5.red)
                        .multilineTextAlignment(.leading)
                    Spacer(minLength: 4)
                    Image(systemName: "xmark").font(.system(size: 10.5, weight: .bold)).foregroundStyle(V5.red.opacity(0.7))
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(V5.redSoft, in: RoundedRectangle(cornerRadius: 12))
            }
            .buttonStyle(.plain)
        }
    }

    private var emptyStateCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("点下面问题会先填入输入框，编辑后再发送（不自动扣额度）")
                .font(.system(size: 12.5)).foregroundStyle(V5.sub)
            ForEach(quickPrompts, id: \.self) { q in
                Button {
                    draft = q
                    inputFocused = true
                    UIImpactFeedbackGenerator(style: .light).impactOccurred()
                } label: {
                    HStack(spacing: 8) {
                        Text(q).font(.system(size: 14, weight: .medium)).foregroundStyle(V5.ink)
                            .multilineTextAlignment(.leading)
                        Spacer()
                        Image(systemName: "arrow.down.left.circle").font(.system(size: 14)).foregroundStyle(V5.accent)
                    }
                    .padding(13).porcelain(16)
                }
                .buttonStyle(.plain)
            }
        }
    }

    @ViewBuilder
    private func messageRow(_ msg: MoloChatMessage) -> some View {
        if msg.role == "user" {
            let st = msg.job_status ?? "done"
            let failedTurn = (st == "failed" || st == "canceled" || st == "interrupted")
            VStack(alignment: .trailing, spacing: 4) {
                HStack {
                    Spacer(minLength: 42)
                    Text(msg.content)
                        .font(.system(size: 14.5)).foregroundStyle(.white)
                        .lineSpacing(3)
                        .textSelection(.enabled)
                        .padding(.horizontal, 13).padding(.vertical, 10)
                        .background(failedTurn ? V5.faint : V5.accent, in: RoundedRectangle(cornerRadius: 16))
                }
                if failedTurn {
                    Text(st == "canceled" ? "已取消 · 不计入后续上下文" : "未完成 · 不计入后续上下文")
                        .font(.system(size: 10.5)).foregroundStyle(V5.faint)
                        .padding(.trailing, 4)
                }
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Text(msg.provider == "gemini" ? "Gemini" : "Codex")
                        .font(.system(size: 10.5, weight: .bold))
                        .foregroundStyle(msg.provider == "gemini" ? V5.green : V5.accent)
                        .padding(.horizontal, 7).padding(.vertical, 2)
                        .background(msg.provider == "gemini" ? V5.greenSoft : V5.accentSoft, in: Capsule())
                    Spacer()
                    Button { vm.copyMessage(msg) } label: {
                        Label(vm.copiedMsgID == msg.msg_id ? "已复制" : "复制",
                              systemImage: vm.copiedMsgID == msg.msg_id ? "checkmark" : "doc.on.doc")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(vm.copiedMsgID == msg.msg_id ? V5.green : V5.sub)
                    }
                    .buttonStyle(.plain)
                }
                Text(msg.content)
                    .font(.system(size: 14.5)).foregroundStyle(V5.ink)
                    .lineSpacing(4)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .porcelain(18)
        }
    }

    private func activeJobBubble(_ job: MoloChatJob) -> some View {
        let modelName = job.provider == "gemini" ? "Gemini" : "Codex"
        let startMs = job.started_ms ?? job.created_ms
        return SwiftUI.TimelineView(.periodic(from: .now, by: 1)) { ctx in
            let sec = max(0, Int(ctx.date.timeIntervalSince1970) - startMs / 1000)
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                VStack(alignment: .leading, spacing: 2) {
                    Text(job.status == "queued"
                         ? "排队中（自动复盘优先）…"
                         : "正在家里 Mac 上用 \(modelName) 思考…（\(sec) 秒）")
                        .font(.system(size: 13.5, weight: .medium)).foregroundStyle(V5.ink)
                    Text("切到后台或锁屏不会中断，回来自动显示回答")
                        .font(.system(size: 11.5)).foregroundStyle(V5.faint)
                }
                Spacer(minLength: 4)
                Button("取消") { Task { await vm.cancelActiveJob() } }
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(V5.red)
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .background(V5.redSoft, in: Capsule())
                    .buttonStyle(.plain)
            }
            .padding(13)
            .frame(maxWidth: .infinity, alignment: .leading)
            .porcelain(18)
        }
    }

    private var canSend: Bool {
        let trimmed = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !vm.submitting, vm.activeJob == nil, !isOffline, !vm.reviewOutdated else { return false }
        if let q = vm.quota, q.remaining <= 0 { return false }
        return vm.hasReview
    }

    private var inputBar: some View {
        VStack(alignment: .leading, spacing: 4) {
            if isOffline && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                Text("已保存本地草稿，连上家里 Mac 后再手动发送")
                    .font(.system(size: 11)).foregroundStyle(V5.faint)
                    .padding(.horizontal, 4)
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField(isOffline ? "离线可先写草稿…" : "继续追问这篇复盘…", text: $draft, axis: .vertical)
                    .lineLimit(1...4)
                    .focused($inputFocused)
                    .font(.system(size: 15))
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .porcelain(20)
                Button {
                    let q = draft
                    inputFocused = false
                    Task {
                        if await vm.send(question: q, provider: provider, currentDraft: { draft }) {
                            if draft == q {
                                draft = ""
                            }
                        }
                    }
                } label: {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(.white)
                        .frame(width: 40, height: 40)
                        .background(canSend ? V5.accent : V5.faint, in: Circle())
                }
                .disabled(!canSend)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(.ultraThinMaterial)
    }
}
