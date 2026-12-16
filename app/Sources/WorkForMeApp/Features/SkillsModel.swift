import Combine
import Foundation
import WorkForMeClient
import WorkForMeCore

/// Settings' skill packs: runs the brain's `skills --json` with its own Python
/// (the bundled one first), off the main thread, and keeps what it answered.
/// The brain ships the packs and stores which are off; this only shows them
/// and turns them on or off. No view here: Settings owns the UI.
final class SkillsModel: ObservableObject {
    @Published private(set) var answer = SkillPacks.Answer(ok: true, error: nil, packs: [], enabled: true)
    @Published private(set) var error: String?
    @Published private(set) var working = false
    private let work = DispatchQueue(label: "ai.workforme.skill-packs")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    var packs: [SkillPacks.Pack] { answer.sorted }

    func refresh() { run(SkillPacks.listArguments) }
    func set(_ id: String, enabled: Bool, done: @escaping (Bool) -> Void = { _ in }) {
        run(SkillPacks.setArguments(id: id, enabled: enabled), done: done)
    }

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
            let got = runner.run(arguments, timeout: 30).flatMap(SkillPacks.parse)
            DispatchQueue.main.async {
                guard let self else { return }
                self.working = false
                if let got {
                    // A refused change still lists the packs as they are.
                    if !got.packs.isEmpty || got.ok { self.answer = got }
                    self.error = got.ok ? nil : got.error
                } else {
                    self.error = "The brain did not answer. Try again in a moment."
                }
                done(got?.ok == true)
            }
        }
    }
}
