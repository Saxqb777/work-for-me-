import AppKit
import CoreGraphics
import WorkForMeClient
import WorkForMeCore

/// `WorkForMe --real-jobs DIR [--voice]`: the app as you use it, given real
/// jobs in the real Calculator and Chrome, on a Mac that belongs to nobody
/// (scripts/check_real_jobs.sh, on GitHub). It says one thing after the other,
/// first typed, then with `--voice` spoken in the Mac's own voice after one
/// single switch on, and looks for itself whether each one happened: what is in
/// front, what the display shows, which page is open. A tick alone counts for
/// nothing here.
///
/// The settings are thrown away and no model is there, so every job that
/// passes is one the app does by itself. Writes DIR/result.json, a picture of
/// the screen after each job and DIR/brain.log. Exits 0 when all passed.
@MainActor
enum RealJobs {
    struct Job {
        let say: String
        /// Aloud, when it is spelled differently.
        var aloud: String?
        /// What the screen must show; nil: this job cannot be done, and the
        /// app has to say so instead of ticking it.
        let shows: (@MainActor () -> Bool)?
        var seconds = 10.0
    }

    static let chrome = "com.google.Chrome"
    static let typed: [Job] = [
        Job(say: "open calculator", shows: { inFront(RealMacCheck.calculator) }),
        Job(say: "type 987", shows: { calculator("987") }),  // left over on the display
        Job(say: "100 plus 100", shows: { calculator("200") }),
        Job(say: "plus 50", shows: { calculator("250") }),
        Job(say: "open chrome", shows: { inFront(chrome) }, seconds: 20),  // its first start on this Mac
        Job(say: "search for weather in Dubai", shows: { page("weather", "dubai") }, seconds: 20),
        Job(say: "what is 12.5 times 8?", shows: { calculator("100") }),
        Job(say: "open chrome", shows: { inFront(chrome) }),
        Job(say: "open youtube", shows: { page("youtube") }, seconds: 20),
        Job(say: "open calculator and 7 times 8", shows: { calculator("56") }),
        // One right after the other: the sum belongs in Calculator, not in the page.
        Job(say: "open chrome, then 12 times 12", shows: { calculator("144") }),
        Job(say: "open Blorptastic", shows: nil),
    ]
    static let spoken: [Job] = [
        Job(say: "open calculator", aloud: "Open Calculator.", shows: { inFront(RealMacCheck.calculator) }),
        Job(say: "100 plus 100", aloud: "One hundred plus one hundred.", shows: { calculator("200") }),
        Job(say: "open chrome", aloud: "Open Chrome.", shows: { inFront(chrome) }),
        Job(say: "search for hotels in Paris", aloud: "Search for hotels in Paris.", shows: { page("hotels", "paris") }, seconds: 20),
    ]

    static var out = URL(fileURLWithPath: "/tmp")
    static var rows: [[String: Any]] = []
    static var ok = true

    /// Before the app starts: settings of its own, and nothing kept.
    static func prepare(outDir: String, voice: Bool) {
        out = URL(fileURLWithPath: outDir, isDirectory: true)
        try? FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let suite = "ai.workforme.app.realjobs"
        guard let store = UserDefaults(suiteName: suite) else { exit(2) }
        store.removePersistentDomain(forName: suite)
        store.set("ws://127.0.0.1:\(SelfTest.freePort())/v1/session", forKey: "brainURL")
        store.set("Local", forKey: "provider")
        store.set("none", forKey: "model")
        store.set(true, forKey: "onboarded")
        store.set(true, forKey: "disclosureAccepted")
        if voice { store.set(LocalSpeechModel.all[0].id, forKey: "speechModel") }
        AppState.store = store
        AppState.memoryDirectory = out.appendingPathComponent("memory", isDirectory: true)
        HistoryStore.enabled = false
        let state = AppState.shared
        state.brainKeys = { _ in [:] }
        state.brain.logURL = out.appendingPathComponent("brain.log")
        Task { @MainActor in
            await run(state, voice: voice)
            finish(state, suite: suite)
        }
    }

    private static var now: Double { ProcessInfo.processInfo.systemUptime }

    private static func wait(_ seconds: Double, until met: () -> Bool) async -> Bool {
        let end = now + seconds
        while !met() {
            if now >= end { return false }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
        return true
    }

    static func run(_ state: AppState, voice: Bool) async {
        let up = await wait(60) { state.status == .connected }
        note("start", up && AXIsProcessTrusted() && ScreenCapturer.hasPermission && state.effectiveMode == .drive,
             ["connected": up, "accessibility": AXIsProcessTrusted(), "screen": ScreenCapturer.hasPermission,
              "mode": state.effectiveMode.rawValue, "note": state.brainNote ?? ""])
        guard up else { return }
        _ = await wait(2) { false }
        for (i, job) in typed.enumerated() { await does(state, job, "typed-\(i + 1)") { state.ask(job.say) } }
        await takenOver(state)
        if voice { await talk(state) }
    }

    /// One job: from the last word to what you can see.
    private static func does(_ state: AppState, _ job: Job, _ name: String, from said: () -> Double? = { nil },
                             start: () -> Void) async {
        let known = Set(state.tasks.map(\.id))
        func record() -> TaskRecord? { state.tasks.first { !known.contains($0.id) } }
        state.answer = nil
        let asked = now
        start()
        var seen: Double?
        var ended: Double?
        _ = await wait(job.seconds + 15) {
            if seen == nil, let shows = job.shows, shows() { seen = now }
            if ended == nil, record()?.ended != nil { ended = now }
            return ended != nil && (seen != nil || job.shows == nil || now - ended! > 3)
        }
        let begin = said() ?? asked
        let ticked = record()?.landed == true
        let right = job.shows == nil ? ended != nil && !ticked
            : ticked && seen != nil && seen! - begin <= job.seconds
        var row: [String: Any] = ["say": job.say, "ticked": ticked, "state": record()?.state ?? "no job", "bar": state.stripLine().text,
                                  "front": NSWorkspace.shared.frontmostApplication?.localizedName ?? "",
                                  "shows": looks(), "answer": state.answer ?? ""]
        if let seen { row["seen_after"] = tenths(seen - begin) }
        if let ended { row["ended_after"] = tenths(ended - begin) }
        note(name, right, row)
        picture(name)
        if state.current != nil { state.stop() }
        _ = await wait(0.7) { false }
    }

    /// A long job, and a hand that takes the mouse in the middle of it.
    private static func takenOver(_ state: AppState) async {
        let known = Set(state.tasks.map(\.id))
        // Sums alone go too fast to get in between; going back and forth takes ten seconds.
        state.ask((13...25).map { "open chrome, then \($0)*\($0)" }.joined(separator: ", then "))
        let began = await wait(10) { calculator("169") || calculator("196") || calculator("225") }
        // A hand still leaving the mouse as the job starts is no stop: ClientSession.settleSeconds.
        _ = await wait(1.6) { false }
        let running = state.current != nil
        let moved = now
        if let from = CGEvent(source: nil)?.location {
            for i in 1...30 {  // as a hand does: 240 points in a third of a second
                CGEvent(mouseEventSource: nil, mouseType: .mouseMoved,
                        mouseCursorPosition: CGPoint(x: from.x + (from.x > 400 ? -8 : 8) * CGFloat(i), y: from.y), mouseButton: .left)?
                    .post(tap: .cghidEventTap)
                try? await Task.sleep(nanoseconds: 11_000_000)
            }
        }
        let stopped = await wait(3) { state.current == nil }
        let after = tenths(now - moved)
        let record = state.tasks.first { !known.contains($0.id) }
        let text = state.stripLine().text
        note("mouse", began && running && stopped && record?.state == "stopped" && text.contains("you moved the mouse"),
             ["say": "Chrome and a sum, thirteen times, then a hand on the mouse", "began": began, "running": running, "stopped": stopped,
              "state": record?.state ?? "no job", "stopped_after": after, "bar": text, "shows": looks()])
        picture("mouse")
        if state.current != nil { state.stop() }
        _ = await wait(1) { false }
    }

    /// One switch on, then one thing after the other, as you talk to it.
    private static func talk(_ state: AppState) async {
        let mic = SampleMic([])
        state.mic = mic
        state.micAccess = { $0(true) }
        state.switchOn()
        let on = await wait(60) { state.brainIsListening }
        _ = await wait(3) { false }
        note("switch on", on && bar(), ["listening": state.listening, "bar_visible": bar(), "bar": state.stripLine().text])
        picture("voice-on")
        guard on else { return }
        let voice = SpokenSample()
        for (i, job) in spoken.enumerated() {
            guard let words = await voice.make(job.aloud ?? job.say) else {
                note("voice-\(i + 1)", false, ["say": job.say, "answer": "this Mac has no English voice"])
                continue
            }
            await does(state, job, "voice-\(i + 1)", from: { mic.saidAt }) { mic.say(words) }
            // Still on, still there: nothing to press for the next one.
            _ = await wait(6) { state.stripLine().kind == .listening }
            note("voice-\(i + 1) and on", state.brainIsListening && bar(),
                 ["listening": state.listening, "bar_visible": bar(), "bar": state.stripLine().text])
        }
        state.switchOff()
        _ = await wait(1) { false }
        note("switch off", !state.listening && !mic.running, ["listening": state.listening])
    }

    // MARK: - Looking for itself

    private static func inFront(_ bundle: String) -> Bool {
        NSWorkspace.shared.frontmostApplication?.bundleIdentifier == bundle && RealMacCheck.hasWindow(bundle)
    }

    private static func windows(_ bundle: String) -> [AXNode] {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundle).first
            .map { AXNode.application(pid: $0.processIdentifier).windows } ?? []
    }

    /// The real Calculator is in front and its display shows this number.
    private static func calculator(_ number: String) -> Bool {
        inFront(RealMacCheck.calculator)
            && windows(RealMacCheck.calculator).contains { $0.first(maxNodes: 600) { RealMacCheck.shows($0.value, number) } != nil }
    }

    /// The front browser window is on a page with these words in its title or address.
    private static func page(_ words: String...) -> Bool {
        guard inFront(chrome) || inFront("com.apple.Safari") else { return false }
        let text = pageText().lowercased()
        return words.allSatisfy { text.contains($0) }
    }

    private static func pageText() -> String {
        guard let app = NSWorkspace.shared.frontmostApplication, let w = windows(app.bundleIdentifier ?? "").first else { return "" }
        let address = w.first(maxNodes: 300) { $0.role == "AXTextField" && !($0.value ?? "").isEmpty }?.value ?? ""
        return w.title + " | " + address
    }

    private static func looks() -> String {
        guard inFront(RealMacCheck.calculator) else { return pageText() }
        var texts: [String] = []
        for w in windows(RealMacCheck.calculator) {
            _ = w.first(maxNodes: 600) { n in
                if n.role == "AXStaticText", let v = n.value, !v.isEmpty { texts.append(v) }
                return false
            }
        }
        return texts.joined(separator: " | ")
    }

    private static func bar() -> Bool { NSApp.windows.contains { $0 is ReceiptPanel && $0.isVisible } }

    private static func tenths(_ s: Double) -> NSDecimalNumber { NSDecimalNumber(string: String(format: "%.1f", max(0, s))) }

    private static func picture(_ name: String) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        p.arguments = ["-x", "-t", "jpg", out.appendingPathComponent(name + ".jpg").path]
        try? p.run()
        p.waitUntilExit()
    }

    private static func note(_ name: String, _ right: Bool, _ more: [String: Any]) {
        ok = ok && right
        rows.append(more.merging(["name": name, "ok": right]) { $1 })
        let d = try? JSONSerialization.data(withJSONObject: rows[rows.count - 1], options: [.sortedKeys, .withoutEscapingSlashes])
        print("\(right ? "PASS" : "FAIL") \(name): \(d.map { String(decoding: $0, as: UTF8.self) } ?? "")")
        fflush(stdout)
    }

    private static func finish(_ state: AppState, suite: String) {
        state.session?.close()
        state.brain.stop()
        UserDefaults.standard.removePersistentDomain(forName: suite)
        let all: [String: Any] = ["ok": ok, "jobs": rows]
        if let d = try? JSONSerialization.data(withJSONObject: all, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]) {
            try? d.write(to: out.appendingPathComponent("result.json"))
        }
        exit(ok ? 0 : 1)
    }
}
