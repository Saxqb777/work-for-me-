import Foundation
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore

/// The switch on the session's side: what goes to the brain, and what a stop ends.
@MainActor
@Suite struct SwitchSessionTests {
    func session(overlay: OverlayController? = nil) -> ClientSession {
        var cfg = SessionConfig()
        cfg.captureEnabled = false
        return ClientSession(config: cfg, overlay: overlay)
    }

    func label(_ text: String) -> Envelope {
        Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": .string(text)])
    }

    let line = Envelope(type: EventType.commands, ts: 1,
                        data: ["cmds": [["cmd_id": "late", "line": "wait 1", "mode": "background"]]])

    /// Its own voice must not come back through the open microphone as a job.
    @Test func aSpokenReplyIsNotHeard() {
        let s = session()
        let voice = FakeSpeech()
        s.speaker = voice
        let chunk = Data(repeating: 7, count: 1920)
        voice.isSpeaking = true
        #expect(s.heard(chunk) == chunk, "Live does its own")
        s.setListening(true)
        #expect(s.heard(chunk) == Data(count: 1920))
        voice.isSpeaking = false
        #expect(s.heard(chunk) == Data(count: 1920), "the room still carries it")
    }

    @Test func nothingIsMutedWhileItIsQuiet() {
        let s = session()
        s.speaker = FakeSpeech()
        s.setListening(true)
        let chunk = Data(repeating: 7, count: 1920)
        #expect(s.heard(chunk) == chunk)
    }

    @Test func stoppingAJobKeepsListening() {
        let s = session()
        s.setListening(true)
        s.handle(label("Working"))
        let sent = s.connection.sentEvents
        s.stopJob()
        #expect(s.listening && s.connection.sentEvents == sent + 1)
        s.handle(line)  // was already on its way
        #expect(s.queue.isEmpty && !s.busy)
        s.handle(label("Paused"))
        s.handle(label("Listening"))
        #expect(s.listening)
    }

    @Test func offStopsTheJobAndEscTwiceIsOffToo() {
        let s = session()
        var stopped = 0
        s.events.stoppedEverything = { stopped += 1 }
        s.setListening(true)
        s.handle(label("Working"))
        s.setListening(false)
        s.handle(line)
        #expect(!s.listening && s.queue.isEmpty && !s.busy && stopped == 0)
        s.setListening(true)
        s.userInput(.killAll)
        #expect(!s.listening && stopped == 1)
    }

    @Test func theBrainSaysWhatItHears() {
        let s = session()
        var states: [ListenState] = []
        s.events.listening = { states.append($0) }
        s.setListening(true)
        s.handle(Envelope(type: EventType.listenState, ts: 0, data: ["on": true, "heard": "open teams"]))
        s.handle(Envelope(type: EventType.listenState, ts: 0, data: ["on": false]))
        #expect(states == [ListenState(on: true, heard: "open teams"), ListenState(on: false)])
        #expect(!s.listening)
    }

    /// "Yes" said out loud: the card goes, and no second answer (which would
    /// be a no) goes to the brain.
    @Test func aQuestionAnsweredByVoiceDropsItsCard() {
        let overlay = OverlayController()
        let s = session(overlay: overlay)
        var answers: [Bool] = []
        overlay.model.onConfirm = { _, ok in answers.append(ok) }
        s.handle(label("Waiting for you"))
        s.handle(Envelope(type: EventType.confirmRequest, ts: 0,
                          data: ["confirm_id": "k1", "cmd_id": "c1", "summary": "Pay 12 EUR", "countdown_s": 30]))
        s.handle(label("Waiting for you"))
        #expect(overlay.model.confirm != nil && answers.isEmpty)
        s.handle(label("Working"))
        #expect(overlay.model.confirm == nil && answers.isEmpty)
    }
}

/// What the brain is told about one point: what a click there would press.
@Suite struct ElementAtTests {
    let m = Mapping(shotW: 1000, shotH: 500, display: DisplayGeometry(id: 1, x: 100, y: 50, widthPt: 500, heightPt: 250, scale: 2))

    func info(_ n: TreeNode) -> AXElementInfo? {
        AXSearch.describe(ElementContext.pressed(n, controls: AXSearch.controls), frame: { $0.frame }, mapping: m,
                          attribute: { $0.attributes[$1] }, identifier: { _ in "" })
    }

    @Test func theWordsInsideAButtonAreTheButton() throws {
        let window = TreeNode("AXWindow", title: "Cart")
        let button = window.add(TreeNode("AXButton", frame: CGRect(x: 200, y: 100, width: 50, height: 25)))
        let text = button.add(TreeNode("AXGroup")).add(TreeNode("AXStaticText", value: "Pay now"))
        let found = try #require(info(text))
        #expect(found.role == "AXButton" && found.title == "Pay now")
        #expect(found.x == 200 && found.y == 100 && found.w == 100 && found.h == 50)
    }

    @Test func aDialogSaysWhatItsButtonDoes() throws {
        let sheet = TreeNode("AXWindow", title: "Finder").add(TreeNode("AXSheet"))
        sheet.add(TreeNode("AXStaticText", value: "Delete “Report 12”? This cannot be undone."))
        let found = try #require(info(sheet.add(TreeNode("AXButton", title: "OK"))))
        #expect(found.title == "OK" && found.layer == "sheet")
        #expect(found.dialog == "Delete “Report 12”? This cannot be undone.")
    }

    @Test func aPasswordFieldAnswersWithItsRoleOnly() throws {
        let field = TreeNode("AXTextField", subrole: "AXSecureTextField", title: "Password", value: "hunter2")
        let found = try #require(info(field))
        #expect(found.role == "AXSecureTextField" && found.title == nil && found.value == nil)
    }

    @Test func plainTextIsNotAControl() throws {
        let text = TreeNode("AXWindow", title: "Notes").add(TreeNode("AXGroup")).add(TreeNode("AXStaticText", value: "Buy milk"))
        #expect(try #require(info(text)).role == "AXStaticText")
    }
}

final class TreeNode: ContextNode {
    let role: String, subrole: String, title: String, label = "", value: String?
    let frame: CGRect?
    var attributes: [String: String] = [:]
    var children: [TreeNode] = []
    var parent: TreeNode?  // kept alive by the tests' chained adds

    init(_ role: String, subrole: String = "", title: String = "", value: String? = nil, frame: CGRect? = nil) {
        (self.role, self.subrole, self.title, self.value, self.frame) = (role, subrole, title, value, frame)
    }

    @discardableResult func add(_ child: TreeNode) -> TreeNode {
        child.parent = self
        children.append(child)
        return child
    }
}
