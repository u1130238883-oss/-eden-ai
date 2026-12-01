import SwiftUI
import UIKit

// MARK: - 絕區零風格：黑底、螢光黃綠、警示條紋、電視螢幕

enum Z {
    static let bg = Color(red: 0.05, green: 0.05, blue: 0.06)
    static let panel = Color(red: 0.11, green: 0.11, blue: 0.13)
    static let panel2 = Color(red: 0.16, green: 0.16, blue: 0.19)
    static let lime = Color(red: 0.83, green: 1.0, blue: 0.12)
    static let orange = Color(red: 1.0, green: 0.42, blue: 0.08)
    static let cyan = Color(red: 0.2, green: 0.85, blue: 1.0)
    static let pink = Color(red: 1.0, green: 0.3, blue: 0.55)
    static let text = Color.white
    static let dim = Color.white.opacity(0.6)

    private static let lightHaptic: UIImpactFeedbackGenerator = {
        let g = UIImpactFeedbackGenerator(style: .light)
        g.prepare()
        return g
    }()

    private static let mediumHaptic: UIImpactFeedbackGenerator = {
        let g = UIImpactFeedbackGenerator(style: .medium)
        g.prepare()
        return g
    }()

    private static let notifHaptic: UINotificationFeedbackGenerator = {
        let g = UINotificationFeedbackGenerator()
        g.prepare()
        return g
    }()

    static func haptic(_ style: UIImpactFeedbackGenerator.FeedbackStyle = .medium) {
        let g = (style == .light) ? lightHaptic : mediumHaptic
        g.impactOccurred()
        g.prepare()
    }

    static func success() {
        notifHaptic.notificationOccurred(.success)
        notifHaptic.prepare()
    }

    static func title(_ size: CGFloat) -> Font { .system(size: size, weight: .black, design: .rounded) }
    static func body(_ size: CGFloat = 15) -> Font { .system(size: size, weight: .semibold, design: .rounded) }
    static func mono(_ size: CGFloat = 11) -> Font { .system(size: size, weight: .heavy, design: .monospaced) }
}

// MARK: - Shapes

/// 黃黑警示條紋（單一 Path 批次繪製 + GPU 快取）
struct HazardStripes: View {
    var color: Color = Z.lime
    var stripe: CGFloat = 10

    var body: some View {
        Canvas { ctx, size in
            ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(.black))
            var p = Path()
            var x: CGFloat = -size.height
            while x < size.width + size.height {
                p.move(to: CGPoint(x: x, y: size.height))
                p.addLine(to: CGPoint(x: x + size.height, y: 0))
                p.addLine(to: CGPoint(x: x + size.height + stripe, y: 0))
                p.addLine(to: CGPoint(x: x + stripe, y: size.height))
                p.closeSubpath()
                x += stripe * 2
            }
            ctx.fill(p, with: .color(color))
        }
        .drawingGroup(opaque: true)
    }
}

/// 切角矩形（右上、左下切角）
struct CutCorner: Shape {
    var cut: CGFloat = 14

    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX - cut, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.minY + cut))
        p.addLine(to: CGPoint(x: r.maxX, y: r.maxY))
        p.addLine(to: CGPoint(x: r.minX + cut, y: r.maxY))
        p.addLine(to: CGPoint(x: r.minX, y: r.maxY - cut))
        p.closeSubpath()
        return p
    }
}

// MARK: - 背景

/// 點陣深色背景（所有點位合併為單一 Path 並快取為 Metal 紋理，避免捲動或彈窗重繪卡頓）
struct ZBackground: View {
    var body: some View {
        Canvas { ctx, size in
            ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(Z.bg))
            // 點陣（單一 Path 一次送出 GPU）
            var dots = Path()
            let step: CGFloat = 18
            var y: CGFloat = 0
            while y < size.height {
                var x: CGFloat = 0
                while x < size.width {
                    dots.addEllipse(in: CGRect(x: x, y: y, width: 1.6, height: 1.6))
                    x += step
                }
                y += step
            }
            ctx.fill(dots, with: .color(.white.opacity(0.07)))
            // 斜向色塊
            var p = Path()
            p.move(to: CGPoint(x: size.width * 0.55, y: 0))
            p.addLine(to: CGPoint(x: size.width, y: 0))
            p.addLine(to: CGPoint(x: size.width, y: size.height * 0.22))
            p.closeSubpath()
            ctx.fill(p, with: .color(Z.lime.opacity(0.06)))
        }
        .drawingGroup(opaque: true)
        .ignoresSafeArea()
    }
}

// MARK: - 卡片

/// 圓角面板 + 偏移色影，左上角可帶「膠帶」標籤。
struct ZCard<Content: View>: View {
    var tag: String? = nil
    var tagColor: Color = Z.lime
    var accent: Color = Z.lime
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let tag {
                Text(tag)
                    .font(Z.title(13))
                    .foregroundColor(.black)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 3)
                    .background(tagColor)
                    .clipShape(Capsule())
            }
            content()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            ZStack {
                RoundedRectangle(cornerRadius: 20).fill(accent.opacity(0.9)).offset(x: 4, y: 5)
                RoundedRectangle(cornerRadius: 20).fill(Z.panel)
                RoundedRectangle(cornerRadius: 20).stroke(Color.black, lineWidth: 3)
            }
        )
    }
}

/// 掃描線層（單一 Path 批次繪製）
struct ScanlinesView: View {
    var color: Color = .white.opacity(0.05)
    var step: CGFloat = 4

    var body: some View {
        Canvas { ctx, size in
            var p = Path()
            var y: CGFloat = 0
            while y < size.height {
                p.addRect(CGRect(x: 0, y: y, width: size.width, height: 1))
                y += step
            }
            ctx.fill(p, with: .color(color))
        }
        .drawingGroup()
    }
}

/// 電視螢幕框（掃描線）
struct TVScreen<Content: View>: View {
    var glow: Color = Z.lime
    @ViewBuilder var content: () -> Content

    var body: some View {
        content()
            .padding(20)
            .frame(maxWidth: .infinity)
            .background(
                ZStack {
                    RoundedRectangle(cornerRadius: 26).fill(Color(red: 0.07, green: 0.09, blue: 0.08))
                    ScanlinesView()
                        .clipShape(RoundedRectangle(cornerRadius: 26))
                    RadialGradient(colors: [glow.opacity(0.22), .clear], center: .center, startRadius: 10, endRadius: 220)
                        .clipShape(RoundedRectangle(cornerRadius: 26))
                }
            )
            .overlay(RoundedRectangle(cornerRadius: 26).stroke(Color.black, lineWidth: 6))
            .overlay(RoundedRectangle(cornerRadius: 26).stroke(glow.opacity(0.8), lineWidth: 2).padding(3))
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 32).fill(Z.panel2))
            .overlay(RoundedRectangle(cornerRadius: 32).stroke(Color.black, lineWidth: 3))
    }
}

// MARK: - 按鈕

struct ZButtonStyle: ButtonStyle {
    var color: Color = Z.lime

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Z.title(19))
            .foregroundColor(.black)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 15)
            .background(
                ZStack {
                    CutCorner().fill(Color.black).offset(x: 4, y: 4)
                    CutCorner().fill(configuration.isPressed ? Color.white : color)
                    CutCorner().stroke(Color.black, lineWidth: 3)
                }
            )
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .animation(.interactiveSpring(response: 0.16, dampingFraction: 0.72), value: configuration.isPressed)
    }
}

/// 清單列與卡片的輕盈按壓回饋（敏捷不黏滯）
struct RowPressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.985 : 1)
            .opacity(configuration.isPressed ? 0.88 : 1)
            .animation(.interactiveSpring(response: 0.14, dampingFraction: 0.8), value: configuration.isPressed)
    }
}

/// 頁首：大標題 + 英文副標 + 警示條紋
struct ZHeader: View {
    let title: String
    let subtitle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(subtitle)
                .font(Z.mono(11))
                .foregroundColor(Z.lime)
            Text(title)
                .font(Z.title(32))
                .italic()
                .foregroundColor(Z.text)
            HazardStripes()
                .frame(width: 90, height: 8)
                .clipShape(Capsule())
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 8)
    }
}

/// 年份切換
struct YearSwitcher: View {
    @Binding var year: Int

    var body: some View {
        HStack(spacing: 16) {
            button("chevron.left") { year -= 1 }
            Text(Words.year(year))
                .font(Z.title(26))
                .foregroundColor(Z.text)
                .frame(minWidth: 120)
            button("chevron.right") { year += 1 }
        }
        .frame(maxWidth: .infinity)
    }

    private func button(_ icon: String, _ action: @escaping () -> Void) -> some View {
        Button {
            Z.haptic(.light)
            action()
        } label: {
            Image(systemName: icon)
                .font(.system(size: 18, weight: .black))
                .foregroundColor(.black)
                .frame(width: 44, height: 44)
                .background(Circle().fill(Z.lime))
                .overlay(Circle().stroke(Color.black, lineWidth: 3))
        }
        .buttonStyle(RowPressStyle())
    }
}

/// 分段選擇
struct ZSegments<T: Hashable>: View {
    let items: [(T, String)]
    @Binding var selection: T

    var body: some View {
        HStack(spacing: 6) {
            ForEach(items.indices, id: \.self) { i in
                let item = items[i]
                Button {
                    guard selection != item.0 else { return }
                    Z.haptic(.light)
                    withAnimation(.spring(response: 0.22, dampingFraction: 0.85)) { selection = item.0 }
                } label: {
                    Text(item.1)
                        .font(Z.title(16))
                        .foregroundColor(selection == item.0 ? .black : Z.text)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(Capsule().fill(selection == item.0 ? Z.lime : Z.panel2))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(5)
        .background(Capsule().fill(Color.black))
    }
}

/// 平行四邊形（左下、右上斜切）
struct Slant: Shape {
    var skew: CGFloat = 14

    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX + skew, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX - skew, y: r.maxY))
        p.addLine(to: CGPoint(x: r.minX, y: r.maxY))
        p.closeSubpath()
        return p
    }
}

/// 合盤橫條：兩人名字膠囊（電視螢幕風）
struct SynastryBar: View {
    let names: String

    var body: some View {
        ZStack {
            Capsule().fill(Color.black)
            Capsule().stroke(Z.panel2, lineWidth: 6)
            ZStack {
                Capsule().fill(Z.lime.opacity(0.16))
                ScanlinesView(color: Color.black.opacity(0.28), step: 3)
                    .clipShape(Capsule())
                Capsule().stroke(Z.lime, lineWidth: 3)
                Text(names)
                    .font(Z.title(24))
                    .foregroundColor(Z.text)
                    .lineLimit(1)
                    .minimumScaleFactor(0.5)
                    .padding(.horizontal, 18)
            }
            .padding(12)
        }
        .frame(height: 100)
    }
}

/// 名字合盤橫幅：左「我的靈數」、中「// SYNASTRY + 大寫名字 + 條紋」、右「字母數」
struct NameSynastryBar: View {
    let lifeNumber: Int
    let name: String
    let count: Int

    var body: some View {
        HStack(spacing: 10) {
            // 左：我的靈數斜切方塊
            ZStack {
                Slant(skew: 10)
                    .fill(Z.orange)
                    .offset(x: 4, y: 4)
                Slant(skew: 10)
                    .fill(Z.lime)
                Slant(skew: 10)
                    .stroke(Color.black, lineWidth: 2.5)
                VStack(spacing: 1) {
                    Text(L("我的靈數", "MY NUM", "MI NÚM", "MIO NUM"))
                        .font(Z.title(11))
                        .foregroundColor(.black)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    Text("\(lifeNumber)")
                        .font(Z.title(38))
                        .foregroundColor(.black)
                        .lineLimit(1)
                }
                .padding(.horizontal, 10)
            }
            .frame(width: 86, height: 84)

            // 中：// SYNASTRY + 名字 + 警示條
            VStack(spacing: 6) {
                Text("// SYNASTRY")
                    .font(Z.mono(11))
                    .foregroundColor(Z.lime)
                Text(name.uppercased())
                    .font(Z.title(24))
                    .foregroundColor(Z.text)
                    .lineLimit(1)
                    .minimumScaleFactor(0.45)
                HazardStripes(color: Z.lime, stripe: 7)
                    .frame(width: 68, height: 6)
                    .clipShape(Capsule())
            }
            .frame(maxWidth: .infinity)

            // 右：字母數量斜切方塊
            ZStack {
                Slant(skew: 10)
                    .fill(Z.lime)
                    .offset(x: 4, y: 4)
                Slant(skew: 10)
                    .fill(Z.orange)
                Slant(skew: 10)
                    .stroke(Color.black, lineWidth: 2.5)
                VStack(spacing: 0) {
                    Text(L("字母", "COUNT", "LETRAS", "LETTERE"))
                        .font(Z.title(11))
                        .foregroundColor(.black)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    Text("\(count)")
                        .font(Z.title(34))
                        .foregroundColor(.black)
                        .lineLimit(1)
                    Text(L("個字母", "LETTERS", "TOTAL", "TOTALE"))
                        .font(Z.title(10))
                        .foregroundColor(.black)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                }
                .padding(.horizontal, 10)
            }
            .frame(width: 86, height: 84)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 14)
        .background(
            ZStack {
                CutCorner(cut: 16).fill(Z.lime).offset(x: 4, y: 4)
                CutCorner(cut: 16).fill(Color(red: 0.06, green: 0.08, blue: 0.07))
                ScanlinesView(color: .white.opacity(0.06), step: 4)
                    .clipShape(CutCorner(cut: 16))
                CutCorner(cut: 16).stroke(Z.lime, lineWidth: 2)
            }
        )
    }
}
