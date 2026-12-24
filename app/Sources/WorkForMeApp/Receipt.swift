import AppKit
import Combine
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// The job receipt: a slip that hangs from the menu-bar icon and prints each
/// step as it happens. A step that needs your OK is printed on it in pink.
/// It grows with the job, then scrolls inside the screen it is on.
struct ReceiptView: View {
    /// The slot it prints from; the paper is a little narrower.
    static let width: CGFloat = 340
    /// Room around the paper for its shadow. The panel is this much bigger on
    /// the left, right and bottom.
    static let margin: CGFloat = 14
    static var panelWidth: CGFloat { width + 2 * margin }

    @ObservedObject var state: AppState
    var openJobs: (JobsTab) -> Void = { _ in }
    var openSettings: (SettingsView.Pane) -> Void = { _ in }
    var newJob: () -> Void = {}
    /// The X in the corner. A running job goes on.
    var close: () -> Void = {}
    /// The tallest the receipt may be on its screen (`CommandBox.maxHeight`);
    /// nil for `--shot` renders.
    var maximumHeight: CGFloat?
    /// Its size, for the panel that holds it.
    var onSize: (CGSize) -> Void = { _ in }

    @ViewState private var activityHeight: CGFloat = 0
    // Copied from the overlay model when they change. Observing the model
    // itself would redraw the receipt 60 times a second (it also moves the ink).
    @ViewState private var confirm: BuddyModel.Confirm?
    @ViewState private var heard: String?
    @ViewState private var said: String?
    @ViewState private var problem: String?

    private var buddy: BuddyModel { state.overlay.model }

    /// For tests and screenshots: AppKit sizes the window from the view
    /// before the first layout pass.
    func makeController() -> NSHostingController<ReceiptView> {
        let host = NSHostingController(rootView: self)
        host.sizingOptions = [.preferredContentSize]
        host.view.setFrameSize(host.preferredContentSize)
        return host
    }

    var body: some View {
        VStack(spacing: 0) {
            slot
            paper.padding(.horizontal, 7)
        }
        .frame(width: Self.width)
        .frame(maxHeight: maximumHeight.map { $0 - Self.margin })
        .fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, Self.margin)
        .padding(.bottom, Self.margin)
        .onGeometryChange(for: CGSize.self, of: { $0.size }) { onSize($0) }
        .onReceive(buddy.$confirm.removeDuplicates()) { confirm = $0 }
        .onReceive(buddy.$bubble.removeDuplicates()) { b in
            guard let b else { return }
            if b.style == .transcript { heard = b.text } else { said = b.text }
        }
        .onReceive(state.$heard) { heard = $0 }
        .onReceive(buddy.$state.combineLatest(buddy.$labelText)) { s, text in
            problem = s == .error && !text.isEmpty ? text : nil
        }
        .onChange(of: state.current?.id) { _, id in
            if id != nil { said = nil }  // a new job starts with a clean slip
        }
    }

    /// The dark slot under the menu bar that the paper comes out of.
    private var slot: some View {
        RoundedRectangle(cornerRadius: 3, style: .continuous)
            .fill(P.stratos)
            .overlay(RoundedRectangle(cornerRadius: 3, style: .continuous).stroke(P.hairline, lineWidth: 0.5))
            .frame(height: 7)
            .accessibilityHidden(true)
    }

    private var paper: some View {
        VStack(alignment: .leading, spacing: 0) {
            top.padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 10)
            notices
            if maximumHeight != nil {
                // Its natural height until the screen runs out; then only the
                // steps, the answer and Recent scroll.
                ScrollView {
                    activity.onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { activityHeight = $0 }
                }
                .frame(idealHeight: activityHeight, maxHeight: activityHeight)
                .scrollBounceBehavior(.basedOnSize)
            } else {
                activity
            }
            // Outside the scroll: the OK must never be scrolled out of sight.
            if let c = confirm { okBlock(c).padding(.horizontal, 8).padding(.bottom, 10) }
            footer.padding(.horizontal, 14).padding(.top, 2).padding(.bottom, 8)
        }
        .padding(.bottom, ReceiptEdge.depth)
        .background(
            ReceiptEdge().fill(P.surface)
                .shadow(color: .black.opacity(0.14), radius: 6, y: 3)
        )
        .overlay(ReceiptEdge().stroke(P.hairline, lineWidth: 0.5))
    }

    // MARK: - Top

    @ViewBuilder private var top: some View {
        if let t = state.current {
            jobTop(t)
        } else {
            idleTop
        }
    }

    private func jobTop(_ t: TaskRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { _ in
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(Self.jobLabel(state.jobNumber(t))).font(T.formLabel).tracking(0.9).foregroundStyle(P.ink3)
                    Text(InputMode(rawValue: t.mode)?.title.uppercased() ?? "").font(T.formLabel).tracking(0.9)
                        .foregroundStyle(P.ink3)
                    Spacer()
                    Text(Self.elapsed(t.duration)).font(T.ticket.monospacedDigit()).foregroundStyle(P.ink2)
                    Button { state.stop() } label: {
                        Text("Stop").font(T.label).foregroundStyle(P.cutaway)
                            .padding(.horizontal, 7).frame(height: 20)
                            .overlay(RoundedRectangle(cornerRadius: 4, style: .continuous).stroke(P.cutaway.opacity(0.45), lineWidth: 0.75))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(state.listening ? "Stop this job and keep listening. Saying \u{201C}stop\u{201D} does the same."
                          : "Stop this job. Esc twice works from any app.")
                    .accessibilityLabel("Stop job")
                    CloseButton(help: "Close. The job goes on.", action: close)
                        .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4 }
                }
                Text(t.title).font(.system(size: 14.5, weight: .semibold)).foregroundStyle(P.ink)
                    .lineLimit(3).fixedSize(horizontal: false, vertical: true)
                if state.listening, let h = heard, !t.title.localizedCaseInsensitiveContains(h) {
                    // Said during the job: it goes to the job.
                    Label("\u{201C}\(h)\u{201D}", systemImage: "waveform").font(T.callout).foregroundStyle(P.canopy)
                        .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Heard: \(h)")
                }
                if let line = Spend.line(model: t.model, usd: t.cost) {
                    Text(line).font(T.ticket).foregroundStyle(P.ink2)
                        .help("Which model is on this job, and about what it has cost so far")
                }
                if state.status == .connected { sending }
            }
        }
    }

    private var idleTop: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 7) {
                DropMark(size: 15)
                Text("WORK FOR ME").font(T.formLabel).tracking(0.9).foregroundStyle(P.ink3)
                Spacer()
                HStack(spacing: 5) {
                    Circle().fill(statusText.1).frame(width: 6, height: 6)
                    Text(statusText.0).font(T.caption).foregroundStyle(P.ink2)
                }
                .accessibilityElement(children: .combine)
                CloseButton(help: "Close", action: close)
            }
            if state.listening || state.live {
                heardLine
            } else {
                newJobButton
            }
            if state.listening {
                Text("Say \u{201C}go to sleep\u{201D}, click the icon or press \(state.companion.talk.display) to switch it off.")
                    .font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            } else if state.cannotHear {
                HStack(alignment: .top, spacing: 8) {
                    Text(SpeechInstall.needed).font(T.caption).foregroundStyle(P.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Button("Set up") { openSettings(.voice) }.buttonStyle(LinkButton())
                        .accessibilityLabel("Set up talking")
                }
            } else {
                HStack(spacing: 5) {
                    Text("Click the icon or press").font(T.caption).foregroundStyle(P.ink2)
                    Keycap(text: state.companion.talk.display)
                    Text("once, then just talk").font(T.caption).foregroundStyle(P.ink2)
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Click the icon or press \(state.companion.talk.words) once, then just talk")
            }
            if state.status == .connected { sending }
        }
    }

    /// Opens the command bar. Looks like the bar's own stub, so the two read as one thing.
    private var newJobButton: some View {
        Button(action: newJob) {
            HStack(spacing: 0) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("JOB").font(T.formLabel).tracking(0.9).foregroundStyle(P.ink3)
                    Text(String(format: "%03d", state.nextJobNumber)).font(Theme.Fonts.ticket(size: 13, bold: true))
                        .foregroundStyle(P.ink)
                }
                .frame(width: 44, alignment: .leading)
                StubLine().stroke(P.hairlineStrong, style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    .frame(width: 1).padding(.vertical, 6)
                Text("New job…").font(T.ticket).foregroundStyle(P.ink2).padding(.leading, 10)
                Spacer(minLength: 6)
                if let open = state.companion.open { Keycap(text: open.display) }
            }
            .padding(.horizontal, 10)
            .frame(height: 40)
            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(P.surfaceSunken))
            .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(P.hairline, lineWidth: 0.5))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("New job")
        .help("Type a job. To say it instead, press \(state.companion.talk.display) once.")
    }

    private var heardLine: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "waveform").font(.system(size: 11, weight: .semibold))
                .foregroundStyle(P.canopy).frame(width: 16, height: 16)
            VStack(alignment: .leading, spacing: 2) {
                Text(starting ? "STARTING" : "LISTENING").font(T.formLabel).tracking(0.9).foregroundStyle(P.ink3)
                Text(heard.map { "\u{201C}\($0)\u{201D}" } ?? (starting ? "One moment." : "Say what you want done."))
                    .font(T.ticket).foregroundStyle(heard == nil ? P.ink2 : P.ink)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(P.surfaceSunken))
        .accessibilityElement(children: .combine)
    }

    /// Switched on, and the brain is not there yet.
    private var starting: Bool { state.status != .connected }

    var statusText: (String, Color) {
        switch state.status {
        case .off: return ("Not connected", P.ink3)
        case .connecting: return ("Connecting", P.hold)
        case .unreachable: return ("Not reachable", P.cutaway)
        case .connected:
            let s = state.menuBarActivity.displayLabel
            return s == .idle ? ("Asleep", P.ink3) : (s.word, s.dot)
        }
    }

    /// What streams, and to whom, while connected.
    private var sending: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Circle().fill(P.canopy).frame(width: 5, height: 5).offset(y: -2)
            Text(state.sendingText).font(T.caption).foregroundStyle(P.ink3).lineLimit(2)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    // MARK: - Notices

    @ViewBuilder private var notices: some View {
        if let p = problem, state.answer == nil {
            notice(icon: "xmark.octagon", color: P.cutaway, text: p) { EmptyView() }
        }
        if let note = state.brainNote, state.status != .connected {
            brainProblem(note)
        }
        if let offer = state.modelOffer {
            modelOffer(offer)
        }
        if let note = state.talkMovedNote ?? state.shortcutNote {
            let dismissable = state.talkMovedNote != nil
            notice(icon: "keyboard", color: P.hold, text: note) {
                if dismissable {
                    Button("OK") { state.talkMovedNote = nil }.buttonStyle(LinkButton())
                } else {
                    Button("Change") { openSettings(.shortcuts) }.buttonStyle(LinkButton())
                }
            }
        }
        if let note = state.updateNote {
            notice(icon: "arrow.down.circle", color: P.sky, text: note) {
                Button("Download…") { state.openUpdate() }.buttonStyle(LinkButton())
                Button("Later") { state.updateNote = nil }.buttonStyle(LinkButton())
            }
        }
    }

    private func notice<Trailing: View>(icon: String, color: Color, text: String,
                                        @ViewBuilder trailing: () -> Trailing) -> some View {
        HStack(alignment: .top, spacing: 7) {
            Image(systemName: icon).font(.system(size: 10.5)).foregroundStyle(color).frame(width: 14)
            Text(text).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            trailing()
        }
        .padding(.horizontal, 14).padding(.bottom, 8)
        .accessibilityElement(children: .contain)
    }

    /// Why the brain is not there, in plain words, with a retry.
    private func brainProblem(_ note: String) -> some View {
        let failed: Bool = { if case .unreachable = state.status { return true }; return false }()
        return HStack(alignment: .top, spacing: 7) {
            if failed {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 10.5)).foregroundStyle(P.cutaway).frame(width: 14)
            } else {
                ProgressView().controlSize(.mini).frame(width: 14)
            }
            Text(note).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            if failed { Button("Retry") { state.connect() }.buttonStyle(LinkButton()) }
        }
        .padding(.horizontal, 14).padding(.bottom, 8)
        .accessibilityElement(children: .combine)
    }

    /// The selected model cannot do real work (the Demo model, or no key):
    /// say so plainly and offer one click to a model that can.
    private func modelOffer(_ offer: ModelChoice.Offer) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 7) {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 10.5)).foregroundStyle(P.hold)
                Text(offer.note).font(T.callout).foregroundStyle(P.ink).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)
            HStack(spacing: 10) {
                Button(offer.title) { if !state.acceptModelOffer() { openSettings(.models) } }.buttonStyle(PrimaryButton())
                if offer.provider != nil {
                    Button("Other models") { openSettings(.models) }.buttonStyle(LinkButton())
                }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 5).fill(P.surfaceSunken))
        .overlay(RoundedRectangle(cornerRadius: 5).stroke(P.hold.opacity(0.5), lineWidth: 1))
        .padding(.horizontal, 8).padding(.bottom, 10)
        .onAppear { if state.chatgptSignIn == .unchecked { state.checkChatGPTPlan() } }
    }

    // MARK: - Steps, answer, recent

    private var activity: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let t = state.current {
                tear
                steps(t).padding(.horizontal, 8).padding(.vertical, 8)
                if let s = said {
                    Text("\u{201C}\(s)\u{201D}").font(T.callout.italic()).foregroundStyle(P.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 14).padding(.bottom, 10)
                        .accessibilityLabel("Work For Me says: \(s)")
                }
            }
            if let a = state.answer {
                tear
                answerCard(a).padding(.horizontal, 14).padding(.vertical, 10)
            }
            if state.current == nil {
                tear
                recent.padding(.horizontal, 14).padding(.top, 10).padding(.bottom, 6)
                live.padding(.horizontal, 14).padding(.bottom, 8)
            }
        }
    }

    private var tear: some View {
        TearLine().stroke(P.hairlineStrong, style: StrokeStyle(lineWidth: 1, dash: [3, 3])).frame(height: 1)
            .padding(.horizontal, 14)
            .accessibilityHidden(true)
    }

    private func steps(_ t: TaskRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
            VStack(alignment: .leading, spacing: 2) {
                if t.steps.isEmpty {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.mini).frame(width: 16)
                        Text("Reading the screen").font(T.ticket).foregroundStyle(P.ink2)
                    }
                    .frame(height: 28).padding(.horizontal, 6)
                }
                ForEach(t.steps) { s in
                    ReceiptStepRow(step: s, time: ctx.date.timeIntervalSinceReferenceDate)
                        .transition(.opacity.combined(with: .move(edge: .top)))
                }
            }
            .animation(Theme.Motion.soft, value: t.steps)
        }
    }

    /// The pink OK. "Send it" when the step sends something, else "Go ahead".
    /// Hovering pauses the countdown; no answer in time means no.
    private func okBlock(_ c: BuddyModel.Confirm) -> some View {
        let yes = Self.okTitle(c.summary)
        let how = state.listening ? "Just say \u{201C}yes\u{201D} or \u{201C}no\u{201D}." : "Nothing happens until you press \(yes)."
        return TimelineView(.periodic(from: .now, by: 0.25)) { _ in
            let left = Int(c.remaining(at: BuddyModel.now).rounded(.up))
            VStack(alignment: .leading, spacing: 9) {
                Text("NEEDS YOUR OK").font(T.formLabel).tracking(0.9).foregroundStyle(Paper.onPink2)
                Text(c.summary).font(Theme.Fonts.ticket(size: 13.5, bold: true)).foregroundStyle(Paper.onPink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                HStack(spacing: 8) {
                    Button(yes) { buddy.answerConfirm(true) }.buttonStyle(PaperButton(filled: true))
                    Button("Stop") { buddy.answerConfirm(false) }.buttonStyle(PaperButton(filled: false))
                        .frame(width: 86)
                }
                Text(c.hoverStart != nil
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
            .accessibilityLabel("Needs your OK: \(c.summary)")
        }
    }

    /// The latest answer in words: copy it, or type it into the field you were in.
    private func answerCard(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            // While a job runs the X only puts the slip away, so the card has its own.
            SectionHeader(text: state.answerIsProblem ? "What happened" : "Answer",
                          trailing: state.current == nil ? AnyView(EmptyView())
                              : AnyView(Button("Dismiss") { state.answer = nil }.buttonStyle(LinkButton())))
            Text(text).font(T.body).foregroundStyle(P.ink).lineLimit(8).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 8) {
                Button("Copy") { state.copyAnswer() }.buttonStyle(SecondaryButton())
                if !state.answerIsProblem {  // an error is for reading, never for typing into an app
                    Button("Insert") { state.insertAnswer() }.buttonStyle(SecondaryButton())
                        .help("Types the answer into the field you were in, through the safety checks, in the current mode.")
                }
                Spacer()
                if let note = state.answerNote { Text(note).font(T.caption).foregroundStyle(P.ink2) }
            }
        }
    }

    private var recent: some View {
        VStack(alignment: .leading, spacing: 4) {
            SectionHeader(text: "Recent", trailing: AnyView(Button("See all") { openJobs(.jobs) }.buttonStyle(LinkButton())))
            if state.recent.isEmpty {
                Text("No jobs yet. Your first one prints here.").font(T.callout).foregroundStyle(P.ink2).frame(height: 26)
            }
            ForEach(state.recent) { t in
                HStack(spacing: 8) {
                    StepGlyph(status: t.landed ? .done : .failed)
                    Text(t.title).font(T.ticket).foregroundStyle(P.ink).lineLimit(1).truncationMode(.tail)
                    Spacer()
                    if let usd = t.cost {
                        Text(Spend.money(usd)).font(T.caption.monospacedDigit()).foregroundStyle(P.ink3).fixedSize()
                            .help("About what this job cost")
                    }
                    Text(Self.ago(t.started)).font(T.caption).foregroundStyle(P.ink3)
                }
                .frame(height: 24)
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// Live: always-on voice and screen (README: Live mode).
    private var live: some View {
        HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text("Live").font(T.label).foregroundStyle(P.ink)
                Text(state.live ? (state.liveDetail ?? "Listening and watching") : "Talk while it watches and works")
                    .font(T.caption).foregroundStyle(P.ink2).lineLimit(1)
            }
            Spacer()
            Toggle("", isOn: Binding(get: { state.live }, set: { state.setLive($0) }))
                .toggleStyle(.switch).controlSize(.mini).labelsHidden()
                .accessibilityLabel("Live")
        }
        .padding(.top, 6)
    }

    private var footer: some View {
        HStack(spacing: 14) {
            Button("Jobs") { openJobs(.jobs) }.buttonStyle(LinkButton())
            Button("Settings") { openJobs(.settings) }.buttonStyle(LinkButton())
            Spacer()
            Button("Quit") { NSApp.terminate(nil) }.buttonStyle(LinkButton(color: P.ink3))
        }
    }

    // MARK: - Words

    static func jobLabel(_ n: Int) -> String { String(format: "JOB %03d", n) }

    /// "Send it" when the step sends something; "Go ahead" for anything else
    /// (deleting, paying, typing a password), so the button says what happens.
    static func okTitle(_ summary: String) -> String {
        let s = summary.lowercased()
        return s.hasPrefix("send") ? "Send it" : s.hasPrefix("delete") ? "Delete it" : "Go ahead"
    }

    static func elapsed(_ s: Double) -> String { String(format: "%d:%02d", Int(s) / 60, Int(s) % 60) }

    static func ago(_ d: Date) -> String {
        let s = Date().timeIntervalSince(d)
        if s < 60 { return "now" }
        if s < 3600 { return "\(Int(s / 60)) m" }
        if s < 86400 { return "\(Int(s / 3600)) h" }
        let f = DateFormatter()
        f.dateFormat = "EEE"
        return f.string(from: d)
    }
}

/// One printed line: a tick when done, the line it is on printed on canary,
/// a line that needs you on pink, the lines still to come in grey.
struct ReceiptStepRow: View {
    let step: Step
    let time: Double

    var body: some View {
        let onCopy = step.status == .active || step.status == .waiting
        HStack(spacing: 8) {
            StepGlyph(status: step.status, time: time)
            Text(step.text).font(onCopy ? T.ticketStrong : T.ticket)
                .foregroundStyle(onCopy ? P.onCopy : step.status == .todo ? P.ink3 : P.ink).lineLimit(2)
            Spacer(minLength: 4)
            switch step.status {
            case .waiting:
                Text("your OK").font(T.caption).foregroundStyle(P.onCopy2)
            case .active:
                Text(String(repeating: ".", count: 1 + Int(time * 3) % 3)).font(T.ticketStrong).foregroundStyle(P.onCopy2)
                    .lineLimit(1).fixedSize().frame(width: 26, alignment: .leading)
            default:
                if step.totalMs > 0 {
                    Text(String(format: "%.1fs", step.totalMs / 1000)).font(T.ticket.monospacedDigit()).foregroundStyle(P.ink3)
                }
            }
        }
        .padding(.horizontal, 6)
        .frame(minHeight: 28)
        .background {
            if onCopy {
                RoundedRectangle(cornerRadius: 3, style: .continuous).fill(step.status == .waiting ? P.pinkCopy : P.canary)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityValue(step.status == .waiting ? "needs your OK" : step.status.rawValue)
    }
}

/// The dashed line down a ticket stub, between the job number and the job.
struct StubLine: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.midX, y: r.minY))
        p.addLine(to: CGPoint(x: r.midX, y: r.maxY))
        return p
    }
}

/// The receipt's outline: square at the top where it leaves the slot, torn
/// in small teeth at the bottom.
struct ReceiptEdge: Shape {
    static let depth: CGFloat = 5
    var tooth: CGFloat = 10

    func path(in r: CGRect) -> Path {
        var p = Path()
        let d = Self.depth
        p.move(to: CGPoint(x: r.minX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.maxY - d))
        let n = max(1, Int((r.width / tooth).rounded()))
        let w = r.width / CGFloat(n)
        for i in 0..<n {
            let x = r.maxX - CGFloat(i) * w
            p.addLine(to: CGPoint(x: x - w / 2, y: r.maxY))
            p.addLine(to: CGPoint(x: x - w, y: r.maxY - d))
        }
        p.closeSubpath()
        return p
    }
}

/// Fixed inks for things printed on pink copy: they read the same in light
/// and dark mode, because the copy itself does not change colour.
enum Paper {
    static let onPink = Color(nsColor: NSColor(hex: 0x1C2030))
    static let onPink2 = Color(nsColor: NSColor(hex: 0x3A3F52))
    static let ballpoint = Color(nsColor: NSColor(hex: 0x2140B8))
    static let ballpointDeep = Color(nsColor: NSColor(hex: 0x182F8C))
}

/// The two buttons on the pink OK.
struct PaperButton: ButtonStyle {
    let filled: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(filled ? Color.white : Paper.onPink)
            .frame(maxWidth: .infinity)
            .frame(height: 32)
            .background(RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(filled ? (configuration.isPressed ? Paper.ballpointDeep : Paper.ballpoint) : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 4, style: .continuous)
                .stroke(filled ? Color.clear : Paper.onPink.opacity(0.75), lineWidth: 1))
            .contentShape(Rectangle())
            .opacity(configuration.isPressed && !filled ? 0.7 : 1)
    }
}

/// The X in the receipt's top corner.
struct CloseButton: View {
    let help: String
    let action: () -> Void
    @ViewState private var over = false

    var body: some View {
        Button(action: action) {
            Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
                .foregroundStyle(over ? P.ink : P.ink2)
                .frame(width: 22, height: 22)
                .background(RoundedRectangle(cornerRadius: 4, style: .continuous).fill(over ? P.surfaceSunken : Color.clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { over = $0 }
        .padding(.trailing, -5)  // the X itself lines up with the paper's margin
        .help(help)
        .accessibilityLabel("Close")
        .accessibilityHint(help)
    }
}

/// When the receipt may open by itself. Closed during a job, it stays away
/// until that job needs an OK or ends. Pure.
struct ReceiptManners: Equatable {
    enum Reason { case asked, newJob, needsOK, finished, heard, answer }

    private(set) var putAway = false

    /// The user closed it.
    mutating func closed(jobRunning: Bool) { putAway = jobRunning }

    mutating func opens(for why: Reason) -> Bool {
        switch why {
        case .asked, .newJob, .finished:
            putAway = false
            return true
        case .needsOK: return true
        case .heard, .answer: return !putAway
        }
    }

    /// Seconds what went wrong stays, by its length: enough to read it.
    static func readingTime(_ text: String) -> Double { min(20, max(8, Double(text.count) / 14)) }
}

extension AppState {
    /// Jobs are numbered in the order they were asked: the oldest one kept is 1.
    func jobNumber(_ t: TaskRecord) -> Int {
        guard let i = tasks.firstIndex(where: { $0.id == t.id }) else { return nextJobNumber }
        return tasks.count - i
    }

    var nextJobNumber: Int { tasks.count + 1 }

    /// "2 / 5": the step it is on, printed next to the ink circle.
    var stepTag: String? {
        guard let t = current, !t.steps.isEmpty else { return nil }
        let at = t.steps.firstIndex { $0.status == .active || $0.status == .waiting }
            ?? t.steps.firstIndex { $0.status == .todo }
            ?? (t.steps.count - 1)
        return "\(at + 1) / \(t.steps.count)"
    }
}

// MARK: - The panel

/// Holds the receipt in a borderless panel under the menu-bar icon. It never
/// makes Work For Me the active app, so the app you are in keeps its focus
/// while the job works in it. It shows itself when a job starts, when a step
/// needs your OK, and when there is an answer; it goes away a few seconds
/// after the job ends, unless you opened it yourself or the pointer is on it.
final class ReceiptController {
    let state: AppState
    weak var statusItem: NSStatusItem?
    var openJobs: (JobsTab) -> Void = { _ in }
    var openSettings: (SettingsView.Pane) -> Void = { _ in }
    var newJob: () -> Void = {}
    private var panel: ReceiptPanel?
    private var host: NSHostingView<ReceiptView>?
    private var size = CGSize(width: ReceiptView.panelWidth, height: 200)
    /// Opened from the icon's menu: stays until you close it or click elsewhere.
    private(set) var pinned = false
    private(set) var manners = ReceiptManners()
    /// The user closed the receipt on this answer: it no longer keeps it open.
    private var answerSeen = false
    /// What went wrong stays at least until then.
    private var keepUntil = Date.distantPast
    private var hideWork: DispatchWorkItem?
    private var watchers: [AnyCancellable] = []
    private var clickMonitors: [Any] = []

    init(state: AppState) {
        self.state = state
        let model = state.overlay.model
        let jobStarted = state.$tasks.map { $0.first { $0.state == "active" }?.id }.removeDuplicates()
        watchers = [
            jobStarted.dropFirst().receive(on: RunLoop.main).sink { [weak self] id in
                guard let self else { return }
                self.show(for: id != nil ? .newJob : .finished)
                if id == nil { self.hideSoon() }
            },
            model.$confirm.map { $0 != nil }.removeDuplicates().dropFirst().receive(on: RunLoop.main).sink { [weak self] waiting in
                guard let self else { return }
                if waiting {
                    self.show(for: .needsOK)
                } else if self.state.current == nil {
                    self.hideSoon()
                } else if self.manners.putAway {
                    self.hide()  // answered: away again, as you left it
                }
            },
            state.$answer.dropFirst().receive(on: RunLoop.main).sink { [weak self] text in
                guard let self, let text else { return }
                self.answerSeen = false
                self.show(for: .answer)
                if self.state.answerIsProblem {
                    let seconds = ReceiptManners.readingTime(text)
                    self.keepUntil = Date().addingTimeInterval(seconds)
                    self.hideSoon(after: seconds)
                }
            },
            model.$state.map { $0 == .error }.removeDuplicates().dropFirst().receive(on: RunLoop.main).sink { [weak self] failed in
                guard let self, failed else { return }
                self.show(for: .answer)
                self.hideSoon(after: 8)
            },
        ]
    }

    var isVisible: Bool { panel?.isVisible ?? false }

    /// Open by itself, unless you put it away.
    func show(for why: ReceiptManners.Reason) {
        if manners.opens(for: why) { open() }
    }

    /// Opened by you, from the icon's menu.
    func pin() {
        _ = manners.opens(for: .asked)
        pinned = true
        open()
    }

    private func open() {
        hideWork?.cancel()
        hideWork = nil
        let p = panel ?? makePanel()
        place(p)
        if !p.isVisible { p.orderFrontRegardless() }
        watchClicks(true)
    }

    private func hide() {
        hideWork?.cancel()
        hideWork = nil
        pinned = false
        watchClicks(false)
        panel?.orderOut(nil)
        clearProblem()
    }

    /// What went wrong is over once the receipt is away; an answer waits for you.
    private func clearProblem() {
        keepUntil = .distantPast
        if state.answerIsProblem { state.answer = nil }
        let model = state.overlay.model
        if model.state == .error, state.current == nil { model.set(state: state.listening ? .listening : .idle) }
    }

    /// You closed it: the X, a click elsewhere, or another window of the app.
    /// A running job goes on, and the receipt comes back only when the job
    /// needs your OK or ends. `done`: the X, so a read answer goes too.
    func close(done: Bool = false) {
        manners.closed(jobRunning: state.current != nil)
        answerSeen = true
        if done, state.current == nil { state.answer = nil }
        hide()
    }

    /// Away a few seconds after the job ends: never while it needs you, while
    /// there is an answer to read, when you opened it, or while the pointer is on it.
    func hideSoon(after seconds: Double = 5) {
        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.state.overlay.model.confirm == nil else { return }
            if let p = self.panel, p.isVisible, p.frame.contains(NSEvent.mouseLocation) {
                self.hideSoon(after: 2)
                return
            }
            self.clearProblem()  // also from a receipt that stays
            guard !self.pinned, self.state.current == nil, self.state.answer == nil || self.answerSeen else { return }
            self.hide()
        }
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + max(seconds, keepUntil.timeIntervalSinceNow), execute: work)
    }

    /// A click anywhere else closes it, like a menu, unless it waits for your
    /// OK. Work For Me's own clicks do not count.
    private func watchClicks(_ on: Bool) {
        if !on {
            clickMonitors.forEach { NSEvent.removeMonitor($0) }
            clickMonitors = []
            return
        }
        guard clickMonitors.isEmpty else { return }
        let clicks: NSEvent.EventTypeMask = [.leftMouseDown, .rightMouseDown]
        if let other = NSEvent.addGlobalMonitorForEvents(matching: clicks, handler: { [weak self] e in
            guard let self, e.cgEvent?.getIntegerValueField(.eventSourceUserData) != WorkForMe.eventTag, !self.onIcon else { return }
            self.clickedElsewhere()
        }) { clickMonitors.append(other) }
        if let own = NSEvent.addLocalMonitorForEvents(matching: clicks, handler: { [weak self] e in
            if let self, let w = e.window, w !== self.panel, !self.onIcon { self.clickedElsewhere() }
            return e
        }) { clickMonitors.append(own) }
    }

    /// The pointer is on the menu-bar icon, which has its own click.
    private var onIcon: Bool {
        statusItem?.button?.window?.frame.contains(NSEvent.mouseLocation) ?? false
    }

    private func clickedElsewhere() {
        if state.overlay.model.confirm == nil { close() }
    }

    private func makePanel() -> ReceiptPanel {
        let p = ReceiptPanel()
        let view = ReceiptView(state: state, openJobs: { [weak self] tab in self?.close(); self?.openJobs(tab) },
                               openSettings: { [weak self] pane in self?.close(); self?.openSettings(pane) },
                               newJob: { [weak self] in self?.newJob() },
                               close: { [weak self] in self?.close(done: true) },
                               maximumHeight: maxHeight(on: screen()),
                               onSize: { [weak self] s in self?.resize(to: s) })
        let h = NSHostingView(rootView: view)
        h.sizingOptions = []
        let fit = h.fittingSize
        if fit.width > 0, fit.height > 0 { size = fit }
        h.frame = NSRect(origin: .zero, size: size)
        h.autoresizingMask = [.width, .height]
        p.contentView = h
        host = h
        panel = p
        return p
    }

    private func maxHeight(on screen: NSScreen?) -> CGFloat? {
        screen.map { CommandBox.maxHeight(visibleFrame: $0.visibleFrame) + ReceiptView.margin }
    }

    /// The screen of the menu-bar icon, else the one the pointer is on.
    private func screen() -> NSScreen? {
        if let s = statusItem?.button?.window?.screen { return s }
        let pointer = CommandBox.visibleFrame(at: NSEvent.mouseLocation, screens: NSScreen.screens.map { ($0.frame, $0.visibleFrame) })
        return NSScreen.screens.first { $0.visibleFrame == pointer } ?? NSScreen.main
    }

    private func resize(to s: CGSize) {
        guard s.width > 0, s.height > 0, s != size else { return }
        size = s
        if let p = panel { place(p) }
    }

    /// Under the icon, its slot just below the menu bar, when the icon is on
    /// screen and clear of the notch; else centred under the menu bar of the
    /// pointer's screen. Always inside the visible frame.
    private func place(_ p: ReceiptPanel) {
        guard let screen = screen() else { return }
        let v = screen.visibleFrame
        var frame: CGRect
        if let b = statusItem?.button, let w = b.window, presentation == .popover {
            let icon = w.convertToScreen(b.convert(b.bounds, to: nil))
            frame = CGRect(x: (icon.midX - size.width / 2).rounded(), y: icon.minY - 2 - size.height,
                           width: size.width, height: size.height)
        } else {
            frame = CGRect(origin: CommandBox.floatingOrigin(size: size, visibleFrame: v, gap: 0), size: size)
        }
        frame = CommandBox.clamped(frame, to: CGRect(x: v.minX, y: v.minY, width: v.width, height: v.height + 2))
        if p.frame != frame { p.setFrame(frame, display: true) }
        if var view = host?.rootView, view.maximumHeight != maxHeight(on: screen) {
            view.maximumHeight = maxHeight(on: screen)
            host?.rootView = view
        }
    }

    private var presentation: CommandBox.Presentation {
        guard let b = statusItem?.button, let w = b.window else { return .floating }
        let frame = w.convertToScreen(b.convert(b.bounds, to: nil))
        let screen = w.screen
        let notch = screen.flatMap { CommandBox.notch(leftArea: $0.auxiliaryTopLeftArea, rightArea: $0.auxiliaryTopRightArea) }
        return CommandBox.presentation(button: frame, visible: w.occlusionState.contains(.visible),
                                       screen: screen?.frame, notch: notch)
    }
}

/// Borderless and non-activating: buttons work without taking focus from
/// the app the job is working in.
final class ReceiptPanel: NSPanel {
    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: ReceiptView.panelWidth, height: 200),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        level = .statusBar
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false  // the paper draws its own, under the teeth
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        isMovable = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
        setAccessibilityLabel("Work For Me job receipt")
    }
    override var canBecomeKey: Bool { true }  // text selection in the answer
    override var canBecomeMain: Bool { false }
}
