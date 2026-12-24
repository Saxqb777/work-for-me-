import AppKit
import AVFoundation
import WorkForMeClient
import WorkForMeCore

/// The check's jobs, done through the same switch, brain and hands as yours.
/// Only the microphone is a stand-in: the sentence comes from the Mac's own
/// voice, in memory, so nothing sounds and nothing from the room is heard.
@MainActor
final class RealMacCheck: MacCheckWork {
    nonisolated static let calculator = "com.apple.calculator"
    nonisolated static let sentence = "Open Calculator."
    nonisolated static let look = "Look at the screen and tell me in one short sentence what is on it. Change nothing."
    nonisolated static let sum = "In Calculator, clear it, then work out 12 times 12."

    private let state: AppState
    /// Replaced in tests.
    var sample: (String) async -> [Int16]? = { await SpokenSample().make($0) }
    var calculatorIsOpen: () -> Bool = { RealMacCheck.hasWindow(RealMacCheck.calculator) }
    var limit: Double = 90

    private var realMic: MicSource?
    private var realAccess: ((@escaping (Bool) -> Void) -> Void)?
    private var wasOn = false
    private var wasOpen = false
    /// Calculator did not run before, not even hidden: the check closes it again.
    private var mayQuit = false
    private var play: SampleMic?
    private var openAt: Double?
    private var before: Set<String> = []
    private var asked: [String] = []

    init(state: AppState) { self.state = state }

    private var now: Double { ProcessInfo.processInfo.systemUptime }

    /// Waits for `met`; false when the time is up or the check was stopped.
    private func wait(_ seconds: Double, until met: () -> Bool) async -> Bool {
        let end = now + seconds
        while !met() {
            if now >= end || Task.isCancelled { return false }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
        return true
    }

    // MARK: - Before and after

    func begin() async {
        state.checking = true
        before = Set(state.tasks.map(\.id))
        asked = []
        openAt = nil
        play = nil
        wasOn = state.listening
        if wasOn { state.switchOff() }
        wasOpen = calculatorIsOpen()
        mayQuit = NSRunningApplication.runningApplications(withBundleIdentifier: Self.calculator).isEmpty
    }

    func tidy() async {
        if state.current != nil {
            state.stop()
            let end = now + 3  // also after a stop, when `wait` gives up at once
            // On a sleep of its own: the check's task may be cancelled already.
            while state.current != nil, now < end { await Task.detached { try? await Task.sleep(nanoseconds: 20_000_000) }.value }
        }
        closeSample()
        if mayQuit { NSRunningApplication.runningApplications(withBundleIdentifier: Self.calculator).forEach { $0.terminate() } }
        state.answer = nil
        state.checking = false
        if wasOn { state.switchOn() }
    }

    private func closeSample() {
        guard let mic = realMic, let access = realAccess else { return }
        if state.listening { state.switchOff() }
        state.mic = mic
        state.micAccess = access
        realMic = nil
        realAccess = nil
    }

    var steps: [Step] { state.tasks.filter { asked.contains($0.id) }.flatMap(\.steps) }
    var cost: Double? {
        let costs = state.tasks.filter { !before.contains($0.id) }.compactMap(\.cost)
        return costs.isEmpty ? nil : costs.reduce(0, +)
    }

    // MARK: - The jobs

    func run(_ item: MacCheck.Item) async -> MacCheck.Outcome {
        switch item {
        case .permissions: return permissions()
        case .picture: return await picture()
        case .brain: return await brain()
        case .hears: return await hears()
        case .opens: return await opens()
        case .looks: return await looks()
        case .works: return await works()
        }
    }

    private func permissions() -> MacCheck.Outcome {
        let missing = [("Accessibility", AXIsProcessTrusted()), ("Screen Recording", ScreenCapturer.hasPermission),
                       ("Microphone", MicStreamer.permission == .authorized)].filter { !$0.1 }.map(\.0)
        guard !missing.isEmpty else { return .ok() }
        return .failed("Missing: \(missing.joined(separator: ", ")). Turn it on in System Settings > Privacy & Security.")
    }

    /// One picture, thrown away: nothing is sent.
    private func picture() async -> MacCheck.Outcome {
        guard ScreenCapturer.hasPermission else { return .skipped("Needs Screen Recording.") }
        let shot = Shot()
        let t = now
        let c = ScreenCapturer(options: CaptureOptions(), clock: SessionClock()) { _ in shot.arrived() }
        c.need(true)
        let start = Task { do { try await c.start() } catch { shot.failed(error.localizedDescription) } }
        _ = await wait(8) { shot.at != nil || shot.why != nil }
        start.cancel()
        c.stop()
        if let at = shot.at { return .ok(max(0, at - t)) }
        return .failed(shot.why ?? "macOS gave no picture in 8 seconds. Restarting the Mac usually helps.")
    }

    private func brain() async -> MacCheck.Outcome {
        if state.status == .connected { return .ok() }
        let t = now
        if state.status != .connecting { state.connect() }
        if await wait(40, until: { state.status == .connected }) { return .ok(now - t, "It was off and started now.") }
        return .failed(state.brainNote ?? "It did not start in 40 seconds.")
    }

    /// Why no job can act now; nil when it can.
    private var idle: String? {
        let mode = state.effectiveMode
        if mode == .background || mode == .drive { return nil }
        if state.provider == "Demo" { return "Demo never acts. Pick Claude in Settings > Models." }
        return "The mode is \u{201C}\(mode.title)\u{201D}, which never presses anything. Pick \u{201C}\(InputMode.drive.title)\u{201D} in Settings > General."
    }

    private func hears() async -> MacCheck.Outcome {
        if let idle { return .skipped(idle) }
        if state.cannotHear { return .failed("There is no speech model yet. Get it in Settings > Voice.") }
        guard let words = await sample(Self.sentence) else { return .skipped("This Mac has no English voice to test with.") }
        let mic = SampleMic(words)
        play = mic
        realMic = state.mic
        realAccess = state.micAccess
        state.mic = mic
        state.micAccess = { $0(true) }
        state.switchOn()
        guard state.listening else { return .failed(problem ?? "The switch did not go on.") }
        // The brain has to say it listens; the first time it loads the speech model.
        _ = await wait(20) { self.state.brainIsListening }
        mic.talk()
        let heard = await wait(20) {
            if self.openAt == nil, !self.wasOpen, self.calculatorIsOpen() { self.openAt = self.now }
            return self.state.heard != nil || !self.state.listening
        }
        guard heard, let text = state.heard, let end = mic.saidAt else {
            return .failed(problem ?? (state.listening ? "It heard nothing in 20 seconds." : "It was switched off during the check."))
        }
        let took = max(0, now - end)
        return text.localizedCaseInsensitiveContains("calculator") ? .ok(took, "After the last word.")
            : .failed("It understood \u{201C}\(text.prefix(60))\u{201D}.", took)
    }

    private func opens() async -> MacCheck.Outcome {
        if let idle { return .skipped(idle) }
        let spoken = state.heard?.localizedCaseInsensitiveContains("calculator") == true ? play?.saidAt : nil
        defer { closeSample() }
        let from = spoken ?? now
        if spoken == nil {  // not heard: type it, so the rest can still be checked
            closeSample()
            openAt = nil
            state.ask("open Calculator")
        }
        // A Calculator that was open already shows nothing new: the job's end counts.
        let open = await wait(15) {
            if self.wasOpen { return self.newest.map { $0.ended != nil } ?? false }
            if self.openAt == nil, self.calculatorIsOpen() { self.openAt = self.now }
            return self.openAt != nil
        }
        _ = await wait(10) { self.state.current == nil }
        guard open else { return .failed(problem ?? "It did not open in 15 seconds.") }
        return .ok(max(0, (openAt ?? now) - from), spoken != nil ? "After the last word." : "Typed, not spoken.")
    }

    private func looks() async -> MacCheck.Outcome {
        if let idle { return .skipped(idle) }
        let r = await job(Self.look)
        guard r.done, r.problem == nil else { return .failed(r.problem ?? "Claude gave no answer.", r.seconds) }
        return .ok(r.seconds, r.note)
    }

    private func works() async -> MacCheck.Outcome {
        if let idle { return .skipped(idle) }
        let r = await job(Self.sum)
        if await wait(2, until: { self.calculatorShows("144") }) { return .ok(r.seconds, r.note) }
        return .failed(r.problem ?? "Calculator does not show 144.", r.seconds)
    }

    // MARK: - One job

    private var newest: TaskRecord? { state.tasks.first { !before.contains($0.id) && !asked.contains($0.id) } }
    private var problem: String? { state.answerIsProblem ? state.answer : nil }

    private func job(_ text: String) async -> (done: Bool, seconds: Double, problem: String?, note: String?) {
        let known = Set(state.tasks.map(\.id))
        func record() -> TaskRecord? { state.tasks.first { !known.contains($0.id) } }
        state.answer = nil
        let t = now
        state.ask(text)
        var refused: Double?
        let ended = await wait(limit) {
            if let r = record() { return r.ended != nil }
            // Refused before it became a job (no key, no connection).
            if self.problem == nil { refused = nil } else if refused == nil { refused = self.now }
            return refused.map { self.now - $0 > 1.5 } ?? false
        }
        let seconds = now - t
        if let r = record() { asked.append(r.id) }
        guard ended else {
            state.stop()
            return (false, seconds, "It took longer than \(Int(limit)) seconds, so it was stopped.", nil)
        }
        _ = await wait(0.3) { false }  // its last words and times
        guard let r = record() else { return (false, seconds, problem, nil) }
        let count = r.steps.count
        let note = [r.model, count > 0 ? (count == 1 ? "1 step" : "\(count) steps") : nil].compactMap { $0 }
        return (r.landed, seconds, r.landed ? nil : (problem ?? "It stopped before the end."), note.isEmpty ? nil : note.joined(separator: ", "))
    }

    // MARK: - Calculator

    /// The app has a window on the screen, in front or behind another one.
    nonisolated static func hasWindow(_ bundle: String) -> Bool {
        let pids = Set(NSRunningApplication.runningApplications(withBundleIdentifier: bundle).map { Int($0.processIdentifier) })
        guard !pids.isEmpty, let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        else { return false }
        return all.contains { w in
            (w[kCGWindowOwnerPID as String] as? Int).map(pids.contains) == true && w[kCGWindowLayer as String] as? Int == 0
        }
    }

    private func calculatorShows(_ number: String) -> Bool {
        guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: Self.calculator).first else { return false }
        // Its windows only: the menus alone have hundreds of items.
        return AXNode.application(pid: app.processIdentifier).windows.contains { w in
            w.first(maxNodes: 600) { Self.shows($0.value, number) } != nil
        }
    }

    /// Calculator puts invisible direction marks around its numbers.
    nonisolated static func shows(_ value: String?, _ number: String) -> Bool {
        guard let value else { return false }
        return value.filter { $0.isNumber || $0 == "." || $0 == "-" } == number && !value.contains(where: \.isLetter)
    }
}

/// When the first picture came, or why none did; told from any thread.
private final class Shot: @unchecked Sendable {
    private let lock = NSLock()
    private var _at: Double?
    private var _why: String?
    var at: Double? { lock.lock(); defer { lock.unlock() }; return _at }
    var why: String? { lock.lock(); defer { lock.unlock() }; return _why }
    func arrived() { lock.lock(); defer { lock.unlock() }; if _at == nil { _at = ProcessInfo.processInfo.systemUptime } }
    func failed(_ why: String) { lock.lock(); defer { lock.unlock() }; _why = why }
}

/// A microphone that hears one sentence and else silence. It runs at the
/// speed of real speech, so the times are the ones you get.
final class SampleMic: MicSource {
    var onChunk: ((Data) -> Void)?
    var onLevel: ((Double) -> Void)?
    var onLost: (() -> Void)?
    var pickDevice: () -> UInt32? = { nil }
    private(set) var running = false
    /// When the last word ended (system uptime).
    private(set) var saidAt: Double?

    static let quiet = Data(count: 1920)  // 40 ms at 24 kHz
    private var words: [Data]
    private var next: Int?
    private var timer: DispatchSourceTimer?

    init(_ samples: [Int16]) { words = Self.chunks(samples) }

    private static func chunks(_ samples: [Int16]) -> [Data] {
        var chunker = PCMChunker()
        var all = chunker.push(samples)
        if let rest = chunker.flush() { all.append(rest) }
        return all
    }

    func start() throws {
        guard !running else { return }
        running = true
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now(), repeating: .milliseconds(40), leeway: .milliseconds(2))
        t.setEventHandler { [weak self] in self?.tick() }
        t.resume()
        timer = t
    }

    func talk() { next = 0 }

    /// Another sentence, while it runs.
    func say(_ samples: [Int16]) {
        words = Self.chunks(samples)
        saidAt = nil
        next = 0
    }

    func stop() {
        running = false
        timer?.cancel()
        timer = nil
    }

    func tick() {
        guard let i = next, i < words.count else {
            onChunk?(Self.quiet)
            return
        }
        next = i + 1
        onChunk?(words[i])
        if i + 1 == words.count { saidAt = ProcessInfo.processInfo.systemUptime }
    }
}

/// A sentence in the Mac's own voice, as samples: 24 kHz, mono, not played.
@MainActor
final class SpokenSample {
    private let synth = AVSpeechSynthesizer()

    private final class Box: @unchecked Sendable {
        private let lock = NSLock()
        private var samples: [Int16] = []
        private var ended = false
        private var converter: PCMConverter?

        func take(_ buffer: AVAudioBuffer) {
            lock.lock()
            defer { lock.unlock() }
            guard let pcm = buffer as? AVAudioPCMBuffer, pcm.frameLength > 0 else {
                ended = true
                return
            }
            if converter == nil { converter = PCMConverter(from: pcm.format) }
            samples += converter?.convert(pcm) ?? []
        }

        var result: [Int16]? {
            lock.lock()
            defer { lock.unlock() }
            return ended ? samples : nil
        }
    }

    func make(_ text: String) async -> [Int16]? {
        guard let voice = AVSpeechSynthesisVoice(language: "en-US") ?? AVSpeechSynthesisVoice(language: "en-GB") else { return nil }
        let u = AVSpeechUtterance(string: text)
        u.voice = voice
        let box = Box()
        synth.write(u) { box.take($0) }
        let end = Date().addingTimeInterval(10)
        while box.result == nil, Date() < end, !Task.isCancelled { try? await Task.sleep(nanoseconds: 20_000_000) }
        guard let all = box.result else { return nil }
        let said = Self.trimmed(all)
        return said.isEmpty ? nil : said
    }

    /// Without the silence before and after, so "after the last word" is exact.
    nonisolated static func trimmed(_ s: [Int16], quieterThan level: Int16 = 330) -> [Int16] {
        func loud(_ v: Int16) -> Bool { v > level || v < -level }
        guard let a = s.firstIndex(where: loud), let b = s.lastIndex(where: loud) else { return [] }
        return Array(s[a...b])
    }
}
