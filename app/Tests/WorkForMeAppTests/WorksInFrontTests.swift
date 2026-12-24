import Foundation
import Testing
@testable import WorkForMeApp
@testable import WorkForMeClient
@testable import WorkForMeCore

/// Working in front of you, with the mouse, is the everyday way.
@MainActor
@Suite(.serialized) struct WorksInFrontTests {
    func app(_ saved: [String: Any]) -> (AppState, UserDefaults) {
        let suite = "ai.workforme.app.front-tests"
        let store = UserDefaults(suiteName: suite)!
        store.removePersistentDomain(forName: suite)
        saved.forEach { store.set($0.value, forKey: $0.key) }
        return (AppState(store: store), store)
    }

    @Test func aNewMacAndAnOlderOneWorkInFront() {
        for saved in [[:], ["mode": "background"], ["mode": "background", "driveConsent": false]] as [[String: Any]] {
            let (state, _) = app(saved)
            #expect(state.mode == .drive && state.driveConsent && state.effectiveMode == .drive)
            #expect(state.pointerTolerance == .assistive, "a nudge does not stop a job")
        }
    }

    @Test func whatYouPickedStays() {
        #expect(app(["mode": "guide"]).0.mode == .guide)
        #expect(app(["mode": "dry-run"]).0.mode == .dryRun)
        #expect(app(["pointerTolerance": "sensitive"]).0.pointerTolerance == .sensitive)
        // Moved once: after that, behind the windows is your choice.
        let (first, store) = app([:])
        first.mode = .background
        #expect(AppState(store: store).mode == .background)
    }

    @Test func theMouseSwitchPicksTheWay() {
        let (state, _) = app([:])
        state.driveConsent = false
        #expect(state.mode == .background)
        state.driveConsent = true
        #expect(state.mode == .drive)
        state.mode = .guide
        state.driveConsent = false
        #expect(state.mode == .guide)
    }

    @Test func theModesAreNamedByWhatYouSee() {
        #expect(InputMode.shown.map(\.title) == ["Do it", "In background", "Show me", "Practice"])
    }
}
