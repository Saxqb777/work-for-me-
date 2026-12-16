import SwiftUI

/// The companion: a work-order tag whose cut corner is the hotspot at
/// (3, 3) in a 28 pt box. Its body centres on (16, 16), where the glyph sits.
/// (Still called DropShape so every call site keeps working.)
public struct DropShape: Shape {
    public init() {}
    public func path(in rect: CGRect) -> Path {
        let k = rect.width / 28
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: rect.minX + x * k, y: rect.minY + y * k) }
        var path = Path()
        path.move(to: p(3, 3))
        path.addLine(to: p(23.5, 8.5))
        path.addQuadCurve(to: p(25, 10.5), control: p(25, 8.9))
        path.addLine(to: p(25, 23))
        path.addQuadCurve(to: p(23, 25), control: p(25, 25))
        path.addLine(to: p(10.5, 25))
        path.addQuadCurve(to: p(8.5, 23.5), control: p(8.9, 25))
        path.closeSubpath()
        return path
    }
}

/// Inner glyph: pause bars, check or "!".
struct BuddyGlyph: View {
    let state: BuddyState
    var body: some View {
        Group {
            switch state {
            case .paused, .waiting:
                HStack(spacing: 2.2) {
                    RoundedRectangle(cornerRadius: 0.8).frame(width: 2.2, height: 7)
                    RoundedRectangle(cornerRadius: 0.8).frame(width: 2.2, height: 7)
                }
            case .error:
                Text("!").font(.system(size: 10, weight: .heavy))
            case .done:
                Image(systemName: "checkmark").font(.system(size: 7.5, weight: .heavy))
            default:
                EmptyView()
            }
        }
        .foregroundStyle(.white)
        .position(x: 16, y: 16)
        .transition(.scale.combined(with: .opacity))
    }
}

/// The companion body with its state effects. 28 x 28, tip at (3, 3).
public struct BuddyView: View {
    public let state: BuddyState
    public var micLevel: Double = 0
    public var time: Double = 0
    public var breath: Double = 0
    public var burst: Double? = nil  // seconds since a done burst started

    public init(state: BuddyState, micLevel: Double = 0, time: Double = 0, breath: Double = 0, burst: Double? = nil) {
        self.state = state
        self.micLevel = micLevel
        self.time = time
        self.breath = breath
        self.burst = burst
    }

    /// A short paper shadow, the same in every state: colour says the state, not a glow.
    var glow: (Color, CGFloat, CGFloat) { (Color.black.opacity(0.22), 1.5, 1) }

    public var body: some View {
        let reduce = Theme.Motion.reduce
        ZStack {
            if state == .listening {
                let lv = micLevel
                Circle().stroke(Theme.Palette.canopy, lineWidth: 1.6)
                    .frame(width: 22, height: 22)
                    .scaleEffect(reduce ? 1.3 : 1 + lv * 0.9)
                    .opacity(reduce ? 0.2 + lv * 0.5 : 0.55)
                    .position(x: 16, y: 16)
                if !reduce {
                    Circle().stroke(Theme.Palette.canopy, lineWidth: 1.2)
                        .frame(width: 22, height: 22)
                        .scaleEffect(1.3 + lv * 1.3)
                        .opacity(0.22)
                        .position(x: 16, y: 16)
                }
            }
            if let b = burst, b < 0.6 {
                Circle().stroke(Theme.Palette.landed, lineWidth: 2)
                    .frame(width: 22, height: 22)
                    .scaleEffect(0.6 + 1.6 * (b / 0.6))
                    .opacity(0.5 * (1 - b / 0.6))
                    .position(x: 16, y: 16)
            }
            // Two stacked flat fills so the state colour crossfades.
            DropShape().fill(Theme.Palette.canopy).opacity(state.usesCanopy ? 1 : 0)
            DropShape().fill(state == .error ? Theme.Palette.cutaway : Theme.Palette.hold).opacity(state.usesCanopy ? 0 : 1)
            if Theme.Accessibility.increaseContrast {
                DropShape().stroke(Theme.Palette.ink.opacity(0.6), lineWidth: 2.6)
            }
            DropShape().stroke(.white.opacity(0.95), style: StrokeStyle(lineWidth: 1.6, lineJoin: .round))
            BuddyGlyph(state: state)
        }
        .frame(width: 28, height: 28)
        .compositingGroup()
        .shadow(color: glow.0, radius: glow.1, y: glow.2)
        .scaleEffect(1 + 0.035 * breath, anchor: UnitPoint(x: 16 / 28, y: 16 / 28))
        .offset(y: -1.5 * breath)
        .animation(.easeInOut(duration: Theme.Duration.fast), value: state)
        .accessibilityHidden(true)
    }
}

extension BuddyState {
    var usesCanopy: Bool { !(self == .waiting || self == .paused || self == .error) }
}

/// The tab under the companion: a state edge, what it is doing, Stop.
public struct LabelPill: View {
    public let state: BuddyState
    public let text: String
    public var time: Double = 0
    public var onStop: () -> Void

    public init(state: BuddyState, text: String, time: Double = 0, onStop: @escaping () -> Void) {
        self.state = state
        self.text = text
        self.time = time
        self.onStop = onStop
    }

    public var body: some View {
        HStack(spacing: 8) {
            RoundedRectangle(cornerRadius: 1).fill(state.stripe).frame(width: 3, height: 14)
            labelText
            Button(action: onStop) {
                Text("Stop").font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink)
                    .padding(.horizontal, 7)
                    .frame(height: 20)
                    .background(RoundedRectangle(cornerRadius: 4).fill(Theme.Palette.ink.opacity(0.07)))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Stop task")
        }
        .padding(.leading, 9)
        .padding(.trailing, 4)
        .frame(height: 28)
        .floatingSurface(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Work For Me, \(text)")
    }

    var labelText: some View {
        Text(text).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink).contentTransition(.interpolate)
    }
}

/// The pink copy: what needs your OK, a countdown to Cancel, and Do it. Replaces the tab.
public struct ConfirmPill: View {
    public let summary: String
    public let remaining: Double
    public let total: Double
    public var hovering = false
    public var onApprove: () -> Void
    public var onCancel: () -> Void

    public init(summary: String, remaining: Double, total: Double, hovering: Bool = false,
                onApprove: @escaping () -> Void, onCancel: @escaping () -> Void)
    {
        self.summary = summary
        self.remaining = remaining
        self.total = total
        self.hovering = hovering
        self.onApprove = onApprove
        self.onCancel = onCancel
    }

    public var body: some View {
        let secs = Int(remaining.rounded(.up))
        HStack(spacing: 10) {
            ZStack {
                Circle().stroke(Theme.Palette.onCopy.opacity(hovering ? 0.12 : 0.18), lineWidth: 2)
                Circle().trim(from: 0, to: total > 0 ? remaining / total : 0)
                    .stroke(Theme.Palette.onCopy, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text("\(secs)").font(Theme.Typography.monoStrong).foregroundStyle(Theme.Palette.onCopy)
            }
            .frame(width: 22, height: 22)
            VStack(alignment: .leading, spacing: 1) {
                Text("NEEDS YOUR OK").font(Theme.Typography.formLabel).foregroundStyle(Theme.Palette.onCopy2)
                Text(summary).font(Theme.Typography.label).foregroundStyle(Theme.Palette.onCopy).lineLimit(1)
            }
            Text(hovering ? "waiting" : "cancels in \(secs) s").font(Theme.Typography.callout.monospacedDigit())
                .foregroundStyle(Theme.Palette.onCopy2)
            Rectangle().fill(Theme.Palette.onCopy.opacity(0.2)).frame(width: 0.75, height: 20)
            Button("Cancel", action: onCancel)
                .buttonStyle(PillTextButton(color: Theme.Palette.onCopy, filled: true))
                .keyboardShortcut(.cancelAction)
            Button("Do it", action: onApprove)
                .buttonStyle(InkButton())
                .keyboardShortcut(.defaultAction)
        }
        .padding(.leading, 9)
        .padding(.trailing, 6)
        .frame(height: 42)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Palette.pinkCopy))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .stroke(Theme.Palette.onCopy.opacity(0.18), lineWidth: 0.75))
        .shadow(color: .black.opacity(0.16), radius: 1.5, y: 1)
        .shadow(color: .black.opacity(0.10), radius: 8, y: 5)
        .fixedSize()
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Work For Me wants to \(summary.lowercased()). It cancels in \(secs) seconds")
        .accessibilityAction(named: "Cancel", onCancel)
        .accessibilityAction(named: "Do it now", onApprove)
    }
}

/// The one filled button on a sheet: ballpoint blue, white words.
struct InkButton: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Theme.Typography.label)
            .foregroundStyle(.white)
            .padding(.horizontal, 10)
            .frame(height: 24)
            .background(RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(Color(nsColor: NSColor(hex: configuration.isPressed ? 0x182F8C : 0x2140B8))))
            .contentShape(Rectangle())
    }
}

struct PillTextButton: ButtonStyle {
    let color: Color
    let filled: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Theme.Typography.label)
            .foregroundStyle(color)
            .padding(.horizontal, 9)
            .frame(height: 22)
            .background(RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(filled ? color.opacity(configuration.isPressed ? 0.16 : 0.08) : .clear))
            .contentShape(Rectangle())
    }
}

/// Rounded bubble with a tail toward the buddy.
public struct BubbleShape: Shape {
    public var tailOnLeft: Bool
    public func path(in r: CGRect) -> Path {
        let tail: CGFloat = 8
        let rect = CGRect(x: tailOnLeft ? r.minX + tail : r.minX, y: r.minY, width: r.width - tail, height: r.height)
        var p = Path(roundedRect: rect, cornerRadius: min(Theme.Radius.bubble, rect.height / 2), style: .continuous)
        let cy = r.midY
        if tailOnLeft {
            p.move(to: CGPoint(x: rect.minX + 1, y: cy - 5))
            p.addQuadCurve(to: CGPoint(x: r.minX, y: cy), control: CGPoint(x: rect.minX - 2, y: cy - 1))
            p.addQuadCurve(to: CGPoint(x: rect.minX + 1, y: cy + 5), control: CGPoint(x: rect.minX - 2, y: cy + 1))
        } else {
            p.move(to: CGPoint(x: rect.maxX - 1, y: cy - 5))
            p.addQuadCurve(to: CGPoint(x: r.maxX, y: cy), control: CGPoint(x: rect.maxX + 2, y: cy - 1))
            p.addQuadCurve(to: CGPoint(x: rect.maxX - 1, y: cy + 5), control: CGPoint(x: rect.maxX + 2, y: cy + 1))
        }
        return p
    }
}

public struct SpeechBubble: View {
    public let bubble: BuddyModel.Bubble
    public let time: Double
    public let tailOnLeft: Bool

    public var body: some View {
        let shown = String(bubble.text.prefix(bubble.visible(at: time)))
        HStack(spacing: 1) {
            Text(shown)
                .font(Theme.Typography.bubble)
                .foregroundStyle(bubble.style == .transcript ? Theme.Palette.ink2 : Theme.Palette.ink)
            if bubble.style == .transcript {
                Rectangle().fill(Theme.Palette.canopy).frame(width: 1.5, height: 15)
                    .opacity(time.truncatingRemainder(dividingBy: 1) < 0.5 ? 1 : 0)
            }
        }
        .lineLimit(4)
        .frame(maxWidth: 240 - 24, alignment: .leading)
        .fixedSize(horizontal: false, vertical: true)
        .padding(.vertical, 9)
        .padding(.leading, 12 + (tailOnLeft ? 8 : 0))
        .padding(.trailing, 12 + (tailOnLeft ? 0 : 8))
        .floatingSurface(BubbleShape(tailOnLeft: tailOnLeft))
        .opacity(bubble.opacity(at: time))
        .offset(y: -4 * (1 - bubble.opacity(at: time)))
        .accessibilityHidden(true)
    }
}
