import SwiftUI

/// 来源只由 Mac 确认。打开页面时读取一次，不唤醒手机后台任务。
struct HealthSyncView: View {
    @State private var status: [String: Any] = [:]
    @State private var busy = false
    @State private var failure: String?
    private var mode: String { status["mode"] as? String ?? "" }

    private func timeLabel(_ raw: Any?) -> String {
        guard let n = raw as? NSNumber, n.doubleValue > 0 else { return "暂无" }
        return Date(timeIntervalSince1970: n.doubleValue / 1000)
            .formatted(.dateTime.month().day().hour().minute())
    }

    private var issue: String? {
        switch status["issue"] as? String {
        case "folder": return "Mac 无法访问导出目录。请检查 iCloud 云盘和文件夹权限。"
        case "download": return "部分文件还在云端。在 Mac 上为 Health 文件夹选择「保留下载」。"
        case "file": return "有 \(status["failed"] as? Int ?? 0) 个文件未能读取，Mac 将自动重试。"
        case "marks": return "训练已收到，健身标签待补写。Mac 将自动重试。"
        default: break
        }
        if (status["has_more"] as? NSNumber)?.boolValue == true { return "还有数据未导出，请在 Health Export 继续导出。" }
        guard let ms = status["last_export"] as? NSNumber else { return "等待 Health Export 首次导出 JSON。" }
        if Date().timeIntervalSince1970 - ms.doubleValue / 1000 > 86400 {
            return "超过一天没有新导出。解锁手机后，在 Health Export 点 Export Now。"
        }
        return nil
    }

    private func option(_ key: String, _ title: String, _ icon: String) -> some View {
        Button {
            guard !busy, mode != key else { return }
            Task { await refresh(["mode": key]) }
        } label: {
            HStack {
                Label(title, systemImage: icon).foregroundStyle(.primary)
                Spacer()
                if key == mode { Image(systemName: "checkmark").foregroundStyle(Color.accentColor) }
            }.contentShape(Rectangle())
        }
        .accessibilityAddTraits(mode == key ? .isSelected : [])
    }

    var body: some View {
        List {
            Section {
                option("icloud", "iCloud 云盘 · JSON", "icloud")
                option("shortcut", "快捷指令直传", "square.stack.3d.up")
                option("off", "暂停健康同步", "pause.circle")
            } header: {
                Text("Mac 接收方式")
            } footer: {
                Text("只接收选中的来源。切换不会删除历史数据，也不会关闭手机上的个人自动化。")
            }
            .disabled(busy || mode.isEmpty || DemoV5.on)
            if let failure {
                Section { Text(failure).foregroundStyle(.secondary) }
            }
            if mode == "icloud" {
                Section {
                    LabeledContent("最近导出", value: timeLabel(status["last_export"]))
                    LabeledContent("最近入库", value: timeLabel(status["last_import"]))
                    LabeledContent("Mac 最近检查", value: timeLabel(status["last_scan"]))
                    LabeledContent("已读文件", value: String(status["files"] as? Int ?? 0))
                    if let issue { Text(issue).foregroundStyle(.orange) }
                } header: {
                    Text("Health Export")
                } footer: {
                    Text("选择 JSON，导出到 iCloud 云盘的 Molo/Health，勾选 Workouts。Mac 每 5 分钟检查一次。检查只读取已导出的文件。")
                }
            } else if mode == "shortcut" {
                Section {
                    LabeledContent("最近直传", value: timeLabel(status["last_shortcut"]))
                } footer: {
                    Text("运行「同步Molo健康-极速版」。健身开始和结束自动化可以照常使用。")
                }
            }
            if let latest = status["latest"] as? [String: Any] {
                Section("已入库的最新记录") {
                    LabeledContent("心率", value: timeLabel(latest["hr"]))
                    LabeledContent("心率变异性", value: timeLabel(latest["hrv"]))
                    LabeledContent("睡眠", value: timeLabel(latest["sleep"]))
                    LabeledContent("体能训练", value: timeLabel(latest["workout"]))
                }
            }
            Section {
                Button {
                    Task { await refresh(mode == "icloud" ? ["scan": true] : nil) }
                } label: {
                    HStack {
                        Text(mode == "icloud" ? "让 Mac 立即检查" : "刷新状态")
                        Spacer()
                        if busy { ProgressView() }
                    }
                }.disabled(busy)
            } footer: {
                Text("JSON 中带起止时间的训练会补成「今日」健身标签，优先保留已有标签。关闭后台刷新时，可解锁后手动导出。")
            }
        }
        .navigationTitle("健康数据")
        .navigationBarTitleDisplayMode(.inline)
        .task { await refresh() }
    }

    @MainActor private func refresh(_ command: [String: Any]? = nil) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            let result = try await Server.call("/v1/molo/health_sync", method: command == nil ? "GET" : "POST",
                                               json: command, timeout: 30)
            guard result["mode"] is String else { throw URLError(.cannotParseResponse) }
            status = result
            failure = nil
        } catch {
            status = [:]
            failure = "暂时无法确认状态，请连接运行 Molo 1.3.0 或更高版本的 Mac 后刷新。"
        }
    }
}
