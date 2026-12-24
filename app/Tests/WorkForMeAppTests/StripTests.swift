import AppKit
import SwiftUI
import Testing
@testable import WorkForMeApp
@testable import WorkForMeClient
@testable import WorkForMeCore

/// The small bar says one thing at a time: the one that matters now.
@MainActor
@Suite(.serialized) struct StripTests {
    func on() -> AppState {
        let state = onboardingState()
        state.tasks = []
        state.status = .connected
        state.keyIsSaved = { _ in true }
        state.listening = true
        return state
    }

    func update(_ state: AppState, _ id: String, _ s: String, _ title: String = "Open Teams and read the chat") {
        state.taskUpdated(TaskUpdated(taskID: id, state: s, title: title))
    }

    @Test func aWholeJobFromTheFirstWordToTheEnd() {
        let state = on()
        #expect(state.stripLine().kind == .listening)
        state.brainListens(ListenState(on: true, speaking: true))
        #expect(state.stripLine().kind == .listening)
        state.brainListens(ListenState(on: true, words: "Open Teams"))
        #expect(state.stripLine() == StripLine(kind: .speaking, text: "Open Teams"))
        state.brainListens(ListenState(on: true, heard: "Open Teams and read the chat"))
        #expect(state.stripLine() == StripLine(kind: .heard, text: "Open Teams and read the chat"))
        update(state, "1", "active")
        state.brainListens(ListenState(on: true, speaking: false))
        #expect(state.stripLine() == StripLine(kind: .working, text: "Open Teams and read the chat"))
        state.tasks[0].steps = [Step(id: "c1", line: "open \"Teams\"", text: "Opened Teams", status: .done),
                                Step(id: "c2", line: "click 1 2", text: "Clicking Chat", status: .active)]
        #expect(state.stripLine().text == "Clicking Chat")
        // Words for the running job come first, then the job is back.
        state.brainListens(ListenState(on: true, speaking: true))
        #expect(state.stripLine().kind == .working)
        state.brainListens(ListenState(on: true, words: "and tell Sam"))
        #expect(state.stripLine().kind == .speaking)
        state.brainListens(ListenState(on: true, heard: "and tell Sam"))
        state.brainListens(ListenState(on: true, speaking: false))
        #expect(state.stripLine().kind == .working)
        state.tasks[0].steps.append(Step(id: "c3", line: "done \"Sam has it\"", text: "Sam has it", status: .done))
        update(state, "1", "done")
        #expect(state.stripLine() == StripLine(kind: .done, text: "Sam has it"))
        state.slipIsAway()
        #expect(state.stripLine().kind == .listening)
    }

    @Test func halfASentenceStaysUntilTheRestComes() {
        let state = on()
        state.brainListens(ListenState(on: true, speaking: false, words: "Open Teams and"))
        #expect(state.stripLine() == StripLine(kind: .speaking, text: "Open Teams and"))
        state.brainListens(ListenState(on: true, speaking: true))
        #expect(state.words == "Open Teams and")
    }

    @Test func whatWentWrongComesBeforeStopped() {
        let state = on()
        update(state, "1", "active")
        state.showProblem("This took too long, so I stopped.")
        #expect(state.stripLine().kind == .working, "the job still runs")
        update(state, "1", "stopped")
        #expect(state.stripLine() == StripLine(kind: .problem, text: "This took too long, so I stopped."))
        state.answer = nil
        #expect(state.stripLine().kind == .stopped)
    }

    @Test func anAnswerYouPutAwayDoesNotComeBackOnTheBar() {
        let state = on()
        state.showAnswer("It is 12 degrees.")
        #expect(state.stripLine() == StripLine(kind: .answer, text: "It is 12 degrees."))
        state.answerSeen = true
        #expect(state.stripLine().kind == .listening)
        state.showAnswer("It is 13 degrees.")
        #expect(state.stripLine().kind == .answer)
    }

    @Test func theLastAnswerDoesNotComeBackAfterTheNextJob() {
        let state = on()
        state.showAnswer("It is 12 degrees.")
        state.brainListens(ListenState(on: true, heard: "open Teams"))
        #expect(state.stripLine() == StripLine(kind: .heard, text: "open Teams"))
        update(state, "2", "active", "open Teams")
        update(state, "2", "done", "open Teams")
        #expect(state.stripLine() == StripLine(kind: .done, text: "open Teams"))
        #expect(state.answer == "It is 12 degrees.", "still on the receipt")
        // A job nobody asked for just now (a schedule) does the same.
        state.showAnswer("It is 13 degrees.")
        update(state, "3", "active", "clear my inbox")
        update(state, "3", "done", "clear my inbox")
        #expect(state.stripLine().text == "clear my inbox")
    }

    /// Taken for talk: it says so, and how to have it done after all.
    @Test func whatItLetsGoIsSaid() {
        let state = on()
        state.showAnswer("It is 12 degrees.")
        state.brainListens(ListenState(on: true, words: "100 plus 100"))
        state.brainListens(ListenState(on: true, ignored: "100 plus 100."))
        #expect(state.words == nil)
        #expect(state.stripLine() == StripLine(kind: .ignored,
                                               text: "Not for me? \u{201C}100 plus 100\u{201D}. Say \u{201C}do it\u{201D} and I will."))
        state.brainListens(ListenState(on: true, words: "do"))
        #expect(state.stripLine().kind == .speaking && state.ignored == nil)
        state.brainListens(ListenState(on: true, ignored: String(repeating: "word ", count: 40)))
        #expect(state.stripLine().text.count < 120)
        state.brainListens(ListenState(on: true, heard: "100 plus 100"))
        #expect(state.stripLine().kind == .heard)
    }

    /// A question back is not a finished job.
    @Test func aQuestionIsNotATick() {
        let state = on()
        update(state, "1", "active")
        state.taskUpdated(TaskUpdated(taskID: "1", state: "done", title: "Open the chat", notes: ["Which chat?"], asks: true))
        #expect(state.stripLine() == StripLine(kind: .asks, text: "Which chat?"))
        #expect(state.tasks[0].landed == false && state.finished?.asks == true)
        update(state, "2", "active")
        update(state, "2", "done")
        #expect(state.stripLine().kind == .done && state.tasks[0].landed)
    }

    @Test func takingTheMouseIsSaidInWords() {
        let state = on()
        let s = ClientSession(config: SessionConfig())
        state.session = s
        state.wire(s)
        update(state, "1", "active")
        s.events.tookOver(true)
        update(state, "1", "stopped")
        #expect(state.stripLine() == StripLine(kind: .stopped, text: "Stopped: you moved the mouse. Say \u{201C}continue\u{201D} to go on."))
        update(state, "2", "active")
        update(state, "2", "stopped")
        #expect(state.stripLine().text == "Stopped: Open Teams and read the chat")
        state.session = nil
    }

    @Test func aTypedJobShowsUntilItStarts() {
        let state = on()
        state.listening = false
        #expect(state.stripLine().kind == .off)
        state.ensureBrain = { _, _ in }
        state.ask("open Teams")
        #expect(state.stripLine() == StripLine(kind: .heard, text: "open Teams"))
    }

    @Test func offForgetsYourWords() {
        let state = on()
        state.brainListens(ListenState(on: true, speaking: true))
        state.brainListens(ListenState(on: true, words: "my secret"))
        state.brainListens(ListenState(on: false))
        #expect(state.words == nil && !state.speaking && state.stripLine().kind == .off)
    }

    /// Slim: one line of text is a small fraction of the receipt; a long
    /// answer stops at three lines, and the OK shows whole.
    @Test func itIsSlim() {
        _ = NSApplication.shared
        func height(_ state: AppState) -> CGFloat {
            NSHostingView(rootView: StripView(state: state)).fittingSize.height
        }
        let state = on()
        let one = height(state)
        #expect(one > 30 && one < 56, "one line is \(one) points")
        state.showAnswer(String(repeating: "A long answer goes on and on. ", count: 40))
        let three = height(state)
        #expect(three > one && three < 100, "a long answer is \(three) points")
        #expect(NSHostingView(rootView: ReceiptView(state: state)).fittingSize.height > 2 * one)
    }
}
