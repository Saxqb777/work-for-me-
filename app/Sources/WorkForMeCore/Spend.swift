import Foundation

/// What Claude costs, as the app shows it. The brain does the counting
/// (src/workforme/spend.py) and sends the numbers in `spend.updated`; here
/// they only become words. Pure, so every line is testable.
public enum Spend {
    /// The day's limit before the next step asks first (Settings > Models).
    public static let defaultCap: Double = 5
    /// The choices in Settings; 0 is no cap.
    public static let caps: [Double] = [1, 2, 5, 10, 20, 50, 0]

    /// "$1.20", "4¢", "under 1¢": the same words the brain uses.
    public static func money(_ usd: Double) -> String {
        guard usd.isFinite, usd > 0 else { return "0¢" }
        if usd >= 0.995 { return String(format: "$%.2f", usd) }
        return usd >= 0.01 ? "\(Int((usd * 100).rounded()))¢" : "under 1¢"
    }

    /// An estimate reads as one: "≈ 4¢".
    public static func about(_ usd: Double) -> String {
        usd > 0 && usd < 0.01 ? money(usd) : "≈ \(money(usd))"
    }

    /// "Claude Sonnet · ≈ 4¢": who did the job and what it cost; nil when
    /// neither is known (another provider, or a job from before this).
    public static func line(model: String?, usd: Double?) -> String? {
        let parts = [model, usd.map(about)].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// "≈ 42¢ of $5.00 today", or "≈ 42¢ today" without a cap.
    public static func today(_ usd: Double, cap: Double) -> String {
        about(usd) + (cap > 0 ? " of \(money(cap))" : "") + " today"
    }

    /// A cap in the Settings menu: "$5 a day", "No cap".
    public static func capTitle(_ usd: Double) -> String {
        guard usd > 0 else { return "No cap" }
        return (usd == usd.rounded() ? "$\(Int(usd))" : money(usd)) + " a day"
    }
}

/// The models offered for a Claude key: Auto first, then one locked model.
public enum ClaudeModels {
    public struct Choice: Equatable, Sendable {
        public let id: String  // the model part of the brain's spec
        public let title: String
        public let note: String
    }

    public static let auto = "auto"
    public static let choices: [Choice] = [
        .init(id: auto, title: "Claude (Auto)",
              note: "Small jobs start on Haiku, longer ones on Sonnet. If a step keeps failing, the rest of the job moves up a model."),
        .init(id: "claude-haiku-5-5", title: "Always Haiku", note: "The quickest and cheapest. Can get lost in long jobs."),
        .init(id: "claude-sonnet-5-6", title: "Always Sonnet", note: "Good at long jobs across several apps."),
        .init(id: "claude-opus-5-6", title: "Always Opus", note: "The most careful, and the most expensive."),
    ]

    /// The choices to show, with a model id typed earlier kept as its own entry.
    public static func choices(including model: String) -> [Choice] {
        let m = model.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !m.isEmpty, !choices.contains(where: { $0.id == m }) else { return choices }
        return choices + [.init(id: m, title: m, note: "A model you picked by its id.")]
    }

    public static func note(for model: String) -> String {
        choices(including: model).first { $0.id == model }?.note ?? choices[0].note
    }
}
