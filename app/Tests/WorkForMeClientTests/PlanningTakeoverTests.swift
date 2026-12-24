import Foundation
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore

@Suite struct PlanningTakeoverTests {
    @MainActor @Test func stopPendingPlanningBeforeTheFirstCommand() {
        var cfg = SessionConfig()
        cfg.mode = .drive
        cfg.driveConsent = true
        cfg.captureEnabled = false
        let session = ClientSession(config: cfg)
        session.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Thinking"]))
        #expect(session.inFlight == nil && session.queue.isEmpty)
        session.userInput(.interrupt)
        #expect(session.connection.sentEvents == 1)
        session.userInput(.interrupt)
        #expect(session.connection.sentEvents == 1)
        session.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Paused"]))
        session.handle(Envelope(type: EventType.labelUpdated, ts: 1, data: ["label": "Thinking"]))
        session.userInput(.interrupt)
        #expect(session.connection.sentEvents == 2)
    }

    @MainActor @Test func takeoverUsesTheExistingInputThresholdAndStopsLateCommands() {
        var config = SessionConfig()
        config.mode = .dryRun
        let s = ClientSession(config: config)
        let tap = UserInputTap(clock: s.clock)
        tap.agentBusy = { s.acceptsTakeover }
        tap.onDecision = { d, _ in s.userInput(d) }
        s.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Thinking"]))
        #expect(s.acceptsTakeover)
        #expect(tap.handle(ObservedInput(kind: .keyDown, userData: WorkForMe.eventTag, time: 0)) == .ignore)
        for i in 0..<8 {
            tap.handle(ObservedInput(kind: .mouseMove, time: 0.01 * Double(i), x: 12 * Double(i), y: 0))
        }
        #expect(!s.acceptsTakeover && s.connection.sentEvents == 1)
        s.handle(Envelope(type: EventType.labelUpdated, ts: 1, data: ["label": "Working"]))
        s.handle(Envelope(type: EventType.commands, ts: 1,
                          data: ["cmds": [["cmd_id": "late", "line": "click 10 10", "mode": "dry-run"]]]))
        #expect(!s.acceptsTakeover && !s.busy && s.queue.isEmpty && s.connection.sentEvents == 1)
        s.handle(Envelope(type: EventType.labelUpdated, ts: 2, data: ["label": "Paused"]))
        #expect(!s.acceptsTakeover)
        s.handle(Envelope(type: EventType.labelUpdated, ts: 3, data: ["label": "Working"]))
        #expect(s.acceptsTakeover)
    }

    /// You say the job and your hand is still on the mouse: that is not taking
    /// over. Once it works in front of you, a move stops it, and it says why.
    @MainActor @Test func onlyAMoveAfterItStartedWorkingStopsIt() {
        var config = SessionConfig()
        config.mode = .dryRun
        config.captureEnabled = false
        let s = ClientSession(config: config)
        var took: [Bool] = []
        s.events.tookOver = { took.append($0) }
        func input(_ kind: ObservedInput.Kind, _ after: Double = 0, key: UInt16? = nil) -> ObservedInput {
            ObservedInput(kind: kind, keyCode: key, time: (s.actedAt ?? 0) + after)
        }
        func start(_ id: String) {
            s.handle(Envelope(type: EventType.taskUpdated, ts: 0, data: ["task_id": .string(id), "state": "active", "title": "t"]))
            s.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Working"]))
        }
        start("1")
        for kind in [ObservedInput.Kind.mouseMove, .mouseDown, .keyDown, .scroll] { s.touched(.interrupt, input(kind, 99)) }
        #expect(s.acceptsTakeover && took.isEmpty, "it has not done anything yet")
        let c = WireCommand(cmdID: "c1", line: "press escape", mode: "dry-run")
        s.inFlight = c
        s.finish(c, ExecOutcome(ok: true, via: "dry-run"))
        #expect(s.actedAt != nil)
        s.touched(.interrupt, input(.mouseMove, 0.5))
        #expect(s.acceptsTakeover, "the hand may still be moving")
        s.touched(.interrupt, input(.mouseMove, 2))
        #expect(!s.acceptsTakeover && took == [true])
        s.touched(.interrupt, input(.mouseMove, 2.1))
        #expect(took == [true], "said once")
        // The next job starts over. Esc always stops it, without a word about the mouse.
        s.handle(Envelope(type: EventType.taskUpdated, ts: 1, data: ["task_id": "1", "state": "stopped", "title": "t"]))
        s.handle(Envelope(type: EventType.labelUpdated, ts: 1, data: ["label": "Listening"]))
        #expect(s.actedAt == nil)
        start("2")
        #expect(s.acceptsTakeover)
        s.touched(.interrupt, input(.keyDown, 0, key: Keys.escapeKeyCode))
        #expect(!s.acceptsTakeover && took == [true])
    }

    @MainActor @Test func typingDuringGuideBackgroundOrConfirmationDoesNotCancelTheTask() {
        for mode in InputMode.allCases {
            var config = SessionConfig()
            config.mode = mode
            let s = ClientSession(config: config)
            #expect(!s.acceptsTakeover)
            s.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Thinking"]))
            #expect(s.acceptsTakeover == (mode == .dryRun || mode == .drive))
            s.handle(Envelope(type: EventType.labelUpdated, ts: 1, data: ["label": "Waiting for you"]))
            #expect(!s.acceptsTakeover)
            s.handle(Envelope(type: EventType.labelUpdated, ts: 2, data: ["label": "Listening"]))
            #expect(!s.acceptsTakeover)
        }
    }
}
