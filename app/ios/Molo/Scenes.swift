import AVFoundation
import SwiftUI

// MARK: 场景：时间轴、阅读、总结都按它分（家里 0.11 的 /v1/day 给 scenes；老的服务或演示数据在手机上按地点和间隔自己分）

struct SceneData: Decodable {
    let a: Int
    let b: Int
    var scene: String? = nil        // 你在后台标的或机器猜的场景：在家 / 办公室 / 路上…
    var place: String? = nil
    var title: String? = nil
    var source: String? = nil       // label 你标的 / guess 机器猜的 / talk 只有对话 / health 手表记的睡觉、锻炼
    var ai: String? = nil           // AI 总结里起的标题（写过才有）
    var mode: String? = nil         // 「路上」主要怎么在动：walking / running / cycling / automotive
    var judge: Judge? = nil         // 0.13：AI 判断这段在干什么
    var summ: SummBody? = nil       // 这段的录音总结
    var fb: Feedback? = nil         // 你点过的「对 / 不对」
    // 0.15：这段的依据够不够（服务端算的）
    var cov: Cov? = nil
    var trust: String? = nil        // full 依据齐全 / nopend 没录音（推测）/ nowatch 没心率 / none 没数据
    var why: String? = nil          // 缺了的那样为什么缺：「吊坠 13:02 没电了，15:38 才回来」
    var cards: Int? = nil           // 这段有几张卡片（值得注意的事）
    var filled: Bool? = nil         // 你在「补一句」里补的
    var guess: Bool? = nil          // 0.17：没戴手表的夜里，按手机推算的睡觉
    var v5: SceneV5? = nil          // 0.18：做得好 / 可改进 / 代表性原话 / 压力分 / 几条灵感
    var mark_id: String? = nil      // Molo：活动区间标记切分出的独立场景
    var mark_tag: String? = nil
    var mark_title: String? = nil
    var mark_note: String? = nil
    var aux: SceneAux? = nil        // Molo v1.4.1：可选外设音频输出与充电摘要（X-Ray 透视展示）
}
struct SceneAux: Decodable, Equatable { var audio: [String: Int]? = nil; var charging_min: Int? = nil }
struct Cov: Decodable, Equatable { var audio: Double; var hr: Double; var phone: Double }
struct Judge: Decodable, Equatable { var doing: String; var short: String? = nil; var sure: String? = nil; var why: [String]? = nil; var body: String? = nil; var tip: String? = nil }
struct SummBody: Decodable, Equatable { var title: String; var gist: String; var points: [String]? = nil; var todos: [String]? = nil }
struct Feedback: Decodable, Equatable { var ok: Bool; var fix: String? = nil }
struct DayAI: Decodable { var headline: String; var highlights: [String]? = nil; var body: String? = nil; var tip: String? = nil }

/// 移动方式的中文名
func moveName(_ k: String?) -> String? {
    switch k { case "walking": return "走路"; case "running": return "跑步"; case "cycling": return "骑车"; case "automotive": return "驾乘"; default: return nil }
}

/// 手机上用的一个场景：时间、叫什么、里面的几段对话。
struct DayScene: Identifiable, Equatable {
    let a: Int, b: Int
    let name: String                // 「办公室」「东湖湾」「路上」
    let place: String?
    let ai: String?
    let guess: Bool
    var segments: [Segment]
    var judge: Judge? = nil         // 0.13：AI 判断
    var summ: SummBody? = nil
    var fb: Feedback? = nil
    var trust = "full", why: String? = nil, cards = 0, filled = false, cov: Cov? = nil, sleepGuess = false
    var v5: SceneV5? = nil
    var markId: String? = nil
    var markTag: String? = nil
    var markTitle: String? = nil
    var markNote: String? = nil
    var aux: SceneAux? = nil
    var id: Int { a }
    static func == (l: DayScene, r: DayScene) -> Bool {
        l.a == r.a && l.b == r.b && l.name == r.name && l.place == r.place && l.ai == r.ai
            && l.judge == r.judge && l.summ == r.summ && l.fb == r.fb
            && l.trust == r.trust && l.cards == r.cards && l.filled == r.filled && l.v5 == r.v5
            && l.markId == r.markId && l.markTag == r.markTag && l.markTitle == r.markTitle && l.markNote == r.markNote
            && l.aux == r.aux
            && l.segments.map(\.count) == r.segments.map(\.count)
    }
    var inferred: Bool { trust == "nopend" && fb?.fix == nil && !filled }    // 没录音，判断只是推测
    var yours: Bool { fb?.fix != nil || filled }                               // 你改过 / 你补的
    /// 卡片的大标题：你改过的 > AI 判断 > 手动标记标题 > 场景名
    var doing: String {
        if let fix = fb?.fix, !fix.isEmpty { return displayName(fix) }
        if let jd = judge?.doing, !jd.isEmpty { return displayName(jd) }
        if let mt = markTitle, !mt.isEmpty { return mt }
        return displayName(name)
    }

    var lines: [Line] { segments.flatMap(\.lines) }
    var clear: Int { segments.reduce(0) { $0 + $1.clearN } }
    var mine: Int { segments.reduce(0) { $0 + $1.mineN } }
    var others: Int { segments.map(\.othersN).max() ?? 0 }
    var talkMs: Int { segments.reduce(0) { $0 + $1.talkMs } }
    var hasTalk: Bool { !segments.isEmpty }
    var start: Int { min(a, segments.first?.start_ms ?? a) }
    var end: Int { max(b, segments.last?.end_ms ?? b) }
    var icon: String { DayScene.icon(name) }
    var tint: Color { DayScene.tint(name) }

    static func icon(_ n: String) -> String {
        switch n {
        case let s where s.contains("睡"): return "moon.zzz.fill"
        case "攀岩": return "figure.climbing"
        case "游泳": return "figure.pool.swim"
        case "瑜伽", "普拉提", "拉伸", "冥想": return "figure.yoga"
        case "力量训练", "核心训练", "HIIT": return "dumbbell.fill"
        case "徒步", "健走": return "figure.hiking"
        case "羽毛球", "篮球", "足球", "网球", "乒乓球", "跳舞", "有氧", "椭圆机", "划船", "爬楼", "锻炼": return "figure.mixed.cardio"
        case let s where s.contains("家"): return "house.fill"
        case let s where s.contains("办公") || s.contains("公司") || s.contains("上班"): return "briefcase.fill"
        case let s where s.contains("开会") || s.contains("评审"): return "person.3.fill"
        case let s where s.contains("1对1") || s.contains("汇报"): return "person.2.fill"
        case let s where s.contains("亲密"): return "heart.fill"
        case let s where s.contains("社交") || s.contains("饭局"): return "sparkles"
        case let s where s.contains("灵感") || s.contains("备忘"): return "lightbulb.fill"
        case let s where s.contains("健身") || s.contains("运动"): return "figure.run"
        case let s where s.contains("驾乘") || s.contains("坐车") || s.contains("开车"): return "car.fill"
        case let s where s.contains("骑车"): return "bicycle"
        case let s where s.contains("跑步"): return "figure.run"
        case let s where s.contains("路上") || s.contains("通勤"): return "figure.walk"
        case let s where s.contains("饭") || s.contains("餐") || s.contains("吃"): return "fork.knife"
        case let s where s.contains("音乐"): return "music.note"
        case let s where s.contains("视频") || s.contains("电视"): return "play.rectangle.fill"
        case "对话": return "bubble.left.and.bubble.right.fill"
        default: return "mappin.and.ellipse"
        }
    }
    static func tint(_ n: String) -> Color {
        switch icon(n) {
        case "moon.zzz.fill": return Color(red: 0.36, green: 0.36, blue: 0.85)
        case "figure.climbing", "figure.pool.swim", "figure.yoga", "dumbbell.fill", "figure.hiking", "figure.mixed.cardio": return Color(red: 0.96, green: 0.45, blue: 0.1)
        case "house.fill": return Color(red: 0.95, green: 0.55, blue: 0.2)
        case "briefcase.fill": return Color(red: 0.2, green: 0.45, blue: 0.9)
        case "figure.walk", "figure.run", "bicycle", "car.fill": return Color(red: 0.2, green: 0.65, blue: 0.45)
        case "fork.knife": return Color(red: 0.85, green: 0.35, blue: 0.35)
        case "music.note", "play.rectangle.fill": return Color(red: 0.6, green: 0.4, blue: 0.85)
        case "bubble.left.and.bubble.right.fill": return Color(red: 0.1, green: 0.6, blue: 0.75)
        default: return Color(red: 0.45, green: 0.5, blue: 0.6)
        }
    }
}

extension DayData {
    /// 这一天的场景，每段对话放进它开始时所在的场景（落在外面的放进最近的那个）。
    func dayScenes(onlyMe: Bool = false) -> [DayScene] {
        let segs: [Segment] = segments.map { s in
            guard onlyMe, s.lines.contains(where: { $0.who != nil }) else { return s }
            return s.with(s.lines.filter { $0.who == "me" })
        }.filter { $0.count > 0 }
        var out: [DayScene]
        if let sc = scenes, !sc.isEmpty {
            out = sc.map { x in
                var name = (x.scene?.isEmpty == false ? x.scene : nil) ?? (x.place?.isEmpty == false ? x.place : nil) ?? "对话"
                if name == "路上", let m = moveName(x.mode) { name = "路上 · " + m }
                return DayScene(a: x.a, b: x.b, name: name, place: x.place == name ? nil : x.place, ai: x.ai, guess: x.source != "label" && x.source != "mark", segments: [],
                                judge: x.judge, summ: x.summ, fb: x.fb, trust: x.trust ?? "full", why: x.why, cards: x.cards ?? 0, filled: x.filled ?? false, cov: x.cov, sleepGuess: x.guess ?? false, v5: x.v5,
                                markId: x.mark_id, markTag: x.mark_tag, markTitle: x.mark_title, markNote: x.mark_note, aux: x.aux)
            }
        } else {
            // 家里没给场景：按地点变了、或者隔了 20 分钟以上来分
            out = []
            for s in segs {
                let name = s.place ?? "对话"
                if let last = out.last, last.name == name, s.start_ms - last.b < 40 * 60_000 {
                    out[out.count - 1] = DayScene(a: last.a, b: s.end_ms, name: name, place: nil, ai: nil, guess: true, segments: [])
                } else {
                    out.append(DayScene(a: s.start_ms, b: s.end_ms, name: name, place: nil, ai: nil, guess: true, segments: []))
                }
            }
        }
        guard !out.isEmpty else { return [] }
        for s in segs {
            let i = out.firstIndex { $0.a <= s.start_ms && s.start_ms < $0.b }
                ?? out.indices.min { abs(dist(out[$0], s)) < abs(dist(out[$1], s)) }!
            out[i].segments.append(s)
        }
        return out
    }
    private func dist(_ x: DayScene, _ s: Segment) -> Int { s.start_ms < x.a ? x.a - s.end_ms : s.start_ms - x.b }
}

/// 毫秒 → 「2 小时 10 分」「25 分钟」（场景用，不到 1 分钟写「1 分钟」）
func span(_ ms: Int) -> String { ms < 60_000 ? String(localized: "1 分钟") : dur(ms) }

/// 一句一句放原声（家里的 /v1/audio）。
@MainActor
final class LinePlayer: NSObject, ObservableObject, AVAudioPlayerDelegate {
    @Published var playing: Int?
    private var queue: [Line] = []
    private var player: AVAudioPlayer?
    func play(_ ls: [Line]) {
        queue = ls.filter { $0.hide != true }
        if queue.isEmpty { queue = ls }
        next()
    }
    private func next() {
        guard !queue.isEmpty else { playing = nil; return }
        let l = queue.removeFirst()
        playing = l.id
        Task {
            do {
                let d = try await Server.audio(lineID: l.id)
                try? AVAudioSession.sharedInstance().setCategory(.playback)
                player = try AVAudioPlayer(data: d)
                player?.delegate = self
                player?.play()
            } catch { next() }
        }
    }
    nonisolated func audioPlayerDidFinishPlaying(_ p: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.next() }
    }
}
