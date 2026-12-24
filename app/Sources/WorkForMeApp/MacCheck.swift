import AppKit
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// "Check my Mac": a few small real jobs, one after the other, the way you
/// would give them, and how long each took. Made to be sent as a picture: it
/// shows no names, no keys and nothing that was on the screen.
@MainActor
final class MacCheck: ObservableObject {
    enum Item: String, CaseIterable, Identifiable {
        case permissions, picture, brain, hears, opens, looks, works
        var id: String { rawValue }

        var title: String {
            switch self {
            case .permissions: return "Allowed to see, press and listen"
            case .picture: return "Takes a picture of the screen"
            case .brain: return "Its brain is running"
            case .hears: return "Understands \u{201C}Open Calculator\u{201D}"
            case .opens: return "Opens Calculator"
            case .looks: return "Claude looks at the screen"
            case .works: return "Claude does 12 \u{00D7} 12 in Calculator"
            }
        }
    }

    struct Outcome: Equatable {
        enum Kind: Equatable { case ok, failed, skipped }
        var kind: Kind
        var seconds: Double?
        var note: String?

        static func ok(_ seconds: Double? = nil, _ note: String? = nil) -> Outcome { Outcome(kind: .ok, seconds: seconds, note: note) }
        static func failed(_ note: String, _ seconds: Double? = nil) -> Outcome { Outcome(kind: .failed, seconds: seconds, note: note) }
        static func skipped(_ note: String) -> Outcome { Outcome(kind: .skipped, note: note) }
    }

    struct Row: Identifiable, Equatable {
        let item: Item
        var running = false
        var outcome: Outcome?
        var id: String { item.rawValue }
    }

    @Published private(set) var rows = Item.allCases.map { Row(item: $0) }
    @Published private(set) var running = false
    /// It ran to the end: when.
    @Published private(set) var finished: Date?
    /// Where one Claude step spends its time.
    @Published private(set) var perStep: String?
    @Published private(set) var cost: Double?
    /// This Mac, macOS, the app and the model, on two lines.
    let facts: [String]
    /// All rows are done or it was stopped: the window comes to the front again.
    var ended: () -> Void = {}

    private let work: MacCheckWork
    private var task: Task<Void, Never>?

    init(work: MacCheckWork, facts: [String] = MacFacts.lines()) {
        self.work = work
        self.facts = facts
    }

    /// For screenshots.
    init(rows: [Row], running: Bool, perStep: String?, cost: Double?, facts: [String]) {
        work = NoCheckWork()
        self.facts = facts
        self.rows = rows
        self.running = running
        self.perStep = perStep
        self.cost = cost
        finished = running ? nil : Date()
    }

    func start() {
        guard !running else { return }
        running = true
        task = Task { await self.go() }
    }

    /// Stops the row in hand; what was changed is still put back.
    func stop() { task?.cancel() }

    func go() async {
        running = true
        finished = nil
        perStep = nil
        cost = nil
        rows = Item.allCases.map { Row(item: $0) }
        await work.begin()
        for i in rows.indices {
            if Task.isCancelled { break }
            rows[i].running = true
            let out: Outcome
            if let why = blocked(rows[i].item) { out = .skipped(why) } else { out = await work.run(rows[i].item) }
            rows[i].running = false
            if Task.isCancelled { break }
            rows[i].outcome = out
        }
        let done = !Task.isCancelled
        await work.tidy()
        perStep = Self.perStep(work.steps)
        cost = work.cost
        finished = done ? Date() : nil
        running = false
        task = nil
        ended()
    }

    private func passed(_ item: Item) -> Bool { rows.first { $0.item == item }?.outcome?.kind == .ok }

    /// A row that cannot work without an earlier one says so instead of failing too.
    private func blocked(_ item: Item) -> String? {
        switch item {
        case .permissions, .picture, .brain: return nil
        case .hears, .opens, .looks, .works:
            if !passed(.permissions) { return "Needs the permissions first." }
            if !passed(.brain) { return "Needs the brain first." }
            if item == .works, !passed(.looks) { return "Claude has to answer first." }
            return nil
        }
    }

    /// "All 7 worked." or how many did not.
    var verdict: String? {
        guard finished != nil else { return nil }
        let bad = rows.filter { $0.outcome?.kind == .failed }.count, left = rows.filter { $0.outcome?.kind == .skipped }.count
        if bad == 0, left == 0 { return "All \(rows.count) worked." }
        let parts = [bad > 0 ? "\(bad) did not work" : nil, left > 0 ? "\(left) left out" : nil].compactMap { $0 }
        return parts.joined(separator: ", ") + "."
    }

    /// The average over the steps that asked Claude, biggest part first.
    static func perStep(_ steps: [Step]) -> String? {
        let asked = steps.filter { ($0.think ?? 0) > 0 }
        guard !asked.isEmpty else { return nil }
        func average(_ part: (Step) -> Double) -> Double { asked.map(part).reduce(0, +) / Double(asked.count) / 1000 }
        let parts: [(String, Double)] = [
            ("thinking", average { $0.think ?? 0 }),
            ("looking", average { ($0.see ?? 0) + ($0.send ?? 0) }),
            ("pressing", average { ($0.act ?? 0) + ($0.app ?? 0) - ($0.waitedMs ?? 0) }),
            ("checking", average { $0.check ?? 0 }),
        ].map { ($0.0, max(0, $0.1)) }
        let total = parts.map(\.1).reduce(0, +)
        let list = parts.sorted { $0.1 > $1.1 }.map { "\($0.0) \(seconds($0.1))" }.joined(separator: ", ")
        return "One Claude step: \(seconds(total)). \(list.prefix(1).uppercased())\(list.dropFirst())."
    }

    static func seconds(_ s: Double) -> String { String(format: s < 10 ? "%.1f s" : "%.0f s", s) }
}

/// What the check does on this Mac. Tests put their own in.
@MainActor
protocol MacCheckWork: AnyObject {
    func begin() async
    func run(_ item: MacCheck.Item) async -> MacCheck.Outcome
    /// Puts everything back; also after a stop.
    func tidy() async
    /// The steps Claude took, with their times, and what they cost.
    var steps: [Step] { get }
    var cost: Double? { get }
}

@MainActor
final class NoCheckWork: MacCheckWork {
    func begin() async {}
    func run(_ item: MacCheck.Item) async -> MacCheck.Outcome { .skipped("") }
    func tidy() async {}
    var steps: [Step] { [] }
    var cost: Double? { nil }
}

/// The Mac, macOS and the app: what decides how fast it can be. No serial
/// number, no name of the Mac or the user.
enum MacFacts {
    static func lines(model: String? = nil) -> [String] {
        let memory = Int((Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824).rounded())
        let v = ProcessInfo.processInfo.operatingSystemVersion
        let mac = [text("hw.model"), text("machdep.cpu.brand_string"), "\(memory) GB"].compactMap { $0 }
        var second = ["macOS \(v.majorVersion).\(v.minorVersion)", "Work For Me \(WorkForMe.version)"]
        if let model { second.append(model) }
        if ProcessInfo.processInfo.isLowPowerModeEnabled { second.append("Low Power Mode is on") }
        return [mac.joined(separator: " \u{00B7} "), second.joined(separator: " \u{00B7} ")]
    }

    private static func text(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 1 else { return nil }
        var bytes = [CChar](repeating: 0, count: size)
        guard sysctlbyname(name, &bytes, &size, nil, 0) == 0 else { return nil }
        return String(cString: bytes)
    }
}

/// The check's window: one slip, a line for each job.
struct MacCheckView: View {
    @ObservedObject var check: MacCheck
    /// Why it cannot start now (a job is running); nil when it can.
    var busy: () -> String? = { nil }
    @ViewState private var why: String?

    static let width: CGFloat = 460

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Check my Mac").font(T.title).foregroundStyle(P.ink).accessibilityAddTraits(.isHeader)
                Text("A few small real jobs, and how long each takes. It says \u{201C}Open Calculator\u{201D} to itself without a sound and uses Calculator. About a minute, about 2\u{00A2}.")
                    .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            }
            .padding(.bottom, 14)
            VStack(spacing: 0) {
                ForEach(check.rows) { row in
                    line(row)
                    if row.item != check.rows.last?.item { Rectangle().fill(P.hairline.opacity(0.7)).frame(height: 1) }
                }
            }
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(P.surface))
            .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).stroke(P.hairline, lineWidth: 0.5))
            if check.perStep != nil || check.finished != nil { result.padding(.top, 12) }
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(check.facts, id: \.self) { Text($0).font(T.caption).foregroundStyle(P.ink3) }
                }
                .textSelection(.enabled)
                Spacer(minLength: 0)
                if check.running {
                    Button("Stop") { check.stop() }.buttonStyle(SecondaryButton())
                } else {
                    Button(check.finished == nil ? "Check now" : "Check again") {
                        why = busy()
                        if why == nil { check.start() }
                    }
                    .buttonStyle(PrimaryButton())
                }
            }
            .padding(.top, 14)
            if let why { Text(why).font(T.callout).foregroundStyle(P.cutaway).padding(.top, 8) }
        }
        .padding(20)
        .frame(width: Self.width)
        .fixedSize(horizontal: false, vertical: true)
        .background(P.surfaceSunken)
    }

    private var result: some View {
        VStack(alignment: .leading, spacing: 3) {
            if let v = check.verdict {
                Text(v + (check.cost.map { " It cost \(Spend.about($0))." } ?? "")).font(T.headline).foregroundStyle(P.ink)
            }
            if let p = check.perStep { Text(p).font(T.callout).foregroundStyle(P.ink2) }
            if check.finished != nil {
                Text("To send it: press \u{21E7}\u{2318}4, then Space, then click this window. The picture is on your Desktop.").font(T.callout).foregroundStyle(P.ink2)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    private func line(_ row: MacCheck.Row) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            StepGlyph(status: Self.status(row)).alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4 }
            VStack(alignment: .leading, spacing: 2) {
                Text(row.item.title).font(T.ticket).foregroundStyle(row.outcome == nil && !row.running ? P.ink3 : P.ink)
                if let note = row.outcome?.note, !note.isEmpty {
                    Text(note).font(T.caption).foregroundStyle(row.outcome?.kind == .failed ? P.cutaway : P.ink3)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            if let s = row.outcome?.seconds {
                Text(MacCheck.seconds(s)).font(T.ticketStrong).foregroundStyle(P.ink)
            } else if row.running {
                ProgressView().controlSize(.mini)
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Self.spoken(row))
    }

    static func status(_ row: MacCheck.Row) -> Step.Status {
        if row.running { return .active }
        switch row.outcome?.kind {
        case .ok: return .done
        case .failed: return .failed
        case .skipped, nil: return .todo
        }
    }

    static func spoken(_ row: MacCheck.Row) -> String {
        let word: String
        switch row.outcome?.kind {
        case .ok: word = "worked"
        case .failed: word = "did not work"
        case .skipped: word = "left out"
        case nil: word = row.running ? "running" : "not checked yet"
        }
        let took = row.outcome?.seconds.map { String(format: ", %.1f seconds", $0) } ?? ""
        return [row.item.title + ": " + word + took, row.outcome?.note].compactMap { $0 }.joined(separator: ". ")
    }
}
