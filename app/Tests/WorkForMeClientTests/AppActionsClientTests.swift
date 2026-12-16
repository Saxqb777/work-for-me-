import Foundation
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore

/// App actions in the executor (AppActions.swift): nothing here runs a real
/// script, opens a URL or starts a Shortcut; `performAction` is stubbed.
@Suite struct AppActionsClientTests {
    let pause = Command.action(AppAction(name: "music.pause"))

    @Test func guideNeverRunsAnAction() {
        let ex = Executor(mode: .guide, poster: RecordingPoster())
        var ran = 0
        ex.performAction = { _, _ in ran += 1; return nil }
        let out = ex.execute(pause, mapping: nil)
        #expect(!out.ok && out.error == Executor.guideRefusal && ran == 0)
    }

    @Test func dryRunChecksAndReportsOnly() {
        let ex = Executor(mode: .dryRun, poster: RecordingPoster())
        var ran = 0
        ex.performAction = { _, _ in ran += 1; return nil }
        let out = ex.execute(pause, mapping: nil)
        #expect(out.ok && out.via == "dry-run" && out.observed["action"] == "music.pause" && ran == 0)
        // A value the client refuses never gets a plan.
        let bad = ex.execute(.action(AppAction(name: "system.volume", params: ["level": "900"])), mapping: nil)
        #expect(!bad.ok && bad.error?.hasPrefix("action_invalid") == true)
        #expect(ex.execute(.action(AppAction(name: "terminal.run")), mapping: nil).error == "action_unknown")
    }

    @Test func backgroundRunsThePlanWithoutBringingTheAppForward() {
        let ex = Executor(mode: .background, poster: RecordingPoster())
        var plans: [(AppActionPlan, Bool)] = []
        ex.performAction = { plan, activate in plans.append((plan, activate)); return nil }
        let out = ex.execute(.action(AppAction(name: "finder.reveal", params: ["path": "~/Downloads"])), mapping: nil)
        #expect(out.ok && out.via == "workspace" && ex.postedCount == 0)
        #expect(plans.count == 1 && plans[0].1 == false)
        let failed = Executor(mode: .drive, poster: RecordingPoster())
        failed.performAction = { _, activate in activate ? "action_not_found" : nil }
        #expect(failed.execute(pause, mapping: nil).error == "action_not_found")
    }

    @Test func aSessionWithATargetAppRunsOnlyThatAppsActions() {
        let ex = Executor(mode: .background, targetApp: "com.apple.Music", poster: RecordingPoster())
        var ran = 0
        ex.performAction = { _, _ in ran += 1; return nil }
        #expect(ex.execute(pause, mapping: nil).ok)
        #expect(ex.execute(.action(AppAction(name: "system.mute")), mapping: nil).error == "off_target_app")
        #expect(ex.execute(.action(AppAction(name: "spotify.pause")), mapping: nil).error == "off_target_app")
        #expect(ran == 1)
    }

    @Test func scriptErrorsMapToClientErrors() {
        #expect(AppActions.scriptError("execution error: No song matches. (1404)") == "action_not_found")
        #expect(AppActions.scriptError("execution error: Can’t get list \"X\". (-1728)\n") == "action_not_found")
        #expect(AppActions.scriptError("execution error: Not authorized to send Apple events to Mail. (-1743)")
            .hasPrefix("action_not_allowed"))
        #expect(AppActions.scriptError("something else") == "action_failed")
    }

    @MainActor @Test func theClientAdvertisesActions() {
        #expect(ClientSession(config: SessionConfig()).capabilities.contains("actions"))
    }
}
