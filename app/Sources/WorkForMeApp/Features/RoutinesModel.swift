import Combine
import Foundation
import WorkForMeClient
import WorkForMeCore

/// Taught routines: a finished task saved with "save that as weekly report"
/// and run again with "do the weekly report for Maria". The brain keeps them
/// (src/workforme/tasks/teach.py, ~/.workforme/routines.json); Settings lists,
/// renames and removes them through `workforme routines --json`. A routine
/// holds only the user's words and app element names, never a raw command.
enum TaughtRoutines {
    struct Variable: Decodable, Equatable {
        var name: String
        var kind: String  // "text" or "person"
        var example: String
    }

    /// One recorded step. Only the fields its action uses are present.
    struct Step: Decodable, Equatable {
        var action: String  // press, focus, type, key or plan
        var role: String?
        var label: String?
        var variable: String?  // "var" on the wire
        var contact: String?
        var key: String?
        var text: String?

        enum CodingKeys: String, CodingKey {
            case action, role, label, contact, key, text
            case variable = "var"
        }
    }

    struct Routine: Decodable, Equatable, Identifiable {
        var name: String
        var template: String
        var target: String
        var variables: [Variable]
        var steps: [Step]
        var created: Double
        var runs: Int
        var lastRun: Double
        /// What to say to run it ("do weekly report for Maria"), with quotes.
        var usage: String
        /// The steps in words, or "planned again each time".
        var summary: String
        var example: String

        var id: String { name.lowercased() }

        enum CodingKeys: String, CodingKey {
            case name, template, target, variables, steps, created, runs, usage, summary, example
            case lastRun = "last_run"
        }
    }

    /// What `routines --json` prints: the outcome, every routine stored now
    /// (also after a refused change) and the name of what was changed.
    struct Answer: Decodable, Equatable {
        var ok: Bool
        var error: String?
        var routines: [Routine]
        var name: String?

        static let empty = Answer(ok: true, error: nil, routines: [], name: nil)
    }

    /// The last JSON line of the output (a warning printed before it is skipped), or nil.
    static func parse(_ output: Data) -> Answer? {
        let lines = String(decoding: output, as: UTF8.self).split(separator: "\n")
        guard let last = lines.last(where: { $0.hasPrefix("{") }) else { return nil }
        return try? JSONDecoder().decode(Answer.self, from: Data(last.utf8))
    }

    static let module = ["-m", "workforme.cli", "routines", "--json"]
    static var listArguments: [String] { module + ["list"] }
    // "--" ends the options: a name that starts with "-" is still a name.
    static func removeArguments(name: String) -> [String] { module + ["remove", "--", name] }
    static func renameArguments(name: String, to new: String) -> [String] { module + ["rename", "--", name, new] }
    static var clearArguments: [String] { module + ["clear"] }
    /// A routine the planner runs each time: `template` with {name} for each
    /// value that changes; `people` names the values that are a person.
    static func addArguments(name: String, template: String, people: [String] = []) -> [String] {
        module + ["add", "--template=\(template)"] + people.map { "--person=\($0)" } + ["--", name]
    }
}

/// Settings' routines list: runs the brain's `routines --json` with its own
/// Python, off the main thread, and keeps what it answered (like AppNotesModel).
/// Saving a routine from a finished task needs no call here: the app sends
/// the text "save that routine as <name>" like any request (with "routine"
/// it is never mistaken for a Save dialog's file name).
final class RoutinesModel: ObservableObject {
    @Published private(set) var answer = TaughtRoutines.Answer.empty
    @Published private(set) var error: String?
    @Published private(set) var working = false
    private let work = DispatchQueue(label: "ai.workforme.routines")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    var routines: [TaughtRoutines.Routine] { answer.routines }

    func refresh() { run(TaughtRoutines.listArguments) }
    func remove(name: String) { run(TaughtRoutines.removeArguments(name: name)) }
    func rename(name: String, to new: String, done: @escaping (Bool) -> Void = { _ in }) {
        run(TaughtRoutines.renameArguments(name: name, to: new), done: done)
    }
    func add(name: String, template: String, people: [String] = [], done: @escaping (Bool) -> Void = { _ in }) {
        run(TaughtRoutines.addArguments(name: name, template: template, people: people), done: done)
    }
    func clear() { run(TaughtRoutines.clearArguments) }

    private func run(_ arguments: [String], done: @escaping (Bool) -> Void = { _ in }) {
        guard !working else { return }
        guard let cmd = try? BrainLaunch.pythonCommand(
            arguments, install: BrainProcess.readInstall(), bundlePath: appPath,
            uvCandidates: BrainProcess.uvCandidates, exists: { FileManager.default.fileExists(atPath: $0) })
        else {
            error = BrainLaunch.notInstalledMessage
            done(false)
            return
        }
        working = true
        let runner = UpdateCheck.Runner(command: cmd)
        work.async { [weak self] in
            let got = runner.run(arguments, timeout: 30).flatMap(TaughtRoutines.parse)
            DispatchQueue.main.async {
                guard let self else { return }
                self.working = false
                if let got {
                    self.answer = got
                    self.error = got.ok ? nil : got.error
                } else {
                    self.error = "The brain did not answer. Try again in a moment."
                }
                done(got?.ok == true)
            }
        }
    }
}
