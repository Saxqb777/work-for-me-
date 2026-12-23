import Foundation
import Testing
@testable import WorkForMeCore

/// What the client tells the brain's safety gate about an element besides
/// its name (tests/test_gate_bypasses.py replays the brain side).
@Suite struct ElementContextTests {
    @Test func sheetsDialogsAndAlertsAreDialogsButTitledGroupsAreNot() {
        #expect(ElementContext.isDialog(role: "AXSheet", subrole: "", title: ""))
        #expect(ElementContext.isDialog(role: "AXWindow", subrole: "AXDialog", title: ""))
        #expect(ElementContext.isDialog(role: "AXWindow", subrole: "AXSystemDialog", title: ""))
        #expect(!ElementContext.isDialog(role: "AXGroup", subrole: "", title: "Delete account"))
        #expect(!ElementContext.isDialog(role: "AXGroup", subrole: "", title: ""))
        #expect(ElementContext.isDialog(role: "AXGroup", subrole: "AXApplicationDialog", title: ""))
        #expect(ElementContext.isDialog(role: "AXGroup", subrole: "AXApplicationAlertDialog", title: ""))
        #expect(!ElementContext.isDialog(role: "AXWindow", subrole: "AXStandardWindow", title: "Delete files"))
    }

    @Test func dialogTextIsTitleThenTextsOnOneCappedLine() {
        let t = ElementContext.dialogText(title: "", texts: ["Delete “Report 12”?", "This  cannot\nbe undone.", "Delete “Report 12”?"])
        #expect(t == "Delete “Report 12”? This cannot be undone.")
        #expect(ElementContext.dialogText(title: "Warning", texts: [String(repeating: "x", count: 500)]).count == ElementContext.dialogLimit)
    }

    @Test func nameFallsBackToHelp() {
        #expect(ElementContext.name(title: "", label: "", placeholder: "", help: "Move to Trash") == "Move to Trash")
        #expect(ElementContext.name(title: "Send", label: "x", placeholder: "", help: "y") == "Send")
        #expect(ElementContext.name(title: " ", label: "", placeholder: "", help: "") == "")
    }

    @Test func unnamedElementsInheritTheNearestNamedAncestorButNotAWindowTitle() {
        #expect(ElementContext.ancestor(role: "AXGroup", ownName: "Message actions", inherited: "Toolbar") == "Message actions")
        #expect(ElementContext.ancestor(role: "AXGroup", ownName: "", inherited: "Toolbar") == "Toolbar")
        #expect(ElementContext.ancestor(role: "AXWindow", ownName: "Blog post draft", inherited: "") == "")
        #expect(ElementContext.listsUnnamed(pressable: true, help: "Delete", ancestor: ""))
        #expect(ElementContext.listsUnnamed(pressable: true, help: "", ancestor: "Message actions"))
        #expect(!ElementContext.listsUnnamed(pressable: true, help: "", ancestor: ""))
        #expect(!ElementContext.listsUnnamed(pressable: false, help: "Delete", ancestor: "x"))
    }

    @Test func clientStateCarriesTheFocusAndItsDialog() throws {
        let s = ClientState(held: [], frontmostApp: nil, pointerX: 1, pointerY: 2, axFocus: (role: "AXButton", title: "OK"),
                            focusContext: "Delete “Report 12”? This cannot be undone.")
        let json = try JSONSerialization.jsonObject(with: JSONEncoder().encode(s)) as? [String: Any]
        let focus = json?["ax_focus"] as? [String: String]
        #expect(focus == ["role": "AXButton", "title": "OK", "context": "Delete “Report 12”? This cannot be undone."])
        let bare = ClientState(held: [], frontmostApp: nil, pointerX: 1, pointerY: 2, axFocus: (role: "AXButton", title: "OK"), focusContext: " ")
        #expect(bare.ax_focus?.context == nil)
    }
}

/// Read from one element upwards, for a click on a bare point.
@Suite struct PressedElementTests {
    @Test func aClickInsideAControlIsAClickOnTheControl() {
        let window = FakeNode("AXWindow", title: "Mail")
        let link = window.add(FakeNode("AXGroup")).add(FakeNode("AXLink"))
        let picture = link.add(FakeNode("AXGroup")).add(FakeNode("AXImage"))
        #expect(ElementContext.pressed(picture, controls: ["AXLink"]) === link)
        // Five levels down is no longer the control: a page inside a link says nothing.
        var deep = picture
        for _ in 0..<3 { deep = deep.add(FakeNode("AXGroup")) }
        #expect(ElementContext.pressed(deep, controls: ["AXLink"]) === deep)
        #expect(ElementContext.pressed(window, controls: ["AXWindow"]) === window)
    }

    @Test func theNameComesFromTheTextInside() {
        let button = FakeNode("AXButton")
        button.add(FakeNode("AXGroup")).add(FakeNode("AXStaticText", value: "Place"))
        button.add(FakeNode("AXStaticText", value: "order"))
        button.add(FakeNode("AXTextField", subrole: "AXSecureTextField", value: "hunter2"))
        #expect(ElementContext.innerText(button) == "Place order")
    }

    @Test func whatIsAroundItIsReadUpToItsWindow() {
        let app = FakeNode("AXApplication", title: "Finder")
        let window = app.add(FakeNode("AXWindow", title: "Delete everything"))
        let toolbar = window.add(FakeNode("AXGroup", label: "Message actions"))
        let icon = toolbar.add(FakeNode("AXButton"))
        let plain = ElementContext.around(icon)
        #expect(plain.ancestor == "Message actions" && plain.dialog.isEmpty && plain.layer == nil)

        let alert = app.add(FakeNode("AXWindow", subrole: "AXDialog"))
        alert.add(FakeNode("AXStaticText", value: "Erase disk?"))
        let ok = alert.add(FakeNode("AXGroup")).add(FakeNode("AXButton", title: "OK"))
        let asked = ElementContext.around(ok)
        #expect(asked.dialog == "Erase disk?" && asked.layer == "dialog")
    }
}
