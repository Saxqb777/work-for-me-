import Foundation
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore
@testable import WorkForMeApp

@Test func theCostLandsOnTheJobOfItsOwnSession() {
    var tasks: [TaskRecord] = []
    for session in ["s_a", "s_b"] {
        TaskBook.update(TaskUpdated(taskID: "1", state: "active", title: session), session: session, mode: "background", in: &tasks)
    }
    TaskBook.spend(SpendUpdated(taskID: 1, model: "Claude Haiku", job: 0.002, today: 0.002, cap: 5), session: "s_b", in: &tasks)
    TaskBook.spend(SpendUpdated(taskID: 1, model: "Claude Sonnet", job: 0.03, today: 0.032, cap: 5), session: "s_b", in: &tasks)
    #expect(tasks[0].model == "Claude Sonnet" && tasks[0].cost == 0.03)  // moved up: the model working now
    #expect(tasks[1].model == nil && tasks[1].cost == nil)

    // Not a job (the session just opened), a job we never saw, a price nobody knows.
    TaskBook.spend(SpendUpdated(today: 0.032, cap: 5), session: "s_b", in: &tasks)
    TaskBook.spend(SpendUpdated(taskID: 9, model: "Claude Opus", job: 1, today: 1, cap: 5), session: "s_b", in: &tasks)
    TaskBook.spend(SpendUpdated(taskID: 1, model: "Claude Opus", today: 1, cap: 5), session: "s_b", in: &tasks)
    #expect(tasks[0].model == "Claude Opus" && tasks[0].cost == 0.03 && tasks.count == 2)
}

@Test func theCostIsKeptInTheHistoryFile() throws {
    var t = TaskRecord(id: "1", title: "x", state: "done", started: Date(timeIntervalSince1970: 0), mode: "background")
    (t.model, t.cost) = ("Claude Sonnet", 0.03)
    #expect(try JSONDecoder().decode(TaskRecord.self, from: JSONEncoder().encode(t)) == t)
}

@Test func upAndDownMoveThroughTheJobsAndStopAtTheEnds() {
    let tasks = ["a", "b", "c"].map { TaskRecord(id: $0, title: $0, state: "done", started: Date(timeIntervalSince1970: 0), mode: "background") }
    #expect(HistoryView.next(in: tasks, after: "a", down: true) == "b")
    #expect(HistoryView.next(in: tasks, after: "b", down: false) == "a")
    #expect(HistoryView.next(in: tasks, after: "a", down: false) == nil && HistoryView.next(in: tasks, after: "c", down: true) == nil)
    #expect(HistoryView.next(in: tasks, after: nil, down: true) == "a" && HistoryView.next(in: [], after: nil, down: true) == nil)
}

@MainActor
struct DailyCapTests {
    func app() -> (AppState, () -> Int) {
        let state = onboardingState()
        state.autoStartBrain = true
        state.brainURL = "ws://127.0.0.1:8765/v1/session"
        var connects = 0
        state.ensureBrain = { _, _ in connects += 1 }  // the brain never answers: only the tries count
        return (state, { connects })
    }

    @Test func fiveDollarsADayUntilChanged() {
        let (state, _) = app()
        #expect(state.dailyCap == 5 && state.countdown == 60)
        state.dailyCap = 0
        #expect(state.defaults.object(forKey: "dailyCap") as? Double == 0)
        #expect(AppState.cap(0) == 0 && AppState.cap(20) == 20)
        #expect(AppState.cap(nil) == 5 && AppState.cap(-1) == 5 && AppState.cap(.nan) == 5)
        #expect(AppState.wait(3) == 5 && AppState.wait(600) == 60)
    }

    @Test func aNewCapReconnectsOnlyWhenNoJobIsRunning() {
        let (state, connects) = app()
        state.tasks = []
        state.dailyCap = 10
        #expect(connects() == 0)  // nothing is open: the next session reads it

        state.session = ClientSession(config: SessionConfig())
        state.status = .connected
        // Set directly: a task update would write the history file.
        state.tasks = [TaskRecord(id: "1", title: "a long job", state: "active", started: Date(), mode: "background")]
        state.dailyCap = 20
        #expect(connects() == 0 && state.session != nil)  // the job goes on

        state.tasks = []
        state.dailyCap = 50
        #expect(connects() == 1)
    }

    @Test func theTotalComesFromTheBrainAndCountsForTodayOnly() {
        let (state, _) = app()
        #expect(state.todaysSpend == nil)
        let s = ClientSession(config: SessionConfig())
        state.session = s
        state.wire(s)
        s.events.spend(SpendUpdated(today: 0.42, cap: 5))
        #expect(state.todaysSpend == 0.42)
    }
}

@MainActor
struct HearingTests {
    /// An open microphone is made into words on this Mac or not at all: no
    /// saved key sends it to a company.
    @Test func noKeyReplacesTheSpeechModel() {
        let state = onboardingState()
        state.provider = "Anthropic"
        state.autoStartBrain = true
        state.keyIsSaved = { $0 == "ANTHROPIC_API_KEY" }
        #expect(state.cannotHear && !state.disclosureText.contains("your voice"))
        state.keyIsSaved = { _ in true }
        #expect(state.cannotHear && !state.disclosureText.contains("your voice"))

        state.brainReportsVoiceLocal = true  // a model on this Mac does it
        #expect(!state.cannotHear)
        state.brainReportsVoiceLocal = nil
        state.autoStartBrain = false  // someone else's brain has its own keys
        #expect(!state.cannotHear)
    }
}
