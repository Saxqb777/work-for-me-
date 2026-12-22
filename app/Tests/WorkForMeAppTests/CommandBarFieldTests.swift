import AppKit
import SwiftUI
import Testing
@testable import WorkForMeApp

/// The job field wraps a long job to a second line. A field that wraps must
/// still send the job on Return instead of starting a new line.
@MainActor
@Test func returnSendsALongJobFromTheCommandBar() async throws {
    _ = NSApplication.shared
    let state = onboardingState()
    state.autoStartBrain = true
    state.brainURL = "ws://127.0.0.1:8765/v1/session"
    state.ensureBrain = { _, _ in }  // no brain is started
    let job = "open teams and download the report and open claude and give it to this chat and ask for a summary"
    state.draft = job
    var sent = 0
    let window = NSWindow(contentViewController: NSHostingController(rootView: CommandBarView(state: state, submitted: { sent += 1 })))
    defer { window.orderOut(nil) }
    window.layoutIfNeeded()

    func field(in view: NSView) -> NSTextField? {
        if let f = view as? NSTextField, f.isEditable { return f }
        for v in view.subviews { if let f = field(in: v) { return f } }
        return nil
    }
    let input = try #require(window.contentView.flatMap(field(in:)))
    #expect(window.makeFirstResponder(input))
    let editor = try #require(input.currentEditor())
    editor.doCommand(by: #selector(NSResponder.insertNewline(_:)))
    for _ in 0..<50 where sent == 0 { try await Task.sleep(nanoseconds: 20_000_000) }

    #expect(sent == 1)
    #expect(state.pendingText.map(\.text) == [job] && state.draft.isEmpty)
}
