import Foundation
import WorkForMeClient
import WorkForMeCore

/// Runs one `workforme <feature> --json ...` command with the brain's own
/// Python (the bundled one first), off the main thread, and hands the last
/// JSON line of its output back on the main thread. The brain owns the
/// files; the app only shows them and asks for changes, like AppNotesModel.
enum BrainCLI {
    /// The last line of `output` that starts with "{" (a warning printed
    /// before it is skipped), decoded as `T`, or nil.
    static func lastJSON<T: Decodable>(_ type: T.Type, from output: Data) -> T? {
        let lines = String(decoding: output, as: UTF8.self).split(separator: "\n")
        guard let last = lines.last(where: { $0.hasPrefix("{") }) else { return nil }
        return try? JSONDecoder().decode(T.self, from: Data(last.utf8))
    }

    /// nil when the brain is not installed (the caller shows
    /// BrainLaunch.notInstalledMessage); else runs and calls `done` on main
    /// with the decoded answer, or nil when the brain did not answer.
    static func run<T: Decodable>(_ arguments: [String], as type: T.Type, appPath: String, queue: DispatchQueue,
                                  timeout: Double = 30, done: @escaping (T?) -> Void) -> Bool {
        if let sample {  // `--shot`: sample answers, no brain is run
            let got = sample(arguments).flatMap { lastJSON(T.self, from: Data($0.utf8)) }
            DispatchQueue.main.async { done(got) }
            return true
        }
        guard let cmd = try? BrainLaunch.pythonCommand(
            arguments, install: BrainProcess.readInstall(), bundlePath: appPath,
            uvCandidates: BrainProcess.uvCandidates, exists: { FileManager.default.fileExists(atPath: $0) })
        else { return false }
        let runner = UpdateCheck.Runner(command: cmd)
        queue.async {
            let got = runner.run(arguments, timeout: timeout).flatMap { lastJSON(T.self, from: $0) }
            DispatchQueue.main.async { done(got) }
        }
        return true
    }

    static let noAnswer = "The brain did not answer. Try again in a moment."

    /// Screenshots set this: the JSON line to answer for these arguments.
    nonisolated(unsafe) static var sample: (([String]) -> String?)?
}
