import SwiftUI

// MARK: - Ember palette (matches the Mac app)

extension Color {
    static let ember = Color(red: 1.0, green: 0.357, blue: 0.122)        // #FF5B1F
    static let emberHot = Color(red: 1.0, green: 0.541, blue: 0.298)     // #FF8A4C
    static let emberDeep = Color(red: 0.761, green: 0.204, blue: 0.043)  // #C2340B
    static let midnight = Color(red: 0.02, green: 0.02, blue: 0.02)      // #050505
    static let card = Color(red: 0.06, green: 0.06, blue: 0.067)         // #0F0F11
    static let cardRaised = Color(red: 0.094, green: 0.094, blue: 0.106) // #18181B
    static let hairline = Color.white.opacity(0.08)
    static let textSecondary = Color(red: 0.631, green: 0.631, blue: 0.651)
}

extension LinearGradient {
    static let emberText = LinearGradient(colors: [Color(red: 1, green: 0.7, blue: 0.48), .ember, Color(red: 0.91, green: 0.25, blue: 0.05)],
                                          startPoint: .leading, endPoint: .trailing)
}

// MARK: - Surfaces & controls

struct CardStyle: ViewModifier {
    var padding: CGFloat = 18
    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .fill(LinearGradient(colors: [Color.white.opacity(0.04), Color.white.opacity(0.012)],
                                         startPoint: .top, endPoint: .bottom))
                    .background(RoundedRectangle(cornerRadius: 22, style: .continuous).fill(Color.card))
            )
            .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(Color.hairline))
    }
}

extension View {
    func card(padding: CGFloat = 18) -> some View { modifier(CardStyle(padding: padding)) }
}

struct EmberButtonStyle: ButtonStyle {
    var prominent = true
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .padding(.horizontal, 18)
            .padding(.vertical, 11)
            .foregroundStyle(prominent ? Color.white : Color.primary)
            .background(
                Capsule().fill(prominent ? Color.ember : Color.cardRaised)
                    .shadow(color: prominent ? Color.ember.opacity(0.55) : .clear, radius: configuration.isPressed ? 4 : 12, y: 4)
            )
            .overlay(Capsule().strokeBorder(prominent ? Color.clear : Color.hairline))
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .animation(.spring(response: 0.3, dampingFraction: 0.7), value: configuration.isPressed)
    }
}

struct SectionLabel: View {
    let text: String
    var body: some View {
        Text(text).font(.system(size: 13, weight: .semibold)).foregroundStyle(Color.textSecondary)
    }
}

// MARK: - Orb (small brand mark / thinking indicator)

struct Orb: View {
    var size: CGFloat = 22
    var thinking = false
    var level: Double = 0
    @State private var pulse = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Circle()
            .fill(RadialGradient(colors: [Color(red: 1, green: 0.95, blue: 0.9), Color(red: 1, green: 0.7, blue: 0.48), .ember, .emberDeep, Color(red: 0.23, green: 0.05, blue: 0.01)],
                                 center: UnitPoint(x: 0.34, y: 0.3), startRadius: 0, endRadius: size * 0.75))
            .frame(width: size, height: size)
            .shadow(color: .ember.opacity(0.6), radius: size * 0.35 + level * 20)
            .scaleEffect((thinking && pulse && !reduceMotion ? 1.1 : 1) + level * 0.3)
            .animation(thinking && !reduceMotion ? .easeInOut(duration: 0.9).repeatForever(autoreverses: true) : .default, value: pulse)
            .animation(.linear(duration: 0.08), value: level)
            .onAppear { pulse = true }
            .accessibilityHidden(true)
    }
}

// MARK: - Ember creature (procedural, GPU-drawn with Canvas)

struct EmberCreature: View {
    var tendrils = 14
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private struct Strand { let offset, length, phase, speed, width, alpha: Double }
    private let strands: [Strand]
    private let sparks: [(x: Double, y: Double, r: Double, speed: Double, a: Double)]

    init(tendrils: Int = 14) {
        self.tendrils = tendrils
        func r(_ a: Double, _ b: Double) -> Double { Double.random(in: a...b) }
        strands = (0..<tendrils).map { i in
            Strand(offset: Double(i) / Double(max(tendrils - 1, 1)) * 2 - 1, length: r(0.45, 0.95),
                   phase: r(0, .pi * 2), speed: r(0.6, 1.2), width: r(0.6, 1.8), alpha: r(0.35, 0.8))
        }
        sparks = (0..<30).map { _ in (x: r(0, 1), y: r(0, 1), r: r(0.5, 1.8), speed: r(0.01, 0.04), a: r(0.2, 0.8)) }
    }

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0, paused: reduceMotion)) { timeline in
            Canvas { context, size in
                draw(in: &context, size: size, time: reduceMotion ? 4 : timeline.date.timeIntervalSinceReferenceDate)
            }
        }
        .mask(RadialGradient(colors: [.black, .black, .clear], center: UnitPoint(x: 0.5, y: 0.46), startRadius: 0, endRadius: 220))
        .accessibilityHidden(true)
    }

    private func draw(in context: inout GraphicsContext, size: CGSize, time t: Double) {
        let w = size.width, h = size.height
        context.blendMode = .plusLighter
        let cx = w / 2 + sin(t * 0.45) * w * 0.025
        let cy = h * 0.3 + sin(t * 0.8) * h * 0.02
        let bellW = min(w * 0.36, h * 0.3) * (1 + sin(t * 1.3) * 0.035)
        let bellH = bellW * 0.78

        // Halo
        context.fill(Path(ellipseIn: CGRect(x: cx - bellW * 2.2, y: cy - bellW * 2.2, width: bellW * 4.4, height: bellW * 4.4)),
                     with: .radialGradient(Gradient(colors: [Color.ember.opacity(0.28), Color.ember.opacity(0)]),
                                           center: CGPoint(x: cx, y: cy), startRadius: 0, endRadius: bellW * 2.2))

        // Tendrils: wide faint stroke + thin bright stroke
        for s in strands {
            var path = Path()
            let startX = cx + s.offset * bellW * 0.92
            let startY = cy + bellH * 0.18 - abs(s.offset) * bellH * 0.12
            let length = h * 0.7 * s.length
            for k in 0...24 {
                let p = Double(k) / 24
                let sway = sin(t * s.speed + s.phase + p * 4.2) * (8 + p * 30) + sin(t * 0.5 + p * 2) * 10 * p
                let point = CGPoint(x: startX + sway + s.offset * p * bellW * 0.35, y: startY + p * length)
                k == 0 ? path.move(to: point) : path.addLine(to: point)
            }
            context.stroke(path, with: .color(Color.ember.opacity(0.09 * s.alpha)), lineWidth: s.width * 5)
            context.stroke(path, with: .color(Color.emberHot.opacity(0.55 * s.alpha)), lineWidth: s.width * 0.9)
        }

        // Bell
        var bell = Path()
        bell.addArc(center: CGPoint(x: cx, y: cy), radius: bellW, startAngle: .degrees(180), endAngle: .degrees(0), clockwise: false)
        let skirt = sin(t * 1.6) * bellH * 0.05
        bell.addCurve(to: CGPoint(x: cx - bellW, y: cy),
                      control1: CGPoint(x: cx + bellW * 0.7, y: cy + bellH * 0.28 + skirt),
                      control2: CGPoint(x: cx - bellW * 0.7, y: cy + bellH * 0.28 - skirt))
        var squashed = context
        squashed.translateBy(x: cx, y: cy)
        squashed.scaleBy(x: 1, y: bellH / bellW)
        squashed.translateBy(x: -cx, y: -cy)
        squashed.fill(bell, with: .radialGradient(
            Gradient(colors: [Color(red: 1, green: 0.93, blue: 0.86).opacity(0.95), Color.emberHot.opacity(0.75), Color.ember.opacity(0.45), Color.emberDeep.opacity(0)]),
            center: CGPoint(x: cx - bellW * 0.2, y: cy - bellW * 0.45), startRadius: bellW * 0.05, endRadius: bellW * 1.1))

        // Rising sparks
        for spark in sparks {
            let y = ((spark.y - t * spark.speed).truncatingRemainder(dividingBy: 1) + 1).truncatingRemainder(dividingBy: 1)
            let x = spark.x + sin(t * 0.6 + spark.x * 10) * 0.015
            let fade = sin(y * .pi)
            context.fill(Path(ellipseIn: CGRect(x: x * w, y: y * h, width: spark.r * 2, height: spark.r * 2)),
                         with: .color(Color.emberHot.opacity(spark.a * fade)))
        }
    }
}

// MARK: - Motivational quotes (offline)

struct Quote: Hashable {
    let text: String
    let by: String

    static let all: [Quote] = [
        Quote(text: "If you want to shine like a sun, first burn like a sun.", by: "A. P. J. Abdul Kalam"),
        Quote(text: "Dream is not that which you see while sleeping, it is something that does not let you sleep.", by: "A. P. J. Abdul Kalam"),
        Quote(text: "Arise, awake, and stop not till the goal is reached.", by: "Swami Vivekananda"),
        Quote(text: "Take up one idea. Make that one idea your life.", by: "Swami Vivekananda"),
        Quote(text: "You have a right to your actions, but never to the fruits of your actions.", by: "Bhagavad Gita 2.47"),
        Quote(text: "The impediment to action advances action. What stands in the way becomes the way.", by: "Marcus Aurelius"),
        Quote(text: "Waste no more time arguing what a good man should be. Be one.", by: "Marcus Aurelius"),
        Quote(text: "Begin at once to live.", by: "Seneca"),
        Quote(text: "Well done is better than well said.", by: "Benjamin Franklin"),
        Quote(text: "Energy and persistence conquer all things.", by: "Benjamin Franklin"),
        Quote(text: "Knowing is not enough; we must apply. Willing is not enough; we must do.", by: "Johann Wolfgang von Goethe"),
        Quote(text: "We are what we repeatedly do. Excellence, then, is not an act, but a habit.", by: "Will Durant"),
        Quote(text: "The best way to predict the future is to invent it.", by: "Alan Kay"),
        Quote(text: "The only way to do great work is to love what you do.", by: "Steve Jobs"),
        Quote(text: "Real artists ship.", by: "Steve Jobs"),
        Quote(text: "Stay hungry. Stay foolish.", by: "Stewart Brand"),
        Quote(text: "Done is better than perfect.", by: "Sheryl Sandberg"),
        Quote(text: "You miss 100% of the shots you don't take.", by: "Wayne Gretzky"),
        Quote(text: "Small deeds done are better than great deeds planned.", by: "Peter Marshall"),
        Quote(text: "Success is the sum of small efforts, repeated day in and day out.", by: "Robert Collier"),
        Quote(text: "Hard choices, easy life. Easy choices, hard life.", by: "Jerzy Gregorek"),
        Quote(text: "Opportunities multiply as they are seized.", by: "Sun Tzu"),
        Quote(text: "Make it work, make it right, make it fast.", by: "Kent Beck"),
        Quote(text: "Nothing will work unless you do.", by: "Maya Angelou"),
        Quote(text: "The best time to plant a tree was 20 years ago. The second best time is now.", by: "Proverb"),
        Quote(text: "If you want to go fast, go alone. If you want to go far, go together.", by: "African proverb"),
        Quote(text: "We do not inherit the earth from our ancestors; we borrow it from our children.", by: "Proverb"),
        Quote(text: "The greatest threat to our planet is the belief that someone else will save it.", by: "Robert Swan"),
        Quote(text: "What you do makes a difference, and you have to decide what kind of difference you want to make.", by: "Jane Goodall"),
    ]

    /// A different quote each time, never the same one twice in a row.
    static func next() -> Quote {
        let last = UserDefaults.standard.integer(forKey: "nexus.lastQuote")
        var index = Int.random(in: 0..<all.count)
        if index == last { index = (index + 1) % all.count }
        UserDefaults.standard.set(index, forKey: "nexus.lastQuote")
        return all[index]
    }
}
