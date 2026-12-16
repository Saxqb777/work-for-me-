import Foundation

/// Skill packs: short built-in notes about one app (Gmail, Slack, Excel ...)
/// that the brain sends the model only while that app is in use. The brain
/// ships and keeps them (its `skills` command, src/workforme/skills.py);
/// Settings lists them and turns each one on or off through that command
/// with `--json`. Turning a pack off never changes a safety rule.
public enum SkillPacks {
    /// One pack as `skills --json` lists it.
    public struct Pack: Decodable, Equatable, Sendable, Identifiable {
        public var id: String
        public var name: String
        public var apps: [String]
        /// A web app (Gmail, Google Sheets): used in a browser when the task names it.
        public var web: Bool
        public var enabled: Bool

        public init(id: String, name: String, apps: [String], web: Bool, enabled: Bool) {
            self.id = id
            self.name = name
            self.apps = apps
            self.web = web
            self.enabled = enabled
        }

        /// Where the pack applies, in plain words, for the row under its name.
        public var whereUsed: String {
            if web { return "In a browser, when the task names \(name)" }
            return apps.isEmpty ? name : apps.joined(separator: ", ")
        }
    }

    /// What `skills --json` prints: the outcome, every pack, and whether the
    /// config sends packs at all (`skill_packs`).
    public struct Answer: Decodable, Equatable, Sendable {
        public var ok: Bool
        public var error: String?
        public var packs: [Pack]
        public var enabled: Bool

        public init(ok: Bool, error: String?, packs: [Pack], enabled: Bool) {
            self.ok = ok
            self.error = error
            self.packs = packs
            self.enabled = enabled
        }

        /// Packs in the order Settings shows them: by name.
        public var sorted: [Pack] {
            packs.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        }
    }

    /// The last JSON line of the tool's output (anything printed before it,
    /// such as a warning, is skipped), or nil.
    public static func parse(_ output: Data) -> Answer? {
        let lines = String(decoding: output, as: UTF8.self).split(separator: "\n")
        guard let last = lines.last(where: { $0.hasPrefix("{") }) else { return nil }
        return try? JSONDecoder().decode(Answer.self, from: Data(last.utf8))
    }

    public static let module = ["-m", "workforme.cli", "skills", "--json"]
    public static var listArguments: [String] { module + ["list"] }
    // "--" ends the options, so an id is always read as the id.
    public static func setArguments(id: String, enabled: Bool) -> [String] {
        module + [enabled ? "enable" : "disable", "--", id]
    }
}
