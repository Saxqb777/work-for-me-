import Foundation
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore
@testable import WorkForMeApp

/// A microphone that never opens the real one.
final class FakeMic: MicSource {
    var onChunk: ((Data) -> Void)?
    var onLevel: ((Double) -> Void)?
    var onLost: (() -> Void)?
    var pickDevice: () -> UInt32? = { nil }
    var running = false
    var starts = 0
    var broken = false
    func start() throws {
        if broken { throw MicStreamer.Failure.noMicrophone }
        running = true
        starts += 1
    }
    func stop() { running = false }
}

/// The one switch: on, it listens until it is off; off, the microphone is
/// closed. No sound is recorded, no brain runs and no socket opens here.
@MainActor
struct SwitchTests {
    func app(connected: Bool = true) -> (AppState, FakeMic) {
        let state = onboardingState()
        state.autoStartBrain = true
        state.brainURL = "ws://127.0.0.1:8765/v1/session"
        state.speechModel = LocalSpeechModel.defaultID
        state.ensureBrain = { _, _ in }  // still starting
        state.micAccess = { $0(true) }
        state.openMicrophonePrivacy = { Issue.record("System Settings must not open here") }
        let mic = FakeMic()
        state.mic = mic
        if connected { connect(state) }
        return (state, mic)
    }

    /// A session that is wired like a real one but never started.
    @discardableResult
    func connect(_ state: AppState) -> ClientSession {
        let s = ClientSession(config: SessionConfig())
        state.session = s
        state.wire(s)
        s.events.connected(SessionCreated(session: "s\(Int.random(in: 1...1_000_000))"))
        return s
    }

    @Test func itIsOffWhenTheAppOpens() {
        let (state, mic) = app()
        #expect(!state.listening && !mic.running)
        #expect(state.menuBarActivity.displayLabel == .idle)
    }

    @Test func onePressIsOnAndTheNextIsOff() {
        let (state, mic) = app()
        state.toggleListening()
        #expect(state.listening && mic.running)
        #expect(state.session?.listening == true, "the brain is told")
        #expect(state.menuBarActivity.microphoneOpen && !state.menuBarActivity.isActive)
        state.toggleListening()  // the second click of a double click
        #expect(state.listening && mic.running)
        state.switchOff()
        #expect(!state.listening && !mic.running)
        #expect(state.session?.listening == false)
    }

    @Test func goToSleepClosesTheMicrophone() {
        let (state, mic) = app()
        state.switchOn()
        state.brainListens(ListenState(on: true))
        state.brainListens(ListenState(on: true, heard: "Open Teams."))
        #expect(state.heard == "Open Teams." && mic.running)
        state.brainListens(ListenState(on: false))
        #expect(!state.listening && !mic.running && state.heard == nil)
        #expect(state.answer == nil, "nothing went wrong")
    }

    /// Off and on again quickly: the answer to the off comes after the on.
    @Test func anOldOffDoesNotSwitchItOff() {
        let (state, mic) = app()
        state.switchOn()
        state.brainListens(ListenState(on: false))
        #expect(state.listening && mic.running)
        state.brainListens(ListenState(on: true))
        state.brainListens(ListenState(on: false))
        #expect(!state.listening && !mic.running)
    }

    @Test func aReasonItCannotListenIsShown() {
        let (state, mic) = app()
        state.switchOn()
        state.brainListens(ListenState(on: false, error: "The speech model is missing."))
        #expect(!state.listening && !mic.running)
        #expect(state.answerIsProblem && state.answer == "The speech model is missing.")
    }

    @Test func withoutASpeechModelItOpensTheVoiceSettings() {
        let (state, mic) = app()
        state.speechModel = ""
        var opened = 0
        state.openVoiceSettings = { opened += 1 }
        state.switchOn()
        #expect(opened == 1 && !state.listening && mic.starts == 0)
    }

    @Test func aRefusedMicrophoneSaysWhereToAllowIt() {
        let (state, mic) = app()
        var opened = 0
        state.openMicrophonePrivacy = { opened += 1 }
        state.micAccess = { $0(false) }
        state.switchOn()
        #expect(!state.listening && mic.starts == 0 && opened == 1)
        #expect(state.answer?.contains("Privacy & Security > Microphone") == true)
    }

    @Test func noMicrophoneAtAllIsSaid() {
        let (state, mic) = app()
        mic.broken = true
        state.switchOn()
        #expect(!state.listening && state.answerIsProblem)
    }

    @Test func aMicrophoneThatGoesAwaySwitchesItOff() {
        let (state, mic) = app()
        state.switchOn()
        mic.running = false
        mic.onLost?()
        #expect(!state.listening && state.answer?.contains("microphone went away") == true)
    }

    @Test func stoppingAJobKeepsListeningAndStoppingEverythingDoesNot() {
        let (state, mic) = app()
        state.switchOn()
        state.stop()  // the receipt's Stop
        #expect(state.listening && mic.running && state.session?.listening == true)
        state.stopEverything()
        #expect(!state.listening && !mic.running)

        state.switchOn()
        #expect(mic.running)
        state.session?.userInput(.killAll)  // Esc twice
        #expect(!state.listening && !mic.running)
    }

    @Test func aLostConnectionComesBackListening() {
        let (state, mic) = app()
        state.scheduleReconnect = { _, work in work.perform() }
        state.switchOn()
        state.session?.events.disconnected("The network connection was lost.")
        #expect(state.listening && mic.running, "it tries again by itself")
        let back = connect(state)
        #expect(back.listening && state.listening)
    }

    @Test func givingUpSwitchesItOff() {
        let (state, mic) = app()
        state.ensureBrain = { _, done in done(.failed("The brain could not start.")) }
        state.scheduleReconnect = { _, work in work.perform() }
        state.switchOn()
        state.session?.events.disconnected("The network connection was lost.")
        #expect(!state.listening && !mic.running)
        #expect(state.answerIsProblem)
    }

    @Test func switchedOnBeforeTheBrainIsUpItListensOnceItIs() {
        let (state, mic) = app(connected: false)
        state.switchOn()
        #expect(state.listening && mic.running && state.status == .connecting)
        #expect(connect(state).listening)

        let (failed, closed) = app(connected: false)
        failed.ensureBrain = { _, done in done(.failed("The brain could not start.")) }
        failed.switchOn()
        #expect(!failed.listening && !closed.running)
        #expect(failed.answer == "The brain could not start.")
    }

    @Test func anotherModeKeepsListening() {
        let (state, mic) = app()
        state.switchOn()
        var starts = 0
        state.ensureBrain = { _, _ in starts += 1 }
        state.mode = .guide
        #expect(starts == 1 && state.listening && mic.running)
        #expect(connect(state).listening)
    }

    @Test func aDarkScreenSwitchesItOffOnceNoJobRuns() {
        let history = HistoryStore.enabled
        HistoryStore.enabled = false  // never the real history
        defer { HistoryStore.enabled = history }
        let (state, mic) = app()
        state.switchOn()
        state.screenWentDark()
        #expect(!state.listening && !mic.running)

        state.switchOn()
        state.tasks = [TaskRecord(id: "1", title: "Export the report", state: "active", started: Date(), mode: "background")]
        state.screenWentDark()
        #expect(state.listening, "the job in hand goes on")
        state.tasks[0].state = "done"
        state.taskUpdated(TaskUpdated(taskID: "1", state: "done", title: "Export the report"))
        #expect(!state.listening && !mic.running)
    }
}
