import SwiftUI
import WatchConnectivity

/// 声音从哪来。传输这一层是：硬件 → 手机 → 家里的电脑。
enum Hardware: String, CaseIterable, Identifiable {
    case pendant
    var id: String { rawValue }
    var name: String { String(localized: "Molo 吊坠") }
    var icon: String { "dot.radiowaves.left.and.right" }
}

/// 这台手机有没有配着 Apple Watch。只看配对状态，不往手表传任何东西。
final class WatchLink: NSObject, ObservableObject, WCSessionDelegate {
    enum State { case checking, unsupported, notPaired, paired }
    static let shared = WatchLink()
    @Published var state: State = .checking

    var text: String {
        switch state {
        case .checking: return String(localized: "正在看有没有手表…")
        case .unsupported: return String(localized: "这台设备配不了 Apple Watch")
        case .notPaired: return String(localized: "这台手机还没配对 Apple Watch")
        case .paired: return String(localized: "已和这台手机配对")
        }
    }

    func start() {
        guard WCSession.isSupported() else { state = .unsupported; return }
        guard WCSession.default.delegate == nil else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }
    private func read(_ s: WCSession) { DispatchQueue.main.async { self.state = s.isPaired ? .paired : .notPaired } }
    func session(_ s: WCSession, activationDidCompleteWith st: WCSessionActivationState, error: Error?) { read(s) }
    func sessionWatchStateDidChange(_ s: WCSession) { read(s) }
    func sessionDidBecomeInactive(_ s: WCSession) {}
    func sessionDidDeactivate(_ s: WCSession) { s.activate() }
}

// MARK: 设置 → 硬件

/// 传输这一层的总览：硬件 → 手机 → 家里的电脑，每一段现在什么情况。
struct HardwareView: View {
    @EnvironmentObject var pendant: Pendant
    @EnvironmentObject var store: ChunkStore
    @EnvironmentObject var link: ServerLink

    private var pendantText: (String, Color) {
        switch pendant.link {
        case .connected: return pendant.paused ? (String(localized: "已连接 · 暂停着"), .orange) : (String(localized: "已连接 · 每秒 \(store.packetsPerSec) 包"), .green)
        case .scanning, .connecting: return (String(localized: "正在找…"), .orange)
        case .bluetoothOff: return (String(localized: "手机的蓝牙关着"), .red)
        case .denied: return (String(localized: "没有蓝牙权限"), .red)
        case .unsupported: return (String(localized: "这台设备没有蓝牙"), .gray)
        case .off: return (String(localized: "没连着"), .red)
        }
    }

    var body: some View {
        List {
            Section {
                hop("1", "硬件", "吊坠 · 蓝牙", pendantText.0, pendantText.1)
                hop("2", "手机", "先存下来，10 秒一包", store.uploading ? String(localized: "在传…") : store.pendingMs > 0 ? String(localized: "还有 \(dur(store.pendingMs)) 没传") : String(localized: "都传了"), store.pendingMs > 0 && !store.uploading ? .orange : .green)
                hop("3", "家里的电脑", "收到后转成文字", link.summary.0, [Color.green, .orange, .red][link.summary.1])
            } header: { Text("声音怎么走") } footer: { Text("硬件收声音，手机存着并传回家，家里的电脑转成文字。哪一段断了，前一段先替它存着。") }

            Section {
                HStack(spacing: 12) {
                    Image(systemName: Hardware.pendant.icon).font(.system(size: 20)).frame(width: 34).foregroundStyle(Color.tint)
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(Hardware.pendant.name).foregroundStyle(Color.primary)
                            Text("主力录音").font(.system(size: 11)).foregroundStyle(Color.green)
                                .padding(.horizontal, 6).padding(.vertical, 1)
                                .background(Color.green.opacity(0.15), in: RoundedRectangle(cornerRadius: 5))
                        }
                        Text(pendantText.0).font(.footnote).foregroundStyle(Color.secondary)
                    }
                    Spacer()
                    Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(Color.tint)
                }
            } header: { Text("当前录音硬件") } footer: { Text("Molo 吊坠通过低功耗蓝牙持续录音；Apple Watch 的心率、睡眠与运动数据请前往「设置 → 健康数据」同步。") }
        }
        .navigationTitle("硬件").navigationBarTitleDisplayMode(.inline)
    }

    private func hop(_ n: String, _ title: LocalizedStringKey, _ sub: LocalizedStringKey, _ value: String, _ color: Color) -> some View {
        HStack(spacing: 12) {
            Text(verbatim: n).font(.system(size: 13, weight: .bold)).foregroundStyle(.white).frame(width: 24, height: 24).background(Color.tint, in: Circle())
            TwoLine(title: title, sub: sub)
            Spacer()
            Circle().fill(color).frame(width: 8, height: 8)
            Text(value).font(.subheadline).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.75)
        }
    }
}
