import WorkForMeClient
import WorkForMeCore
import SwiftUI

typealias P = Theme.Palette
typealias T = Theme.Typography

/// The brand mark: the ballpoint loop, the same one it draws around a target.
struct DropMark: View {
    var size: CGFloat = 16
    var body: some View {
        Canvas { ctx, s in
            let c = CGPoint(x: s.width / 2, y: s.height / 2)
            ctx.stroke(InkLoop.path(center: c, rx: s.width * 0.42, ry: s.height * 0.32), with: .color(P.canopy),
                       style: StrokeStyle(lineWidth: max(1.4, size * 0.11), lineCap: .round, lineJoin: .round))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The hand-drawn loop shared by the mark and the menu bar icon.
enum InkLoop {
    static func path(center c: CGPoint, rx: CGFloat, ry: CGFloat, turns: Double = 1.12) -> Path {
        var p = Path()
        let n = 72
        for i in 0...n {
            let u = Double(i) / Double(n)
            let a = -2.0 + u * turns * 2 * Double.pi
            let wobble = 1 + 0.05 * sin(3 * a + 0.7) + 0.03 * sin(5 * a)
            let drift = 1 + 0.07 * u
            let pt = CGPoint(x: c.x + rx * CGFloat(cos(a) * wobble * drift), y: c.y + ry * CGFloat(sin(a) * wobble * drift))
            if i == 0 { p.move(to: pt) } else { p.addLine(to: pt) }
        }
        return p
    }
}

/// The perforation across a ticket: where the request ends and the steps begin.
struct TearLine: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.midY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.midY))
        return p
    }
}

struct Keycap: View {
    let text: String
    var lit = false
    var body: some View {
        Text(text)
            .font(.system(size: 11.5, weight: .medium))  // not monospaced: its ⇧⌘ run into each other
            .tracking(0.4)
            .foregroundStyle(P.ink2)
            .lineLimit(1).fixedSize()
            .padding(.horizontal, 6)
            .frame(height: 20)
            .background(RoundedRectangle(cornerRadius: 5).fill(P.surface))
            .overlay(RoundedRectangle(cornerRadius: 5).stroke(lit ? P.canopy : P.hairlineStrong, lineWidth: lit ? 1.5 : 0.5))
    }
}

/// Do it | In background | Show me | Practice, as a segmented track (Settings).
struct ModeSegments: View {
    @Binding var mode: InputMode
    var driveAllowed: Bool
    var body: some View {
        HStack(spacing: 2) {
            ForEach(InputMode.shown, id: \.self) { m in
                let disabled = m == .drive && !driveAllowed
                Button { if !disabled { mode = m } } label: {
                    Text(m.title)
                        .font(.system(size: 12, weight: mode == m ? .semibold : .regular))
                        .foregroundStyle(disabled ? P.ink3 : P.ink)
                        .frame(maxWidth: .infinity)
                        .frame(height: 24)
                        .background {
                            if mode == m {
                                RoundedRectangle(cornerRadius: Theme.Radius.segment).fill(P.surface)
                                    .shadow(color: .black.opacity(0.08), radius: 1.5, y: 1)
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(disabled ? InputMode.needsMouse : m.note)
                .accessibilityLabel(m.title)
                .accessibilityAddTraits(mode == m ? .isSelected : [])
            }
        }
        .padding(2)
        .background(RoundedRectangle(cornerRadius: 9).fill(P.surfaceSunken))
        .animation(Theme.Motion.snappy, value: mode)
    }
}

extension InputMode {
    var title: String {
        switch self {
        case .drive: return "Do it"
        case .background: return "In background"
        case .guide: return "Show me"
        case .dryRun: return "Practice"
        }
    }
    var note: String {
        switch self {
        case .drive: return "Works in front of you. Move your mouse to stop."
        case .background: return "Works behind your windows. Your mouse stays free."
        case .guide: return "Points and explains. You click."
        case .dryRun: return "Shows each step. Clicks nothing."
        }
    }
    static let needsMouse = "Turn on \u{201C}Let it use my mouse\u{201D} in Settings > Safety first"
    /// The order modes are offered in: the everyday one first.
    static let shown: [InputMode] = [.drive, .background, .guide, .dryRun]
}

/// 16 pt mark for a step or task: an ink tick when done, a play mark for the
/// step it is on (printed on canary), a dot when it needs you (on pink), an
/// empty box for a step still to come, a red cross when it failed.
struct StepGlyph: View {
    let status: Step.Status
    var time: Double = 0
    var body: some View {
        ZStack {
            switch status {
            case .done:
                Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundStyle(P.landed)
            case .active:
                // A canary square, so it reads off the canary row too (History).
                RoundedRectangle(cornerRadius: 2.5).fill(P.canary).frame(width: 12, height: 12)
                Image(systemName: "play.fill").font(.system(size: 6.5, weight: .bold)).foregroundStyle(P.onCopy)
            case .waiting:
                // Drawn on the pink row: dark ink reads in light and dark mode.
                Circle().stroke(P.onCopy, lineWidth: 1.2).frame(width: 10, height: 10)
                Circle().fill(P.onCopy).frame(width: 4, height: 4)
            case .todo:
                RoundedRectangle(cornerRadius: 1.5).stroke(P.ink3, lineWidth: 1).frame(width: 9, height: 9)
            case .failed:
                Image(systemName: "xmark").font(.system(size: 9, weight: .bold)).foregroundStyle(P.cutaway)
            }
        }
        .frame(width: 16, height: 16)
        .accessibilityHidden(true)
    }
}

struct SectionHeader: View {
    let text: String
    var trailing: AnyView? = nil
    var body: some View {
        HStack {
            Text(text.uppercased()).font(T.formLabel).tracking(0.6).foregroundStyle(P.ink3)
            Spacer()
            trailing
        }
    }
}

struct PrimaryButton: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12.5, weight: .semibold))
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                .fill(configuration.isPressed ? P.canopyDeep : P.canopy))
    }
}

struct SecondaryButton: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12.5, weight: .medium))
            .foregroundStyle(P.ink)
            .padding(.horizontal, 12)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.button).fill(P.surface))
            .overlay(RoundedRectangle(cornerRadius: Theme.Radius.button).stroke(P.hairlineStrong, lineWidth: 0.5))
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}

struct LinkButton: ButtonStyle {
    var color: Color = P.ink2
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(T.callout).foregroundStyle(color).opacity(configuration.isPressed ? 0.6 : 1)
    }
}

/// Switch tinted Canopy in every window state (the system switch greys out
/// in inactive windows, which reads as "off").
struct CanopySwitch: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack {
            configuration.label
            Spacer()
            Button { configuration.isOn.toggle() } label: {
                ZStack(alignment: configuration.isOn ? .trailing : .leading) {
                    Capsule().fill(configuration.isOn ? P.canopy : P.ink.opacity(0.12)).frame(width: 32, height: 19)
                    Circle().fill(.white).shadow(color: .black.opacity(0.2), radius: 1, y: 0.5).frame(width: 17, height: 17).padding(1)
                }
                .animation(Theme.Motion.snappy, value: configuration.isOn)
            }
            .buttonStyle(.plain)
        }
        .accessibilityRepresentation {
            Toggle(isOn: configuration.$isOn) { configuration.label }
                .toggleStyle(.switch)
        }
    }
}

/// The left column of a page: rows on sunken paper, a hairline to the page.
/// Drawn here instead of a system sidebar, which greys out in the background
/// and puts its own bar over the tabs.
struct SideColumn<Content: View>: View {
    let width: CGFloat
    @ViewBuilder var content: () -> Content
    var body: some View {
        HStack(spacing: 0) {
            VStack(spacing: 0) { content() }
                .frame(width: width)
                .frame(maxHeight: .infinity, alignment: .top)
                .background(P.surfaceSunken)
            Rectangle().fill(P.hairline).frame(width: 0.5).frame(maxHeight: .infinity)
        }
    }
}

/// One row of a side column: the picked one is on paper with an ink edge.
struct SideRow: ButtonStyle {
    let on: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .padding(.horizontal, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(on ? P.surface : configuration.isPressed ? P.ink.opacity(0.06) : Color.clear)
                    .overlay {
                        if on { RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(P.hairlineStrong, lineWidth: 0.5) }
                    }
            }
            .overlay(alignment: .leading) {
                if on { Capsule().fill(P.canopy).frame(width: 2.5).padding(.vertical, 7) }
            }
            .contentShape(Rectangle())
    }
}

extension View {
    /// Lines a heading up with the cards of the grouped form under it: they
    /// sit 20 points in, and in a wide window they stay 702 wide, centred.
    func overForm() -> some View {
        frame(maxWidth: 702, alignment: .leading).padding(.horizontal, 20).frame(maxWidth: .infinity)
    }
}

/// A text field in a card. A grouped form keeps room for a label and sets
/// the text on the right; this one starts at the left like any other field.
struct CardField: View {
    let prompt: String
    @Binding var text: String
    var width: CGFloat?
    var secure = false
    var submit: () -> Void = {}
    @FocusState private var focused: Bool
    var body: some View {
        Group {
            if secure {
                SecureField(prompt, text: $text, prompt: Text(verbatim: prompt).foregroundColor(P.ink3))
            } else {
                TextField(prompt, text: $text, prompt: Text(verbatim: prompt).foregroundColor(P.ink3))
            }
        }
        .labelsHidden()
        .textFieldStyle(.plain)  // the system's bezel turns brown on carbon paper
        .foregroundStyle(P.ink)
        .multilineTextAlignment(.leading)
        .focused($focused)
        .padding(.horizontal, 8).frame(minHeight: 26)
        .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(P.surface))
        .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous)
            .stroke(focused ? P.canopy : P.hairlineStrong, lineWidth: focused ? 1.5 : 0.5))
        .frame(width: width)
        .onSubmit(submit)
    }
}

struct FormHeader: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text.uppercased()).font(T.formLabel).tracking(0.6).foregroundStyle(P.ink3) }
}

func formatDuration(_ s: Double) -> String {
    if s < 10 { return String(format: "%.1f s", s) }
    if s < 60 { return String(format: "%.0f s", s) }
    if s < 3600 { return String(format: "%.0f min", s / 60) }
    return String(format: "%.0f h", s / 3600)
}
