import Foundation

/// What the brain's safety gate reads around an element besides its own
/// name: the dialog it sits in and, for an element with no name, its nearest
/// named ancestor. Pure rules, so they are testable without the
/// Accessibility API.
public enum ElementContext {
    public static let dialogLimit = 200
    public static let nameLimit = 120

    /// A container whose title and text make the context of the buttons in
    /// it: a sheet, a dialog or alert window, or a web page's dialog (a group
    /// with subrole AXApplicationDialog or AXApplicationAlertDialog, from
    /// role="dialog" and role="alertdialog"). An OK button under "Delete
    /// “Report 12”? This cannot be undone." is a delete. Titled groups are
    /// not: a settings pane titled "Notifications for sent mail" would make
    /// every switch in it ask.
    public static func isDialog(role: String, subrole: String, title: String) -> Bool {
        role == "AXSheet" || role == "AXDialog" || subrole == "AXDialog" || subrole == "AXSystemDialog"
            || subrole == "AXApplicationDialog" || subrole == "AXApplicationAlertDialog"
    }

    /// Containers that open on top of an app for a moment: an open menu, a
    /// popover, a sheet, a dialog or alert window. What sits in one is what
    /// the user is looking at, and controls behind it are often covered, so
    /// the element table lists it first (`layer`).
    public static func layer(role: String, subrole: String) -> String? {
        switch role {
        case "AXMenu": return "menu"
        case "AXPopover": return "popover"
        case "AXSheet": return "sheet"
        case "AXDialog": return "dialog"
        default:
            return subrole == "AXDialog" || subrole == "AXSystemDialog" || subrole == "AXApplicationDialog"
                || subrole == "AXApplicationAlertDialog" ? "dialog" : nil
        }
    }

    /// The dialog's title, then its texts, on one line and capped.
    public static func dialogText(title: String, texts: [String], limit: Int = dialogLimit) -> String {
        let parts = ([title] + texts).map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
            .filter { !$0.isEmpty }
        var seen = Set<String>()
        let unique = parts.filter { seen.insert($0).inserted }
        return String(unique.joined(separator: " ").prefix(limit))
    }

    /// The name an element is reported by: title, description, placeholder,
    /// then help (tooltip). Empty when it has none of them.
    public static func name(title: String, label: String, placeholder: String, help: String) -> String {
        let n = [title, label, placeholder, help].first { !$0.trimmingCharacters(in: .whitespaces).isEmpty } ?? ""
        return String(n.prefix(nameLimit))
    }

    /// The name an unnamed element inherits for its children: its own title
    /// or description, else the one it inherited. Windows pass theirs on
    /// to nobody: a document title ("Blog post draft") says nothing about
    /// the buttons in it.
    public static func ancestor(role: String, ownName: String, inherited: String) -> String {
        if role == "AXWindow" { return "" }
        return ownName.isEmpty ? inherited : String(ownName.prefix(nameLimit))
    }

    /// An unnamed control is listed when it has a tooltip or a named
    /// ancestor, so a pixel click on it can still be named for the gate.
    public static func listsUnnamed(pressable: Bool, help: String, ancestor: String) -> Bool {
        pressable && !(help.isEmpty && ancestor.isEmpty)
    }

    /// A password field: never read, and nothing under it either.
    public static func isSecure(role: String, subrole: String) -> Bool {
        role == "AXSecureTextField" || subrole == "AXSecureTextField"
    }

    /// A dialog's title and the text in it (static texts, a bounded walk,
    /// never under a password field), for the gate: "Delete “Report 12”?
    /// This cannot be undone."
    public static func dialogText<N: ContextNode>(of d: N, title: String, maxNodes: Int = 80) -> String {
        var texts: [String] = []
        var stack = Array(d.children.reversed())
        var seen = 0
        while let n = stack.popLast(), seen < maxNodes {
            seen += 1
            let role = n.role
            if isSecure(role: role, subrole: n.subrole) { continue }
            if role == "AXStaticText", let v = n.value, !v.isEmpty { texts.append(v) }
            stack.append(contentsOf: n.children.reversed())
        }
        return dialogText(title: title, texts: texts)
    }

    /// The dialog text an open container inherits when the walk starts at
    /// the container itself rather than at its window: that of its nearest
    /// dialog ancestor, up to and including its window. A popover in a
    /// "Delete account? This cannot be undone." dialog keeps that text for
    /// the gate. "" when no ancestor up to the window is a dialog.
    public static func inheritedDialogText<N: ContextNode>(_ n: N, maxDepth: Int = 32) -> String {
        var p = n.parent
        var depth = 0
        while let a = p, depth < maxDepth {
            depth += 1
            let own = a.title.isEmpty ? a.label : a.title
            if isDialog(role: a.role, subrole: a.subrole, title: own) { return dialogText(of: a, title: own) }
            if a.role == "AXWindow" || a.role == "AXApplication" { return "" }
            p = a.parent
        }
        return ""
    }

    /// What a click on `n` presses: the words or the picture inside a button
    /// belong to the button. `n` itself when no control is close around it.
    public static func pressed<N: ContextNode>(_ n: N, controls: Set<String>, maxUp: Int = 4) -> N {
        var p: N? = n
        for _ in 0...maxUp {
            guard let a = p, a.role != "AXWindow", a.role != "AXApplication" else { break }
            if controls.contains(a.role) { return a }
            p = a.parent
        }
        return n
    }

    /// The text inside a control that has no name of its own ("Send" in a
    /// web page's button), capped.
    public static func innerText<N: ContextNode>(_ n: N, maxNodes: Int = 12) -> String {
        var parts: [String] = []
        var stack = Array(n.children.reversed())
        var seen = 0
        while let c = stack.popLast(), seen < maxNodes {
            seen += 1
            if isSecure(role: c.role, subrole: c.subrole) { continue }
            let own = [c.title, c.label, c.role == "AXStaticText" ? c.value ?? "" : ""].first { !$0.isEmpty } ?? ""
            if own.isEmpty { stack.append(contentsOf: c.children.reversed()) } else { parts.append(own) }
        }
        return String(parts.joined(separator: " ").prefix(nameLimit))
    }

    /// What surrounds one element: its nearest named ancestor, the text of the
    /// dialog it sits in and the open container (`layer`) around it. The same
    /// rules as the walk from the window down.
    public static func around<N: ContextNode>(_ n: N, maxDepth: Int = 32) -> (ancestor: String, dialog: String, layer: String?) {
        var named = "", dialog = ""
        var open = layer(role: n.role, subrole: n.subrole)
        var p = n.parent
        var depth = 0
        while let a = p, depth < maxDepth, a.role != "AXApplication" {
            depth += 1
            let role = a.role, subrole = a.subrole
            let own = a.title.isEmpty ? a.label : a.title
            if named.isEmpty { named = ancestor(role: role, ownName: own, inherited: "") }
            if open == nil { open = layer(role: role, subrole: subrole) }
            if dialog.isEmpty, isDialog(role: role, subrole: subrole, title: own) { dialog = dialogText(of: a, title: own) }
            if role == "AXWindow" { break }
            p = a.parent
        }
        return (named, dialog, open)
    }
}

/// A node of the accessibility tree as the context rules read it: AXNode
/// in the client, a small fake tree in tests.
public protocol ContextNode {
    var role: String { get }
    var subrole: String { get }
    var title: String { get }
    var label: String { get }
    var value: String? { get }
    var children: [Self] { get }
    var parent: Self? { get }
}
