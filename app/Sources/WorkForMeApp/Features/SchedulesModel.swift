import Combine
import Foundation
import WorkForMeCore

/// What `workforme schedules --json` prints (src/workforme/feature_cli.py):
/// the outcome, whether scheduled tasks are on, the Mac's time zone, the
/// schedule the command touched and every schedule. Off by default.
enum Schedules {
    struct Run: Decodable, Equatable, Hashable {
        var at: String
        var outcome: String  // started, done, stopped, waiting, missed, failed...
        var detail: String
    }

    struct Item: Decodable, Equatable, Identifiable, Hashable {
        var id: String
        var task: String
        var when: String  // "Weekdays at 9:00", "Every 2 hours", "Once, Friday 18 Dec at 16:00"
        var paused: Bool
        var next: String?  // ISO 8601 UTC, nil while paused or when a one-time run is past
        var last: Run?
        var history: [Run]

        var nextDate: Date? { next.flatMap(Schedules.date) }
    }

    struct Answer: Decodable, Equatable {
        var ok: Bool
        var error: String?
        var enabled: Bool
        var zone: String?
        var item: Item?
        var items: [Item]

        static let empty = Answer(ok: true, error: nil, enabled: false, zone: nil, item: nil, items: [])
    }

    static let module = ["-m", "workforme.cli", "schedules", "--json"]
    static var listArguments: [String] { module + ["list"] }
    // "--" ends the options: a phrase or id that starts with "-" is still
    // read as the phrase or the id.
    static func addArguments(phrase: String) -> [String] { module + ["add", "--", phrase] }
    static func arguments(_ verb: String, id: String) -> [String] { module + [verb, "--", id] }
    static func enableArguments(_ on: Bool) -> [String] { module + [on ? "enable" : "disable"] }

    static func date(_ iso: String) -> Date? {
        ISO8601DateFormatter().date(from: iso)
    }
}

/// Settings > Schedules: lists, adds, pauses, runs and removes schedules
/// through the brain's command. The brain runs them (only while on, only
/// when Work For Me is idle and the user is not typing); this only edits.
final class SchedulesModel: ObservableObject {
    @Published private(set) var answer = Schedules.Answer.empty
    @Published private(set) var error: String?
    @Published private(set) var working = false
    private let work = DispatchQueue(label: "ai.workforme.schedules")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    func refresh() { run(Schedules.listArguments) }
    /// "every weekday at 9, clear my inbox", "in 20 minutes, check the build"...
    func add(_ phrase: String, done: @escaping (Bool) -> Void = { _ in }) {
        run(Schedules.addArguments(phrase: phrase), done: done)
    }
    func setEnabled(_ on: Bool) { run(Schedules.enableArguments(on)) }
    func pause(_ id: String) { run(Schedules.arguments("pause", id: id)) }
    func resume(_ id: String) { run(Schedules.arguments("resume", id: id)) }
    func runNow(_ id: String) { run(Schedules.arguments("run-now", id: id)) }
    func remove(_ id: String) { run(Schedules.arguments("remove", id: id)) }

    private func run(_ arguments: [String], done: @escaping (Bool) -> Void = { _ in }) {
        guard !working else { return }
        working = true
        let started = BrainCLI.run(arguments, as: Schedules.Answer.self, appPath: appPath, queue: work) { [weak self] got in
            guard let self else { return }
            self.working = false
            if let got {
                self.answer = got
                self.error = got.ok ? nil : got.error
            } else {
                self.error = BrainCLI.noAnswer
            }
            done(got?.ok == true)
        }
        if !started {
            working = false
            error = BrainLaunch.notInstalledMessage
            done(false)
        }
    }
}
