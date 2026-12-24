import AppKit
import Foundation
import Testing
@testable import WorkForMeApp
@testable import WorkForMeClient
@testable import WorkForMeCore

/// The receipt can always be closed, and knows when it may come back.
@MainActor
@Suite(.serialized) struct ReceiptMannersTests {
    @Test func closedDuringAJobItStaysAwayUntilItIsNeeded() {
        var m = ReceiptManners()
        func may(_ why: ReceiptManners.Reason) -> Bool { m.opens(for: why) }
        #expect(may(.newJob) && may(.heard) && may(.answer))
        m.closed(jobRunning: true)
        #expect(!may(.heard) && !may(.answer))
        #expect(may(.needsOK))
        #expect(!may(.heard), "after the OK it is away again")
        #expect(may(.finished) && may(.heard))
        m.closed(jobRunning: true)
        #expect(may(.asked) && may(.answer), "the user opened it")
        m.closed(jobRunning: false)
        #expect(may(.heard) && may(.answer), "no job: the next word opens it")
    }

    @Test func whatWentWrongStaysLongEnoughToRead() {
        #expect(ReceiptManners.readingTime("Too long") == 8)
        #expect(ReceiptManners.readingTime(String(repeating: "word ", count: 34)) > 12)
        #expect(ReceiptManners.readingTime(String(repeating: "word ", count: 500)) == 20)
    }

    // MARK: The real panel

    func receipt() -> (AppState, ReceiptController) {
        let state = onboardingState()
        state.tasks = []
        return (state, ReceiptController(state: state))
    }

    func job(_ s: String) -> TaskRecord { TaskRecord(id: "1", title: "Open Teams", state: s, started: Date(), mode: "background") }

    func wait(for done: () -> Bool) async {
        let end = Date().addingTimeInterval(5)
        while !done(), Date() < end { try? await Task.sleep(nanoseconds: 20_000_000) }
    }

    /// Long enough for a change that must not come.
    func moment() async { try? await Task.sleep(nanoseconds: 250_000_000) }

    @Test func theXPutsARunningJobAwayAndTheEndBringsItBack() async {
        let (state, r) = receipt()
        state.tasks = [job("active")]
        await wait { r.isVisible }
        #expect(r.isVisible, "a new job shows itself")
        r.close(done: true)
        #expect(!r.isVisible && state.current != nil, "the job goes on")
        r.show(for: .heard)
        await moment()
        #expect(!r.isVisible)
        // It needs an OK: it must come back, and goes again once answered.
        state.overlay.model.requestConfirm(id: "c", summary: "Send it", countdown: 30)
        await wait { r.isVisible }
        #expect(r.isVisible)
        state.overlay.model.answerConfirm(true)
        await wait { !r.isVisible }
        #expect(!r.isVisible)
        state.tasks = [job("done")]
        await wait { r.isVisible }
        #expect(r.isVisible, "finished: it says so")
        r.close()
    }

    @Test func theXClosesAnAnswerForGood() async {
        let (state, r) = receipt()
        state.showAnswer("It is 12 degrees.")
        await wait { r.isVisible }
        #expect(r.isVisible)
        r.hideSoon(after: 0)
        await moment()
        #expect(r.isVisible, "an answer waits for you")
        r.close(done: true)
        #expect(!r.isVisible && state.answer == nil)
    }

    /// Clicking elsewhere puts an answer away but does not throw it away.
    @Test func anAnswerPutAwayByAClickIsStillThere() async {
        let (state, r) = receipt()
        state.showAnswer("It is 12 degrees.")
        await wait { r.isVisible }
        r.close()
        #expect(!r.isVisible && state.answer == "It is 12 degrees.")
        r.show(for: .heard)
        r.hideSoon(after: 0)
        await wait { !r.isVisible }
        #expect(!r.isVisible, "read once: it no longer keeps the receipt open")
        #expect(state.answer != nil)
    }

    @Test func whatWentWrongIsGoneOnceItIsClosed() async {
        let (state, r) = receipt()
        state.showProblem("Claude refused the key. Check it in Settings > Models.")
        state.overlay.model.showError("Claude refused the key")
        await wait { r.isVisible }
        #expect(r.isVisible)
        r.close()
        #expect(!r.isVisible && state.answer == nil && state.overlay.model.state != .error)
    }

    @Test func aNewJobClearsWhatWentWrongBeforeItButKeepsAnAnswer() {
        let (state, r) = receipt()
        _ = r
        state.showProblem("This took too long, so I stopped.")
        state.taskUpdated(TaskUpdated(taskID: "7", state: "active", title: "Open Teams"))
        #expect(state.answer == nil)
        state.taskUpdated(TaskUpdated(taskID: "7", state: "done", title: "Open Teams"))
        state.showAnswer("Done, it is in your Downloads.")
        state.taskUpdated(TaskUpdated(taskID: "8", state: "active", title: "Open Claude"))
        #expect(state.answer == "Done, it is in your Downloads.")
    }
}
