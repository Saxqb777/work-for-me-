import Foundation
import Testing
@testable import WorkForMeApp

/// Settings' memory book and routines read what `workforme memory --json` and
/// `workforme routines --json` print (tests/test_memory_cli.py checks the
/// brain side) and build argument lists that never let a value pose as an
/// option. No brain runs here.
struct MemoryRoutinesModelTests {
    @Test func memoryAnswerDecodesTheBrainsOutput() throws {
        let out = """
        note: something printed before the answer
        {"ok": true, "error": null, "enabled": true, "people": [{"id": "p_cd41f98a", "name": "John Smith", "aliases": ["John"], "email": "john@example.com", "handle": "", "phone": "", "org": "Acme", "notes": ""}], "facts": [{"id": "f_2b61192c", "text": "I sign emails Best, Sam", "at": 1797436573.5392692}], "id": "f_2b61192c"}
        """
        let got = try #require(MemoryBookCommand.parse(Data(out.utf8)))
        #expect(got.ok && got.enabled && got.id == "f_2b61192c")
        #expect(got.people.map(\.name) == ["John Smith"] && got.people[0].aliases == ["John"])
        #expect(got.facts.map(\.text) == ["I sign emails Best, Sam"])
        let refused = #"{"ok": false, "error": "Work For Me never remembers passwords", "enabled": true, "people": [], "facts": [], "id": null}"#
        #expect(MemoryBookCommand.parse(Data(refused.utf8))?.error == "Work For Me never remembers passwords")
        #expect(MemoryBookCommand.parse(Data("Traceback".utf8)) == nil)
    }

    @Test func memoryArgumentsKeepValuesOutOfTheOptions() {
        let m = MemoryBookCommand.module
        #expect(MemoryBookCommand.addPersonArguments(name: "-John", fields: .init(aliases: ["J"], email: "j@example.net"))
            == m + ["add-person", "--alias=J", "--email=j@example.net", "--", "-John"])
        // Edit: "" clears a field and [] removes every other name; nil leaves it.
        #expect(MemoryBookCommand.editArguments(key: "p_1", name: "John Smith", fields: .init(aliases: [], org: ""))
            == m + ["edit", "--name=John Smith", "--no-aliases", "--org=", "--", "p_1"])
        #expect(MemoryBookCommand.addFactArguments(text: "-x") == m + ["add-fact", "--", "-x"])
        #expect(MemoryBookCommand.removeArguments(key: "f_1") == m + ["remove", "--", "f_1"])
        #expect(MemoryBookCommand.enableArguments(false) == m + ["disable"])
    }

    @Test func routinesAnswerDecodesTheBrainsOutput() throws {
        let out = #"""
        {"ok": true, "error": null, "routines": [{"name": "weekly report", "template": "send the weekly report to {person}", "target": "Mail", "variables": [{"name": "person", "kind": "person", "example": "Maria"}], "steps": [{"action": "press", "role": "AXButton", "label": "Compose"}, {"action": "type", "role": "AXTextField", "label": "To", "var": "person", "contact": "email"}, {"action": "key", "key": "return"}, {"action": "plan"}], "created": 1797436573.75, "runs": 2, "last_run": 1797436600.0, "usage": "“do weekly report for Maria”", "summary": "press Button 'Compose'; type {person} into TextField 'To'; press return; the rest, by looking at the screen", "example": "send the weekly report to Maria"}], "name": null}
        """#
        let got = try #require(TaughtRoutines.parse(Data(out.utf8)))
        let r = try #require(got.routines.first)
        #expect(r.id == "weekly report" && r.runs == 2 && r.lastRun == 1797436600.0)
        #expect(r.usage == "“do weekly report for Maria”")
        #expect(r.steps.map(\.action) == ["press", "type", "key", "plan"])
        #expect(r.steps[1].variable == "person" && r.steps[1].contact == "email" && r.steps[2].key == "return")
        #expect(r.variables == [TaughtRoutines.Variable(name: "person", kind: "person", example: "Maria")])
    }

    @Test func routineArgumentsKeepValuesOutOfTheOptions() {
        let m = TaughtRoutines.module
        #expect(TaughtRoutines.addArguments(name: "-x", template: "email {person}", people: ["person"])
            == m + ["add", "--template=email {person}", "--person=person", "--", "-x"])
        #expect(TaughtRoutines.renameArguments(name: "a", to: "-b") == m + ["rename", "--", "a", "-b"])
        #expect(TaughtRoutines.removeArguments(name: "-a") == m + ["remove", "--", "-a"])
    }
}
