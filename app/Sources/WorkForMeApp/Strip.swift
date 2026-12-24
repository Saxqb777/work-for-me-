import AppKit
import Combine
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// What the small bar says: one thing at a time, the one that matters now.
struct StripLine: Equatable {
    enum Kind: Equatable { case off, starting, listening, speaking, ignored, heard, working, done, asks, stopped, answer, problem, notice }
    var kind: Kind
    var text: String

    /// Lines of text at most; the whole receipt has the rest.
    var lines: Int {
        switch kind {
        case .working, .off, .starting, .listening: return 1
        case .heard, .done, .stopped: return 2
        case .speaking, .answer, .asks, .ignored: return 3
        case .problem, .notice: return 4
        }
    }
}

extension AppState {
    /// `problem`: what the companion says went wrong, in a few words.
    func stripLine(problem: String? = nil) -> StripLine {
        if listening, let w = words { return StripLine(kind: .speaking, text: w) }
        if let t = current {
            let now = t.steps.last { $0.status == .active || $0.status == .waiting }
            return StripLine(kind: .working, text: now?.text ?? t.title)
        }
        // Never dropped in silence: you see that it heard you, and what to say.
        if listening, let i = ignored {
            return StripLine(kind: .ignored, text: "Not for me? \u{201C}\(Self.short(i))\u{201D}. Say \u{201C}do it\u{201D} and I will.")
        }
        if let a = answer, !answerSeen { return StripLine(kind: answerIsProblem ? .problem : .answer, text: a) }
        if let p = problem { return StripLine(kind: .problem, text: p) }
        if case .unreachable = status, let note = brainNote { return StripLine(kind: .problem, text: note) }
        if let h = heard { return StripLine(kind: .heard, text: h) }
        if let t = finished {
            // It needs something from you: a question, never a tick.
            if t.asks == true { return StripLine(kind: .asks, text: t.notes.last ?? t.title) }
            guard t.landed else { return StripLine(kind: .stopped, text: tookOver ?? "Stopped: \(t.title)") }
            // "done" says in a few words what came of it.
            let said = t.steps.last.flatMap { $0.line.hasPrefix("done \"") && !$0.text.isEmpty ? $0.text : nil }
            return StripLine(kind: .done, text: said ?? t.title)
        }
        if let offer = modelOffer { return StripLine(kind: .notice, text: offer.note) }
        if let note = talkMovedNote { return StripLine(kind: .notice, text: note) }
        if live { return StripLine(kind: .listening, text: liveDetail ?? "Listening and watching") }
        if listening {
            return status == .connected ? StripLine(kind: .listening, text: speaking ? "Listening" : "Listening, just talk")
                : StripLine(kind: .starting, text: "Starting, one moment")
        }
        return StripLine(kind: .off, text: "Off. \(companion.talk.display) switches it on")
    }

    /// The words, cut after a few when there are many.
    static func short(_ words: String) -> String {
        let t = words.trimmingCharacters(in: CharacterSet(charactersIn: " .,!?\n"))
        return t.count <= 60 ? t : t.prefix(57).trimmingCharacters(in: .whitespaces) + "\u{2026}"
    }
}

/// The small bar under the menu-bar icon: the first line of the receipt,
/// torn off early. It prints from the same slot, so clicking it reads as the
/// slip coming out the rest of the way. A step that needs your OK is printed
/// on it whole, because that must never take a click to see.
struct StripView: View {
    @ObservedObject var state: AppState
    /// Clicked: the whole receipt.
    var expand: () -> Void = {}
    /// The X. A running job goes on.
    var close: () -> Void = {}

    @ViewState private var confirm: BuddyModel.Confirm?
    @ViewState private var problem: String?
    @ViewState private var over = false

    private var buddy: BuddyModel { state.overlay.model }

    /// While it only listens it is a small tag, out of your way.
    static let restingWidth: CGFloat = 212

    var body: some View {
        let line = state.stripLine(problem: problem)
        let resting = confirm == nil && [.listening, .starting].contains(line.kind) && !state.live
        VStack(spacing: 0) {
            ReceiptSlot()
            VStack(spacing: 0) {
                if let c = confirm {
                    OKBlock(state: state, confirm: c).padding(8)
                } else {
                    row(line)
                }
            }
            .slip()
            .padding(.horizontal, 7)
        }
        .frame(width: resting ? Self.restingWidth : ReceiptView.width)
        .fixedSize(horizontal: false, vertical: true)
        .onReceive(buddy.$confirm.removeDuplicates()) { confirm = $0 }
        .onReceive(buddy.$state.combineLatest(buddy.$labelText)) { s, text in
            problem = s == .error && !text.isEmpty ? text : nil
        }
    }

    private func row(_ line: StripLine) -> some View {
        HStack(alignment: .top, spacing: 4) {
            Button(action: expand) {
                HStack(alignment: .top, spacing: 8) {
                    glyph(line.kind).frame(width: 16, height: 18)
                    Text(line.text)
                        .font(printed(line.kind) ? T.ticket : T.callout)
                        .foregroundStyle(quiet(line.kind) ? P.ink2 : P.ink)
                        // While you talk the newest words matter.
                        .lineLimit(line.lines).truncationMode(line.kind == .speaking ? .head : .tail)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, minHeight: 18, alignment: .leading)
                }
                .padding(.leading, 12).padding(.vertical, 8)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("Click to see the whole receipt")
            .accessibilityLabel(Self.spoken(line))
            .accessibilityHint("Opens the whole receipt")
            HStack(spacing: 6) {
                if line.kind == .working || state.current != nil { StopButton(state: state) }
                CloseButton(help: state.current != nil ? "Close. The job goes on." : "Close", action: close)
            }
            .padding(.top, 6).padding(.trailing, 9)
        }
        .background(over ? P.surfaceSunken.opacity(0.6) : Color.clear)
        .onHover { over = $0 }
    }

    @ViewBuilder private func glyph(_ kind: StripLine.Kind) -> some View {
        switch kind {
        case .off: DropMark(size: 14).opacity(0.55)
        case .starting: ProgressView().controlSize(.mini)
        case .listening: wave(moving: state.speaking)
        case .speaking: wave(moving: true)
        case .ignored: Image(systemName: "ear").font(.system(size: 11, weight: .semibold)).foregroundStyle(P.hold)
        case .asks: Image(systemName: "questionmark.circle").font(.system(size: 12, weight: .semibold)).foregroundStyle(P.hold)
        case .heard:
            if state.listening { wave(moving: false) } else { StepGlyph(status: .active) }  // typed
        case .working: StepGlyph(status: .active)
        case .done: StepGlyph(status: .done)
        case .stopped: StepGlyph(status: .failed)
        case .answer: Image(systemName: "text.bubble").font(.system(size: 11)).foregroundStyle(P.canopy)
        case .problem: Image(systemName: "xmark.octagon").font(.system(size: 11)).foregroundStyle(P.cutaway)
        case .notice: Image(systemName: "exclamationmark.triangle").font(.system(size: 11)).foregroundStyle(P.hold)
        }
    }

    private func wave(moving: Bool) -> some View {
        Image(systemName: "waveform").font(.system(size: 12, weight: .semibold)).foregroundStyle(P.canopy)
            .symbolEffect(.variableColor.iterative, options: .repeating, isActive: moving && !Theme.Motion.reduce)
    }

    /// Words and steps are printed like a ticket; what the app says about itself is not.
    private func printed(_ kind: StripLine.Kind) -> Bool { [.speaking, .heard, .working, .done, .stopped].contains(kind) }
    private func quiet(_ kind: StripLine.Kind) -> Bool { [.off, .starting, .listening].contains(kind) }

    static func spoken(_ line: StripLine) -> String {
        switch line.kind {
        case .speaking, .heard: return "Heard: \(line.text)"
        case .working: return "Working: \(line.text)"
        case .done: return "Done: \(line.text)"
        case .answer: return "Answer: \(line.text)"
        case .asks: return "It asks: \(line.text)"
        case .problem: return "Problem: \(line.text)"
        default: return line.text
        }
    }
}

/// How a job in a list ended: a tick only when it happened, a question mark
/// when it needs something from you.
struct JobMark: View {
    let job: TaskRecord

    var body: some View {
        if job.state != "active", job.asks == true {
            Image(systemName: "questionmark").font(.system(size: 10, weight: .bold)).foregroundStyle(P.hold)
                .frame(width: 16, height: 16)
                .accessibilityLabel("Asked you something")
        } else {
            StepGlyph(status: job.state == "active" ? .active : job.landed ? .done : .failed)
        }
    }
}

/// Stops the job in hand; on the bar and on the receipt.
struct StopButton: View {
    @ObservedObject var state: AppState

    var body: some View {
        Button { state.stop() } label: {
            Text("Stop").font(T.label).foregroundStyle(P.cutaway)
                .padding(.horizontal, 7).frame(height: 20)
                .overlay(RoundedRectangle(cornerRadius: 4, style: .continuous).stroke(P.cutaway.opacity(0.45), lineWidth: 0.75))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize()
        .help(state.listening ? "Stop this job and keep listening. Saying \u{201C}stop\u{201D} does the same."
              : "Stop this job. Esc twice works from any app.")
        .accessibilityLabel("Stop job")
    }
}

/// The pink OK. "Send it" when the step sends something, else "Go ahead".
/// Hovering pauses the countdown; no answer in time means no.
struct OKBlock: View {
    @ObservedObject var state: AppState
    let confirm: BuddyModel.Confirm

    var body: some View {
        let buddy = state.overlay.model
        let yes = ReceiptView.okTitle(confirm.summary)
        let how = state.listening ? "Just say \u{201C}yes\u{201D} or \u{201C}no\u{201D}." : "Nothing happens until you press \(yes)."
        TimelineView(.periodic(from: .now, by: 0.25)) { _ in
            let left = Int(confirm.remaining(at: BuddyModel.now).rounded(.up))
            VStack(alignment: .leading, spacing: 9) {
                Text("NEEDS YOUR OK").font(T.formLabel).tracking(0.9).foregroundStyle(Paper.onPink2)
                Text(confirm.summary).font(Theme.Fonts.ticket(size: 13.5, bold: true)).foregroundStyle(Paper.onPink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                HStack(spacing: 8) {
                    Button(yes) { buddy.answerConfirm(true) }.buttonStyle(PaperButton(filled: true))
                    Button("Stop") { buddy.answerConfirm(false) }.buttonStyle(PaperButton(filled: false))
                        .frame(width: 86)
                }
                Text(confirm.hoverStart != nil
                     ? "Paused while you read. Nothing happens until you choose."
                     : "\(how) No answer in \(left) s means no.")
                    .font(T.caption).foregroundStyle(Paper.onPink2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 4, style: .continuous).fill(P.pinkCopy))
            .contentShape(Rectangle())
            .onHover { buddy.hoverConfirm($0) }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Needs your OK: \(confirm.summary)")
        }
    }
}

/// The dark slot under the menu bar that the paper comes out of.
struct ReceiptSlot: View {
    var body: some View {
        RoundedRectangle(cornerRadius: 3, style: .continuous)
            .fill(P.stratos)
            .overlay(RoundedRectangle(cornerRadius: 3, style: .continuous).stroke(P.hairline, lineWidth: 0.5))
            .frame(height: 7)
            .accessibilityHidden(true)
    }
}

extension View {
    /// Printed on a slip of paper: torn at the bottom, a small shadow under it.
    func slip() -> some View {
        frame(maxWidth: .infinity)
            .padding(.bottom, ReceiptEdge.depth)
            .background(ReceiptEdge().fill(P.surface).shadow(color: .black.opacity(0.14), radius: 6, y: 3))
            .overlay(ReceiptEdge().stroke(P.hairline, lineWidth: 0.5).allowsHitTesting(false))
    }
}

/// Whether the slip shows its first line only, or all of it.
final class SlipMode: ObservableObject {
    @Published var isOpen = false
}

/// What the panel under the icon holds: the small bar, or the whole receipt.
struct SlipView: View {
    @ObservedObject var mode: SlipMode
    var bar: StripView
    var receipt: ReceiptView
    /// Its size, for the panel that holds it.
    var onSize: (CGSize) -> Void = { _ in }

    var body: some View {
        Group {
            if mode.isOpen { receipt } else { bar.slipMargins() }
        }
        .onGeometryChange(for: CGSize.self, of: { $0.size }) { onSize($0) }
    }
}

extension View {
    /// Room around the paper for its shadow.
    func slipMargins() -> some View {
        padding(.horizontal, ReceiptView.margin).padding(.bottom, ReceiptView.margin)
    }
}

/// Its buttons work on the first click, though the app you are in stays in front.
final class SlipHost: NSHostingView<SlipView> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
