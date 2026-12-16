import Foundation
import Testing
@testable import WorkForMeCore

/// `action NAME key="value" ...` (AppAction.swift), mirror of tests/test_actions.py.
@Suite struct AppActionTests {
    func action(_ line: String) -> AppAction? {
        if case .action(let a)? = CommandParser.parse(line)?.command { return a }
        return nil
    }

    func reason(_ line: String) -> String? {
        if case .rejected(let r)? = CommandParser.parse(line)?.result { return r }
        return nil
    }

    @Test func parsesTheBrainsCanonicalLines() {
        #expect(action("action music.pause") == AppAction(name: "music.pause"))
        let a = action(#"action mail.compose to="ana@example.com,bo@example.org" subject="Q3 \"final\"" body="Hi\nBye""#)
        #expect(a == AppAction(name: "mail.compose", params: [
            "to": "ana@example.com,bo@example.org", "subject": "Q3 \"final\"", "body": "Hi\nBye",
        ]))
        #expect(action("action system.volume level=40")?.params == ["level": "40"])
        #expect(action("action system.dark_mode mode=on")?.params == ["mode": "on"])
        #expect(action(#"action calendar.new_event title="Dentist" start="2027-01-05 09:30" minutes=45"#)?.params["start"]
            == "2027-01-05 09:30")
        let c = Command.action(AppAction(name: "music.pause"))
        #expect(c.verb == "action" && c.isMutating && !c.isGuideSafe && c.point == nil)
        var held = HeldState()
        #expect((try? EventPlanner.plan(c, mapping: nil, held: &held))?.isEmpty == true)
    }

    @Test func proseIsNotACommand() {
        #expect(CommandParser.parse("Action items: buy milk") == nil)
        #expect(CommandParser.parse("action plan for today") == nil)
        #expect(CommandParser.parse("Action foo.bar x=1") == nil)
    }

    @Test func refusesWhatTheBrainRefuses() {
        #expect(reason("action foo.bar")?.contains("unknown action") == true)
        #expect(reason(#"action shortcut.run name="A" extra=1"#)?.contains("no parameter 'extra'") == true)
        #expect(reason("action notes.new")?.contains("needs title") == true)
        #expect(reason(#"action notes.new title="a" title="b""#)?.contains("given twice") == true)
        #expect(reason(#"action notes.new title="open"#)?.contains("unterminated") == true)
        #expect(reason("action system.volume level=150") != nil)
        #expect(reason(#"action url.open url="javascript:alert(1)""#) != nil)
        #expect(reason(#"action url.open url="file:///etc/passwd""#) != nil)
        #expect(reason(#"action url.open url="https://user:pw@example.com""#) != nil)
        #expect(reason(#"action mail.compose to="not an address""#) != nil)
        #expect(reason(#"action calendar.new_event title="x" start="2027-02-30 09:00""#) != nil)
        #expect(reason(#"action finder.reveal path="/etc/hosts""#) != nil)
        #expect(reason(#"action finder.reveal path="~/a/../../etc""#) != nil)
        #expect(reason(#"action finder.open_folder path="~/.ssh""#) != nil)
        #expect(reason(#"action notes.new title="zero\#u{200B}width""#) != nil)
        #expect(reason(#"action zoom.join meeting="12""#) != nil)
    }

    @Test func valuesStayData() throws {
        let home = "/Users/Shared"
        // Every argument reaches osascript as v:value, after fixed script text.
        let plan = try AppActionPlan.make(AppAction(name: "notes.new", params: ["title": "<b>\"x\" & y</b>", "body": "a\nb"]),
                                          home: home, activate: false)
        guard case .script(let lines, let args, let bundle) = plan else { Issue.record("not a script"); return }
        #expect(bundle == AppActionCatalog.notes)
        #expect(args == ["v:<div><h1>&lt;b&gt;&quot;x&quot; &amp; y&lt;/b&gt;</h1></div><div>a</div><div>b</div>", "v:0"])
        #expect(!lines.joined().contains("&lt;b&gt;"))  // the value is not in the script
        #expect(args.allSatisfy { $0.hasPrefix("v:") })

        let mail = try AppActionPlan.make(AppAction(name: "mail.compose", params: ["to": "a@example.com", "subject": "-e do shell script"]),
                                          home: home, activate: true)
        guard case .script(let mailLines, let mailArgs, _) = mail else { Issue.record("not a script"); return }
        #expect(mailArgs == ["v:a@example.com", "v:", "v:", "v:-e do shell script", "v:", "v:1"])
        #expect(!mailLines.contains { $0.contains("send") && !$0.contains("Never") })  // never sends
        #expect(!mailLines.joined().contains("do shell script"))
    }

    @Test func plansLinksAndPaths() throws {
        let home = "/Users/Shared"
        #expect(try AppActionPlan.make(AppAction(name: "finder.reveal", params: ["path": "~/Downloads/a.pdf"]), home: home, activate: true)
            == .reveal(path: "/Users/Shared/Downloads/a.pdf"))
        #expect(try AppActionPlan.make(AppAction(name: "finder.open_folder", params: ["path": "~"]), home: home, activate: true)
            == .openFolder(path: "/Users/Shared"))
        let teams = try AppActionPlan.make(AppAction(name: "teams.chat", params: ["to": "a@example.com", "message": "hi & bye"]),
                                           home: home, activate: true)
        #expect(teams == .url(URL(string: "https://teams.microsoft.com/l/chat/0/0?users=a%40example.com&message=hi%20%26%20bye")!, bundleID: nil))
        let zoom = try AppActionPlan.make(AppAction(name: "zoom.join", params: ["meeting": "123456789"]), home: home, activate: true)
        #expect(zoom == .url(URL(string: "zoommtg://zoom.us/join?action=join&confno=123456789")!, bundleID: AppActionCatalog.zoom))
        let web = try AppActionPlan.make(AppAction(name: "url.open", params: ["url": "https://example.com", "browser": "chrome"]),
                                         home: home, activate: true)
        #expect(web == .url(URL(string: "https://example.com")!, bundleID: "com.google.Chrome"))
        #expect(try AppActionPlan.make(AppAction(name: "shortcut.run", params: ["name": "Morning"]), home: home, activate: true)
            == .shortcut(name: "Morning"))
        #expect(throws: AppActionError.self) {
            try AppActionPlan.make(AppAction(name: "shortcut.run", params: ["name": "-h"]), home: home, activate: true)
        }
    }

    @Test func theCatalogMatchesTheSpec() throws {
        var dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        var spec: [String: Any]?
        for _ in 0..<6 {
            let candidate = dir.appendingPathComponent("protocol/workforme-protocol.v1.json")
            if FileManager.default.fileExists(atPath: candidate.path) {
                spec = try JSONSerialization.jsonObject(with: Data(contentsOf: candidate)) as? [String: Any]
                break
            }
            dir = dir.deletingLastPathComponent()
        }
        let gate = (spec?["x-actions"] as? [String: Any])?["gate"] as? [String: String] ?? [:]
        #expect(Set(gate.keys) == Set(AppActionCatalog.specs.map(\.name)))
        #expect((spec?["x-capabilities"] as? [String])?.contains("actions") == true)
    }
}
