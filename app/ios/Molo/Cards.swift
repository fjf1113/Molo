import SwiftUI

/// 第三栏「总结」（0.9，照原型 /p/yuyin-summary-proto-2afdb8/）：AI 读完一段记录后发的一张张卡片。
/// 用户 12-01 定的：每段结束就读，有价值才发；收藏 / 已处理 / 忽略（都能撤销），忽略过的那类少发；要紧的推手机；当天的第二天清空，只留收藏。
struct InsightCard: Decodable, Identifiable, Equatable {
    struct Quote: Decodable, Equatable { var t: String?; var who: String?; var text: String? }
    struct Ctx: Decodable, Equatable { var t: String; var who: String; var text: String; var hit: Bool? }
    let id: Int
    let day: String
    let a_ms: Int, b_ms: Int
    let scene: String
    let type: String
    let title: String
    let body: String
    var quote: Quote? = nil
    var better: String? = nil
    var action: String? = nil
    var score: Int? = nil
    var urgent: Bool? = nil
    var urgent_why: String? = nil
    var ctx: [Ctx]? = nil
    var state: String
    let from: String, to: String

    var kind: (name: String, icon: String, color: Color) {
        switch type {
        case "express": return (String(localized: "表达"), "text.bubble", .purple)
        case "stress": return (String(localized: "压力"), "heart.text.square", .red)
        case "todo": return (String(localized: "要做的"), "checkmark.square", .blue)
        case "followup": return (String(localized: "跟进"), "arrow.uturn.forward.circle", .orange)
        default: return (String(localized: "照顾自己"), "leaf", .green)
        }
    }
}
