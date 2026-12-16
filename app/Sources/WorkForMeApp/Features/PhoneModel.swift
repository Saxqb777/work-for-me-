import Combine
import Foundation
import WorkForMeCore

/// What `workforme phone --json` prints (src/workforme/feature_cli.py): on
/// or off, where the brain listens, the certificate fingerprint to check on
/// the phone, a fresh pairing code (only right after `pair`) and the paired
/// phones. Never a token. Off by default.
enum Phone {
    struct Device: Decodable, Equatable, Identifiable, Hashable {
        var id: String
        var name: String
        var created: String?
        var last_seen: String?
    }

    struct Answer: Decodable, Equatable {
        var ok: Bool
        var error: String?
        var enabled: Bool
        var preview: Bool
        var port: Int?
        var listening: Bool
        var url: String?
        var fingerprint: String?
        var pair_code: String?  // 8 digits, good for one phone for 5 minutes
        var pair_url: String?  // the address with #pair=CODE: show it as a QR code
        var pairing_expires: String?
        var devices: [Device]
        var last_used: String?
        var brain_error: String?

        static let empty = Answer(ok: true, error: nil, enabled: false, preview: false, port: nil, listening: false,
                                  url: nil, fingerprint: nil, pair_code: nil, pair_url: nil, pairing_expires: nil,
                                  devices: [], last_used: nil, brain_error: nil)

        /// "1234 5678": easier to read off the screen.
        var spacedCode: String? {
            guard let c = pair_code, c.count == 8 else { return pair_code }
            return String(c.prefix(4)) + " " + String(c.suffix(4))
        }
    }

    static let module = ["-m", "workforme.cli", "phone", "--json"]
    static var statusArguments: [String] { module + ["status"] }
    static func enableArguments(_ on: Bool) -> [String] { module + [on ? "enable" : "disable"] }
    static var pairArguments: [String] { module + ["pair"] }
    static func revokeArguments(id: String) -> [String] { module + ["revoke", "--", id] }
    static var revokeAllArguments: [String] { module + ["revoke-all"] }
    static func previewArguments(_ on: Bool) -> [String] { module + ["preview", on ? "on" : "off"] }
}

/// Settings > Phone remote: turns it on and off, shows a pairing code and
/// the paired phones, revokes them, and turns the screen preview on or off.
/// The brain serves the page and checks every request; this only edits
/// phone.json through the brain's command.
final class PhoneModel: ObservableObject {
    @Published private(set) var answer = Phone.Answer.empty
    @Published private(set) var error: String?
    @Published private(set) var working = false
    private let work = DispatchQueue(label: "ai.workforme.phone")
    private let appPath: String

    init(appPath: String = Bundle.main.bundleURL.path) {
        self.appPath = appPath
    }

    func refresh() { run(Phone.statusArguments) }
    func setEnabled(_ on: Bool) { run(Phone.enableArguments(on)) }
    /// A new code; the answer's pair_code and pair_url hold it until the next refresh.
    func pair() { run(Phone.pairArguments) }
    func revoke(_ id: String) { run(Phone.revokeArguments(id: id)) }
    func revokeAll() { run(Phone.revokeAllArguments) }
    func setPreview(_ on: Bool) { run(Phone.previewArguments(on)) }

    private func run(_ arguments: [String]) {
        guard !working else { return }
        working = true
        let started = BrainCLI.run(arguments, as: Phone.Answer.self, appPath: appPath, queue: work) { [weak self] got in
            guard let self else { return }
            self.working = false
            if let got {
                self.answer = got
                self.error = got.ok ? nil : got.error
            } else {
                self.error = BrainCLI.noAnswer
            }
        }
        if !started {
            working = false
            error = BrainLaunch.notInstalledMessage
        }
    }
}
