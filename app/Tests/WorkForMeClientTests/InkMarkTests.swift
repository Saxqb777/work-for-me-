import CoreGraphics
import Foundation
import Testing
@testable import WorkForMeClient

/// The ballpoint loop around a click target: it is drawn by the time the
/// companion arrives, stays for the click, then fades and is gone.
@MainActor @Suite(.serialized) struct InkMarkTests {
    @Test func everyActionFlightCirclesItsTarget() throws {
        let m = BuddyModel()
        m.advance(pointer: .zero)
        let target = CGPoint(x: 600, y: 400)
        m.fly(to: target)
        let mark = try #require(m.mark)
        #expect(mark.point == target)
        #expect(mark.landed == nil)
        // Reduce Motion: no flight, the loop is drawn at once (InkMark draws it whole).
        guard !Theme.Motion.reduce, let flight = m.flight else { return }
        let arrive = flight.startTime + flight.duration
        #expect(mark.start + InkMark.drawSeconds <= arrive + 0.001, "the loop is fully drawn when the companion arrives")
        #expect(mark.start >= BuddyModel.now - 1)

        // The flight lands: the click ripple marks it landed, at the frame's time.
        let land = arrive + 0.01
        m.advance(pointer: .zero, now: land)
        #expect(m.mark?.landed == land)

        // Still there during the hold, gone once it has faded.
        let fade = InkMark.fadeStart(try #require(m.mark), landed: land)
        m.advance(pointer: .zero, now: fade - 0.01)
        #expect(m.mark != nil)
        m.advance(pointer: .zero, now: fade + InkMark.fadeSeconds + 0.01)
        #expect(m.mark == nil)
    }

    @Test func aDeclinedPreviewTakesItsLoopBack() {
        let m = BuddyModel()
        m.advance(pointer: .zero)
        m.preview(to: CGPoint(x: 300, y: 200))
        #expect(m.mark != nil)
        m.cancelPreview(pointer: .zero)
        #expect(m.mark == nil)
    }

    @Test func thePreviewAndTheLineShareOneLoop() throws {
        let m = BuddyModel()
        m.advance(pointer: .zero)
        let target = CGPoint(x: 300, y: 200)
        m.preview(to: target)
        let first = try #require(m.mark)
        m.fly(to: CGPoint(x: 301, y: 201))  // the line itself, a point away
        #expect(m.mark == first)
    }

    @Test func drawingWithThePenLeavesNoLoop() {
        let m = BuddyModel()
        m.advance(pointer: .zero)
        _ = m.trace([CGPoint(x: 100, y: 100), CGPoint(x: 200, y: 100)], duration: 0.5)
        #expect(m.mark == nil)
    }

    @Test func theLoopIsALoop() {
        // Closed enough to read as a circle: it overshoots its start.
        let p = InkMark.loop(center: CGPoint(x: 50, y: 50), progress: 1)
        let b = p.boundingRect
        #expect(b.width > 40 && b.width < 50)
        #expect(b.height > 28 && b.height < 36)
        #expect(InkMark.loop(center: .zero, progress: 0.5).boundingRect.width < b.width)
    }
}
