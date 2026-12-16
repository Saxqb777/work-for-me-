import Combine
import Foundation
import WorkForMeClient
import WorkForMeCore

/// The browser extension's pairings (clients/browser-extension). The brain
/// keeps them (its `browser` command, src/workforme/browser/store.py); Settings
/// shows them, makes a one-time pairing code and unpairs, through that command
/// with `--json`. No UI here: a view reads `answer`, `error` and `working`.
enum BrowserLink {
    /// One paired browser. `connected`: it talked to the brain in the last
    /// 75 seconds. Times are Unix seconds.
    struct Device: Decodable, Equatable, Identifiable {
        var id: String
        var name: String
        var paired_at: Double
        var last_seen: Double
        var connected: Bool
    }

    struct Pairing: Decodable, Equatable {
        var expires_in: Int
    }

    /// What `browser --json` prints. `code` ("ABCD-EFGH") only right after
    /// `pair`; `removed` only after `unpair`.
    struct Answer: Decodable, Equatable {
        var ok: Bool
        var error: String?
        var code: String?
        var expires_in: Int?
        var removed: Int?
        var devices: [Device]
        var pairing: Pairing?

        static let empty = Answer(ok: true, error: nil, code: nil, expires_in: nil, removed: nil, devices: [], pairing: nil)
    }

    /// The last JSON line of the tool's output (a warning printed before it is skipped), or nil.
    static func parse(_ output: Data) -> Answer? {
        let lines = String(decoding: output, as: UTF8.self).split(separator: "\n")
        guard let last = lines.last(where: { $0.hasPrefix("{") }) else { return nil }
        return try? JSONDecoder().decode(Answer.self, from: Data(last.utf8))
    }

    static let module = ["-m", "workforme.cli", "browser", "--json"]
    static var statusArguments: [String] { module + ["status"] }
    static var pairArguments: [String] { module + ["pair"] }
    static var cancelArguments: [String] { module + ["cancel"] }
    // "--" ends the options: an id that starts with "-" is still an id.
    static func unpairArguments(device: String?) -> [String] {
        device.map { module + ["unpair", "--", $0] } ?? module + ["unpair"]
    }
}

/// Runs the brain's `browser --json` with its own Python (the bundled one
/// first), off the main thread, and keeps what it answered. Mirrors
/// AppNotesModel.
final class BrowserModel: ObservableObject {
    @Published private(set) var answer = BrowserLink.Answer.empty
    @Published private(set) var error: String?
    @Published private(set) var working = false
    /// The code to type into the extension, until it is used, cancelled or expires.
    @Published private(set) var code: String?
    private let work = DispatchQueue(label: "ai.workforme.browser")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    func refresh() { run(BrowserLink.statusArguments) }
    func pair() { run(BrowserLink.pairArguments) }
    func cancel() { run(BrowserLink.cancelArguments) }
    func unpair(device: String? = nil) { run(BrowserLink.unpairArguments(device: device)) }

    private func run(_ arguments: [String]) {
        guard !working else { return }
        guard let cmd = try? BrainLaunch.pythonCommand(
            arguments, install: BrainProcess.readInstall(), bundlePath: appPath,
            uvCandidates: BrainProcess.uvCandidates, exists: { FileManager.default.fileExists(atPath: $0) })
        else {
            error = BrainLaunch.notInstalledMessage
            return
        }
        working = true
        let runner = UpdateCheck.Runner(command: cmd)
        work.async { [weak self] in
            let got = runner.run(arguments, timeout: 30).flatMap(BrowserLink.parse)
            DispatchQueue.main.async {
                guard let self else { return }
                self.working = false
                guard let got else {
                    self.error = "The brain did not answer. Try again in a moment."
                    return
                }
                self.answer = got
                self.error = got.ok ? nil : got.error
                // A new code replaces the old one; no code waiting means none to show.
                if let code = got.code {
                    self.code = code
                } else if got.pairing == nil {
                    self.code = nil
                }
            }
        }
    }
}
