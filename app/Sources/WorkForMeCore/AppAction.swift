import Foundation

/// `action NAME key="value" ...`: one fixed job in a Mac app, mirror of
/// `workforme/actions.py` (the brain checks every value first; this client
/// checks them again and never runs anything that fails).
///
/// The brain never sends script source. Each action maps to a fixed plan
/// (`AppActionPlan`): a URL opened with NSWorkspace, a file shown in Finder,
/// a fixed AppleScript whose values arrive as run-handler arguments, or a
/// Shortcut run by its exact name. A value is data, never script text.
public struct AppAction: Equatable, Sendable {
    public var name: String
    public var params: [String: String]

    public init(name: String, params: [String: String] = [:]) {
        self.name = name
        self.params = params
    }

    public subscript(_ key: String) -> String? { params[key] }
}

/// Why an action line or value was refused (the reason goes back to the model).
public struct AppActionError: Error, Equatable, Sendable {
    public var message: String
    public init(_ message: String) { self.message = message }
}

public enum AppActionCatalog {
    public enum Kind: Equatable, Sendable {
        case text(max: Int)  // one printable line
        case body(max: Int)  // printable lines (\n allowed)
        case emails  // comma-separated addresses
        case url  // http or https
        case choice([String])
        case int(ClosedRange<Int>)
        case datetime  // "YYYY-MM-DD HH:MM", local time
        case path  // ~/... under the home folder
        case digits  // a 9-11 digit meeting number
    }

    public struct Param: Equatable, Sendable {
        public var name: String
        public var kind: Kind
        public var required: Bool
        init(_ name: String, _ kind: Kind, required: Bool = false) {
            self.name = name
            self.kind = kind
            self.required = required
        }
    }

    public struct Spec: Equatable, Sendable {
        public var name: String
        /// The app the action drives (its bundle id), nil for system settings
        /// and links opened in the default browser.
        public var bundleID: String?
        public var params: [Param]
        init(_ name: String, _ bundleID: String?, _ params: [Param] = []) {
            self.name = name
            self.bundleID = bundleID
            self.params = params
        }
    }

    public static let maxText = 200
    public static let maxBody = 2_000
    public static let maxAddresses = 20
    public static let maxLine = 6_000

    /// Browser choice for url.open -> bundle id.
    public static let browsers: [String: String] = [
        "safari": "com.apple.Safari", "chrome": "com.google.Chrome", "firefox": "org.mozilla.firefox",
        "edge": "com.microsoft.edgemac", "brave": "com.brave.Browser", "arc": "company.thebrowser.Browser",
    ]
    static let browserChoices = ["safari", "chrome", "firefox", "edge", "brave", "arc"]

    public static let mail = "com.apple.mail"
    public static let music = "com.apple.Music"
    public static let spotify = "com.spotify.client"
    public static let finder = "com.apple.finder"
    public static let calendar = "com.apple.iCal"
    public static let reminders = "com.apple.reminders"
    public static let notes = "com.apple.Notes"
    public static let maps = "com.apple.Maps"
    public static let slack = "com.tinyspeck.slackmacgap"
    public static let zoom = "us.zoom.xos"
    public static let systemEvents = "com.apple.systemevents"

    static func text(_ n: String, required: Bool = false, max: Int = maxText) -> Param { Param(n, .text(max: max), required: required) }
    static func body(_ n: String, max: Int = maxBody) -> Param { Param(n, .body(max: max)) }

    /// Same names, parameters and order as CATALOG in actions.py.
    public static let specs: [Spec] = [
        Spec("url.open", nil, [Param("url", .url, required: true), Param("browser", .choice(browserChoices))]),
        Spec("mail.compose", mail, [Param("to", .emails), Param("cc", .emails), Param("bcc", .emails), text("subject"), body("body")]),
        Spec("music.play", music), Spec("music.pause", music), Spec("music.next", music), Spec("music.previous", music),
        Spec("music.play_song", music, [text("query", required: true, max: 100)]),
        Spec("spotify.play", spotify), Spec("spotify.pause", spotify), Spec("spotify.next", spotify),
        Spec("spotify.previous", spotify),
        Spec("spotify.search", spotify, [text("query", required: true, max: 100)]),
        Spec("finder.reveal", finder, [Param("path", .path, required: true)]),
        Spec("finder.open_folder", finder, [Param("path", .path, required: true)]),
        Spec("calendar.new_event", calendar, [
            text("title", required: true), Param("start", .datetime, required: true), Param("minutes", .int(5...1440)),
            text("calendar", max: 100), text("location"), body("notes"),
        ]),
        Spec("reminders.add", reminders, [text("title", required: true), Param("due", .datetime), text("list", max: 100), body("notes")]),
        Spec("notes.new", notes, [text("title", required: true), body("body")]),
        Spec("shortcut.run", nil, [text("name", required: true, max: 100)]),
        Spec("system.volume", nil, [Param("level", .int(0...100), required: true)]),
        Spec("system.mute", nil), Spec("system.unmute", nil),
        Spec("system.dark_mode", systemEvents, [Param("mode", .choice(["on", "off", "toggle"]), required: true)]),
        Spec("maps.directions", maps, [text("to", required: true), text("from")]),
        Spec("slack.open", slack),
        Spec("teams.chat", nil, [Param("to", .emails, required: true), body("message", max: 1_000)]),
        Spec("zoom.join", zoom, [Param("meeting", .digits, required: true)]),
    ]

    public static func spec(_ name: String) -> Spec? { specs.first { $0.name == name } }

    /// One line of text a person can read: no control, format, separator
    /// (other than the space), private-use or unassigned characters. Same
    /// rule as Python's str.isprintable.
    public static func printable<S: StringProtocol>(_ text: S) -> Bool {
        for u in text.unicodeScalars {
            if u == " " { continue }
            switch u.properties.generalCategory {
            case .control, .format, .surrogate, .privateUse, .unassigned, .lineSeparator, .paragraphSeparator, .spaceSeparator:
                return false
            default: continue
            }
        }
        return true
    }

    static func matches(_ s: String, _ pattern: String) -> Bool {
        s.range(of: "^(?:" + pattern + ")$", options: .regularExpression) != nil
    }

    /// The canonical value, or AppActionError (mirror of `check_value`).
    public static func check(_ p: Param, _ value: String) throws -> String {
        if value.unicodeScalars.contains("\u{0}") { throw AppActionError("\(p.name) has a NUL character") }
        switch p.kind {
        case .text(let max):
            let v = value.trimmingCharacters(in: .whitespacesAndNewlines)
            if v.isEmpty { throw AppActionError("\(p.name) is empty") }
            guard v.unicodeScalars.count <= max, printable(v) else {
                throw AppActionError("\(p.name) must be one line of 1-\(max) printable characters")
            }
            return v
        case .body(let max):
            let v = value.trimmingCharacters(in: CharacterSet(charactersIn: "\n "))
            if v.isEmpty { throw AppActionError("\(p.name) is empty") }
            guard v.unicodeScalars.count <= max, v.split(separator: "\n", omittingEmptySubsequences: false).allSatisfy({ printable($0) })
            else { throw AppActionError("\(p.name) must be 1-\(max) printable characters") }
            return v
        case .emails:
            let parts = value.replacingOccurrences(of: ";", with: ",").split(separator: ",")
                .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            if parts.isEmpty { throw AppActionError("\(p.name) needs an email address") }
            if parts.count > maxAddresses { throw AppActionError("\(p.name) takes at most \(maxAddresses) addresses") }
            for a in parts where !matches(a, #"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+"#) {
                throw AppActionError("\(p.name): '\(a)' is not an email address")
            }
            return parts.joined(separator: ",")
        case .url:
            let v = value.trimmingCharacters(in: .whitespaces)
            guard !v.isEmpty, v.count <= 2_000, printable(v), !v.contains(where: { $0.isWhitespace }),
                  let u = URLComponents(string: v), let scheme = u.scheme?.lowercased(), scheme == "http" || scheme == "https",
                  let host = u.host, !host.isEmpty
            else { throw AppActionError("\(p.name) must be one web address that starts with https:// or http://") }
            if u.user != nil || u.password != nil { throw AppActionError("\(p.name) may not carry a user name or password") }
            return v
        case .choice(let choices):
            let v = value.trimmingCharacters(in: .whitespaces).lowercased()
            guard choices.contains(v) else { throw AppActionError("\(p.name) must be one of \(choices.joined(separator: ", "))") }
            return v
        case .int(let range):
            let v = value.trimmingCharacters(in: .whitespaces)
            guard matches(v, #"-?\d{1,6}"#), let n = Int(v), range.contains(n) else {
                throw AppActionError("\(p.name) must be a whole number \(range.lowerBound)-\(range.upperBound)")
            }
            return String(n)
        case .datetime:
            guard let d = dateParts(value) else {
                throw AppActionError("\(p.name) must be \"YYYY-MM-DD HH:MM\" (local time, 24-hour)")
            }
            return "\(pad(d.year, 4))-\(pad(d.month))-\(pad(d.day)) \(pad(d.hour)):\(pad(d.minute))"
        case .path:
            guard value.unicodeScalars.count <= 400, printable(value) else {
                throw AppActionError("\(p.name) must be one line of at most 400 characters")
            }
            return try homePath(value)
        case .digits:
            let v = value.filter { !$0.isWhitespace && $0 != "-" }
            guard matches(v, #"[0-9]{9,11}"#) else { throw AppActionError("\(p.name) must be the 9-11 digit meeting number") }
            return v
        }
    }

    static func pad(_ n: Int, _ width: Int = 2) -> String {
        let s = String(n)
        return String(repeating: "0", count: max(0, width - s.count)) + s
    }

    public struct DateParts: Equatable, Sendable {
        public var year, month, day, hour, minute: Int
    }

    /// "2027-01-05 09:30" (or with a T) -> its parts, nil unless it is a real
    /// date and time in 2000-2100.
    public static func dateParts(_ value: String) -> DateParts? {
        let v = value.trimmingCharacters(in: .whitespaces)
        guard matches(v, #"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}"#) else { return nil }
        let digits = v.split(whereSeparator: { !$0.isNumber }).compactMap { Int($0) }
        guard digits.count == 5 else { return nil }
        let d = DateParts(year: digits[0], month: digits[1], day: digits[2], hour: digits[3], minute: digits[4])
        guard (2000...2100).contains(d.year), (1...12).contains(d.month), (0...23).contains(d.hour), (0...59).contains(d.minute)
        else { return nil }
        var c = DateComponents()
        c.year = d.year
        c.month = d.month
        c.day = d.day
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC") ?? .current
        guard d.day >= 1, c.isValidDate(in: cal) else { return nil }
        return d
    }

    /// "~/Documents/a.pdf", "Downloads", "~" -> the canonical ~/... form.
    /// Only under the home folder; no "." or "..", nothing hidden.
    public static func homePath(_ value: String) throws -> String {
        var v = value.trimmingCharacters(in: .whitespaces)
        if v == "~" || v == "~/" { return "~" }
        if v.hasPrefix("~/") {
            v = String(v.dropFirst(2))
        } else if v.hasPrefix("/") || v.hasPrefix("~") {
            throw AppActionError("path must be under the home folder, written ~/Folder/Name")
        }
        let parts = v.split(separator: "/").map(String.init)
        if parts.isEmpty { return "~" }
        for part in parts {
            if part == "." || part == ".." { throw AppActionError("path may not contain . or ..") }
            if part.hasPrefix(".") { throw AppActionError("hidden files and folders are not opened") }
        }
        return "~/" + parts.joined(separator: "/")
    }

    /// Checks every parameter of an action (unknown, missing, bad values):
    /// the action with canonical values, or the reason.
    public static func validate(_ a: AppAction) throws -> AppAction {
        guard let found = AppActionCatalog.spec(a.name) else { throw AppActionError("unknown action '\(a.name)'") }
        var out: [String: String] = [:]
        for (key, value) in a.params {
            guard let p = found.params.first(where: { $0.name == key }) else {
                throw AppActionError("\(a.name) has no parameter '\(key)'")
            }
            out[key] = try check(p, value)
        }
        let missing = found.params.filter { $0.required && out[$0.name] == nil }.map(\.name)
        if !missing.isEmpty { throw AppActionError("\(a.name) needs \(missing.joined(separator: ", "))") }
        return AppAction(name: a.name, params: out)
    }
}

public enum AppActionParser {
    /// `mail.compose to="..." subject="..."` (what follows `action `).
    /// nil: prose ("Action items: ..."); otherwise the action or the reason.
    public static func parse(_ rest: String, prose: Bool) -> Result<AppAction, AppActionError>? {
        guard let m = rest.range(of: #"^[A-Za-z]+(?:\.[A-Za-z_]+)+"#, options: .regularExpression) else { return nil }
        let name = rest[m].lowercased()
        if let next = rest[m.upperBound...].first, !next.isWhitespace { return nil }
        if AppActionCatalog.spec(name) == nil {
            return prose ? nil : .failure(AppActionError("unknown action '\(name)'"))
        }
        if rest.unicodeScalars.count > AppActionCatalog.maxLine {
            return .failure(AppActionError("action line longer than \(AppActionCatalog.maxLine) characters"))
        }
        do {
            let params = try parameters(String(rest[m.upperBound...]))
            return .success(try AppActionCatalog.validate(AppAction(name: name, params: params)))
        } catch let e as AppActionError {
            return .failure(e)
        } catch {
            return .failure(AppActionError("bad action line"))
        }
    }

    /// `key="value" key=bare ...` -> [key: value] (mirror of `parse_params`).
    /// Quoted values take the escapes `type` uses: \" \' \\ \n \t.
    public static func parameters(_ text: String) throws -> [String: String] {
        let s = Array(text)
        var out: [String: String] = [:]
        var i = 0
        func isKey(_ c: Character) -> Bool { c == "_" || (c.isASCII && c.isLetter) }
        while true {
            while i < s.count, s[i].isWhitespace { i += 1 }
            if i >= s.count { return out }
            var key = ""
            while i < s.count, isKey(s[i]) { key.append(s[i]); i += 1 }
            while i < s.count, s[i].isWhitespace { i += 1 }
            guard !key.isEmpty, i < s.count, s[i] == "=" else { throw AppActionError("parameters are written key=\"value\"") }
            i += 1
            while i < s.count, s[i].isWhitespace { i += 1 }
            key = key.lowercased()
            if out[key] != nil { throw AppActionError("\(key) is given twice") }
            guard i < s.count else { throw AppActionError("missing value") }
            var value = ""
            let q = s[i]
            if q == "\"" || q == "'" {
                i += 1
                var closed = false
                while i < s.count {
                    let ch = s[i]
                    if ch == "\\", i + 1 < s.count {
                        switch s[i + 1] {
                        case "n": value.append("\n")
                        case "t": value.append("\t")
                        case "\"", "'", "\\": value.append(s[i + 1])
                        default: value.append("\\"); value.append(s[i + 1])
                        }
                        i += 2
                        continue
                    }
                    if ch == q { closed = true; i += 1; break }
                    value.append(ch)
                    i += 1
                }
                if !closed { throw AppActionError("unterminated quoted string") }
            } else {
                while i < s.count, !s[i].isWhitespace, s[i] != "\"", s[i] != "'" { value.append(s[i]); i += 1 }
                if value.isEmpty { throw AppActionError("missing value") }
            }
            if i < s.count, !s[i].isWhitespace { throw AppActionError("put a space after \(key)=...") }
            out[key] = value
        }
    }
}

/// What the client does for one action. Pure: no AppKit, testable.
public enum AppActionPlan: Equatable, Sendable {
    /// Open a URL, with the app of that bundle id, or the default handler.
    case url(URL, bundleID: String?)
    /// Show a file or folder, selected, in Finder (an absolute path).
    case reveal(path: String)
    /// Open a folder in Finder (an absolute path; the runner checks it is a folder).
    case openFolder(path: String)
    /// Run a fixed AppleScript with `osascript`. Each argument goes to the
    /// run handler as `v:` + value (so none can look like an osascript
    /// option); the script's `arg(argv, i)` drops the prefix.
    case script(lines: [String], arguments: [String], bundleID: String?)
    /// `shortcuts run NAME` with the exact name, nothing else.
    case shortcut(name: String)

    /// The AppleScript helper every script starts with: argument i without
    /// its `v:` prefix.
    static let argHelper = [
        "on arg(argv, i)",
        "set s to item i of argv",
        "if (count of s) < 3 then return \"\"",
        "return text 3 thru -1 of s",
        "end arg",
    ]

    /// Splits "a@example.net,b@example.org" into a list (`split(s)`); "" -> {}.
    static let splitHelper = [
        "on split(s)",
        "if s is \"\" then return {}",
        "set AppleScript's text item delimiters to \",\"",
        "set out to text items of s",
        "set AppleScript's text item delimiters to \"\"",
        "return out",
        "end split",
    ]

    static func osa(_ body: [String], _ args: [String], app: String?, helpers: [String] = []) -> AppActionPlan {
        .script(lines: argHelper + helpers + ["on run argv"] + body + ["end run"], arguments: args.map { "v:" + $0 }, bundleID: app)
    }

    /// Percent-encoding for one query value or URI part: only unreserved
    /// characters stay as they are.
    static func encode(_ s: String) -> String {
        let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        return s.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
    }

    static func escapeHTML(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;").replacingOccurrences(of: "\"", with: "&quot;")
    }

    /// "~/Downloads/a.pdf" -> "/Users/Shared/Downloads/a.pdf".
    static func absolute(_ path: String, home: String) -> String {
        let h = home.hasSuffix("/") ? String(home.dropLast()) : home
        return path == "~" ? h : h + "/" + path.dropFirst(2)
    }

    /// The plan for a validated action (`AppActionCatalog.validate` first).
    /// `activate`: bring the app forward (Drive); Background leaves focus where it is.
    public static func make(_ a: AppAction, home: String, activate: Bool) throws -> AppActionPlan {
        let act = activate ? "1" : "0"
        func p(_ k: String) -> String { a[k] ?? "" }
        switch a.name {
        case "url.open":
            guard let url = URL(string: p("url")) else { throw AppActionError("url is not a valid web address") }
            return .url(url, bundleID: a["browser"].flatMap { AppActionCatalog.browsers[$0] })
        case "mail.compose":
            return osa([
                "set toList to my split(my arg(argv, 1))",
                "set ccList to my split(my arg(argv, 2))",
                "set bccList to my split(my arg(argv, 3))",
                "tell application id \"\(AppActionCatalog.mail)\"",
                "set m to make new outgoing message with properties {subject:(my arg(argv, 4)), content:(my arg(argv, 5)), visible:true}",
                "tell m",
                "repeat with addr in toList",
                "make new to recipient at end of to recipients with properties {address:(contents of addr)}",
                "end repeat",
                "repeat with addr in ccList",
                "make new cc recipient at end of cc recipients with properties {address:(contents of addr)}",
                "end repeat",
                "repeat with addr in bccList",
                "make new bcc recipient at end of bcc recipients with properties {address:(contents of addr)}",
                "end repeat",
                "end tell",
                // Never `send`: the draft waits for the user.
                "if my arg(argv, 6) is \"1\" then activate",
                "end tell",
            ], [p("to"), p("cc"), p("bcc"), p("subject"), p("body"), act], app: AppActionCatalog.mail, helpers: splitHelper)
        case "music.play", "music.pause", "music.next", "music.previous",
             "spotify.play", "spotify.pause", "spotify.next", "spotify.previous":
            let parts = a.name.split(separator: ".")
            let app = parts[0] == "music" ? AppActionCatalog.music : AppActionCatalog.spotify
            let verb = ["play": "play", "pause": "pause", "next": "next track", "previous": "previous track"][String(parts[1])] ?? "pause"
            return osa(["tell application id \"\(app)\" to \(verb)"], [], app: app)
        case "music.play_song":
            return osa([
                "set q to my arg(argv, 1)",
                "tell application id \"\(AppActionCatalog.music)\"",
                "set hits to (every track of library playlist 1 whose name contains q)",
                "if hits is {} then error \"No song matches.\" number 1404",
                "play item 1 of hits",
                "end tell",
            ], [p("query")], app: AppActionCatalog.music)
        case "spotify.search":
            guard let url = URL(string: "spotify:search:" + encode(p("query"))) else { throw AppActionError("bad query") }
            return .url(url, bundleID: AppActionCatalog.spotify)
        case "finder.reveal":
            return .reveal(path: absolute(p("path"), home: home))
        case "finder.open_folder":
            return .openFolder(path: absolute(p("path"), home: home))
        case "calendar.new_event":
            guard let d = AppActionCatalog.dateParts(p("start")) else { throw AppActionError("start is not a date and time") }
            return osa([
                "set startDate to current date",
                "set day of startDate to 1",
                "set year of startDate to (my arg(argv, 2)) as integer",
                "set month of startDate to (my arg(argv, 3)) as integer",
                "set day of startDate to (my arg(argv, 4)) as integer",
                "set time of startDate to ((my arg(argv, 5)) as integer) * hours + ((my arg(argv, 6)) as integer) * minutes",
                "set endDate to startDate + ((my arg(argv, 7)) as integer) * minutes",
                "set calName to my arg(argv, 8)",
                "set theLocation to my arg(argv, 9)",
                "set theNotes to my arg(argv, 10)",
                "tell application id \"\(AppActionCatalog.calendar)\"",
                "if calName is \"\" then",
                "try",
                "set theCal to first calendar whose writable is true",
                "on error",
                "set theCal to calendar 1",
                "end try",
                "else",
                "set found to (every calendar whose name is calName)",
                "if found is {} then error \"No calendar has that name.\" number 1404",
                "set theCal to item 1 of found",
                "end if",
                "set props to {summary:(my arg(argv, 1)), start date:startDate, end date:endDate}",
                "if theLocation is not \"\" then set props to props & {location:theLocation}",
                "if theNotes is not \"\" then set props to props & {description:theNotes}",
                "tell theCal to make new event at end of events with properties props",
                "if my arg(argv, 11) is \"1\" then activate",
                "end tell",
            ], [p("title"), String(d.year), String(d.month), String(d.day), String(d.hour), String(d.minute),
                a["minutes"] ?? "60", p("calendar"), p("location"), p("notes"), act], app: AppActionCatalog.calendar)
        case "reminders.add":
            let due = a["due"].flatMap(AppActionCatalog.dateParts)
            return osa([
                "set listName to my arg(argv, 8)",
                "set theNotes to my arg(argv, 9)",
                "set props to {name:(my arg(argv, 1))}",
                "if theNotes is not \"\" then set props to props & {body:theNotes}",
                "if my arg(argv, 2) is \"1\" then",
                "set dueDate to current date",
                "set day of dueDate to 1",
                "set year of dueDate to (my arg(argv, 3)) as integer",
                "set month of dueDate to (my arg(argv, 4)) as integer",
                "set day of dueDate to (my arg(argv, 5)) as integer",
                "set time of dueDate to ((my arg(argv, 6)) as integer) * hours + ((my arg(argv, 7)) as integer) * minutes",
                "set props to props & {due date:dueDate}",
                "end if",
                "tell application id \"\(AppActionCatalog.reminders)\"",
                "if listName is \"\" then",
                "try",
                "set theList to default list",
                "on error",
                "set theList to list 1",
                "end try",
                "else",
                "set found to (every list whose name is listName)",
                "if found is {} then error \"No list has that name.\" number 1404",
                "set theList to item 1 of found",
                "end if",
                "tell theList to make new reminder with properties props",
                "end tell",
            ], [p("title"), due == nil ? "0" : "1", String(due?.year ?? 0), String(due?.month ?? 0), String(due?.day ?? 0),
                String(due?.hour ?? 0), String(due?.minute ?? 0), p("list"), p("notes")], app: AppActionCatalog.reminders)
        case "notes.new":
            // Notes reads the body as HTML: every value is escaped, and the
            // title is the first line.
            var html = "<div><h1>\(escapeHTML(p("title")))</h1></div>"
            for line in p("body").split(separator: "\n", omittingEmptySubsequences: false) {
                html += line.isEmpty ? "<div><br></div>" : "<div>\(escapeHTML(String(line)))</div>"
            }
            return osa([
                "tell application id \"\(AppActionCatalog.notes)\"",
                "make new note with properties {body:(my arg(argv, 1))}",
                "if my arg(argv, 2) is \"1\" then activate",
                "end tell",
            ], [html, act], app: AppActionCatalog.notes)
        case "shortcut.run":
            let name = p("name")
            if name.hasPrefix("-") { throw AppActionError("a Shortcut name may not start with -") }
            return .shortcut(name: name)
        case "system.volume":
            return osa(["set volume output volume ((my arg(argv, 1)) as integer)"], [p("level")], app: nil)
        case "system.mute":
            return osa(["set volume output muted true"], [], app: nil)
        case "system.unmute":
            return osa(["set volume output muted false"], [], app: nil)
        case "system.dark_mode":
            return osa([
                "set m to my arg(argv, 1)",
                "tell application id \"\(AppActionCatalog.systemEvents)\"",
                "tell appearance preferences",
                "if m is \"on\" then",
                "set dark mode to true",
                "else if m is \"off\" then",
                "set dark mode to false",
                "else",
                "set dark mode to not dark mode",
                "end if",
                "end tell",
                "end tell",
            ], [p("mode")], app: AppActionCatalog.systemEvents)
        case "maps.directions":
            var link = "maps://?daddr=" + encode(p("to"))
            if let from = a["from"] { link += "&saddr=" + encode(from) }
            guard let url = URL(string: link) else { throw AppActionError("bad place") }
            return .url(url, bundleID: AppActionCatalog.maps)
        case "slack.open":
            guard let url = URL(string: "slack://open") else { throw AppActionError("bad link") }
            return .url(url, bundleID: AppActionCatalog.slack)
        case "teams.chat":
            // Microsoft's deep link to a new chat: the message is filled in, never sent.
            let users = p("to").split(separator: ",").map { encode(String($0)) }.joined(separator: ",")
            var link = "https://teams.microsoft.com/l/chat/0/0?users=" + users
            if let message = a["message"] { link += "&message=" + encode(message) }
            guard let url = URL(string: link) else { throw AppActionError("bad address") }
            return .url(url, bundleID: nil)
        case "zoom.join":
            guard let url = URL(string: "zoommtg://zoom.us/join?action=join&confno=" + p("meeting")) else {
                throw AppActionError("bad meeting number")
            }
            return .url(url, bundleID: AppActionCatalog.zoom)
        default:
            throw AppActionError("unknown action '\(a.name)'")
        }
    }
}
