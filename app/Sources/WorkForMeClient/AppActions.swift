import AppKit
import Foundation
import WorkForMeCore

/// Runs `action NAME ...` lines (WorkForMeCore/AppAction.swift).
///
/// Every action has a fixed implementation: a URL opened with NSWorkspace, a
/// file shown in Finder, a fixed AppleScript run by `/usr/bin/osascript`
/// with the values as run-handler arguments (each as `v:` + value, so none
/// can look like an option, and none is ever part of the script text), or
/// `/usr/bin/shortcuts run` with the exact name of one of the user's
/// Shortcuts. The values were checked by the brain and are checked again here.
///
/// Errors for the brain (protocol x-client-errors): action_unknown,
/// action_invalid, action_app_missing, action_not_found, action_not_allowed
/// (macOS Automation permission), action_failed, action_timeout,
/// off_target_app (a session with a target app runs only that app's actions).
public enum AppActions {
    /// The longest an action may run. The brain waits 30 s for the answer,
    /// and the first run of a script can wait on the Automation prompt.
    public static let timeout: TimeInterval = 25

    /// Outcome of one child process; nil on timeout or when it cannot start.
    public struct ProcessResult: Equatable, Sendable {
        public var status: Int32
        public var stdout: String
        public var stderr: String
    }

    /// Runs a program with an argument list (no shell). Kills it after `timeout`.
    public static func run(_ executable: String, _ arguments: [String], timeout: TimeInterval = timeout) -> ProcessResult? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: executable)
        p.arguments = arguments
        p.standardInput = FileHandle.nullDevice
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        var outData = Data(), errData = Data()
        let lock = NSLock()
        out.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            lock.lock(); outData.append(d); lock.unlock()
        }
        err.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            lock.lock(); errData.append(d); lock.unlock()
        }
        let done = DispatchSemaphore(value: 0)
        p.terminationHandler = { _ in done.signal() }
        do { try p.run() } catch { return nil }
        if done.wait(timeout: .now() + timeout) == .timedOut {
            p.terminate()
            _ = done.wait(timeout: .now() + 2)
            out.fileHandleForReading.readabilityHandler = nil
            err.fileHandleForReading.readabilityHandler = nil
            return nil
        }
        out.fileHandleForReading.readabilityHandler = nil
        err.fileHandleForReading.readabilityHandler = nil
        let restOut = out.fileHandleForReading.readDataToEndOfFile()
        let restErr = err.fileHandleForReading.readDataToEndOfFile()
        lock.lock(); defer { lock.unlock() }
        return ProcessResult(status: p.terminationStatus,
                             stdout: String(decoding: outData + restOut, as: UTF8.self),
                             stderr: String(decoding: errData + restErr, as: UTF8.self))
    }

    /// osascript's "execution error: ... (-1743)" -> the client error.
    /// 1404 is the scripts' own "nothing by that name"; -1728 is AppleScript's
    /// "can't get" (no such list, calendar or track); -1743 means the user
    /// has not allowed Work For Me to control that app.
    public static func scriptError(_ message: String) -> String {
        var code: Int?
        if let r = message.range(of: #"\((-?\d+)\)\s*$"#, options: .regularExpression) {
            code = Int(message[r].filter { ch in ch == "-" || ch.isNumber })
        }
        switch code {
        case 1404, -1728: return "action_not_found"
        case -1743: return "action_not_allowed: macOS has not allowed Work For Me to control that app "
            + "(System Settings > Privacy & Security > Automation)"
        default: return "action_failed"
        }
    }

    /// The installed app for a bundle id, or nil.
    public static var appURL: (String) -> URL? = { NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }

    /// Runs one plan. Returns an error string or nil. `activate`: bring the
    /// app forward (Drive); Background leaves focus where it is.
    public static func perform(_ plan: AppActionPlan, activate: Bool) -> String? {
        let ws = NSWorkspace.shared
        func wait(_ body: (@escaping (Error?) -> Void) -> Void) -> String? {
            let done = DispatchSemaphore(value: 0)
            var failed = false
            body { e in failed = e != nil; done.signal() }
            // In front, the wait for the window goes on (`cameForward`).
            if done.wait(timeout: .now() + (activate ? 1.5 : 5)) == .timedOut { return activate ? nil : "action_timeout" }
            return failed ? "action_failed" : nil
        }
        switch plan {
        case .url(let url, let bundleID):
            let cfg = NSWorkspace.OpenConfiguration()
            cfg.activates = activate
            if let bundleID {
                guard let app = appURL(bundleID) else { return "action_app_missing" }
                return wait { finish in ws.open([url], withApplicationAt: app, configuration: cfg) { _, e in finish(e) } }
            }
            return wait { finish in ws.open(url, configuration: cfg) { _, e in finish(e) } }
        case .reveal(let path):
            guard FileManager.default.fileExists(atPath: path) else { return "action_not_found" }
            if activate {
                ws.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                return nil
            }
            // Background: Finder selects it without coming forward.
            let lines = ["on run argv", "set target to (POSIX file (item 1 of argv)) as alias",
                         "tell application id \"\(AppActionCatalog.finder)\" to reveal target", "end run"]
            return script(lines, [path], prefixed: false)  // an absolute path: never starts with "-"
        case .openFolder(let path):
            let url = URL(fileURLWithPath: path).resolvingSymlinksInPath()
            var dir: ObjCBool = false
            guard FileManager.default.fileExists(atPath: url.path, isDirectory: &dir) else { return "action_not_found" }
            // A folder only: never a file (it would run its app) or a package
            // such as an .app (it would launch).
            guard dir.boolValue, !ws.isFilePackage(atPath: url.path) else { return "action_invalid: not a folder" }
            guard let finder = appURL(AppActionCatalog.finder) else { return "action_app_missing" }
            let cfg = NSWorkspace.OpenConfiguration()
            cfg.activates = activate
            return wait { finish in ws.open([url], withApplicationAt: finder, configuration: cfg) { _, e in finish(e) } }
        case .script(let lines, let arguments, let bundleID):
            if let bundleID, appURL(bundleID) == nil { return "action_app_missing" }
            return script(lines, arguments, prefixed: true)
        case .shortcut(let name):
            guard let list = run("/usr/bin/shortcuts", ["list"], timeout: 10), list.status == 0 else { return "action_failed" }
            let names = list.stdout.split(separator: "\n").map { String($0) }
            // The exact name; else the one name that matches ignoring case.
            let exact = names.first { $0 == name }
            let folded = names.filter { $0.compare(name, options: .caseInsensitive) == .orderedSame }
            guard let real = exact ?? (folded.count == 1 ? folded[0] : nil), !real.hasPrefix("-") else {
                return "action_not_found"
            }
            guard let r = run("/usr/bin/shortcuts", ["run", real]) else { return "action_timeout" }
            return r.status == 0 ? nil : "action_failed"
        }
    }

    /// `osascript -e line ... arg ...`. `prefixed`: the arguments already
    /// carry the `v:` prefix (AppActionPlan scripts); otherwise the script
    /// reads them as they are, and each must not start with "-".
    static func script(_ lines: [String], _ arguments: [String], prefixed: Bool) -> String? {
        if !prefixed, arguments.contains(where: { $0.hasPrefix("-") }) { return "action_invalid" }
        let source = lines.flatMap { ["-e", $0] }
        guard let r = run("/usr/bin/osascript", source + arguments) else { return "action_timeout" }
        return r.status == 0 ? nil : scriptError(r.stderr)
    }
}

extension Executor {
    /// `action NAME ...`: checked again, then run by its fixed plan. Dry-run
    /// checks and reports only. A session with a target app runs only that
    /// app's actions (never system settings or links in another app).
    func runAction(_ action: AppAction) -> ExecOutcome {
        func fail(_ why: String) -> ExecOutcome { ExecOutcome(ok: false, error: why, via: "none") }
        // execute() refuses this first in Guide; kept here too so no path runs one.
        if mode == .guide { return fail(Self.guideRefusal) }
        guard let found = AppActionCatalog.spec(action.name) else { return fail("action_unknown") }
        let checked: AppAction
        let plan: AppActionPlan
        do {
            checked = try AppActionCatalog.validate(action)
            plan = try AppActionPlan.make(checked, home: FileManager.default.homeDirectoryForCurrentUser.path,
                                          activate: mode == .drive)
        } catch let e as AppActionError {
            return fail("action_invalid: \(e.message)")
        } catch {
            return fail("action_invalid")
        }
        if let target = targetApp?.lowercased() {
            let app = checked.name == "url.open" ? checked["browser"].flatMap { AppActionCatalog.browsers[$0] } : found.bundleID
            let bundle = app?.lowercased()
            let runningBundle = Apps.find(target)?.bundleIdentifier?.lowercased()
            guard let bundle, bundle == target || bundle == runningBundle else { return fail("off_target_app") }
        }
        var observed = ["action": checked.name]
        if mode == .dryRun {
            return ExecOutcome(ok: true, via: "dry-run", postedAt: clock.now(), observed: observed)
        }
        let t = clock.now()
        if let err = performAction(plan, mode == .drive) { return fail(err) }
        let via: String
        switch plan {
        case .script: via = "apple-events"
        case .shortcut: via = "shortcuts"
        case .url, .reveal, .openFolder: via = "workspace"
        }
        if mode == .drive {
            switch plan {
            case .url(let url, let bundleID):
                let app = bundleID.map { AppActions.appURL($0) } ?? defaultHandler(url)
                observed["opened_app"] = cameForward(app?.path)
            case .reveal, .openFolder: observed["opened_app"] = cameForward(Self.finderPath)
            case .script, .shortcut: break
            }
        }
        return ExecOutcome(ok: true, via: via, postedAt: t, observed: observed)
    }
}
