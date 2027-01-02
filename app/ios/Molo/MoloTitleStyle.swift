import SwiftUI
import UIKit

// MARK: - v1.4.5 设备页左上角标题自定义（12 款字体 + 3 档字号 + 5 种艺术字效，仅作用于左上角标题）

enum MoloTitleFont: String, CaseIterable, Identifiable {
    case serif
    case rounded
    case sans
    case mono
    case snell
    case zapfino
    case chalk
    case marker
    case didot
    case copperplate
    case mashanzheng
    case zcoolkuaile

    var id: String { rawValue }

    var label: String {
        switch self {
        case .serif: return "优雅衬线（默认）"
        case .rounded: return "柔和圆体"
        case .sans: return "现代极简"
        case .mono: return "极客等宽"
        case .snell: return "花体签名"
        case .zapfino: return "华丽艺术花体"
        case .chalk: return "黑板粉笔涂鸦"
        case .marker: return "手绘马克笔"
        case .didot: return "高奢杂志风"
        case .copperplate: return "复古金属铭牌"
        case .mashanzheng: return "马善政毛笔"
        case .zcoolkuaile: return "站酷快乐体"
        }
    }

    var shortName: String {
        switch self {
        case .serif: return "优雅衬线"
        case .rounded: return "柔和圆体"
        case .sans: return "现代极简"
        case .mono: return "极客等宽"
        case .snell: return "花体签名"
        case .zapfino: return "华丽花体"
        case .chalk: return "粉笔涂鸦"
        case .marker: return "马克笔"
        case .didot: return "高奢杂志"
        case .copperplate: return "复古铭牌"
        case .mashanzheng: return "毛笔楷书"
        case .zcoolkuaile: return "站酷快乐"
        }
    }

    var badgeTag: String {
        switch self {
        case .serif, .rounded, .sans, .mono: return "中英皆宜"
        case .snell, .zapfino, .chalk, .marker, .didot, .copperplate: return "英文特色"
        case .mashanzheng, .zcoolkuaile: return "中文艺术字"
        }
    }

    var visualScale: CGFloat {
        switch self {
        case .snell: return 1.24
        case .zapfino: return 0.70
        case .chalk: return 0.94
        case .marker: return 1.02
        case .didot: return 1.06
        case .copperplate: return 1.00
        case .mashanzheng: return 1.18
        case .zcoolkuaile: return 1.08
        default: return 1.0
        }
    }

    var tracking: CGFloat {
        switch self {
        case .serif: return 0.6
        case .rounded: return 0.5
        case .sans: return 0.4
        case .mono: return 1.2
        case .snell: return 0.4
        case .zapfino: return 0.2
        case .chalk, .marker: return 0.5
        case .didot: return 1.6
        case .copperplate: return 1.8
        case .mashanzheng: return 1.2
        case .zcoolkuaile: return 1.0
        }
    }

    private var customPostScriptName: String? {
        switch self {
        case .snell: return "SnellRoundhand-Bold"
        case .zapfino: return "Zapfino"
        case .chalk: return "Chalkduster"
        case .marker: return "MarkerFelt-Wide"
        case .didot: return "Didot-Bold"
        case .copperplate: return "Copperplate-Bold"
        case .mashanzheng: return "MaShanZheng-Regular"
        case .zcoolkuaile: return "ZCOOLKuaiLe-Regular"
        default: return nil
        }
    }

    func swiftUIFont(baseSize: CGFloat, isASCII: Bool) -> Font {
        let adjusted = max(16, (baseSize * visualScale).rounded())
        if let ps = customPostScriptName {
            if UIFont(name: ps, size: adjusted) != nil {
                return .custom(ps, size: adjusted)
            }
            // 安全回退：若系统未找到指定字体名，降级至接近的系统字形
            return .system(size: baseSize, weight: .semibold, design: isASCII ? .serif : .rounded)
        }
        switch self {
        case .serif:
            let sz = isASCII ? baseSize : max(18, baseSize - 3)
            return .system(size: sz, weight: .semibold, design: isASCII ? .serif : .serif)
        case .rounded:
            let sz = isASCII ? baseSize : max(18, baseSize - 2)
            return .system(size: sz, weight: .bold, design: .rounded)
        case .sans:
            let sz = isASCII ? baseSize : max(18, baseSize - 2)
            return .system(size: sz, weight: .bold, design: .default)
        case .mono:
            let sz = isASCII ? max(18, baseSize - 1) : max(18, baseSize - 3)
            return .system(size: sz, weight: .bold, design: .monospaced)
        default:
            return .system(size: baseSize, weight: .semibold, design: .serif)
        }
    }

    static func resolve(_ raw: String) -> MoloTitleFont {
        MoloTitleFont(rawValue: raw) ?? .serif
    }
}

enum MoloTitleSize: String, CaseIterable, Identifiable {
    case small
    case medium
    case large

    var id: String { rawValue }

    var label: String {
        switch self {
        case .small: return "小"
        case .medium: return "中"
        case .large: return "大"
        }
    }

    var basePoints: CGFloat {
        switch self {
        case .small: return 22
        case .medium: return 26
        case .large: return 32
        }
    }

    static func resolve(_ raw: String) -> MoloTitleSize {
        MoloTitleSize(rawValue: raw) ?? .medium
    }
}

enum MoloTitleEffect: String, CaseIterable, Identifiable {
    case white
    case aurora
    case gold
    case neon
    case badge

    var id: String { rawValue }

    var label: String {
        switch self {
        case .white: return "纯净白"
        case .aurora: return "极光渐变"
        case .gold: return "香槟鎏金"
        case .neon: return "赛博霓虹"
        case .badge: return "复古铭牌"
        }
    }

    var foregroundStyle: AnyShapeStyle {
        switch self {
        case .white, .badge:
            return AnyShapeStyle(Color.white)
        case .aurora:
            return AnyShapeStyle(LinearGradient(
                colors: [.white, Color(red: 0.77, green: 0.82, blue: 1.0), Color(red: 0.49, green: 0.91, blue: 1.0)],
                startPoint: .leading, endPoint: .trailing
            ))
        case .gold:
            return AnyShapeStyle(LinearGradient(
                colors: [Color(red: 1.0, green: 0.96, blue: 0.84), Color(red: 0.96, green: 0.81, blue: 0.48), Color(red: 0.89, green: 0.66, blue: 0.29)],
                startPoint: .topLeading, endPoint: .bottomTrailing
            ))
        case .neon:
            return AnyShapeStyle(Color(red: 0.92, green: 0.98, blue: 1.0))
        }
    }

    static func resolve(_ raw: String) -> MoloTitleEffect {
        MoloTitleEffect(rawValue: raw) ?? .white
    }
}

/// 仅用于设备页左上角与设置预览的标题渲染视图。
struct MoloTitleBadgeView: View {
    let text: String
    let fontStyle: MoloTitleFont
    let sizeTier: MoloTitleSize
    let effect: MoloTitleEffect
    var scaleOverride: CGFloat = 1.0

    private var isASCII: Bool {
        text.unicodeScalars.allSatisfy { $0.isASCII }
    }

    private var effectiveTracking: CGFloat {
        effect == .badge ? max(fontStyle.tracking, 2.0) : fontStyle.tracking
    }

    var body: some View {
        let baseSize = sizeTier.basePoints * scaleOverride
        let label = Text(verbatim: text)
            .font(fontStyle.swiftUIFont(baseSize: baseSize, isASCII: isASCII))
            .tracking(effectiveTracking)
            .foregroundStyle(effect.foregroundStyle)
            .lineLimit(1)
            .minimumScaleFactor(0.56)

        styledLabel(label)
    }

    @ViewBuilder
    private func styledLabel<Content: View>(_ content: Content) -> some View {
        switch effect {
        case .white:
            content
                .shadow(color: Color(red: 0.06, green: 0.07, blue: 0.15).opacity(0.24), radius: 6, y: 2)
        case .aurora:
            content
                .shadow(color: Color(red: 0.49, green: 0.91, blue: 1.0).opacity(0.32), radius: 8, y: 2)
        case .gold:
            content
                .shadow(color: Color(red: 0.96, green: 0.78, blue: 0.36).opacity(0.45), radius: 9, y: 2)
        case .neon:
            content
                .shadow(color: Color(red: 0.43, green: 0.90, blue: 1.0).opacity(0.92), radius: 6, y: 0)
                .shadow(color: Color(red: 0.56, green: 0.52, blue: 0.98).opacity(0.68), radius: 14, y: 0)
        case .badge:
            content
                .padding(.horizontal, 12)
                .padding(.vertical, 4)
                .background(Color.white.opacity(0.13), in: Capsule())
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.34), lineWidth: 1))
                .shadow(color: Color(red: 0.04, green: 0.06, blue: 0.14).opacity(0.28), radius: 8, y: 2)
        }
    }
}

/// 统一的设备页左上角名称、字体、字号与字效编辑器（点击首页标题或从「设置 → 显示与外观」均可打开）。
@MainActor
struct MoloTitleStyleEditorSheet: View {
    @Environment(\.dismiss) private var dismiss
    @AppStorage("pendantName") private var savedName = ""
    @AppStorage("titleFontStyle") private var savedFont = MoloTitleFont.serif.rawValue
    @AppStorage("titleFontSize") private var savedSize = MoloTitleSize.medium.rawValue
    @AppStorage("titleFontEffect") private var savedEffect = MoloTitleEffect.white.rawValue

    @State private var draftName: String = ""
    @State private var draftFont: MoloTitleFont = .serif
    @State private var draftSize: MoloTitleSize = .medium
    @State private var draftEffect: MoloTitleEffect = .white
    @FocusState private var nameFocused: Bool

    private var previewText: String {
        let s = draftName.trimmingCharacters(in: .whitespacesAndNewlines)
        return s.isEmpty ? "Molo" : s
    }

    private let columns = [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    livePreviewCard
                    nameSection
                    sizeAndEffectSection
                    fontGallerySection
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
                .padding(.bottom, 24)
            }
            .background(V5Background())
            .navigationTitle("左上角名称与字体")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") {
                        nameFocused = false
                        savedName = draftName.trimmingCharacters(in: .whitespacesAndNewlines)
                        savedFont = draftFont.rawValue
                        savedSize = draftSize.rawValue
                        savedEffect = draftEffect.rawValue
                        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
            .onAppear {
                draftName = savedName.trimmingCharacters(in: .whitespacesAndNewlines)
                draftFont = MoloTitleFont.resolve(savedFont)
                draftSize = MoloTitleSize.resolve(savedSize)
                draftEffect = MoloTitleEffect.resolve(savedEffect)
            }
        }
    }

    private var skyGradient: LinearGradient {
        LinearGradient(
            colors: [
                Color(red: 0.114, green: 0.129, blue: 0.22),
                Color(red: 0.247, green: 0.263, blue: 0.40),
                Color(red: 0.365, green: 0.384, blue: 0.529),
            ],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
    }

    private var livePreviewCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 10) {
                MoloTitleBadgeView(
                    text: previewText,
                    fontStyle: draftFont,
                    sizeTier: draftSize,
                    effect: draftEffect
                )
                Spacer(minLength: 8)
                HStack(spacing: 6) {
                    Circle().fill(Color.green).frame(width: 7, height: 7)
                    Text("在听 · 86%")
                }
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.leading, 9).padding(.trailing, 11).padding(.vertical, 5)
                .background(Color.white.opacity(0.14), in: Capsule())
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.24), lineWidth: 1))
                .layoutPriority(1)
            }
            .frame(minHeight: 54)
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .background(skyGradient, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Color.white.opacity(0.14), lineWidth: 1))

            Text("仅作用于设备页左上角标题，App 其余界面字体与字号保持默认不变。")
                .font(.system(size: 11.5))
                .foregroundStyle(V5.sub)
                .padding(.horizontal, 4)
        }
    }

    private var nameSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("标题名称").font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink)
                Spacer()
                if !draftName.isEmpty {
                    Button("恢复默认 Molo") {
                        draftName = ""
                    }
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(V5.accent)
                }
            }
            TextField("留空显示 Molo（如 MOLO / 小灵通）", text: $draftName)
                .focused($nameFocused)
                .submitLabel(.done)
                .onSubmit { nameFocused = false }
                .font(.system(size: 15))
                .padding(.horizontal, 12).padding(.vertical, 10)
                .background(V5.cardSoft, in: RoundedRectangle(cornerRadius: 12))

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(["Molo", "MOLO", "小灵通", "默录"], id: \.self) { preset in
                        Button {
                            draftName = preset
                            nameFocused = false
                            UIImpactFeedbackGenerator(style: .light).impactOccurred()
                        } label: {
                            Text(preset)
                                .font(.system(size: 12.5, weight: .medium))
                                .foregroundStyle(previewText == preset ? .white : V5.ink)
                                .padding(.horizontal, 11).padding(.vertical, 5.5)
                                .background(previewText == preset ? V5.accent : V5.cardSoft, in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .padding(14)
        .porcelain(18)
    }

    private var sizeAndEffectSection: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 8) {
                Text("字号档位").font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink)
                Picker("字号档位", selection: $draftSize) {
                    ForEach(MoloTitleSize.allCases) { sz in
                        Text("\(sz.label)（\(Int(sz.basePoints))pt）").tag(sz)
                    }
                }
                .pickerStyle(.segmented)
            }

            Divider().opacity(0.45)

            VStack(alignment: .leading, spacing: 8) {
                Text("艺术字效").font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink)
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(MoloTitleEffect.allCases) { eff in
                            let active = draftEffect == eff
                            Button {
                                draftEffect = eff
                                nameFocused = false
                                UIImpactFeedbackGenerator(style: .light).impactOccurred()
                            } label: {
                                Text(eff.label)
                                    .font(.system(size: 12.5, weight: active ? .semibold : .medium))
                                    .foregroundStyle(active ? .white : V5.ink)
                                    .padding(.horizontal, 12).padding(.vertical, 6.5)
                                    .background(active ? V5.accent : V5.cardSoft, in: Capsule())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .padding(14)
        .porcelain(18)
    }

    private var fontGallerySection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("字体风格（12 款）").font(.system(size: 13.5, weight: .semibold)).foregroundStyle(V5.ink)
                Spacer()
                Text("含 2 款内置中文艺术字").font(.system(size: 11.5)).foregroundStyle(V5.sub)
            }
            .padding(.horizontal, 2)

            LazyVGrid(columns: columns, spacing: 10) {
                ForEach(MoloTitleFont.allCases) { f in
                    let selected = draftFont == f
                    Button {
                        draftFont = f
                        nameFocused = false
                        UIImpactFeedbackGenerator(style: .light).impactOccurred()
                    } label: {
                        VStack(alignment: .leading, spacing: 0) {
                            HStack {
                                MoloTitleBadgeView(
                                    text: previewText,
                                    fontStyle: f,
                                    sizeTier: .small,
                                    effect: draftEffect,
                                    scaleOverride: 0.92
                                )
                                Spacer(minLength: 0)
                            }
                            .frame(height: 52)
                            .padding(.horizontal, 12)
                            .background(skyGradient)

                            VStack(alignment: .leading, spacing: 3) {
                                HStack(spacing: 4) {
                                    Text(f.shortName)
                                        .font(.system(size: 12.5, weight: .semibold))
                                        .foregroundStyle(V5.ink)
                                        .lineLimit(1)
                                    Spacer(minLength: 2)
                                    if selected {
                                        Image(systemName: "checkmark.circle.fill")
                                            .font(.system(size: 13))
                                            .foregroundStyle(V5.accent)
                                    }
                                }
                                Text(f.badgeTag)
                                    .font(.system(size: 10.5))
                                    .foregroundStyle(V5.sub)
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 8)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(V5.card)
                        }
                        .clipShape(RoundedRectangle(cornerRadius: 15, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 15, style: .continuous)
                                .strokeBorder(selected ? V5.accent : V5.border, lineWidth: selected ? 2 : 1)
                        )
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }
}
