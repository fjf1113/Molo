import SwiftUI

// MARK: - 总结 Tab（Molo 2.0 原生一页式复盘中心：每日 / 周月 / 经验库 / 人物画像）

@MainActor
final class MoloReviewsVM: ObservableObject {
    @Published var reviews: [MoloReviewListItem] = MoloAPI.cached("/v1/molo/reviews?limit=30", as: MoloReviewsListResp.self)?.reviews ?? []
    @Published var quotas: MoloQuotas? = MoloAPI.cached("/v1/molo/reviews?limit=30", as: MoloReviewsListResp.self)?.quotas
    @Published var pendingInboxTotal: Int = MoloAPI.cached("/v1/molo/reviews?limit=30", as: MoloReviewsListResp.self)?.pending_inbox_total ?? 0
    @Published var selectedDate: String = MoloMeta.dateKey(Date())
    @Published var detail: MoloReviewDetailResp? = MoloAPI.cached("/v1/molo/review?date=\(MoloMeta.dateKey(Date()))", as: MoloReviewDetailResp.self)
    @Published var dayMarks: [MoloContextMark] = MoloAPI.cached("/v1/molo/review?date=\(MoloMeta.dateKey(Date()))", as: MoloReviewDetailResp.self)?.context_marks ?? []
    @Published var playbooks: MoloPlaybookBuckets = MoloAPI.cached("/v1/molo/playbooks", as: MoloPlaybooksResp.self)?.playbooks
        ?? MoloPlaybookBuckets(work: [], social: [], relationship: [], relationship_inbox: [])
    @Published var periodicItems: [MoloPeriodicItem] = MoloAPI.cached("/v1/molo/periodic?type=weekly", as: MoloPeriodicResp.self)?.periodic ?? []
    @Published var recordedDays: Set<String> = {
        guard let d = MoloReviewCache.loadRaw("recorded_days"),
              let arr = try? JSONDecoder().decode([String].self, from: d) else { return [] }
        return Set(arr)
    }()
    @Published var jobs: [MoloJobItem] = []
    @Published var loading = false
    @Published var isOffline = false
    @Published var offlineSyncedAt: Date? = MoloReviewCache.lastSyncedAt
    @Published var cachedDayCount: Int = MoloReviewCache.cachedDailyDates().count
    @Published var prefetchTargetCount: Int = 0
    @Published var toast: String?
    @Published var duplicate: PhoneDuplicate?
    @Published var reminderErrors: [String: String] = [:]
    @Published var errorMsg: String?

    private var idemCache: [String: String] = [:]
    private var requestedPeriodicType: String = "weekly"
    private var seenFinishedJobIds: Set<String> = []
    private var loadGen: UInt64 = 0
    private var lastPrefetchAt: Date?
    private var lastPrefetchKey: String = ""
    private var prefetchTask: Task<Void, Never>?
    private var toastID = UUID()
    private var toastExpiresAt: Date?
    private var toastTask: Task<Void, Never>?

    func showToast(_ message: String, duration: TimeInterval = 3.5) {
        let id = UUID()
        toastID = id
        toastExpiresAt = Date().addingTimeInterval(duration)
        toast = message
        toastTask?.cancel()
        toastTask = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(duration * 1_000_000_000))
            guard let self, !Task.isCancelled, self.toastID == id else { return }
            self.clearToast()
        }
    }

    func clearToast() {
        toastTask?.cancel()
        toastTask = nil
        toastID = UUID()
        toastExpiresAt = nil
        toast = nil
    }

    func clearExpiredToast() {
        if let exp = toastExpiresAt, Date() >= exp {
            clearToast()
        }
    }

    private func idemKey(_ prefix: String, _ id: String, _ action: String, _ ver: Int) -> (String, String) {
        let k = "\(prefix):\(id):\(action):\(ver)"
        if let existing = idemCache[k] { return (k, existing) }
        let gen = "\(prefix)-\(Int(Date().timeIntervalSince1970))-\(UUID().uuidString.prefix(8).lowercased())"
        idemCache[k] = gen
        return (k, gen)
    }

    var runningJobs: [MoloJobItem] { jobs.filter { $0.status == "running" } }
    var recentFailedJob: MoloJobItem? {
        let cutoff = nowMs() - 600_000
        return jobs.first { $0.status == "failed" && ($0.finished_ms ?? 0) > cutoff }
    }

    /// 切换演示模式开关时立刻作废在途请求与预缓存任务，并从当前模式的权威数据源（Demo 或真实本地缓存）干净重置内存态
    func resetForModeChange(selectDate: String) {
        loadGen &+= 1
        prefetchTask?.cancel()
        prefetchTask = nil
        selectedDate = selectDate
        jobs = []
        duplicate = nil
        reminderErrors = [:]
        clearToast()
        errorMsg = nil
        let revResp = MoloAPI.cached("/v1/molo/reviews?limit=30", as: MoloReviewsListResp.self)
        reviews = revResp?.reviews ?? []
        quotas = revResp?.quotas
        pendingInboxTotal = revResp?.pending_inbox_total ?? 0
        let det = MoloAPI.cached("/v1/molo/review?date=\(selectDate)", as: MoloReviewDetailResp.self)
        detail = det
        dayMarks = det?.context_marks ?? []
        playbooks = MoloAPI.cached("/v1/molo/playbooks", as: MoloPlaybooksResp.self)?.playbooks
            ?? MoloPlaybookBuckets(work: [], social: [], relationship: [], relationship_inbox: [])
        periodicItems = MoloAPI.cached("/v1/molo/periodic?type=\(requestedPeriodicType)", as: MoloPeriodicResp.self)?.periodic ?? []
        if DemoV5.on {
            recordedDays = []
        } else if let d = MoloReviewCache.loadRaw("recorded_days"),
                  let arr = try? JSONDecoder().decode([String].self, from: d) {
            recordedDays = Set(arr)
        } else {
            recordedDays = []
        }
        cachedDayCount = MoloReviewCache.cachedDailyDates().count
        offlineSyncedAt = MoloReviewCache.lastSyncedAt
    }

    func loadOverview(selectDate: String? = nil) async {
        loadGen &+= 1
        let gen = loadGen
        let startedDemo = DemoV5.on
        loading = true
        defer { if gen == loadGen { loading = false } }
        if let d = selectDate, !d.isEmpty { selectedDate = d }
        // 离线优先：先立刻回显本地已缓存日期详情；若切到了未缓存日期则清空旧日详情避免串日展示
        let dPath = "/v1/molo/review?date=\(selectedDate)"
        if detail?.date != selectedDate {
            if let hit = MoloAPI.cached(dPath, as: MoloReviewDetailResp.self) {
                detail = hit
                dayMarks = hit.context_marks ?? []
            } else {
                detail = nil
                dayMarks = []
            }
        }
        // 未连上家里 Mac 时：若正处于网络微波动的 0.2s 重探窗口先短暂等待，避免误闪「离线模式」
        if !startedDemo && ServerLink.shared.active == nil {
            for _ in 0..<6 where ServerLink.shared.active == nil && ServerLink.shared.testing {
                try? await Task.sleep(nanoseconds: 200_000_000)
            }
            if ServerLink.shared.active == nil {
                isOffline = true
                offlineSyncedAt = MoloReviewCache.lastSyncedAt
                cachedDayCount = MoloReviewCache.cachedDailyDates().count
                errorMsg = nil
                return
            }
        }
        async let rList = try? MoloAPI.get("/v1/molo/reviews?limit=30", as: MoloReviewsListResp.self, timeout: 12)
        async let rPb = try? MoloAPI.get("/v1/molo/playbooks", as: MoloPlaybooksResp.self, timeout: 12)
        async let rJobs = try? MoloAPI.get("/v1/molo/jobs", as: MoloJobsResp.self, timeout: 8, cacheResponse: false)
        async let rDays = try? Server.call("/v1/days")
        let (l, p, j, dObj) = await (rList, rPb, rJobs, rDays)
        guard !Task.isCancelled && gen == loadGen && DemoV5.on == startedDemo else { return }
        if let daysMap = dObj?["days"] as? [String: [String: Any]] {
            let set = Set(daysMap.compactMap { (k, v) in
                let rec = (v["recorded_ms"] as? Int) ?? 0
                let sents = (v["sentences"] as? Int) ?? 0
                return (rec > 0 || sents > 0) ? k : nil
            })
            recordedDays = set
            if !startedDemo && !DemoV5.on, let encoded = try? JSONEncoder().encode(Array(set).sorted()) {
                MoloReviewCache.saveRaw("recorded_days", data: encoded)
            }
        }
        if let l {
            isOffline = false
            reviews = l.reviews ?? []
            quotas = l.quotas
            pendingInboxTotal = l.pending_inbox_total ?? 0
            if !startedDemo && !DemoV5.on {
                MoloReviewCache.markSyncedNow()
            }
            offlineSyncedAt = MoloReviewCache.lastSyncedAt
            errorMsg = nil
        } else {
            isOffline = true
            offlineSyncedAt = MoloReviewCache.lastSyncedAt
            errorMsg = nil
        }
        if let p, let buckets = p.playbooks { playbooks = buckets }
        if let j, let list = j.jobs { jobs = list }
        await loadDetail(for: selectedDate)
        guard gen == loadGen && DemoV5.on == startedDemo else { return }
        cachedDayCount = MoloReviewCache.cachedDailyDates().count
        if !isOffline {
            if !startedDemo && !DemoV5.on {
                scheduleOfflinePrefetch()
            }
            await MoloPersonaStore.shared.refresh()
        }
    }

    func loadDetail(for dateStr: String) async {
        let epoch = MoloReviewCache.epoch
        let startedDemo = DemoV5.on
        selectedDate = dateStr
        let path = "/v1/molo/review?date=\(dateStr)"
        if detail?.date != dateStr {
            if let cached = MoloAPI.cached(path, as: MoloReviewDetailResp.self) {
                detail = cached
                dayMarks = cached.context_marks ?? []
            } else {
                detail = nil
                dayMarks = []
            }
        }
        if !startedDemo && ServerLink.shared.active == nil {
            for _ in 0..<6 where ServerLink.shared.active == nil && ServerLink.shared.testing {
                try? await Task.sleep(nanoseconds: 200_000_000)
            }
            guard ServerLink.shared.active != nil else {
                isOffline = true
                return
            }
        }
        if let resp = try? await MoloAPI.get(path, as: MoloReviewDetailResp.self, timeout: 12) {
            guard epoch == MoloReviewCache.epoch && !Task.isCancelled && selectedDate == dateStr && DemoV5.on == startedDemo else { return }
            isOffline = false
            detail = resp
            dayMarks = resp.context_marks ?? []
            cachedDayCount = MoloReviewCache.cachedDailyDates().count
        } else {
            guard epoch == MoloReviewCache.epoch && !Task.isCancelled && selectedDate == dateStr && DemoV5.on == startedDemo else { return }
            if detail?.date != dateStr { detail = nil; dayMarks = [] }
            if let mk = try? await MoloAPI.get("/v1/molo/marks?date=\(dateStr)", as: MoloMarksResp.self, timeout: 8) {
                guard epoch == MoloReviewCache.epoch && !Task.isCancelled && selectedDate == dateStr && DemoV5.on == startedDemo else { return }
                isOffline = false
                dayMarks = mk.marks ?? []
            }
        }
    }

    func loadPeriodic(type: String) async {
        let startedDemo = DemoV5.on
        requestedPeriodicType = type
        let path = "/v1/molo/periodic?type=\(type)"
        if let cached = MoloAPI.cached(path, as: MoloPeriodicResp.self)?.periodic {
            periodicItems = cached
        } else {
            periodicItems = []
        }
        if !startedDemo && ServerLink.shared.active == nil {
            for _ in 0..<6 where ServerLink.shared.active == nil && ServerLink.shared.testing {
                try? await Task.sleep(nanoseconds: 200_000_000)
            }
            guard ServerLink.shared.active != nil else {
                isOffline = true
                return
            }
        }
        if let resp = try? await MoloAPI.get(path, as: MoloPeriodicResp.self, timeout: 12),
           let list = resp.periodic {
            guard !Task.isCancelled && requestedPeriodicType == type && DemoV5.on == startedDemo else { return }
            isOffline = false
            if !startedDemo && !DemoV5.on {
                MoloReviewCache.markSyncedNow()
            }
            offlineSyncedAt = MoloReviewCache.lastSyncedAt
            periodicItems = list
        }
    }

    /// 连上家里 Mac 时低并发（最多 2 路）后台预缓存最近 14 天复盘 + 周报 + 月报，确保出门离线秒开
    private func scheduleOfflinePrefetch() {
        let recentDates = Array(reviews.map(\.date).prefix(14))
        prefetchTargetCount = recentDates.count
        let sig = recentDates.joined(separator: ",")
        if let last = lastPrefetchAt, Date().timeIntervalSince(last) < 600, sig == lastPrefetchKey {
            return
        }
        lastPrefetchAt = Date()
        lastPrefetchKey = sig
        prefetchTask?.cancel()
        prefetchTask = Task { [weak self] in
            guard let self else { return }
            // 串行/2路限流，避免打满服务端复盘读线程池
            _ = try? await MoloAPI.get("/v1/molo/periodic?type=weekly", as: MoloPeriodicResp.self, timeout: 12)
            if Task.isCancelled { return }
            _ = try? await MoloAPI.get("/v1/molo/periodic?type=monthly", as: MoloPeriodicResp.self, timeout: 12)
            if Task.isCancelled { return }
            _ = try? await MoloAPI.get("/v1/molo/periodic?type=yearly", as: MoloPeriodicResp.self, timeout: 12)
            if Task.isCancelled { return }
            _ = try? await MoloAPI.get("/v1/molo/periodic?type=custom", as: MoloPeriodicResp.self, timeout: 12)
            for chunkStart in stride(from: 0, to: recentDates.count, by: 2) {
                if Task.isCancelled || ServerLink.shared.active == nil { return }
                let pair = Array(recentDates[chunkStart..<min(chunkStart + 2, recentDates.count)])
                await withTaskGroup(of: Void.self) { grp in
                    for d in pair {
                        grp.addTask {
                            _ = try? await MoloAPI.get("/v1/molo/review?date=\(d)", as: MoloReviewDetailResp.self, timeout: 12)
                        }
                    }
                }
                self.cachedDayCount = MoloReviewCache.cachedDailyDates().count
            }
            MoloReviewCache.markSyncedNow()
            self.offlineSyncedAt = MoloReviewCache.lastSyncedAt
        }
    }

    func rerun(date: String, stage: String) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            showToast("当前处于离线模式，回家连 Wi-Fi（或按需开启 Tailscale）后再补跑")
            return
        }
        if DemoV5.on {
            showToast("演示模式：已模拟刷新 \(date) 复盘（真机连 M1 时将触发真实双模型补跑）")
            await loadDetail(for: date)
            return
        }
        do {
            let r = try await MoloAPI.post("/v1/molo/reviews/rerun", json: ["date": date, "stage": stage], as: MoloSimpleResp.self)
            showToast(r.already_running == true ? "\(date) 正在后台补跑中…" : "已触发 \(date) 后台补跑，稍后自动刷新")
            await refreshJobs()
        } catch {
            showToast("触发补跑失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func generatePeriodic(type: String) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            showToast("当前处于离线模式，回家连 Wi-Fi（或按需开启 Tailscale）后再生成")
            return
        }
        let label = type == "weekly" ? "周" : type == "monthly" ? "月" : type == "yearly" ? "年" : "周期"
        do {
            _ = try await MoloAPI.post("/v1/molo/periodic/generate", json: ["period_type": type, "date": selectedDate], as: MoloSimpleResp.self)
            if DemoV5.on {
                showToast("演示模式：已即时生成示例\(label)复盘")
                await loadPeriodic(type: type)
            } else {
                showToast("已开始生成\(label)复盘，完成后自动同步 iCloud")
                await refreshJobs(periodicType: type)
            }
        } catch {
            showToast("生成失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func generateCustomPeriodic(start: String, end: String, topic: String) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            showToast("当前处于离线模式，回家连 Wi-Fi（或按需开启 Tailscale）后再生成")
            return
        }
        let cleanTopic = topic.trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            _ = try await MoloAPI.post("/v1/molo/periodic/generate", json: [
                "period_type": "custom",
                "start_date": start,
                "end_date": end,
                "focus_topic": cleanTopic,
            ], as: MoloSimpleResp.self)
            if DemoV5.on {
                showToast("演示模式：已生成 \(start) ~ \(end) 自定义专项复盘")
                await loadPeriodic(type: "custom")
            } else {
                showToast("已开始生成 \(start) ~ \(end) 自定义专项复盘，完成后自动同步 iCloud")
                await refreshJobs(periodicType: "custom")
            }
        } catch {
            showToast("生成失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func deletePeriodic(_ item: MoloPeriodicItem) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            showToast("当前处于离线模式，回家连 Wi-Fi 后再删除")
            return
        }
        do {
            _ = try await MoloAPI.post("/v1/molo/periodic/delete", json: ["period_key": item.period_key], as: MoloSimpleResp.self)
            showToast("已删除该自定义复盘")
            await loadPeriodic(type: item.period_type)
        } catch {
            showToast("删除失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func todoAction(_ td: MoloTodoItem, action: String, chosenDue: String = "", confirming choice: PhoneDuplicate? = nil) async {
        let phone = PhoneReminders.shared
        if action == "recheck" && (DemoV5.on || phone.receipt(for: td) == nil) { return }
        reminderErrors[td.id] = nil
        if !DemoV5.on && (td.offlinePlan != nil || phone.receipt(for: td) != nil) {
            let epoch = MoloReviewCache.epoch
            do {
                let message: String
                if action == "recheck" {
                    message = try await phone.recheck(td, confirming: choice)
                } else {
                    message = try await phone.perform(td, remove: action == "revoke", chosenDue: chosenDue)
                }
                guard epoch == MoloReviewCache.epoch, !DemoV5.on else { return }
                showToast(message)
                UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            } catch is CancellationError { return }
            catch let pair as PhoneDuplicate {
                guard epoch == MoloReviewCache.epoch, !DemoV5.on else { return }
                duplicate = pair
            }
            catch {
                guard epoch == MoloReviewCache.epoch, !DemoV5.on else { return }
                reminderErrors[td.id] = error.localizedDescription
            }
            return
        }
        guard DemoV5.on || ServerLink.shared.active != nil else {
            reminderErrors[td.id] = "这条待办还没有离线提醒信息，Molo 连上 Mac 后会检查并更新"
            return
        }
        let (ck, ik) = idemKey("todo", td.todo_id, action + chosenDue, td.version)
        do {
            let r = try await MoloAPI.post("/v1/molo/todos/action", json: [
                "todo_id": td.todo_id,
                "action": action,
                "chosen_due": chosenDue,
                "version": td.version,
                "idempotency_key": ik,
            ], as: MoloSimpleResp.self, timeout: 30)
            idemCache.removeValue(forKey: ck)
            showToast(r.message ?? (action == "promote" ? "已加入 iCloud 提醒" : "已撤销提醒"))
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            await loadDetail(for: selectedDate)
        } catch {
            showToast("操作失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func playbookAction(_ card: MoloPlaybookCard, action: String, edits: [String: Any]? = nil) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            isOffline = true
            clearToast()
            return
        }
        let (ck, ik) = idemKey("pb", card.card_id, action, card.version)
        var body: [String: Any] = [
            "card_id": card.card_id,
            "action": action,
            "version": card.version,
            "idempotency_key": ik,
        ]
        if let e = edits { body["edits"] = e }
        do {
            _ = try await MoloAPI.post("/v1/molo/playbooks/action", json: body, as: MoloSimpleResp.self, timeout: 25)
            idemCache.removeValue(forKey: ck)
            showToast(action == "approve" ? "已认可入库并同步 iCloud" : action == "edit" ? "已保存修改" : "已从经验库删除")
            await loadOverview(selectDate: selectedDate)
        } catch {
            showToast("操作失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func createPlaybookCard(category: String, topic: String, title: String, rule: String, insight: String, dateStr: String? = nil, idempotencyKey: String) async -> String? {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            return "当前处于离线模式，回家连 Wi-Fi 后再存入经验库"
        }
        var body: [String: Any] = [
            "display_category": category,
            "topic": topic,
            "title": title,
            "actionable_rule": rule,
            "insight": insight,
            "idempotency_key": idempotencyKey,
        ]
        if let d = dateStr, !d.isEmpty { body["date"] = d }
        do {
            let r = try await MoloAPI.post("/v1/molo/playbooks/create", json: body, as: MoloSimpleResp.self, timeout: 25)
            showToast((r.mirror_synced == false)
                ? "✅ 已存入本地经验库（受人工保护；iCloud 镜像稍后自动重试同步）"
                : "✅ 已存入经验库并同步 iCloud（受人工保护）")
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            await loadOverview(selectDate: selectedDate)
            return nil
        } catch {
            return "存入经验库失败：\(error.localizedDescription)"
        }
    }

    func distillPlaybook(category: String) async {
        guard DemoV5.on || ServerLink.shared.active != nil else {
            isOffline = true
            clearToast()
            return
        }
        let catZh = category == "work" ? "工作经验" : (category == "social" ? "社交秘诀" : "亲密关系")
        do {
            _ = try await MoloAPI.post("/v1/molo/playbooks/distill", json: ["category": category], as: MoloSimpleResp.self, timeout: 25)
            showToast(DemoV5.on ? "演示模式：已精炼合并\(catZh)" : "已启动后台「AI 精炼合并\(catZh)」，完成后将自动刷新")
            if DemoV5.on {
                await loadOverview(selectDate: selectedDate)
            } else {
                await refreshJobs()
            }
        } catch {
            showToast("精炼启动失败：\(error.localizedDescription)", duration: 5.0)
        }
    }

    func deleteMark(_ mark: MoloContextMark) async {
        let synced = await MoloMarkQueue.shared.deleteMark(mark)
        showToast(synced ? "已删除场景标记" : "已在本地移除，回家连 Wi-Fi 后自动同步删除")
        await loadDetail(for: selectedDate)
    }

    func refreshJobs(periodicType: String = "weekly") async {
        if let j = try? await MoloAPI.get("/v1/molo/jobs", as: MoloJobsResp.self, timeout: 8, cacheResponse: false),
           let list = j.jobs {
            let hadRunning = !runningJobs.isEmpty
            let nowMsVal = Int(Date().timeIntervalSince1970 * 1000)
            let newlyDone = list.filter { job in
                job.status == "done"
                    && !seenFinishedJobIds.contains(job.job_id)
                    && (job.finished_ms ?? 0) > (nowMsVal - 60_000)
            }
            let newlyFailed = list.filter { job in
                job.status == "failed"
                    && !seenFinishedJobIds.contains(job.job_id)
                    && (job.finished_ms ?? 0) > (nowMsVal - 60_000)
            }
            for job in list where job.status != "running" {
                seenFinishedJobIds.insert(job.job_id)
            }
            jobs = list
            if let doneJob = newlyDone.first {
                showToast("✅ \(doneJob.label) 已完成，页面已自动刷新")
            } else if let failJob = newlyFailed.first {
                showToast("⚠️ \(failJob.label) 未完成：\(failJob.error ?? "受门禁或配额限制")", duration: 5.0)
            }
            if (hadRunning && runningJobs.isEmpty) || !newlyDone.isEmpty {
                await loadOverview(selectDate: selectedDate)
                await loadPeriodic(type: periodicType)
            }
        }
    }
}

struct MoloReviewsView: View {
    @EnvironmentObject var app: AppModel
    @Environment(\.scenePhase) private var scenePhase
    @StateObject private var vm = MoloReviewsVM()
    @StateObject private var mirrorVM = MoloMirrorVM()
    @ObservedObject private var phone = PhoneReminders.shared
    @ObservedObject private var markQ = MoloMarkQueue.shared
    @ObservedObject private var remPrefs = MoloReminderPrefsStore.shared
    @ObservedObject private var serverLink = ServerLink.shared

    @State private var topTab: Int = 0          // 0 每日 · 1 周期 · 2 经验 · 3 画像
    @State private var dailyType: Int = 0       // 0 工作 · 1 生活 · 2 待办 · 3 标记
    @State private var modelTab: Int = 0        // 0 主视角 · 1 Gemini
    @State private var periodicType: String = "weekly"
    @State private var customStartDate: Date = Calendar.current.date(byAdding: .day, value: -1, to: Date()) ?? Date()
    @State private var customEndDate: Date = Date()
    @State private var customTopic: String = ""
    @State private var playbookCat: String = "work"
    @State private var mirrorSelectedKey: String = ""
    @State private var mirrorShowAltView: Bool = false

    @State private var showMarkEditor = false
    @State private var editingMark: MoloContextMark? = nil
    @State private var showDatePicker = false
    @State private var editingCard: MoloPlaybookCard?
    @State private var showCreatePlaybook = false
    @State private var chatTarget: MoloChatTarget? = nil

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                topBar
                ScrollViewReader { scrollProxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 12) {
                            Color.clear.frame(height: 0).id("molo-reviews-top")
                            banners
                            mainContent
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 10)
                        .padding(.bottom, 24)
                    }
                    .refreshable {
                        await vm.loadOverview(selectDate: vm.selectedDate)
                        if topTab == 1 { await vm.loadPeriodic(type: periodicType) }
                        if topTab == 3 { await mirrorVM.load() }
                    }
                    .onChange(of: topTab) { _, _ in
                        scrollProxy.scrollTo("molo-reviews-top", anchor: .top)
                    }
                }
            }
            .background(V5Background())
            .navigationBarHidden(true)
        }
        .sheet(isPresented: $showMarkEditor) {
            MoloMarkEditorSheet(defaultDate: MoloMeta.date(from: vm.selectedDate)) {
                Task { await vm.loadDetail(for: vm.selectedDate) }
            }
            .presentationDetents([.large])
        }
        .sheet(item: $editingMark) { mk in
            MoloMarkEditorSheet(editingMark: mk) {
                Task { await vm.loadDetail(for: vm.selectedDate) }
            }
            .presentationDetents([.large])
        }
        .sheet(isPresented: $showDatePicker) {
            MonthCalendarSheet(selected: MoloMeta.date(from: vm.selectedDate), allowFuture: true) { picked in
                showDatePicker = false
                Task { await vm.loadDetail(for: MoloMeta.dateKey(picked)) }
            }
            .presentationDetents([.fraction(0.64), .large])
        }
        .sheet(item: $editingCard) { card in
            MoloPlaybookEditSheet(card: card) { edits in
                Task { await vm.playbookAction(card, action: "edit", edits: edits) }
            }
            .presentationDetents([.medium, .large])
        }
        .sheet(isPresented: $showCreatePlaybook) {
            MoloPlaybookCreateSheet(defaultCategory: playbookCat == "inbox" ? "work" : playbookCat) { cat, topic, title, rule, insight, idemKey in
                await vm.createPlaybookCard(category: cat, topic: topic, title: title, rule: rule, insight: insight, dateStr: vm.selectedDate, idempotencyKey: idemKey)
            }
            .presentationDetents([.medium, .large])
        }
        .sheet(item: $chatTarget) { target in
            MoloChatView(date: target.date, stage: target.stage)
                .presentationDetents([.large])
        }
        .task {
            let seed = app.openReviewDate
            if seed != nil { app.openReviewDate = nil; topTab = 0; dailyType = 0 }
            await vm.loadOverview(selectDate: seed)
            await mirrorVM.load()
            await remPrefs.refresh()
        }
        .onChange(of: app.openReviewDate) { _, d in
            guard let d, !d.isEmpty else { return }
            app.openReviewDate = nil
            topTab = 0; dailyType = 0
            Task { await vm.loadOverview(selectDate: d) }
        }
        .alert(item: $vm.duplicate) { pair in
            Alert(title: Text("发现两条相同待办"),
                  message: Text("「\(pair.item.title)」\n保留 Mac 提醒 \(pair.survivorDue)\n移除手机添加的 \(pair.localDue)"),
                  primaryButton: .destructive(Text("移除手机重复项")) {
                      Task { await vm.todoAction(pair.item, action: "recheck", confirming: pair) }
                  }, secondaryButton: .cancel(Text("保留两条")))
        }
        .onReceive(ReminderCacheUpgrade.upgradedDay) { day in
            guard !app.demoDay, day == vm.selectedDate,
                  let cached = MoloAPI.cached("/v1/molo/review?date=\(day)", as: MoloReviewDetailResp.self) else { return }
            vm.detail = cached
            for td in cached.todos ?? [] where td.offlinePlan != nil { vm.reminderErrors[td.id] = nil }
        }
        .onChange(of: phone.revision) { _, _ in
            if !app.demoDay { Task { await vm.loadDetail(for: vm.selectedDate) } }
        }
        .onChange(of: markQ.syncNonce) { _, _ in
            Task { await vm.loadDetail(for: vm.selectedDate) }
        }
        .onChange(of: serverLink.active?.id) { _, newId in
            guard newId != nil, !app.demoDay, vm.isOffline else { return }
            Task {
                await vm.loadOverview(selectDate: vm.selectedDate)
                await mirrorVM.load()
                if topTab == 1 { await vm.loadPeriodic(type: periodicType) }
            }
        }
        .onChange(of: app.daySession) { _, _ in
            chatTarget = nil
            mirrorSelectedKey = ""
            mirrorShowAltView = false
            let todayKey = MoloMeta.dateKey(Date())
            vm.resetForModeChange(selectDate: todayKey)
            mirrorVM.resetForModeChange()
            Task {
                await vm.loadOverview(selectDate: todayKey)
                await mirrorVM.load()
                await MoloPersonaStore.shared.refresh()
                if topTab == 1 { await vm.loadPeriodic(type: periodicType) }
            }
        }
        .onChange(of: topTab) { _, _ in vm.clearToast() }
        .onChange(of: dailyType) { _, _ in vm.clearToast() }
        .onChange(of: periodicType) { _, _ in vm.clearToast() }
        .onChange(of: app.tab) { _, _ in vm.clearToast() }
        .onChange(of: vm.selectedDate) { _, _ in vm.clearToast() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { vm.clearExpiredToast() }
        }
        .task {
            while !Task.isCancelled {
                if !vm.runningJobs.isEmpty { await vm.refreshJobs(periodicType: periodicType) }
                try? await Task.sleep(nanoseconds: 3_000_000_000)
            }
        }
    }

    // MARK: 顶栏 + 一级导航

    private var topBar: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("总结").font(.system(size: 28, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                if let q = vm.quotas {
                    Text("C:\(q.codex?.logical_used ?? 0)/\(q.codex?.logical_limit ?? 5) · G:\(q.gemini?.logical_used ?? 0)/\(q.gemini?.logical_limit ?? 5)")
                        .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                        .foregroundStyle(V5.sub)
                        .padding(.horizontal, 9).padding(.vertical, 4)
                        .background(V5.card, in: Capsule())
                }
            }
            Picker("分区", selection: $topTab) {
                Text("每日").tag(0)
                Text("周期").tag(1)
                Text("经验").tag(2)
                Text("画像").tag(3)
            }
            .pickerStyle(.segmented)
            .onChange(of: topTab) { _, t in
                if t == 1 { Task { await vm.loadPeriodic(type: periodicType) } }
                if t == 2 && vm.pendingInboxTotal > 0 { playbookCat = "inbox" }
                if t == 3 { Task { await mirrorVM.load() } }
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 6)
    }

    @ViewBuilder
    private var banners: some View {
        if app.demoDay {
            HStack(spacing: 8) {
                Image(systemName: "sparkles.rectangle.stack.fill").font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.accent)
                Text("演示模式 · 当前为全量虚构示例数据（含双复盘、周/月/年/自定义专项与经验库），不会改动你的真实记录。")
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(V5.accent)
            }
            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 12))
        } else if vm.isOffline {
            HStack(spacing: 8) {
                Image(systemName: "icloud.slash").font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.amber)
                Text(topTab == 2 ? "离线浏览 · 连接 Mac 后可编辑" : "离线浏览 · 已缓存 \(vm.cachedDayCount) 天复盘")
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(V5.sub)
                    .lineLimit(1).minimumScaleFactor(0.85)
            }
            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(V5.amberSoft, in: RoundedRectangle(cornerRadius: 12))
        } else if vm.cachedDayCount > 0 {
            HStack(spacing: 6) {
                Image(systemName: "checkmark.icloud.fill").font(.system(size: 11)).foregroundStyle(V5.green)
                let denom = max(vm.cachedDayCount, vm.prefetchTargetCount)
                Text("离线可读已就绪 · 已缓存 \(vm.cachedDayCount)/\(denom) 天复盘与周月报")
                    .font(.system(size: 11.5)).foregroundStyle(V5.faint)
            }
        }
        if let err = vm.errorMsg {
            Text(err).font(.system(size: 12)).foregroundStyle(V5.amber)
        }
        if !vm.runningJobs.isEmpty {
            SwiftUI.TimelineView(.periodic(from: .now, by: 1)) { ctx in
                let earliestMs = vm.runningJobs.compactMap(\.started_ms).min() ?? nowMs()
                let elapsedSec = max(0, Int(ctx.date.timeIntervalSince1970) - earliestMs / 1000)
                let elapsedText = elapsedSec >= 60 ? "\(elapsedSec / 60) 分 \(elapsedSec % 60) 秒" : "\(elapsedSec) 秒"
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("后台运行中：\(vm.runningJobs.map(\.label).joined(separator: "、"))")
                            .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(V5.accent)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text("已耗时 \(elapsedText)")
                            .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                            .foregroundStyle(V5.accent)
                    }
                    ProgressView()
                        .progressViewStyle(.linear)
                        .tint(V5.accent)
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 12))
            }
        } else if let f = vm.recentFailedJob {
            Text("最近补跑未完成：\(f.label)（\(f.error ?? "受门禁或配额限制")）")
                .font(.system(size: 12)).foregroundStyle(V5.red)
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(V5.redSoft, in: RoundedRectangle(cornerRadius: 12))
        }
        if let t = vm.toast {
            Button {
                withAnimation(.easeOut(duration: 0.18)) { vm.clearToast() }
            } label: {
                HStack(spacing: 8) {
                    Text(t).font(.system(size: 12.5, weight: .medium)).foregroundStyle(V5.accent)
                        .multilineTextAlignment(.leading)
                    Spacer(minLength: 4)
                    Image(systemName: "xmark").font(.system(size: 10.5, weight: .bold)).foregroundStyle(V5.accent.opacity(0.65))
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 12))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(t)，点击关闭")
        }
    }

    @ViewBuilder
    private var mainContent: some View {
        switch topTab {
        case 0: dailySection
        case 1: periodicSection
        case 2: playbookSection
        case 3:
            MoloMirrorTabView(
                vm: mirrorVM,
                selectedKey: $mirrorSelectedKey,
                showAltView: $mirrorShowAltView
            )
        default: playbookSection
        }
    }

    // MARK: 0. 每日复盘（近 3 天快捷胶囊 + 日历月视图 + 一键回到今天 + Type 一页切 Tab）

    private var recentThreeDays: [(label: String, key: String)] {
        let cal = Calendar.current
        let now = Date()
        let titles = ["今天", "昨天", "前天"]
        return (0..<3).map { off in
            let d = cal.date(byAdding: .day, value: -off, to: now) ?? now
            return (titles[off], MoloMeta.dateKey(d))
        }
    }

    private var dailySection: some View {
        let recent = recentThreeDays
        let isRecent = recent.contains { $0.key == vm.selectedDate }
        let todayKey = recent[0].key
        let hasDayRecord = vm.recordedDays.contains(vm.selectedDate) || vm.reviews.contains { $0.date == vm.selectedDate } || vm.detail?.stages != nil
        let todoCnt = vm.detail?.todos?.count ?? 0
        let markCnt = markQ.merged(server: vm.dayMarks, for: vm.selectedDate).count

        return VStack(alignment: .leading, spacing: 12) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(recent, id: \.key) { item in
                        let sel = item.key == vm.selectedDate
                        let hasGem = vm.reviews.first(where: { $0.date == item.key })?.has_gemini == true
                        Button {
                            Task { await vm.loadDetail(for: item.key) }
                        } label: {
                            Text(item.label + (hasGem ? " ✦" : ""))
                                .font(.system(size: 13, weight: sel ? .bold : .medium))
                                .lineLimit(1)
                                .fixedSize(horizontal: true, vertical: false)
                                .foregroundStyle(sel ? .white : V5.ink)
                                .padding(.horizontal, 11).padding(.vertical, 6)
                                .background(sel ? V5.accent : V5.card, in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }

                    Button { showDatePicker = true } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "calendar").font(.system(size: 12, weight: .semibold))
                            if !isRecent {
                                Text(String(vm.selectedDate.suffix(5)))
                                    .font(.system(size: 12.5, weight: .bold).monospacedDigit())
                                    .lineLimit(1)
                                    .fixedSize(horizontal: true, vertical: false)
                            }
                        }
                        .fixedSize(horizontal: true, vertical: false)
                        .foregroundStyle(isRecent ? V5.ink : .white)
                        .padding(.horizontal, 10).padding(.vertical, 6)
                        .background(isRecent ? V5.card : V5.accent, in: Capsule())
                    }
                    .buttonStyle(.plain)

                    if !isRecent {
                        Button {
                            Task { await vm.loadDetail(for: todayKey) }
                        } label: {
                            Text("回到今天")
                                .font(.system(size: 12, weight: .semibold))
                                .lineLimit(1)
                                .fixedSize(horizontal: true, vertical: false)
                                .foregroundStyle(V5.accent)
                                .padding(.horizontal, 10).padding(.vertical, 6)
                                .background(V5.accentSoft, in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.vertical, 1)
            }

            Picker("类型", selection: $dailyType) {
                Text("工作").tag(0)
                Text("生活").tag(1)
                Text("待办(\(todoCnt))").tag(2)
                Text("标记(\(markCnt))").tag(3)
            }
            .pickerStyle(.segmented)

            if dailyType == 0 {
                MoloStageCardView(
                    title: "今日工作复盘",
                    stageKey: "work_base",
                    isWork: true,
                    hasDayRecord: hasDayRecord,
                    stage: vm.detail?.stages?["work_base"],
                    modelTab: $modelTab,
                    onRerun: { Task { await vm.rerun(date: vm.selectedDate, stage: "work_base") } },
                    onAskFollowUp: { chatTarget = MoloChatTarget(date: vm.selectedDate, stage: "work_base") }
                )
            } else if dailyType == 1 {
                MoloStageCardView(
                    title: "今日生活复盘 & 晚间补充",
                    stageKey: "evening_base",
                    isWork: false,
                    hasDayRecord: hasDayRecord,
                    stage: vm.detail?.stages?["evening_base"],
                    modelTab: $modelTab,
                    onRerun: { Task { await vm.rerun(date: vm.selectedDate, stage: "evening_base") } },
                    onAskFollowUp: { chatTarget = MoloChatTarget(date: vm.selectedDate, stage: "evening_base") }
                )
            } else if dailyType == 2 {
                todosCard
            } else {
                marksCard
            }
        }
    }

    private var todosCard: some View {
        let items = vm.detail?.todos ?? []
        return VStack(alignment: .leading, spacing: 10) {
            Text("待办事项（\(items.count)）")
                .font(.system(size: 16, weight: .bold)).foregroundStyle(V5.ink)
            if items.isEmpty {
                Text("当天暂无提取到的待办事项").font(.system(size: 13.5)).foregroundStyle(V5.sub)
                    .frame(maxWidth: .infinity, alignment: .center).padding(.vertical, 24)
            } else {
                ForEach(items) { td in
                    MoloTodoRowView(td: td, reminderError: vm.reminderErrors[td.id]) { act, due in
                        Task { await vm.todoAction(td, action: act, chosenDue: due) }
                    }
                    if td.id != items.last?.id { Divider().opacity(0.5) }
                }
            }
        }
        .padding(15).frame(maxWidth: .infinity, alignment: .leading).porcelain(20)
    }

    private var marksCard: some View {
        let allMarks = app.demoDay ? vm.dayMarks : markQ.merged(server: vm.dayMarks, for: vm.selectedDate)
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("\(vm.selectedDate) 场景标记").font(.system(size: 16, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                Button { showMarkEditor = true } label: {
                    Label("新增", systemImage: "plus").font(.system(size: 12.5, weight: .semibold))
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(V5.accentSoft, in: Capsule()).foregroundStyle(V5.accent)
                }.buttonStyle(.plain)
            }
            if allMarks.isEmpty {
                Text("暂无场景标记。可在「设备」页一键打点，或点右上角新增会议/娱乐背景，再重跑复盘。")
                    .font(.system(size: 13)).foregroundStyle(V5.sub).padding(.vertical, 14)
            } else {
                ForEach(allMarks) { mk in
                    let isQuickPin = mk.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && mk.tag == "custom" && mk.end_ms == nil
                    let isAllDay = MoloMeta.isAllDayMark(mk)
                    let timeText = isAllDay ? "全天" : (mk.end_ms != nil ? "\(clock(mk.start_ms))–\(clock(mk.end_ms!))" : clock(mk.start_ms))
                    HStack(alignment: .top, spacing: 10) {
                        Button { editingMark = mk } label: {
                            HStack(alignment: .top, spacing: 10) {
                                Image(systemName: isQuickPin ? "mappin.and.ellipse" : MoloMeta.tagIcon(mk.tag))
                                    .foregroundStyle(mk.isExcluded ? V5.amber : V5.accent)
                                    .frame(width: 24, height: 24)
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 6) {
                                        Text(isQuickPin ? "快捷打点" : MoloMeta.tagLabel(mk.tag))
                                            .font(.system(size: 12, weight: .semibold))
                                            .foregroundStyle(mk.isExcluded ? V5.amber : V5.accent)
                                        Text(timeText)
                                            .font(.system(size: 11.5).monospacedDigit()).foregroundStyle(V5.sub)
                                        if let loc = mk.location, !loc.isEmpty {
                                            Text("· \(loc)").font(.system(size: 11.5)).foregroundStyle(V5.sub)
                                        }
                                        if mk.source == "ios_pending" {
                                            Text("待同步").font(.system(size: 10.5, weight: .bold)).foregroundStyle(V5.amber)
                                        }
                                    }
                                    Text(isQuickPin ? "待补充主题 · 点此编辑" : (mk.title.isEmpty ? MoloMeta.tagLabel(mk.tag) : mk.title))
                                        .font(.system(size: 14.5, weight: isQuickPin ? .medium : .semibold))
                                        .foregroundStyle(isQuickPin ? V5.accent : V5.ink)
                                    if !mk.note.isEmpty {
                                        Text(mk.note).font(.system(size: 12.5)).foregroundStyle(V5.sub)
                                    }
                                }
                                Spacer(minLength: 0)
                            }
                            .contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        Button(role: .destructive) { Task { await vm.deleteMark(mk) } } label: {
                            Image(systemName: "trash").font(.system(size: 13)).foregroundStyle(V5.sub)
                                .frame(width: 28, height: 28)
                        }.buttonStyle(.plain)
                    }
                    .padding(.vertical, 6)
                    if mk.id != allMarks.last?.id { Divider().opacity(0.5) }
                }
            }
            Button {
                Task { await vm.rerun(date: vm.selectedDate, stage: "both") }
            } label: {
                Label("按最新标记重跑当天复盘", systemImage: "arrow.triangle.2.circlepath")
                    .font(.system(size: 13.5, weight: .semibold))
                    .frame(maxWidth: .infinity).padding(.vertical, 10)
                    .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 12))
                    .foregroundStyle(V5.accent)
            }.buttonStyle(.plain)
        }
        .padding(15).frame(maxWidth: .infinity, alignment: .leading).porcelain(20)
    }

    // MARK: 1. 周期复盘汇总（周报 / 月报 / 年报 / 自定义区间）

    private var periodicSection: some View {
        let labelMap = ["weekly": "周报", "monthly": "月报", "yearly": "年报", "custom": "自定义区间复盘"]
        let curLabel = labelMap[periodicType] ?? "周期复盘"
        return VStack(alignment: .leading, spacing: 12) {
            Picker("周期", selection: $periodicType) {
                Text("周报").tag("weekly")
                Text("月报").tag("monthly")
                Text("年报").tag("yearly")
                Text("自定义").tag("custom")
            }
            .pickerStyle(.segmented)
            .onChange(of: periodicType) { _, t in Task { await vm.loadPeriodic(type: t) } }

            if periodicType == "custom" {
                customRangeBuilderCard
            } else {
                HStack {
                    Text(periodicType == "weekly" ? "按当前选中日期所在自然周汇总"
                         : periodicType == "monthly" ? "优先聚合月内周报 + 每日复盘"
                         : "优先聚合全年各月月报 + 经验沉淀")
                        .font(.system(size: 12.5)).foregroundStyle(V5.sub)
                    Spacer()
                    Button {
                        Task { await vm.generatePeriodic(type: periodicType) }
                    } label: {
                        Text("生成\(curLabel)").font(.system(size: 13, weight: .semibold))
                            .padding(.horizontal, 12).padding(.vertical, 7)
                            .background(V5.accent, in: Capsule()).foregroundStyle(.white)
                    }.buttonStyle(.plain)
                }
            }

            if vm.periodicItems.isEmpty {
                Text(periodicType == "custom"
                     ? "暂无自定义区间专项复盘。选择起止日期（如周二到周三两天集中办公），点上方按钮即可一键分析并同步 iCloud。"
                     : "暂无已生成的\(curLabel)，点击上方「生成\(curLabel)」即可汇总复盘并同步 iCloud Markdown。")
                    .font(.system(size: 13.5)).foregroundStyle(V5.sub)
                    .padding(20).frame(maxWidth: .infinity).porcelain(20)
            } else {
                ForEach(vm.periodicItems) { it in
                    MoloPeriodicCardView(
                        item: it,
                        onDelete: it.period_type == "custom" ? { Task { await vm.deletePeriodic(it) } } : nil
                    )
                }
            }
        }
    }

    private var customRangeBuilderCard: some View {
        let cal = Calendar.current
        let today = cal.startOfDay(for: Date())
        let startKey = MoloMeta.dateKey(customStartDate)
        let endKey = MoloMeta.dateKey(customEndDate)
        let spanDays = max(1, (cal.dateComponents([.day], from: cal.startOfDay(for: customStartDate), to: cal.startOfDay(for: customEndDate)).day ?? 0) + 1)

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("自定义区间专项复盘").font(.system(size: 15, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                Text("共 \(spanDays) 天").font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(V5.accent)
                    .padding(.horizontal, 8).padding(.vertical, 3)
                    .background(V5.accentSoft, in: Capsule())
            }
            HStack(spacing: 8) {
                presetRangeBtn("近 2 天") {
                    customEndDate = today
                    customStartDate = cal.date(byAdding: .day, value: -1, to: today) ?? today
                }
                presetRangeBtn("近 3 天") {
                    customEndDate = today
                    customStartDate = cal.date(byAdding: .day, value: -2, to: today) ?? today
                }
                presetRangeBtn("本周至今") {
                    let wd = (cal.component(.weekday, from: today) + 5) % 7
                    customEndDate = today
                    customStartDate = cal.date(byAdding: .day, value: -wd, to: today) ?? today
                }
            }
            HStack(spacing: 10) {
                DatePicker("开始", selection: $customStartDate, in: ...today, displayedComponents: .date)
                    .labelsHidden()
                    .onChange(of: customStartDate) { _, s in
                        if s > customEndDate { customEndDate = s }
                    }
                Text("至").font(.system(size: 13)).foregroundStyle(V5.sub)
                DatePicker("结束", selection: $customEndDate, in: ...today, displayedComponents: .date)
                    .labelsHidden()
                    .onChange(of: customEndDate) { _, e in
                        if e < customStartDate { customStartDate = e }
                    }
                Spacer()
            }
            TextField("聚焦主题（选填，如：周二至周三集中办公专项）", text: $customTopic)
                .font(.system(size: 13.5))
                .padding(.horizontal, 12).padding(.vertical, 9)
                .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 11))
            Button {
                Task { await vm.generateCustomPeriodic(start: startKey, end: endKey, topic: customTopic) }
            } label: {
                Label("分析 \(startKey) ~ \(endKey) 生成专项总结", systemImage: "sparkles")
                    .font(.system(size: 13.5, weight: .semibold))
                    .frame(maxWidth: .infinity).padding(.vertical, 10)
                    .background(V5.accent, in: RoundedRectangle(cornerRadius: 12))
                    .foregroundStyle(.white)
            }.buttonStyle(.plain)
        }
        .padding(14).frame(maxWidth: .infinity, alignment: .leading).porcelain(18)
    }

    private func presetRangeBtn(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title).font(.system(size: 12, weight: .medium)).foregroundStyle(V5.ink)
                .padding(.horizontal, 10).padding(.vertical, 5)
                .background(V5.cardSoft, in: Capsule())
        }.buttonStyle(.plain)
    }

    // MARK: 2. 经验库（全量审批 / 编辑 / 删除）

    private var playbookSection: some View {
        let inbox = vm.playbooks.relationship_inbox ?? []
        let work = vm.playbooks.work ?? []
        let social = vm.playbooks.social ?? []
        let rel = vm.playbooks.relationship ?? []
        let current: [MoloPlaybookCard] = {
            switch playbookCat {
            case "inbox": return inbox
            case "social": return social
            case "relationship": return rel
            default: return work
            }
        }()

        let canDistill = (playbookCat != "inbox" && current.count >= 2)
        let isDistilling = vm.runningJobs.contains { $0.kind == "distill_playbook" }

        return VStack(alignment: .leading, spacing: 12) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    pbChip("inbox", "待审批 (\(inbox.count))")
                    pbChip("work", "工作经验 (\(work.count))")
                    pbChip("social", "社交秘诀 (\(social.count))")
                    pbChip("relationship", "亲密关系 (\(rel.count))")
                }
            }
            HStack(spacing: 8) {
                if canDistill {
                    ViewThatFits(in: .horizontal) {
                        Text("去重提炼 1–2 句").fixedSize()
                        Text("去重提炼").fixedSize()
                        Text("精炼")
                    }
                        .font(.system(size: 12))
                        .foregroundStyle(V5.sub)
                        .lineLimit(1)
                }
                Spacer(minLength: 4)
                Button {
                    showCreatePlaybook = true
                } label: {
                    HStack(spacing: 3) {
                        Image(systemName: "plus").font(.system(size: 11, weight: .bold))
                        Text("存入经验").font(.system(size: 12, weight: .semibold))
                    }
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(V5.card, in: Capsule())
                    .overlay(Capsule().stroke(V5.border, lineWidth: 1))
                    .foregroundStyle(V5.ink)
                }
                .buttonStyle(.plain)
                if canDistill {
                    Button {
                        Task { await vm.distillPlaybook(category: playbookCat) }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "wand.and.stars").font(.system(size: 11.5, weight: .semibold))
                            Text(isDistilling ? "精炼中…" : "AI 精炼合并")
                                .font(.system(size: 12, weight: .semibold))
                        }
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                        .padding(.horizontal, 11).padding(.vertical, 6)
                        .background(V5.accent, in: Capsule())
                        .foregroundStyle(.white)
                    }
                    .disabled(isDistilling)
                    .buttonStyle(.plain)
                }
            }
            if current.isEmpty {
                Text(playbookCat == "inbox" ? "目前没有待审批的经验卡片。" : "该分类暂无经验卡片。")
                    .font(.system(size: 13.5)).foregroundStyle(V5.sub)
                    .padding(20).frame(maxWidth: .infinity).porcelain(20)
            } else {
                ForEach(current) { c in
                    MoloPlaybookCardView(
                        card: c,
                        onApprove: { Task { await vm.playbookAction(c, action: "approve") } },
                        onEdit: { editingCard = c },
                        onDelete: { Task { await vm.playbookAction(c, action: "delete") } }
                    )
                }
            }
        }
    }

    private func pbChip(_ key: String, _ title: String) -> some View {
        let sel = playbookCat == key
        return Button { playbookCat = key } label: {
            Text(title).font(.system(size: 12.5, weight: sel ? .bold : .medium))
                .foregroundStyle(sel ? .white : V5.ink)
                .padding(.horizontal, 12).padding(.vertical, 6)
                .background(sel ? V5.accent : V5.card, in: Capsule())
        }.buttonStyle(.plain)
    }
}

// MARK: - 独立小视图（防 Swift 编译器超时）

struct MoloStageCardView: View {
    let title: String
    let stageKey: String
    let isWork: Bool
    let hasDayRecord: Bool
    let stage: MoloStageRun?
    @Binding var modelTab: Int
    var onRerun: () -> Void
    var onAskFollowUp: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(title).font(.system(size: 16.5, weight: .bold)).foregroundStyle(V5.ink)
                Spacer()
                Button("立即补跑") { onRerun() }
                    .font(.system(size: 12, weight: .semibold))
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .background(V5.accentSoft, in: Capsule())
                    .foregroundStyle(V5.accent)
                    .buttonStyle(.plain)
            }
            contentBody
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .porcelain(20)
    }

    @ViewBuilder
    private var contentBody: some View {
        let st = stage?.status ?? "pending"
        if st == "pending" {
            Text(hasDayRecord
                 ? "已有当天记录，该阶段复盘尚未生成（等待音频转写定稿，或点击右上角立即补跑）"
                 : "当天暂无录音或尚未同步到 M1（回家连 Wi-Fi 上传后自动生成，也可点右上角手动尝试）")
                .font(.system(size: 13.5)).foregroundStyle(V5.sub)
        } else if st == "empty" {
            Text("该时段无有效对话记录").font(.system(size: 13.5)).foregroundStyle(V5.sub)
        } else if st != "done" {
            Text("状态：\(st == "deferred_quota" ? "额度受限已顺延，可点右上角立即补跑" : st)")
                .font(.system(size: 13.5)).foregroundStyle(V5.amber)
        } else if let p = stage?.primary {
            let hasGem = stage?.second_opinion?.status == "done"
            Picker("视角", selection: $modelTab) {
                Text("主视角 (\(p._model ?? "Codex"))").tag(0)
                Text("Gemini 第二视角\(hasGem ? " ✦" : "")").tag(1)
            }
            .pickerStyle(.segmented)

            if modelTab == 0 {
                primaryBody(p)
            } else {
                secondOpinionBody(stage?.second_opinion)
            }
            Divider().opacity(0.45).padding(.top, 4)
            Button(action: onAskFollowUp) {
                HStack(spacing: 8) {
                    Image(systemName: "sparkles").font(.system(size: 13.5, weight: .bold))
                    Text("基于这篇复盘继续追问").font(.system(size: 14, weight: .semibold))
                    Spacer()
                    Text("Codex · Gemini").font(.system(size: 11.5, weight: .medium)).opacity(0.8)
                    Image(systemName: "chevron.right").font(.system(size: 11, weight: .bold)).opacity(0.75)
                }
                .foregroundStyle(V5.accent)
                .padding(.horizontal, 13).padding(.vertical, 11)
                .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 14))
            }
            .buttonStyle(PressStyle())
        }
    }

    @ViewBuilder
    private func primaryBody(_ p: MoloPrimaryStageData) -> some View {
        if p._failover_from != nil {
            Text("主模型受限，已由 Gemini 自动兜底完成（未扣主模型额度）")
                .font(.system(size: 11.5, weight: .semibold)).foregroundStyle(V5.green)
                .padding(.horizontal, 9).padding(.vertical, 4)
                .background(V5.greenSoft, in: Capsule())
        }
        if let hl = isWork ? p.headline : p.life_headline, !hl.isEmpty {
            Text(hl).font(.system(size: 15, weight: .semibold)).foregroundStyle(V5.ink).lineSpacing(3)
        }
        if isWork {
            bulletGroup("核心推进", p.highlights)
            bulletGroup("技术研发与项目管理", p.tech_and_project)
            bulletGroup("向上沟通与跨部门协同", p.communication_and_org)
            bulletGroup("个人长期成长洞察", p.growth_insights)
        } else {
            bulletGroup("晚间工作补充", p.work_supplement)
            if let coaches = p.relationship_coach, !coaches.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("亲密关系沟通教练").font(.system(size: 13.5, weight: .bold)).foregroundStyle(V5.accent)
                    ForEach(coaches) { c in
                        VStack(alignment: .leading, spacing: 4) {
                            if let s = c.scene { Text(s).font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink) }
                            if let q = c.quote { Text("原话：「\(q)」").font(.system(size: 12.5)).foregroundStyle(V5.sub) }
                            if let n = c.needs { Text("双方需求：\(n)").font(.system(size: 13)).foregroundStyle(V5.ink) }
                            if let b = c.better_phrasing { Text("替代话术：「\(b)」").font(.system(size: 13, weight: .medium)).foregroundStyle(V5.green) }
                        }
                        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12))
                    }
                }
            }
            bulletGroup("社交与向上表达", p.social_playbook)
            bulletGroup("个人长期成长洞察", p.growth_insights)
        }
    }

    @ViewBuilder
    private func secondOpinionBody(_ so: MoloSecondOpinion?) -> some View {
        if let so, so.status == "done" {
            bulletGroup("盲点与另一种解读", so.blind_spots)
            if let phs = so.better_phrasings, !phs.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("高情商替代话术").font(.system(size: 13.5, weight: .bold)).foregroundStyle(V5.accent)
                    ForEach(phs) { ph in
                        VStack(alignment: .leading, spacing: 4) {
                            if let o = ph.original { Text("原话：「\(o)」").font(.system(size: 12.5)).foregroundStyle(V5.sub) }
                            if let s = ph.suggested { Text("建议：「\(s)」").font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink) }
                            if let w = ph.why { Text("原因：\(w)").font(.system(size: 12.5)).foregroundStyle(V5.sub) }
                        }
                        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12))
                    }
                }
            }
            if let t = so.long_term_takeaway, !t.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("长期成长建议").font(.system(size: 13.5, weight: .bold)).foregroundStyle(V5.accent)
                    Text(t).font(.system(size: 13.5)).foregroundStyle(V5.ink).lineSpacing(3)
                }
                .padding(11).frame(maxWidth: .infinity, alignment: .leading)
                .background(V5.accentSoft, in: RoundedRectangle(cornerRadius: 12))
            }
        } else {
            Text(so?.note ?? "Gemini 第二视角尚未生成或正在后台补挂，可点击右上角「立即补跑」。")
                .font(.system(size: 13)).foregroundStyle(V5.sub)
        }
    }

    @ViewBuilder
    private func bulletGroup(_ heading: String, _ items: [String]?) -> some View {
        if let arr = items, !arr.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(heading).font(.system(size: 13.5, weight: .bold)).foregroundStyle(V5.accent)
                ForEach(arr, id: \.self) { line in
                    HStack(alignment: .firstTextBaseline, spacing: 7) {
                        Text("•").foregroundStyle(V5.accent).fontWeight(.bold)
                        Text(line).font(.system(size: 13.5)).foregroundStyle(V5.ink).lineSpacing(3)
                    }
                }
            }
        }
    }
}

struct MoloTodoRowView: View {
    let td: MoloTodoItem
    let reminderError: String?
    var onAction: (String, String) -> Void
    @State private var pickingDate = false
    @State private var chosen = Date().addingTimeInterval(3600)
    @ObservedObject private var phone = PhoneReminders.shared

    init(td: MoloTodoItem, reminderError: String?, onAction: @escaping (String, String) -> Void) {
        self.td = td
        self.reminderError = reminderError
        self.onAction = onAction
    }

    private var receipt: PhoneReceipt? { phone.receipt(for: td) }
    private var needsDate: Bool { receipt == nil && td.needsPhoneDate }
    private var dueLabel: String {
        if needsDate { return td.due_kind == "unknown" ? "日期待确认" : "请重选时间" }
        let plan = receipt?.plan ?? td.phone_plan
        let raw = plan?.due ?? "\(td.due_date ?? "") \(td.due_time ?? "")"
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: (plan?.zone_minutes ?? 480) * 60)
        formatter.dateFormat = "yyyy-MM-dd"
        let today = formatter.string(from: Date())
        let tomorrow = formatter.string(from: Date().addingTimeInterval(86400))
        if raw.hasPrefix(today + " ") { return "今天 " + String(raw.suffix(5)) }
        if raw.hasPrefix(tomorrow + " ") { return "明天 " + String(raw.suffix(5)) }
        return raw
    }
    private var busy: Bool { phone.busy.contains(td.todo_id) }
    private var label: String {
        if busy { return "正在处理…" }
        if let r = receipt {
            switch r.phase {
            case .prepared: return "操作待核对"
            case .pending: return r.removed ? "已撤销 · 待同步" : "已加入 · 待同步"
            case .confirmed: return r.removed ? "已撤销" : "已入提醒"
            case .conflict: return "请核对苹果提醒事项"
            }
        }
        switch td.status {
        case "skipped_past": return "已过期"
        case "phone_added": return "已加入 · 待核对"
        case "phone_revoked": return "已撤销 · 待核对"
        case "phone_conflict", "conflict_manual_edit", "needs_recheck_source_changed": return "请核对提醒"
        case "synced": return "已入提醒"
        case "revoked": return "已撤销"
        default: return td.pending_op != nil ? "Mac 处理中" : "待确认候选"
        }
    }

    private var action: String? {
        if let r = receipt {
            if r.phase == .prepared { return r.removed ? "revoke" : "promote" }
            if r.phase == .conflict { return "recheck" }
            if r.removed { return nil }
            return "revoke"
        }
        guard td.pending_op == nil else { return nil }
        if td.status == "skipped_past" && td.phone_choice != nil { return "promote" }
        if ["candidate", "revoked", "failed"].contains(td.status) { return "promote" }
        return td.status == "synced" ? "revoke" : nil
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    let synced = label.hasPrefix("已入") || label.hasPrefix("已加入")
                    Text(label)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(synced ? V5.green : V5.accent)
                        .padding(.horizontal, 7).padding(.vertical, 2)
                        .background(synced ? V5.greenSoft : V5.accentSoft, in: Capsule())
                    Text(dueLabel)
                        .font(.system(size: 11.5).monospacedDigit()).foregroundStyle(V5.sub)
                }
                Text(td.title).font(.system(size: 14.5, weight: .semibold)).foregroundStyle(V5.ink)
                if let q = td.source_quote, !q.isEmpty {
                    Text("原话：「\(q)」").font(.system(size: 12)).foregroundStyle(V5.sub)
                }
                if let err = reminderError ?? td.conflict_reason, !err.isEmpty {
                    Text("提示：\(err)").font(.system(size: 11.5)).foregroundStyle(V5.amber)
                }
            }
            Spacer(minLength: 6)
            if let action {
                let button = action == "recheck" ? "核对" :
                    (receipt?.phase == .prepared ? "重试" : (action == "promote" ? "加入提醒" : "撤销"))
                Button(needsDate ? "选时间" : button) {
                    if needsDate {
                        chosen = Date().addingTimeInterval(3600)
                        pickingDate = true
                    } else { onAction(action, "") }
                }
                    .font(.system(size: 12, weight: .semibold))
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(action == "promote" ? V5.accent : V5.cardSoft, in: Capsule())
                    .foregroundStyle(action == "promote" ? Color.white : V5.sub)
                    .buttonStyle(.plain).disabled(busy)
            }
        }
        .padding(.vertical, 4)
        .sheet(isPresented: $pickingDate) {
            NavigationStack {
                Form {
                    Text(td.title)
                    DatePicker("提醒时间", selection: $chosen, in: Date()..., displayedComponents: [.date, .hourAndMinute])
                    Text(td.offlinePlan == nil ? "按 Mac 所在时区填写。确认时需连接 Mac。" :
                         "按手机当地时间选择。直接加入苹果提醒事项，连上 Mac 后自动核对。").font(.footnote)
                    Button("确认并加入提醒") {
                        let f = DateFormatter()
                        f.locale = Locale(identifier: "en_US_POSIX")
                        f.dateFormat = "yyyy-MM-dd HH:mm"
                        if let plan = td.offlinePlan, (-840...840).contains(plan.zone_minutes) {
                            f.timeZone = TimeZone(secondsFromGMT: plan.zone_minutes * 60)
                        }
                        pickingDate = false
                        onAction("promote", f.string(from: chosen))
                    }
                    .disabled(!needsDate || busy || action != "promote" || chosen <= Date())
                }
                .navigationTitle("选择提醒日期")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { Button("取消") { pickingDate = false } }
            }
            .presentationDetents([.medium, .large])
        }
    }
}

struct MoloPlaybookCardView: View {
    let card: MoloPlaybookCard
    var onApprove: () -> Void
    var onEdit: () -> Void
    var onDelete: () -> Void

    @State private var showEvidence = false

    private var countBadgeStyle: (bg: Color, fg: Color, ring: Color) {
        switch card.confirmCount {
        case ...1:
            return (V5.accent.opacity(0.11), V5.sub, .clear)
        case 2:
            return (V5.accent.opacity(0.24), V5.accent, .clear)
        case 3:
            return (V5.accent.opacity(0.52), .white, .clear)
        case 4:
            return (V5.accent.opacity(0.80), .white, .clear)
        default:
            return (V5.accent, .white, V5.amber.opacity(0.65))
        }
    }

    var body: some View {
        let evItems = card.evidence ?? []
        let hasHistory = !evItems.isEmpty
        let badge = countBadgeStyle
        let countText = card.confirmCount > 99 ? "99+" : "\(card.confirmCount)"

        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 4) {
                    if let t = card.topic, !t.isEmpty {
                        HStack(spacing: 6) {
                            Text(t)
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(V5.accent)
                                .padding(.horizontal, 7).padding(.vertical, 2)
                                .background(V5.accentSoft, in: Capsule())
                            if card.isPrincipleCard {
                                Text("核心准则")
                                    .font(.system(size: 10.5, weight: .semibold))
                                    .foregroundStyle(V5.green)
                                    .padding(.horizontal, 6).padding(.vertical, 2)
                                    .background(V5.greenSoft, in: Capsule())
                            }
                            Text(card.date)
                                .font(.system(size: 11).monospacedDigit())
                                .foregroundStyle(V5.faint)
                        }
                    }
                    Text(card.title)
                        .font(.system(size: 15.5, weight: .bold))
                        .foregroundStyle(V5.ink)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 4)
                Text(countText)
                    .font(.system(size: card.confirmCount > 9 ? 10.5 : 12, weight: .bold).monospacedDigit())
                    .foregroundStyle(badge.fg)
                    .frame(width: 24, height: 24)
                    .background(badge.bg, in: Circle())
                    .overlay(Circle().strokeBorder(badge.ring, lineWidth: badge.ring == .clear ? 0 : 1.5))
                    .accessibilityLabel("已印证 \(card.confirmCount) 次")
            }

            if let r = card.actionable_rule, !r.isEmpty {
                Text(r)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(V5.accent)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.insight.isEmpty && card.insight != (card.actionable_rule ?? "") {
                Text(card.insight)
                    .font(.system(size: 13))
                    .foregroundStyle(V5.sub)
                    .lineSpacing(2.5)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if hasHistory {
                Button {
                    withAnimation(.easeInOut(duration: 0.2)) { showEvidence.toggle() }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: showEvidence ? "chevron.down" : "chevron.right")
                            .font(.system(size: 10.5, weight: .semibold))
                        Text("已印证 \(card.confirmCount) 次 · \(showEvidence ? "收起" : "查看")历史案例与原话（\(evItems.count)）")
                            .font(.system(size: 12, weight: .medium))
                        Spacer()
                    }
                    .foregroundStyle(V5.sub)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
                .buttonStyle(.plain)

                if showEvidence {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(evItems) { ev in
                            VStack(alignment: .leading, spacing: 3) {
                                HStack(spacing: 6) {
                                    Text(ev.date)
                                        .font(.system(size: 11, weight: .semibold).monospacedDigit())
                                        .foregroundStyle(V5.accent)
                                    Text(ev.title)
                                        .font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(V5.ink)
                                        .lineLimit(2)
                                }
                                if let q = ev.source_quote, !q.isEmpty {
                                    Text("原话：「\(q)」")
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(V5.sub)
                                } else if let ins = ev.insight, !ins.isEmpty {
                                    Text(ins)
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(V5.sub)
                                }
                            }
                            .padding(8)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(V5.cardSoft.opacity(0.7), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        }
                    }
                }
            } else if let q = card.source_quote, !q.isEmpty {
                Text("原话：「\(q)」").font(.system(size: 12)).foregroundStyle(V5.sub)
            }

            HStack(spacing: 10) {
                if card.status == "pending" {
                    Button("认可入库") { onApprove() }
                        .font(.system(size: 12.5, weight: .semibold))
                        .padding(.horizontal, 12).padding(.vertical, 6)
                        .background(V5.accent, in: Capsule()).foregroundStyle(.white)
                        .buttonStyle(.plain)
                }
                Button("编辑") { onEdit() }
                    .font(.system(size: 12.5, weight: .medium))
                    .padding(.horizontal, 12).padding(.vertical, 6)
                    .background(V5.cardSoft, in: Capsule()).foregroundStyle(V5.ink)
                    .buttonStyle(.plain)
                Button(card.status == "pending" ? "丢弃" : "删除") { onDelete() }
                    .font(.system(size: 12.5, weight: .medium))
                    .padding(.horizontal, 12).padding(.vertical, 6)
                    .background(V5.redSoft, in: Capsule()).foregroundStyle(V5.red)
                    .buttonStyle(.plain)
            }
        }
        .padding(14).frame(maxWidth: .infinity, alignment: .leading).porcelain(18)
    }
}

struct MoloPlaybookEditSheet: View {
    let card: MoloPlaybookCard
    var onSave: ([String: Any]) -> Void
    @Environment(\.dismiss) private var dismiss

    @State private var title: String
    @State private var insight: String
    @State private var rule: String
    @State private var cat: String

    init(card: MoloPlaybookCard, onSave: @escaping ([String: Any]) -> Void) {
        self.card = card
        self.onSave = onSave
        _title = State(initialValue: card.title)
        _insight = State(initialValue: card.insight)
        _rule = State(initialValue: card.actionable_rule ?? "")
        _cat = State(initialValue: card.display_category)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("分类") {
                    Picker("分类", selection: $cat) {
                        Text("工作经验").tag("work")
                        Text("社交秘诀").tag("social")
                        Text("亲密关系").tag("relationship")
                    }.pickerStyle(.segmented)
                }
                Section("内容（保存后受人工保护，重跑复盘不会覆盖）") {
                    TextField("标题", text: $title)
                    TextField("核心洞察", text: $insight, axis: .vertical).lineLimit(3...6)
                    TextField("可执行准则", text: $rule, axis: .vertical).lineLimit(2...4)
                }
            }
            .navigationTitle("编辑经验卡片")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        onSave(["title": title, "insight": insight, "actionable_rule": rule, "display_category": cat])
                        dismiss()
                    }.fontWeight(.semibold)
                }
            }
        }
    }
}

struct MoloPlaybookCreateSheet: View {
    let defaultCategory: String
    var onCreate: (String, String, String, String, String, String) async -> String?
    @Environment(\.dismiss) private var dismiss

    @State private var cat: String
    @State private var topic: String
    @State private var title: String = ""
    @State private var rule: String = ""
    @State private var insight: String = ""
    @State private var idemKey: String = "pbcreate-\(Int(Date().timeIntervalSince1970))-\(UUID().uuidString.prefix(8).lowercased())"
    @State private var saving: Bool = false
    @State private var errMsg: String?

    private let presetTopics = ["工作推进", "研发项目", "客户沟通", "领导沟通", "亲密关系", "长辈沟通"]

    init(defaultCategory: String, onCreate: @escaping (String, String, String, String, String, String) async -> String?) {
        self.defaultCategory = defaultCategory
        self.onCreate = onCreate
        let safeCat = (defaultCategory == "social" || defaultCategory == "relationship") ? defaultCategory : "work"
        _cat = State(initialValue: safeCat)
        _topic = State(initialValue: safeCat == "relationship" ? "亲密关系" : "工作推进")
    }

    private func resetIdem() {
        idemKey = "pbcreate-\(Int(Date().timeIntervalSince1970))-\(UUID().uuidString.prefix(8).lowercased())"
    }

    var body: some View {
        NavigationStack {
            Form {
                if let err = errMsg {
                    Section {
                        Text(err).font(.system(size: 13)).foregroundStyle(V5.red)
                    }
                }
                Section("分类") {
                    Picker("分类", selection: $cat) {
                        Text("工作经验").tag("work")
                        Text("社交秘诀").tag("social")
                        Text("亲密关系").tag("relationship")
                    }.pickerStyle(.segmented)
                        .onChange(of: cat) { _, _ in resetIdem() }
                }
                Section("场景维度") {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(presetTopics, id: \.self) { t in
                                Button {
                                    topic = t
                                    if t == "亲密关系" { cat = "relationship" }
                                    else if t == "长辈沟通" { cat = "social" }
                                    resetIdem()
                                } label: {
                                    Text(t)
                                        .font(.system(size: 12.5, weight: topic == t ? .semibold : .medium))
                                        .padding(.horizontal, 10).padding(.vertical, 5)
                                        .background(topic == t ? V5.accent : V5.cardSoft, in: Capsule())
                                        .foregroundStyle(topic == t ? .white : V5.ink)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    TextField("自定义维度标签（最多 40 字）", text: $topic)
                        .onChange(of: topic) { _, _ in resetIdem() }
                }
                Section("核心准则（存入后受人工保护，AI 精炼不覆盖）") {
                    TextField("标题（选填，留空自动提炼）", text: $title)
                        .onChange(of: title) { _, _ in resetIdem() }
                    TextField("可执行准则（1–2 句话，最多 1000 字）", text: $rule, axis: .vertical).lineLimit(2...5)
                        .onChange(of: rule) { _, _ in resetIdem() }
                    TextField("补充背景 / 续聊心得（选填，最多 2000 字）", text: $insight, axis: .vertical).lineLimit(2...5)
                        .onChange(of: insight) { _, _ in resetIdem() }
                }
            }
            .navigationTitle("存入经验库")
            .navigationBarTitleDisplayMode(.inline)
            .interactiveDismissDisabled(saving)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    Button(saving ? "保存中…" : "存入") {
                        let cTopic = topic.trimmingCharacters(in: .whitespacesAndNewlines)
                        let cTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
                        let cRule = rule.trimmingCharacters(in: .whitespacesAndNewlines)
                        let cInsight = insight.trimmingCharacters(in: .whitespacesAndNewlines)
                        if cTopic.count > 40 { errMsg = "维度标签最多 40 字"; return }
                        if cTitle.count > 120 { errMsg = "标题最多 120 字"; return }
                        if cRule.count > 1000 { errMsg = "核心准则最多 1000 字（当前 \(cRule.count) 字）"; return }
                        if cInsight.count > 2000 { errMsg = "补充说明最多 2000 字（当前 \(cInsight.count) 字）"; return }
                        errMsg = nil
                        saving = true
                        Task {
                            let err = await onCreate(cat, cTopic, cTitle, cRule, cInsight, idemKey)
                            saving = false
                            if let err {
                                errMsg = err
                            } else {
                                dismiss()
                            }
                        }
                    }
                    .fontWeight(.semibold)
                    .disabled(saving || (rule.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && insight.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty))
                }
            }
        }
    }
}

struct MoloPeriodicCardView: View {
    let item: MoloPeriodicItem
    var onDelete: (() -> Void)? = nil

    var body: some View {
        let slug = item.period_key.split(separator: ":").last.map(String.init) ?? item.period_key
        let s = item.summary
        let customTitle = [s?.title, s?.focus_topic].compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }.first { !$0.isEmpty }
        let heading: String = {
            if item.period_type == "custom", let ct = customTitle {
                return ct
            }
            if item.period_type == "yearly" {
                return "\(slug) 年度复盘"
            }
            return "\(slug)（\(item.start_date) ~ \(item.end_date)）"
        }()
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(heading)
                        .font(.system(size: 15, weight: .bold)).foregroundStyle(V5.ink)
                    if item.period_type == "custom" || item.period_type == "yearly" {
                        Text("\(item.start_date) ~ \(item.end_date)")
                            .font(.system(size: 11.5).monospacedDigit()).foregroundStyle(V5.sub)
                    }
                }
                Spacer()
                HStack(spacing: 8) {
                    Text(item.model ?? item.provider ?? "").font(.system(size: 11)).foregroundStyle(V5.sub)
                    if let onDelete {
                        Button(role: .destructive, action: onDelete) {
                            Image(systemName: "trash").font(.system(size: 12)).foregroundStyle(V5.sub)
                        }.buttonStyle(.plain)
                    }
                }
            }
            if let topic = s?.focus_topic, !topic.isEmpty {
                Label("聚焦主题：\(topic)", systemImage: "scope")
                    .font(.system(size: 12, weight: .semibold)).foregroundStyle(V5.accent)
                    .padding(.horizontal, 9).padding(.vertical, 4)
                    .background(V5.accentSoft, in: Capsule())
            }
            if let h = s?.headline, !h.isEmpty {
                Text(h).font(.system(size: 14.5, weight: .semibold)).foregroundStyle(V5.ink)
            }
            sec("工作与项目汇总", s?.work_summary)
            sec("生活与社交观察", s?.life_and_social)
            sec("反复出现的模式", s?.recurring_patterns)
            sec("亮点与经验沉淀", s?.growth_wins)
            sec(item.period_type == "yearly" ? "明年行动抓手" : item.period_type == "custom" ? "后续行动抓手" : "下一周期抓手", s?.next_period_focus)
        }
        .padding(15).frame(maxWidth: .infinity, alignment: .leading).porcelain(20)
    }

    @ViewBuilder
    private func sec(_ title: String, _ arr: [String]?) -> some View {
        if let list = arr, !list.isEmpty {
            VStack(alignment: .leading, spacing: 5) {
                Text(title).font(.system(size: 13, weight: .bold)).foregroundStyle(V5.accent)
                ForEach(list, id: \.self) { x in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text("•").foregroundStyle(V5.accent)
                        Text(x).font(.system(size: 13.5)).foregroundStyle(V5.ink)
                    }
                }
            }
        }
    }
}
