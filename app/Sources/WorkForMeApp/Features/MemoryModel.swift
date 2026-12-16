import Combine
import Foundation
import WorkForMeClient
import WorkForMeCore

/// The memory book: people and facts the user asked Work For Me to remember
/// ("remember that John means John Smith at Acme"). The brain keeps it
/// (src/workforme/memory.py, ~/.workforme/memory-book.json) and refuses
/// passwords, codes, keys and card numbers; Settings lists and edits it
/// through `workforme memory --json`. Nothing here stores anything itself.
enum MemoryBookCommand {
    struct Person: Decodable, Equatable, Identifiable {
        var id: String
        var name: String
        var aliases: [String]
        var email: String
        var handle: String
        var phone: String
        var org: String
        var notes: String
    }

    struct Fact: Decodable, Equatable, Identifiable {
        var id: String
        var text: String
        var at: Double
    }

    /// What `memory --json` prints: the outcome, whether the book is used at
    /// all, everything stored now (also after a refused change) and the id
    /// of what was added or changed.
    struct Answer: Decodable, Equatable {
        var ok: Bool
        var error: String?
        var enabled: Bool
        var people: [Person]
        var facts: [Fact]
        var id: String?

        static let empty = Answer(ok: true, error: nil, enabled: true, people: [], facts: [], id: nil)
    }

    /// The fields of a person to send. nil: leave as is; "" clears it (edit).
    /// aliases [] removes every other name (edit).
    struct Fields: Equatable {
        var aliases: [String]?
        var email: String?
        var handle: String?
        var phone: String?
        var org: String?
        var notes: String?
    }

    /// The last JSON line of the output (a warning printed before it is skipped), or nil.
    static func parse(_ output: Data) -> Answer? {
        let lines = String(decoding: output, as: UTF8.self).split(separator: "\n")
        guard let last = lines.last(where: { $0.hasPrefix("{") }) else { return nil }
        return try? JSONDecoder().decode(Answer.self, from: Data(last.utf8))
    }

    static let module = ["-m", "workforme.cli", "memory", "--json"]
    static var listArguments: [String] { module + ["list"] }
    // Options as --name=value, so a value that starts with "-" is still a
    // value; "--" ends the options, so a name that starts with "-" is still a name.
    static func addPersonArguments(name: String, fields: Fields) -> [String] {
        module + ["add-person"] + options(fields, clearing: false) + ["--", name]
    }
    static func editArguments(key: String, name: String? = nil, fields: Fields) -> [String] {
        module + ["edit"] + (name.map { ["--name=\($0)"] } ?? []) + options(fields, clearing: true) + ["--", key]
    }
    static func addFactArguments(text: String) -> [String] { module + ["add-fact", "--", text] }
    static func removeArguments(key: String) -> [String] { module + ["remove", "--", key] }
    static var clearArguments: [String] { module + ["clear"] }
    static func enableArguments(_ on: Bool) -> [String] { module + [on ? "enable" : "disable"] }

    static func options(_ f: Fields, clearing: Bool) -> [String] {
        var out: [String] = []
        if let aliases = f.aliases {
            if aliases.isEmpty, clearing { out.append("--no-aliases") }
            out += aliases.map { "--alias=\($0)" }
        }
        for (key, value) in [("email", f.email), ("handle", f.handle), ("phone", f.phone), ("org", f.org), ("notes", f.notes)] {
            guard let value, clearing || !value.isEmpty else { continue }
            out.append("--\(key)=\(value)")
        }
        return out
    }
}

/// Settings > Memory: runs the brain's `memory --json` with its own Python
/// (the bundled one first), off the main thread, and keeps what it answered,
/// like AppNotesModel. The app's Memory switch (companion.memoryEnabled) is
/// sent to the brain with memory.set; `setEnabled` here only pauses the book.
final class MemoryModel: ObservableObject {
    @Published private(set) var answer = MemoryBookCommand.Answer.empty
    @Published private(set) var error: String?
    @Published private(set) var working = false
    private let work = DispatchQueue(label: "ai.workforme.memory-book")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    var people: [MemoryBookCommand.Person] { answer.people }
    var facts: [MemoryBookCommand.Fact] { answer.facts }
    var isEmpty: Bool { answer.people.isEmpty && answer.facts.isEmpty }

    func refresh() { run(MemoryBookCommand.listArguments) }
    func addPerson(name: String, fields: MemoryBookCommand.Fields, done: @escaping (Bool) -> Void = { _ in }) {
        run(MemoryBookCommand.addPersonArguments(name: name, fields: fields), done: done)
    }
    func edit(id: String, name: String? = nil, fields: MemoryBookCommand.Fields, done: @escaping (Bool) -> Void = { _ in }) {
        run(MemoryBookCommand.editArguments(key: id, name: name, fields: fields), done: done)
    }
    func addFact(_ text: String, done: @escaping (Bool) -> Void = { _ in }) {
        run(MemoryBookCommand.addFactArguments(text: text), done: done)
    }
    func remove(id: String) { run(MemoryBookCommand.removeArguments(key: id)) }
    func clear() { run(MemoryBookCommand.clearArguments) }
    func setEnabled(_ on: Bool) { run(MemoryBookCommand.enableArguments(on)) }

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
            let got = runner.run(arguments, timeout: 30).flatMap(MemoryBookCommand.parse)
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
