import AppKit
import Combine
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// The command bar: one wide bar near the top of the screen, opened by the
/// open shortcut from any app. Type the job and press Return, or hold the
/// talk shortcut and say it. The job then prints on the receipt.
struct CommandBarView: View {
    static let width: CGFloat = 640
    /// Room around the bar for its shadow.
    static let margin: CGFloat = 18

    @ObservedObject var state: AppState
    var close: () -> Void = {}
    var submitted: () -> Void = {}
    @FocusState private var focused: Bool
    @ViewState private var heard: String?

    var body: some View {
        VStack(spacing: 0) {
            bar
            Rectangle().fill(P.hairline).frame(height: 0.5)
            strip
        }
        .background(P.surface)
        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(P.hairlineStrong, lineWidth: 0.5))
        .shadow(color: .black.opacity(0.18), radius: 12, y: 5)
        .frame(width: Self.width)
        .padding(Self.margin)
        .onAppear { DispatchQueue.main.async { focused = true } }
        .onExitCommand(perform: close)
        .onReceive(state.overlay.model.$bubble) { b in
            if let b, b.style == .transcript { heard = b.text }
        }
        .onChange(of: state.listening) { _, on in if on { heard = nil } }
    }

    /// The ticket stub with the job number, the field, and what Return does.
    private var bar: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 1) {
                Text("JOB").font(T.formLabel).tracking(1).foregroundStyle(P.ink3)
                Text(String(format: "%03d", state.nextJobNumber)).font(Theme.Fonts.ticket(size: 20, bold: true))
                    .foregroundStyle(P.ink).monospacedDigit()
            }
            .frame(width: 70, alignment: .leading)
            .padding(.leading, 18)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Job \(state.nextJobNumber)")
            StubLine().stroke(P.hairlineStrong, style: StrokeStyle(lineWidth: 1, dash: [3, 3])).frame(width: 1)
            Group {
                if state.listening {
                    Text(heard ?? "Listening. Say the job, then let go.")
                        .font(Theme.Fonts.ticket(size: 19)).foregroundStyle(heard == nil ? P.ink3 : P.ink)
                        .lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityLabel(heard.map { "Heard: \($0)" } ?? "Listening")
                } else {
                    // A long job wraps to a second line; Return still sends it.
                    TextField("", text: $state.draft, prompt: Text("Type a job for it to do").foregroundColor(P.ink3), axis: .vertical)
                        .lineLimit(1...2)
                        .textFieldStyle(.plain)
                        .font(Theme.Fonts.ticket(size: 19))
                        .foregroundStyle(P.ink)
                        .focused($focused)
                        .onSubmit(submit)
                        .accessibilityLabel("Job")
                }
            }
            .padding(.leading, 16).padding(.trailing, 12)
            HStack(spacing: 8) {
                mic
                if !state.listening && !state.draft.trimmingCharacters(in: .whitespaces).isEmpty {
                    Keycap(text: "\u{21A9}")
                    Text("start").font(T.caption).foregroundStyle(P.ink3)
                }
            }
            .padding(.trailing, 16)
        }
        .frame(height: 68)
    }

    private var mic: some View {
        Button { state.listening ? state.stopListening() : state.startListening() } label: {
            ZStack {
                Circle().fill(state.listening ? P.canopy : Color.clear)
                Circle().stroke(state.listening ? Color.clear : P.hairlineStrong, lineWidth: 1)
                Image(systemName: state.listening ? "waveform" : "mic").font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(state.listening ? Color.white : P.ink2)
            }
            .frame(width: 28, height: 28)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(state.listening ? "Stop listening" : "Talk")
        .help(state.listening ? "Stop listening" : "Talk. From any app: hold \(state.companion.talk.display)")
    }

    /// How it works on this job, and the talk shortcut.
    private var strip: some View {
        HStack(spacing: 12) {
            ModeChips(mode: $state.mode, driveAllowed: state.driveConsent).fixedSize()
            Group {
                if BrainLaunch.provider(named: state.provider).scripted {
                    Text("Demo model: practice only").foregroundStyle(P.hold)
                } else {
                    Text(state.mode.note).foregroundStyle(P.ink3)
                }
            }
            .font(T.caption).lineLimit(1).minimumScaleFactor(0.8)
            .frame(maxWidth: .infinity, alignment: .trailing)
            HStack(spacing: 4) {
                Text("Hold").font(T.caption).foregroundStyle(P.ink3)
                Keycap(text: state.companion.talk.display)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Hold \(state.companion.talk.words) to talk")
        }
        .padding(.horizontal, 14)
        .frame(height: 38)
        .background(P.surfaceSunken)
    }

    private func submit() {
        let t = state.draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        state.ask(t)
        submitted()
    }
}

/// Do it | Show me | Practice | Use my mouse. The one picked is circled in
/// ink, the same loop it draws around what it is about to click.
struct ModeChips: View {
    @Binding var mode: InputMode
    var driveAllowed: Bool

    var body: some View {
        HStack(spacing: 4) {
            ForEach(InputMode.shown, id: \.self) { m in
                let off = m == .drive && !driveAllowed
                let on = mode == m
                Button { if !off { mode = m } } label: {
                    Text(m.title)
                        .font(.system(size: 12, weight: on ? .semibold : .regular))
                        .foregroundStyle(off ? P.ink3.opacity(0.6) : on ? P.canopy : P.ink2)
                        .padding(.horizontal, 9)
                        .frame(height: 26)
                        .background {
                            if on {
                                GeometryReader { g in
                                    InkLoop.path(center: CGPoint(x: g.size.width / 2, y: g.size.height / 2),
                                                 rx: g.size.width / 2 - 1, ry: g.size.height / 2 - 3)
                                        .stroke(P.canopy, style: StrokeStyle(lineWidth: 1.3, lineCap: .round, lineJoin: .round))
                                }
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(off ? "Turn on \u{201C}Let it use my mouse\u{201D} in Settings > Safety first" : m.note)
                .accessibilityLabel(m.title)
                .accessibilityHint(m.note)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
    }
}

// MARK: - The panel

/// Holds the command bar. Borderless and non-activating: it takes the
/// keyboard without making Work For Me the active app, so the job runs in
/// the app you were in. Closes on Esc, after Return, or on a click elsewhere.
final class CommandBarController: NSObject, NSWindowDelegate {
    let state: AppState
    var submitted: () -> Void = {}
    private var panel: CommandBarPanel?
    /// Opened only to show what it hears while the talk shortcut is held:
    /// it never takes the keyboard then.
    private(set) var forListening = false

    init(state: AppState) {
        self.state = state
    }

    var isVisible: Bool { panel?.isVisible ?? false }

    /// `listening`: show what it hears, without taking the keyboard from the app you are in.
    func show(listening: Bool = false) {
        if let p = panel, p.isVisible {
            if !listening { forListening = false; p.makeKey() }
            return
        }
        forListening = listening
        let p = panel ?? CommandBarPanel()
        p.delegate = self
        p.onCancel = { [weak self] in self?.close() }
        let view = CommandBarView(state: state, close: { [weak self] in self?.close() },
                                  submitted: { [weak self] in
                                      self?.close()
                                      self?.submitted()
                                  })
        let host = NSHostingView(rootView: view)
        let size = host.fittingSize
        p.contentView = host
        place(p, size: size)
        panel = p
        if listening {
            p.orderFrontRegardless()
        } else {
            p.orderFrontRegardless()
            p.makeKey()
        }
    }

    func close() {
        forListening = false
        panel?.orderOut(nil)
    }

    /// The talk shortcut was let go: the bar that only showed the words goes.
    func listeningEnded() {
        guard forListening else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { [weak self] in
            guard let self, self.forListening, !self.state.listening else { return }
            self.close()
        }
    }

    func windowDidResignKey(_ notification: Notification) {
        guard !forListening else { return }
        close()
    }

    /// Centred on the screen the pointer is on, about a sixth of the way down.
    private func place(_ p: NSPanel, size: CGSize) {
        let screens = NSScreen.screens
        let visible = CommandBox.visibleFrame(at: NSEvent.mouseLocation, screens: screens.map { ($0.frame, $0.visibleFrame) })
            ?? NSScreen.main?.visibleFrame ?? .zero
        let w = max(size.width, CommandBarView.width + 2 * CommandBarView.margin)
        let h = max(size.height, 106 + 2 * CommandBarView.margin)
        let top = visible.maxY - (visible.height * 0.16).rounded()
        let want = CGRect(x: (visible.midX - w / 2).rounded(), y: top - h, width: w, height: h)
        p.setFrame(CommandBox.clamped(want, to: visible), display: true)
    }
}

final class CommandBarPanel: NSPanel {
    var onCancel: () -> Void = {}

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: CommandBarView.width + 2 * CommandBarView.margin, height: 140),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        level = .statusBar
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false  // the bar draws its own
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        isMovableByWindowBackground = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .transient]
        setAccessibilityLabel("Work For Me command bar")
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
    /// Esc in the field comes here when SwiftUI does not take it.
    override func cancelOperation(_ sender: Any?) { onCancel() }
}
