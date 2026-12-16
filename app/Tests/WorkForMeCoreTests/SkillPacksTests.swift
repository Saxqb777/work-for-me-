import Foundation
import Testing
@testable import WorkForMeCore

/// Settings' skill packs: the brain's `skills --json` answer is read back, and
/// a change runs that command with the pack id after "--".
@Suite struct SkillPacksTests {
    @Test func runsTheBrainsSkillsCommand() {
        #expect(SkillPacks.listArguments == ["-m", "workforme.cli", "skills", "--json", "list"])
        #expect(SkillPacks.setArguments(id: "gmail", enabled: false)
            == ["-m", "workforme.cli", "skills", "--json", "disable", "--", "gmail"])
        #expect(SkillPacks.setArguments(id: "google-sheets", enabled: true).suffix(3) == ["enable", "--", "google-sheets"])
        // An id that looks like an option is still the id.
        #expect(SkillPacks.setArguments(id: "-h", enabled: false).suffix(2) == ["--", "-h"])
    }

    @Test func readsTheBrainsAnswer() throws {
        let out = Data("""
        warning: ignoring something
        {"ok": true, "error": null, "packs": [{"id": "slack", "name": "Slack", "apps": ["Slack"], "web": false, "enabled": false}, {"id": "gmail", "name": "Gmail", "apps": [], "web": true, "enabled": true}, {"id": "vscode", "name": "VS Code", "apps": ["Code", "Visual Studio Code"], "web": false, "enabled": true}], "enabled": true}
        """.utf8)
        let got = try #require(SkillPacks.parse(out))
        #expect(got.ok && got.error == nil && got.enabled)
        #expect(got.sorted.map(\.id) == ["gmail", "slack", "vscode"])
        let slack = try #require(got.packs.first { $0.id == "slack" })
        #expect(!slack.enabled && slack.whereUsed == "Slack")
        #expect(got.packs.first { $0.id == "gmail" }?.whereUsed == "In a browser, when the task names Gmail")
        #expect(got.packs.first { $0.id == "vscode" }?.whereUsed == "Code, Visual Studio Code")
    }

    @Test func readsARefusalAndABrokenConfig() throws {
        let refused = try #require(SkillPacks.parse(Data(#"{"ok": false, "error": "no skill pack 'nope'", "packs": [{"id": "slack", "name": "Slack", "apps": ["Slack"], "web": false, "enabled": true}], "enabled": true}"#.utf8)))
        #expect(!refused.ok && refused.error == "no skill pack 'nope'" && refused.packs.count == 1)
        let broken = try #require(SkillPacks.parse(Data(#"{"ok": false, "error": "The brain's config file has an error", "packs": [], "enabled": true}"#.utf8)))
        #expect(!broken.ok && broken.packs.isEmpty)
        let off = try #require(SkillPacks.parse(Data(#"{"ok": true, "error": null, "packs": [], "enabled": false}"#.utf8)))
        #expect(!off.enabled)
    }

    @Test func nothingReadableIsNil() {
        #expect(SkillPacks.parse(Data()) == nil)
        #expect(SkillPacks.parse(Data("Traceback (most recent call last):\n".utf8)) == nil)
        #expect(SkillPacks.parse(Data(#"{"ok": true}"#.utf8)) == nil)
    }
}
