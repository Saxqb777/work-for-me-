import Foundation
import Testing
@testable import WorkForMeCore

@Suite struct SpendTests {
    @Test func moneyReadsLikeAReceipt() {
        #expect(Spend.money(0) == "0¢" && Spend.money(.nan) == "0¢")
        #expect(Spend.money(0.004) == "under 1¢")
        #expect(Spend.money(0.038) == "4¢")
        #expect(Spend.money(0.997) == "$1.00" && Spend.money(5) == "$5.00")
        #expect(Spend.about(0.038) == "≈ 4¢" && Spend.about(0.004) == "under 1¢")
    }

    @Test func aJobSaysWhoDidItAndWhatItCost() {
        #expect(Spend.line(model: "Claude Sonnet", usd: 0.038) == "Claude Sonnet · ≈ 4¢")
        #expect(Spend.line(model: "Claude Opus", usd: nil) == "Claude Opus")
        #expect(Spend.line(model: nil, usd: nil) == nil)
    }

    @Test func todaysTotalNamesTheCapOnlyWhenThereIsOne() {
        #expect(Spend.today(0.42, cap: 5) == "≈ 42¢ of $5.00 today")
        #expect(Spend.today(0.42, cap: 0) == "≈ 42¢ today")
        #expect(Spend.capTitle(5) == "$5 a day" && Spend.capTitle(0) == "No cap" && Spend.capTitle(2.5) == "$2.50 a day")
        #expect(Spend.caps.contains(Spend.defaultCap))
    }

    @Test func autoComesFirstAndATypedModelIsKept() {
        #expect(ClaudeModels.choices.first?.id == BrainLaunch.provider(named: "Anthropic").defaultModel)
        #expect(ClaudeModels.choices(including: "auto") == ClaudeModels.choices)
        #expect(ClaudeModels.choices(including: " ") == ClaudeModels.choices)
        #expect(ClaudeModels.choices(including: "claude-opus-5").last?.id == "claude-opus-5")
        #expect(ClaudeModels.note(for: "claude-sonnet-5-6").contains("long jobs"))
    }

    @Test func theCapGoesOutWithTheSession() throws {
        let d = DisplayInfo(id: 1, widthPt: 100, heightPt: 100, scale: 2, originX: 0, originY: 0)
        func sent(_ cap: Double?) throws -> Double? {
            let create = SessionCreate(displays: [d], mode: .background, inputBackend: "ax+pid", dailyCapUSD: cap)
            let obj = try JSONSerialization.jsonObject(with: JSONEncoder().encode(create)) as? [String: Any]
            return obj?["daily_cap_usd"] as? Double
        }
        #expect(try sent(10) == 10)
        #expect(try sent(0) == 0)  // no cap is said out loud, not left out
        #expect(try sent(nil) == nil)
    }
}
