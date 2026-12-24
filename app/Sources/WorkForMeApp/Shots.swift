import AppKit
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// `WorkForMeApp --shot NAME`: render one window with sample data so the
/// design can be checked against the mock. No brain, no microphone, no prompts.
enum Shots {
    static var keep: [AnyObject] = []
    static let suite = "ai.workforme.app.shots"

    /// Sample settings go to a throwaway suite. They used to go to the user's
    /// own settings: a shot of the dry-run page left the real install on the
    /// Demo model, which plans and never acts.
    static func isolateSettings(store given: UserDefaults? = nil) {
        guard let store = given ?? UserDefaults(suiteName: suite) else { exit(2) }
        if given == nil { store.removePersistentDomain(forName: suite) }
        AppState.store = store
        HistoryStore.enabled = false
    }

    static func run(name: String, argv: [String]) {
        isolateSettings()
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        if let i = argv.firstIndex(of: "--theme"), i + 1 < argv.count {
            app.appearance = NSAppearance(named: argv[i + 1] == "dark" ? .darkAqua : .aqua)
        }
        let state = sample()
        let w: NSWindow
        switch name {
        case "receipt", "receipt-voice", "receipt-on", "receipt-heard", "receipt-job", "receipt-ok", "receipt-demo",
             "receipt-problem":
            switch name {
            case "receipt":  // idle: no job in hand, recent jobs below
                state.tasks.removeAll { $0.state == "active" }
                state.label = .idle
            case "receipt-voice":  // a Claude key and no way to hear yet
                state.tasks.removeAll { $0.state == "active" }
                state.label = .idle
                state.brainReportsVoiceLocal = nil
            case "receipt-on":  // switched on, nothing said yet
                state.tasks.removeAll { $0.state == "active" }
                state.label = .listening
                state.listening = true
            case "receipt-heard":  // something said while the job runs
                state.label = .working
                state.tasks[0].steps[2].status = .active
                state.listening = true
                state.heard = "and tell it to keep it to 5 bullets"
            case "receipt-problem":  // on, and the last job did not work
                state.tasks.removeAll { $0.state == "active" }
                state.label = .listening
                state.listening = true
                state.heard = "open Teams"
                state.showProblem("Claude refused the key. Check it in Settings > Models.")
            case "receipt-job":
                state.label = .working
                state.tasks[0].steps[2].status = .active
            case "receipt-ok":  // the step that sends waits for the OK
                for (i, text) in [(2, "Downloaded Q3-deck.pdf"), (3, "Opened Claude"), (4, "Attached Q3-deck.pdf")] {
                    state.tasks[0].steps[i].status = .done
                    state.tasks[0].steps[i].text = text
                    state.tasks[0].steps[i].act = 300 + Double(i) * 110
                }
                state.tasks[0].steps.append(Step(id: "c6", line: "press \"Send\"", text: "Send the request", status: .waiting))
                state.overlay.model.requestConfirm(id: "shot", summary: "Send to Claude: \u{201C}Summarize this deck in 5 bullets\u{201D}",
                                                   countdown: 60)
            default:  // the Demo model with a Codex CLI signed in
                state.provider = "Demo"
                state.model = "demo"
                state.status = .off
                state.tasks.removeAll { $0.state == "active" }
                state.chatgptSignIn = .chatgpt
                state.keyIsSaved = { _ in false }
            }
            w = transparentWindow(ReceiptView(state: state))
        case _ where name.hasPrefix("strip-"):
            sampleStrip(String(name.dropFirst("strip-".count)), state)
            w = transparentWindow(StripView(state: state).slipMargins())
        case "check", "check-done", "check-trouble":
            w = NSWindow(contentViewController: NSHostingController(rootView: MacCheckSample(name: name)))
            w.styleMask = [.titled, .closable]
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
            w.backgroundColor = NSColor(P.surfaceSunken)
        case "bar":
            state.draft = "open chat, get the Q3 deck, ask Claude to sum it up"
            w = transparentWindow(CommandBarView(state: state))
        case "menu-icons":  // off, on, off with a job, on with a job
            w = transparentWindow(HStack(spacing: 14) {
                ForEach(0..<4, id: \.self) { i in
                    Image(nsImage: StatusIcon.image(on: i % 2 == 1, working: i > 1)).renderingMode(.template)
                        .foregroundStyle(P.ink).scaleEffect(3).frame(width: 60, height: 60)
                }
            }.padding(20).background(P.surface))
        case _ where name == "jobs" || name.hasPrefix("jobs-"):
            let tab = JobsTab.allCases.first { name == "jobs-" + $0.rawValue.lowercased() || name.hasPrefix("jobs-" + $0.rawValue.lowercased() + "-") } ?? .jobs
            BrainCLI.sample = sampleAnswer
            let sel = JobsSelection()
            sel.tab = tab
            if let pane = SettingsView.Pane.allCases.first(where: { name == "jobs-settings-" + $0.rawValue.lowercased() }) {
                sel.settings = pane
                if pane == .voice { state.brainReportsVoiceLocal = nil }
            }
            w = JobsWindow.make(state: state, selection: sel)
        case _ where name == "onboarding" || name.hasPrefix("onboarding-"):
            // onboarding (agent), onboarding-share, -permissions, -voice, -practice (old names still work)
            let step = OnboardingRender.step(named: String(name.dropFirst("onboarding".count).drop { $0 == "-" }))
            state.brainReportsVoiceLocal = nil  // nothing set up yet
            w = AppWindows.make("onboarding", state: state)
            w.contentViewController = NSHostingController(rootView: OnboardingView(state: state, flow: .walked(to: step)))
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
        default:
            w = AppWindows.make(name, state: state)
        }
        w.level = .floating
        w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        w.center()
        w.orderFrontRegardless()
        keep.append(w)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
            let mainH = CGDisplayBounds(CGMainDisplayID()).height
            let f = w.frame
            let s = String(format: "%.0f,%.0f,%.0f,%.0f", f.minX, mainH - f.maxY, f.width, f.height)
            // Window id for `screencapture -l` (captures only this window).
            if let i = argv.firstIndex(of: "--frame-file"), i + 1 < argv.count {
                try? String(w.windowNumber).write(toFile: argv[i + 1], atomically: true, encoding: .utf8)
            }
            print("window \(w.windowNumber) \(s)")
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { exit(0) }
        app.run()
    }

    /// The small bar in each of its states.
    static func sampleStrip(_ name: String, _ state: AppState) {
        var job = state.tasks[0]
        state.listening = true
        state.label = .listening
        if !["job", "words-job", "ok"].contains(name) { state.tasks.removeFirst() }
        switch name {
        case "off":
            state.listening = false
            state.label = .idle
        case "words":  // while you talk
            state.speaking = true
            state.words = "open Teams and download the Q3 deck and give it"
        case "words-long":
            state.speaking = true
            state.words = "open Teams and download the Q3 deck and give it to Claude and tell it to sum it up in five bullets and then mail it to"
        case "job", "words-job":
            state.label = .working
            state.tasks[0].steps[2].status = .active
            if name == "words-job" {
                state.speaking = true
                state.words = "and tell it to keep it short"
            }
        case "ok":
            state.overlay.model.requestConfirm(id: "shot", summary: "Send to Claude: \u{201C}Summarize this deck in 5 bullets\u{201D}",
                                               countdown: 60)
        case "done":
            job.state = "done"
            job.steps.append(Step(id: "c9", line: "done \"Claude has the deck and is writing\"", text: "Claude has the deck and is writing", status: .done))
            state.finished = job
        case "ignored":  // heard, and taken for talk
            state.ignored = "I might open the window later"
        case "question":  // it needs something from you
            job.state = "done"
            job.asks = true
            job.notes = ["Which chat should I open, Sam or the design team?"]
            state.finished = job
        case "moved":  // you took the mouse
            job.state = "stopped"
            state.finished = job
            state.tookOver = "Stopped: you moved the mouse. Say \u{201C}continue\u{201D} to go on."
        case "answer":
            state.showAnswer("The Q3 deck has 14 slides. Sales are up 8 percent on last quarter, and Sam needs the final numbers by Thursday at noon, "
                             + "so check slide 9 before you send it.")
        case "problem":
            state.showProblem("Claude refused the key. Check it in Settings > Models.")
        default: break  // on, nothing said yet
        }
    }

    /// A borderless, clear window around a view that draws its own paper and shadow.
    static func transparentWindow<V: View>(_ view: V) -> NSWindow {
        let host = NSHostingView(rootView: view)
        let size = host.fittingSize
        let w = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered, defer: false)
        w.isOpaque = false
        w.backgroundColor = .clear
        w.hasShadow = false
        w.contentView = host
        return w
    }

    /// What the brain's feature commands answer in screenshots.
    static func sampleAnswer(_ arguments: [String]) -> String? {
        let next = ISO8601DateFormatter().string(from: Date().addingTimeInterval(15 * 3600))
        let last = ISO8601DateFormatter().string(from: Date().addingTimeInterval(-9 * 3600))
        let now = Date().timeIntervalSince1970
        if arguments.contains("schedules") {
            return #"{"ok":true,"enabled":true,"zone":"Europe/London","items":["#
                + #"{"id":"s1","task":"clear my inbox","when":"Weekdays at 9:00","paused":false,"next":"\#(next)","#
                + #""last":{"at":"\#(last)","outcome":"done","detail":"archived 14"},"history":[]},"#
                + #"{"id":"s2","task":"send the timesheet to Omar","when":"Fridays at 17:00","paused":true,"history":[]}]}"#
        }
        if arguments.contains("memory") {
            return #"{"ok":true,"enabled":true,"people":["#
                + #"{"id":"p1","name":"Maria Lopez","aliases":["Maria"],"email":"maria@example.com","handle":"","phone":"","org":"Acme","notes":"Design lead"},"#
                + #"{"id":"p2","name":"Omar K.","aliases":[],"email":"omar@example.com","handle":"@omar","phone":"","org":"","notes":""}],"#
                + #""facts":[{"id":"f1","text":"I sign emails with Best, Sam","at":\#(now)}]}"#
        }
        if arguments.contains("routines") {
            return #"{"ok":true,"routines":[{"name":"weekly report","template":"send the weekly report to {to}","target":"Mail","#
                + #""variables":[{"name":"to","kind":"person","example":"maria@example.com"}],"steps":[],"created":\#(now),"runs":3,"#
                + #""last_run":\#(now),"usage":"“do the weekly report for Omar”","summary":"Opens Mail, new message, fills To, attaches the report","#
                + #""example":"send the weekly report to maria@example.com"}]}"#
        }
        if arguments.contains("skills") {
            return #"{"ok":true,"enabled":true,"packs":["#
                + #"{"id":"mail","name":"Mail","apps":["Mail"],"web":false,"enabled":true},"#
                + #"{"id":"teams","name":"Microsoft Teams","apps":["Microsoft Teams"],"web":false,"enabled":true},"#
                + #"{"id":"gmail","name":"Gmail","apps":["Chrome","Safari"],"web":true,"enabled":false}]}"#
        }
        if arguments.contains("browser") {
            return #"{"ok":true,"devices":[{"id":"b1","name":"Chrome on this Mac","paired_at":\#(now - 86400),"last_seen":\#(now),"connected":true}]}"#
        }
        if arguments.contains("phone") {
            return #"{"ok":true,"enabled":true,"preview":false,"listening":true,"url":"https://192.168.1.20:8766","#
                + #""fingerprint":"4F:9A:12:C0:7E:55:81:3B","pair_code":"48213907","pair_url":"https://192.168.1.20:8766/#pair=48213907","#
                + #""devices":[{"id":"d1","name":"iPhone","last_seen":"\#(last)"}]}"#
        }
        return nil
    }

    /// Sample tasks shaped like the design mock. Never saved to disk.
    static func sample() -> AppState {
        let s = AppState.shared
        // A Claude key, and speech turned into text on this Mac: no Keychain read, no offer.
        s.keyIsSaved = { $0 == "ANTHROPIC_API_KEY" }
        s.brainReportsVoiceLocal = true
        s.chatgptSignIn = .missing  // and the Codex CLI is never run for a shot
        s.status = .connected
        s.label = .waiting
        s.driveConsent = true
        s.mode = .drive
        let now = Date()
        func step(_ id: String, _ line: String, _ text: String, _ st: Step.Status, _ c: [Double], waited: Double? = nil) -> Step {
            var x = Step(id: id, line: line, text: text, status: st)
            if c.count == 6 { (x.see, x.send, x.think, x.act, x.app, x.check) = (c[0], c[1], c[2], c[3], c[4], c[5]) }
            x.waitedMs = waited
            return x
        }
        var current = TaskRecord(id: "9", title: "Download the Q3 deck and give it to Claude for a summary", state: "active",
                                 started: now.addingTimeInterval(-21), mode: "drive")
        current.steps = [
            step("c1", "open \"Microsoft Teams\"", "Opened Teams", .done, [120, 60, 420, 40, 80, 80]),
            step("c2", "click 712 116", "Opened Design team", .done, [90, 40, 610, 60, 210, 130]),
            step("c3", "click 852 316", "Clicking Download", .waiting, []),
            step("c4", "open \"Claude\"", "Open Claude", .todo, []),
            step("c5", "attach \"Q3-deck.pdf\"", "Attach Q3-deck.pdf", .todo, []),
        ]
        (current.model, current.cost) = ("Claude Sonnet", 0.038)
        var t1 = TaskRecord(id: "8", title: "Search for Jev", state: "done", started: now.addingTimeInterval(-600), ended: now.addingTimeInterval(-591.6), mode: "drive",
                            notes: ["Typed Jev in Directory and pressed Search after your OK. One result, Jev Lindqvist."])
        t1.steps = [
            step("a1", "click 712 116", "Clicked the search field", .done, [90, 40, 610, 120, 180, 100]),
            step("a2", "type \"Jev\"", "Typed into the field", .done, [80, 40, 430, 90, 120, 80]),
            step("a3", "click 852 116", "Pressed Search", .done, [90, 40, 410, 3260, 120, 100], waited: 3000),
            step("a4", "check \"Results for Jev\"", "Confirmed one result", .done, [60, 30, 300, 0, 0, 70]),
        ]
        (t1.model, t1.cost) = ("Claude Haiku", 0.004)
        var t2 = TaskRecord(id: "7", title: "Rename the Q4 deck in Finder", state: "done", started: now.addingTimeInterval(-7200), ended: now.addingTimeInterval(-7186), mode: "drive")
        (t2.model, t2.cost) = ("Claude Haiku", 0.006)
        var t3 = TaskRecord(id: "6", title: "Find the Kitehouse invoice in Mail", state: "done", started: now.addingTimeInterval(-14400), ended: now.addingTimeInterval(-14378), mode: "dry-run")
        (t3.model, t3.cost) = ("Claude Sonnet", 0.052)
        var t4 = TaskRecord(id: "5", title: "Book Thursday 3 pm with Sam", state: "stopped", started: now.addingTimeInterval(-90000), ended: now.addingTimeInterval(-89991), mode: "drive")
        (t4.model, t4.cost) = ("Claude Haiku", 0.011)
        s.tasks = [current, t1, t2, t3, t4]
        s.spendUpdated(SpendUpdated(today: 0.42, cap: 5))
        return s
    }
}

/// The check's window with made-up times.
struct MacCheckSample: View {
    let name: String
    var body: some View {
        let facts = ["MacBookPro17,1 \u{00B7} Apple M1 \u{00B7} 16 GB", "macOS 26.2 \u{00B7} Work For Me 0.2.0 \u{00B7} Claude auto"]
        let good: [MacCheck.Outcome] = [.ok(), .ok(0.2), .ok(), .ok(0.7, "After the last word."), .ok(1.1, "After the last word."),
                                        .ok(2.9, "Claude Haiku, 1 step"), .ok(7.4, "Claude Sonnet, 3 steps")]
        let bad: [MacCheck.Outcome] = [.ok(), .ok(0.3), .ok(8.2, "It was off and started now."), .ok(0.9, "After the last word."),
                                       .ok(1.4, "After the last word."), .failed("Claude refused the key. Check it in Settings > Models.", 1.2),
                                       .skipped("Claude has to answer first.")]
        let running = name == "check"
        let rows = MacCheck.Item.allCases.enumerated().map { i, item in
            MacCheck.Row(item: item, running: running && i == 5, outcome: running && i > 4 ? nil : (name == "check-trouble" ? bad : good)[i])
        }
        MacCheckView(check: MacCheck(rows: rows, running: running,
                                     perStep: name == "check-done" ? "One Claude step: 2.4 s. Thinking 1.8 s, checking 0.3 s, looking 0.2 s, pressing 0.1 s." : nil,
                                     cost: name == "check-done" ? 0.016 : nil, facts: facts))
    }
}

struct VisualEffect: NSViewRepresentable {
    let material: NSVisualEffectView.Material
    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = material
        v.blendingMode = .behindWindow
        v.state = .active
        return v
    }
    func updateNSView(_ v: NSVisualEffectView, context: Context) {}
}
