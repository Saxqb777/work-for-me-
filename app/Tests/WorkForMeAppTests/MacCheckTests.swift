import AppKit
import Foundation
import SwiftUI
import Testing
@testable import WorkForMeApp
@testable import WorkForMeClient
@testable import WorkForMeCore

@MainActor
final class Shown { var open = false }

@MainActor
final class FakeCheckWork: MacCheckWork {
    var answers: [MacCheck.Item: MacCheck.Outcome] = [:]
    var ran: [MacCheck.Item] = []
    var begun = 0, tidied = 0
    var during: (MacCheck.Item) async -> Void = { _ in }
    var steps: [Step] = []
    var cost: Double?
    func begin() async { begun += 1 }
    func run(_ item: MacCheck.Item) async -> MacCheck.Outcome {
        ran.append(item)
        await during(item)
        return answers[item] ?? .ok(1)
    }
    func tidy() async { tidied += 1 }
}

/// "Check my Mac": what runs, what is left out, and that everything is put back.
@MainActor
@Suite(.serialized) struct MacCheckTests {
    func check(_ work: FakeCheckWork) -> MacCheck { MacCheck(work: work, facts: ["a Mac"]) }

    @Test func allOfItInOrder() async {
        let work = FakeCheckWork(), c = check(work)
        var ended = 0
        c.ended = { ended += 1 }
        await c.go()
        #expect(work.ran == MacCheck.Item.allCases && work.begun == 1 && work.tidied == 1 && ended == 1)
        #expect(c.rows.allSatisfy { $0.outcome == .ok(1) && !$0.running })
        #expect(!c.running && c.finished != nil && c.verdict == "All 7 worked.")
    }

    @Test func whatCannotWorkIsLeftOutWithTheReason() async {
        let work = FakeCheckWork(), c = check(work)
        work.answers[.permissions] = .failed("Missing: Microphone.")
        await c.go()
        #expect(work.ran == [.permissions, .picture, .brain])
        #expect(c.rows.last?.outcome == .skipped("Needs the permissions first."))
        #expect(c.verdict == "1 did not work, 4 left out.")
        work.answers = [.looks: .failed("Claude refused the key.")]
        work.ran = []
        await c.go()
        #expect(work.ran.last == .looks)
        #expect(c.rows.last?.outcome == .skipped("Claude has to answer first."))
        // Not hearing does not stop the rest.
        work.answers = [.hears: .failed("It heard nothing.")]
        await c.go()
        #expect(c.verdict == "1 did not work.")
    }

    @Test func stoppedInTheMiddleItStillPutsEverythingBack() async {
        let work = FakeCheckWork(), c = check(work)
        work.during = { item in
            guard item == .opens else { return }
            c.stop()
            while !Task.isCancelled { await Task.yield() }
        }
        c.start()
        while c.running { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(work.ran.last == .opens && work.tidied == 1)
        #expect(c.finished == nil && c.verdict == nil && c.rows.allSatisfy { !$0.running })
        #expect(c.rows.last?.outcome == nil)
    }

    @Test func whereOneClaudeStepSpendsItsTime() {
        func step(_ think: Double?, act: Double = 50) -> Step {
            var s = Step(id: UUID().uuidString, line: "", text: "", status: .done)
            (s.see, s.send, s.think, s.act, s.app, s.check) = (100, 100, think, act, 50, 300)
            return s
        }
        #expect(MacCheck.perStep([]) == nil && MacCheck.perStep([step(nil), step(0)]) == nil)
        #expect(MacCheck.perStep([step(1000), step(3000), step(0, act: 9000)])
            == "One Claude step: 2.6 s. Thinking 2.0 s, checking 0.3 s, looking 0.2 s, pressing 0.1 s.")
    }

    @Test func theNumberInCalculator() {
        #expect(RealMacCheck.shows("\u{200E}144", "144") && RealMacCheck.shows("144", "144"))
        #expect(!RealMacCheck.shows("12", "144") && !RealMacCheck.shows(nil, "144") && !RealMacCheck.shows("M144", "144"))
        #expect(!RealMacCheck.shows("12\u{00D7}12=1440", "144"))
    }

    @Test func theSampleMicrophoneSaysItOnceAndKnowsWhenItEnded() throws {
        let mic = SampleMic([Int16](repeating: 900, count: 1000))
        var chunks: [Data] = []
        mic.onChunk = { chunks.append($0) }
        mic.tick()
        #expect(chunks == [SampleMic.quiet] && mic.saidAt == nil)
        mic.talk()
        mic.tick()
        #expect(chunks[1] != SampleMic.quiet && mic.saidAt == nil)
        mic.tick()
        #expect(mic.saidAt != nil)
        mic.tick()
        #expect(chunks.count == 4 && chunks[3] == SampleMic.quiet)
    }

    @Test func silenceIsCutOff() {
        #expect(SpokenSample.trimmed([0, 5, -900, 3, 800, -10, 0]) == [-900, 3, 800])
        #expect(SpokenSample.trimmed([0, 5, 3]).isEmpty)
    }

    /// The spoken job through the real switch, with a brain that only answers.
    /// The real microphone is never opened, and it is back afterwards.
    @Test func theSpokenJobUsesTheRealSwitch() async {
        let (state, real) = SwitchTests().app()
        state.mode = .background
        let work = RealMacCheck(state: state)
        let calculator = Shown()
        work.calculatorIsOpen = { calculator.open }
        work.sample = { _ in [Int16](repeating: 900, count: 2000) }
        await work.begin()
        #expect(state.checking)
        let brain = Task { @MainActor in
            while !state.listening { try? await Task.sleep(nanoseconds: 5_000_000) }
            state.brainListens(ListenState(on: true))
            while (state.mic as? SampleMic)?.saidAt == nil { try? await Task.sleep(nanoseconds: 5_000_000) }
            state.brainListens(ListenState(on: true, heard: "Open Calculator."))
            try? await Task.sleep(nanoseconds: 60_000_000)
            calculator.open = true
        }
        let heard = await work.run(.hears)
        #expect(heard.kind == .ok && (heard.seconds ?? 9) < 5, "\(heard)")
        let opened = await work.run(.opens)
        #expect(opened.kind == .ok && opened.note == "After the last word.", "\(opened)")
        await brain.value
        await work.tidy()
        #expect(state.mic === real && real.starts == 0 && !state.listening && !state.checking)
    }

    @Test func aModeThatNeverActsIsLeftOut() async {
        let (state, _) = SwitchTests().app()
        state.mode = .guide
        let work = RealMacCheck(state: state)
        work.calculatorIsOpen = { true }
        let out = await work.run(.opens)
        #expect(out.kind == .skipped && out.note?.contains(InputMode.guide.title) == true)
    }

    @Test func theWindowFitsAndNamesNothingPrivate() {
        _ = NSApplication.shared
        let facts = MacFacts.lines(model: "Claude auto")
        #expect(facts.count == 2 && facts[0].contains("GB") && facts[1].contains("macOS"))
        #expect(!facts.joined().contains(NSUserName()) || NSUserName().count < 3)
        let c = MacCheck(work: FakeCheckWork(), facts: facts)
        let size = NSHostingView(rootView: MacCheckView(check: c)).fittingSize
        #expect(size.width == MacCheckView.width && size.height > 300 && size.height < 700, "\(size)")
        #expect(MacCheckView.spoken(.init(item: .opens, outcome: .ok(1.1))) == "Opens Calculator: worked, 1.1 seconds")
    }
}
