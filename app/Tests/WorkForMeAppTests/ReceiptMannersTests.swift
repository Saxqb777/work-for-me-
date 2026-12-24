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

    /// People talk near the Mac: the X keeps their words away until something
    /// said is acted on. A click somewhere else does not.
    @Test func theXKeepsMereTalkAway() {
        var m = ReceiptManners()
        func may(_ why: ReceiptManners.Reason) -> Bool { m.opens(for: why) }
        #expect(may(.words))
        m.closed(jobRunning: false)
        #expect(may(.words), "only clicked elsewhere")
        m.closed(jobRunning: false, byX: true)
        #expect(!may(.words))
        #expect(may(.heard) && may(.words))
        m.closed(jobRunning: true, byX: true)
        #expect(!may(.words), "put away for this job")
        #expect(may(.finished) && may(.words))
    }

    /// While the switch is on only the X puts it away.
    @Test func onItStaysUntilTheX() {
        var m = ReceiptManners()
        func may(_ why: ReceiptManners.Reason) -> Bool { m.opens(for: why) }
        m.switched(on: true)
        m.closed(jobRunning: true)
        #expect(m.stays && may(.answer), "only clicked elsewhere")
        m.closed(jobRunning: true, byX: true)
        #expect(!m.stays && !may(.answer))
        #expect(may(.finished) && !m.stays, "it says how the job ended and goes again")
        m.switched(on: false)
        m.switched(on: true)
        #expect(m.stays)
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
        #expect(r.isVisible && !r.isOpen, "a new job shows its first line only")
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

    /// Only a click opens all of it, and a click elsewhere folds it back
    /// while the job runs.
    @Test func theBarOpensOnAClickAndFoldsBack() async {
        let (state, r) = receipt()
        state.tasks = [job("active")]
        await wait { r.isVisible }
        r.pin()  // what a click on the bar does
        #expect(r.isOpen)
        r.stepAside()
        #expect(r.isVisible && !r.isOpen, "the job still runs: the bar stays")
        r.stepAside()
        #expect(r.isVisible && !r.isOpen, "clicking around while it works leaves the bar alone")
        r.pin()
        state.tasks = [job("done")]
        r.hideSoon(after: 0)
        await moment()
        #expect(r.isOpen, "you opened it: it stays")
        r.stepAside()
        #expect(!r.isVisible)
        r.show(for: .heard)
        #expect(r.isVisible && !r.isOpen, "next time only the bar again")
        r.close()
    }

    /// On, the bar is there: you see that it listens, what it hears, and that
    /// it is ready again. It went away between two jobs, which read as off.
    @Test func onItStaysAndYourWordsComeAndGo() async {
        let (state, r) = receipt()
        state.status = .connected
        state.keyIsSaved = { _ in true }
        state.listening = true
        await wait { r.isVisible }
        #expect(r.isVisible && !r.isOpen && [.listening, .starting].contains(state.stripLine().kind))
        state.brainListens(ListenState(on: true, words: "Open Teams and"))
        #expect(state.stripLine() == StripLine(kind: .speaking, text: "Open Teams and"))
        r.stepAside()
        #expect(r.isVisible, "a click elsewhere does not cut you off")
        r.hideSoon(after: 0)
        await moment()
        #expect(r.isVisible, "nor does time")
        state.brainListens(ListenState(on: true, speaking: false))
        #expect(state.words == nil && state.heard == nil)
        r.hideSoon(after: 0)
        await moment()
        #expect(r.isVisible, "it still listens")
        // A job from start to end, and the bar is there for the next one.
        state.tasks = [job("active")]
        await moment()
        state.tasks = [job("done")]
        state.finished = job("done")
        await moment()
        r.hideSoon(after: 0)
        await wait { state.finished == nil }
        #expect(r.isVisible && state.finished == nil)
        r.pin()
        r.stepAside()
        #expect(r.isVisible && !r.isOpen, "a click elsewhere only folds it")
        r.close(done: true)
        #expect(!r.isVisible, "the X does put it away")
        state.brainListens(ListenState(on: true, heard: "Open Teams"))
        await wait { r.isVisible }
        #expect(r.isVisible, "a job brings it back")
        r.hideSoon(after: 0)
        await wait { !r.isVisible }
        #expect(!r.isVisible, "and it goes again, as you left it")
    }

    @Test func offItSaysSoAndGoes() async {
        let (state, r) = receipt()
        state.status = .connected
        state.keyIsSaved = { _ in true }
        state.listening = true
        await wait { r.isVisible }
        state.brainListens(ListenState(on: false))
        await moment()
        #expect(state.stripLine().kind == .off)
        r.hideSoon(after: 0)
        await wait { !r.isVisible }
        #expect(!r.isVisible)
    }

    /// The real mouse goes through the app's own windows while a job uses it.
    @Test func aJobNeverClicksTheBar() async {
        let (state, r) = receipt()
        state.listening = true
        await wait { r.isVisible }
        func bar() -> ReceiptPanel? {
            NSApplication.shared.windows.compactMap { $0 as? ReceiptPanel }.first { $0.isVisible }
        }
        #expect(bar()?.ignoresMouseEvents == false)
        state.letClicksThrough(true)
        state.letClicksThrough(true)
        #expect(bar()?.ignoresMouseEvents == true)
        state.letClicksThrough(false)
        #expect(bar()?.ignoresMouseEvents == false)
        r.close(done: true)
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
