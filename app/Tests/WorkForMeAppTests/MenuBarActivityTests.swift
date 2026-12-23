import AppKit
import WorkForMeClient
import Testing
@testable import WorkForMeApp

@Test func connectedRestingLabelWithClosedMicShowsIdle() {
    let activity = MenuBarActivity(label: BuddyState(label: "Listening"), microphoneOpen: false)
    #expect(activity.displayLabel == .idle)
    #expect(!activity.isActive)
}

/// Switched on and nothing asked: it listens, and nothing leaves the Mac.
@Test(arguments: [BuddyState.idle, .listening])
func openMicShowsListeningAndSendsNothing(label: BuddyState) {
    let activity = MenuBarActivity(label: label, microphoneOpen: true)
    #expect(activity.displayLabel == .listening)
    #expect(!activity.isActive)
    #expect(MenuBarActivity(label: label, microphoneOpen: true, live: true).isActive)
}

@Test(arguments: [BuddyState.thinking, .working, .waiting])
func tasksKeepTheirStatusWhetherTheMicIsOpenOrNot(label: BuddyState) {
    for open in [false, true] {
        let activity = MenuBarActivity(label: label, microphoneOpen: open)
        #expect(activity.displayLabel == label)
        #expect(activity.isActive)
    }
}

@Test func pausedKeepsItsLabel() {
    #expect(MenuBarActivity(label: .paused, microphoneOpen: false).displayLabel == .paused)
    #expect(!MenuBarActivity(label: .paused, microphoneOpen: true).isActive)
}

/// The icon says on or off at a glance: the share of it that is inked.
@MainActor
@Test func theMenuBarIconLooksDifferentInEveryState() throws {
    func ink(on: Bool, working: Bool) throws -> Double {
        let image = StatusIcon.image(on: on, working: working)
        #expect(image.isTemplate)
        let side = 36
        let rep = try #require(NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8,
                                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        image.draw(in: NSRect(x: 0, y: 0, width: side, height: side))
        NSGraphicsContext.current?.flushGraphics()
        var sum = 0.0
        for x in 0..<side { for y in 0..<side { sum += Double(rep.colorAt(x: x, y: y)?.alphaComponent ?? 0) } }
        return sum / Double(side * side)
    }
    let off = try ink(on: false, working: false), on = try ink(on: true, working: false)
    let offJob = try ink(on: false, working: true), onJob = try ink(on: true, working: true)
    #expect(off > 0.05 && on > off * 1.6)  // filled in, not just an outline
    #expect(offJob > off + 0.02)  // a dot in the empty loop
    #expect(onJob < on - 0.02 && onJob > offJob)  // the dot is left out of the ink
}
