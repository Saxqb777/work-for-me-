import AppKit
import CoreVideo
import Foundation
import ScreenCaptureKit
import Testing
@testable import WorkForMeClient
@testable import WorkForMeCore

/// A job needs a new picture also of a screen where nothing moves, after a
/// sleep, and after the capture broke. It used to wait for one that
/// never came: "waiting for a fresh frame".
@MainActor
@Suite(.serialized) struct StillScreenTests {
    /// What the capture sent, from any queue.
    final class Box: @unchecked Sendable {
        private let lock = NSLock()
        private var frames: [CapturedFrame] = []
        private var ends: [ScreenCapturer.End] = []
        func add(_ f: CapturedFrame) { lock.withLock { frames.append(f) } }
        func add(_ e: ScreenCapturer.End) { lock.withLock { ends.append(e) } }
        var all: [CapturedFrame] { lock.withLock { frames } }
        var ended: [ScreenCapturer.End] { lock.withLock { ends } }
    }

    /// A capture whose stream never says anything. `picture` is what macOS
    /// answers when asked for one.
    func silent(every: Double = 0.3, _ picture: @escaping () -> CVPixelBuffer?) -> (ScreenCapturer, Box) {
        var o = CaptureOptions()
        o.heartbeat = every
        let box = Box()
        let c = ScreenCapturer(options: o, clock: SessionClock()) { box.add($0) }
        c.fullDisplay = SecureFieldMaskTests.area
        c.display = SecureFieldMaskTests.area
        c.secureFields = { _ in .mask([]) }
        c.onEnd = { box.add($0) }
        c.stillReplaced = true
        c.still = { _, done in
            let pb = picture()
            done(pb, pb == nil ? "SCStreamErrorDomain -3815" : nil)
        }
        return (c, box)
    }

    func wait(_ seconds: Double = 10, for done: () -> Bool) async {
        let end = Date().addingTimeInterval(seconds)
        while !done(), Date() < end { try? await Task.sleep(nanoseconds: 20_000_000) }
    }

    static func grey(_ level: Int32) throws -> CVPixelBuffer {
        let pb = try SecureFieldMaskTests.white()
        CVPixelBufferLockBaseAddress(pb, [])
        memset(CVPixelBufferGetBaseAddress(pb), level, CVPixelBufferGetBytesPerRow(pb) * CVPixelBufferGetHeight(pb))
        CVPixelBufferUnlockBaseAddress(pb, [])
        return pb
    }

    @Test func picturesKeepComingWhileNothingMoves() async throws {
        let white = try SecureFieldMaskTests.white()
        let (c, box) = silent { white }
        c.need(true, now: true)
        c.startTicking()
        await wait { box.all.count >= 4 }
        c.stop()
        let frames = box.all
        try #require(frames.count >= 4)
        #expect(frames.map(\.seq) == Array(1...UInt32(frames.count)))
        #expect(zip(frames, frames.dropFirst()).allSatisfy { ($0.captured ?? 0) < ($1.captured ?? 0) })
        #expect(frames.dropFirst().allSatisfy { $0.changedRect == [] }, "the same picture: nothing to check again")
        #expect(box.ended.isEmpty, "a still screen is not a broken one")
    }

    @Test func oneAskedForComesAtOnce() async throws {
        let white = try SecureFieldMaskTests.white()
        let (c, box) = silent(every: 60) { white }
        c.startTicking()
        c.need(true, now: true)
        await wait(3) { !box.all.isEmpty }
        #expect(box.all.count == 1)
        c.need(true)
        try await Task.sleep(nanoseconds: 700_000_000)
        #expect(box.all.count == 1, "and only one")
        c.stop()
    }

    @Test func nothingIsTakenAfterAStop() async throws {
        let white = try SecureFieldMaskTests.white()
        let (c, box) = silent { white }
        c.startTicking()
        c.stop()
        c.need(true, now: true)
        try await Task.sleep(nanoseconds: 600_000_000)
        #expect(box.all.isEmpty && box.ended.isEmpty)
    }

    /// The stream was faster: its pixels are newer, so the late one is dropped.
    @Test func aPictureOlderThanTheStreamIsDropped() throws {
        let white = try SecureFieldMaskTests.white()
        let (c, box) = silent { white }
        c.queue.sync {
            c.streamAt = 5
            c.took(white, why: nil, area: SecureFieldMaskTests.area, asked: 4.9)
        }
        #expect(box.all.isEmpty)
        c.queue.sync { c.took(white, why: nil, area: SecureFieldMaskTests.area, asked: 5.1) }
        #expect(box.all.count == 1 && box.all.first?.captured == 5.1)
    }

    /// Password fields are hidden in these pictures too, or nothing goes out.
    @Test func passwordFieldsAreHiddenInThemToo() throws {
        let white = try SecureFieldMaskTests.white()
        let (c, box) = silent { white }
        c.secureFields = { _ in .hold(.noBounds) }
        c.queue.sync { c.took(white, why: nil, area: SecureFieldMaskTests.area, asked: 1) }
        #expect(box.all.isEmpty)
        c.secureFields = { _ in .mask([SecureFieldMaskTests.field]) }
        c.queue.sync { c.took(white, why: nil, area: SecureFieldMaskTests.area, asked: 2) }
        let frame = try #require(box.all.first)
        #expect(MaskTests.luma(frame.jpeg).px[20 * 160 + 60] < 10)
    }

    /// The screen moves and the stream says nothing: it died in a sleep.
    @Test func aSilentStreamOverAMovingScreenIsBroken() async throws {
        var level: Int32 = 0
        let shades = try (0..<6).map { try Self.grey(Int32($0) * 45) }
        let (c, box) = silent {
            level += 1
            return shades[Int(level) % 6]
        }
        c.need(true, now: true)
        c.startTicking()
        await wait { !box.ended.isEmpty }
        #expect(box.ended == [.broken("the stream went silent")])
        try await Task.sleep(nanoseconds: 600_000_000)
        #expect(box.ended.count == 1, "said once")
        #expect(box.all.count >= 2, "the pictures it took are used all the same")
        c.stop()
    }

    @Test func noPictureAtAllIsBroken() async {
        let (c, box) = silent { nil }
        c.need(true, now: true)
        c.startTicking()
        await wait { !box.ended.isEmpty }
        #expect(box.ended.count == 1 && box.all.isEmpty)
        c.stop()
    }

    @Test func theUsersOwnStopIsTold() {
        #expect(ScreenCapturer.userStopped(NSError(domain: SCStreamErrorDomain, code: -3817)))
        #expect(!ScreenCapturer.userStopped(NSError(domain: SCStreamErrorDomain, code: -3815)))
        #expect(!ScreenCapturer.userStopped(NSError(domain: "Other", code: -3817)))
    }

    // MARK: The session starts it again

    func session() -> (ClientSession, () -> [ErrorEvent]) {
        var cfg = SessionConfig()
        cfg.captureMode = .screen
        cfg.inputTap = false
        let s = ClientSession(config: cfg)
        s.brainVerified = true
        s.startSource = { _ in }  // never touches the screen
        s.mayCapture = { true }
        final class Errors { var all: [ErrorEvent] = [] }
        let errors = Errors()
        s.events.error = { errors.all.append($0) }
        return (s, { errors.all })
    }

    @Test func aBrokenCaptureIsReplacedAndTheNumbersGoOn() async throws {
        let (s, errors) = session()
        s.startCapture()
        let first = try #require(s.capturer)
        s.lastFrameSeq = 17
        first.onEnd?(.broken("test"))
        await wait { s.capturer !== first }
        #expect(first.stopped)
        #expect(s.capturer?.seq == 17 && s.capturing, "the brain takes only higher numbers")
        #expect(errors().isEmpty, "it repairs itself: nothing to tell")
        // A word from the old one changes nothing any more.
        let second = s.capturer
        first.onEnd?(.broken("late"))
        try await Task.sleep(nanoseconds: 500_000_000)
        #expect(s.capturer === second)
        s.close()
    }

    @Test func aJobThatWaitsTooLongGetsANewCapture() async throws {
        let (s, _) = session()
        s.startCapture()
        let first = try #require(s.capturer)
        // The session's clock starts at 0: the last picture came a minute before now.
        s.captureStarted = s.clock.now() - 60
        s.lastFrameAt = s.captureStarted
        s.checkPictures()
        #expect(s.capturer === first && s.capturing, "asleep: no picture is missed")
        s.setListening(true)
        s.checkPictures()
        await wait { s.capturer !== first }
        #expect(s.capturer !== first && s.capturing)
        s.close()
    }

    @Test func afterASleepItStartsAgain() async throws {
        let (s, errors) = session()
        s.startCapture()
        let first = try #require(s.capturer)
        // The Mac's own word that it woke up, and the screen's a moment later.
        NSWorkspace.shared.notificationCenter.post(name: NSWorkspace.didWakeNotification, object: nil)
        NSWorkspace.shared.notificationCenter.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        await wait { s.capturer !== first }
        let second = s.capturer
        #expect(second !== first && first.stopped && s.capturing)
        try await Task.sleep(nanoseconds: 900_000_000)
        #expect(s.capturer === second, "once, not twice")
        #expect(errors().isEmpty)
        s.close()
        NSWorkspace.shared.notificationCenter.post(name: NSWorkspace.didWakeNotification, object: nil)
        try await Task.sleep(nanoseconds: 900_000_000)
        #expect(s.capturer === second, "closed: nothing starts")
    }

    /// The user pressed Stop in macOS's sharing menu: it stays off until they
    /// switch Work For Me on again.
    @Test func theUsersStopIsKeptUntilTheySwitchItOn() async throws {
        let (s, errors) = session()
        s.startCapture()
        let first = try #require(s.capturer)
        first.onEnd?(.user)
        await wait { !errors().isEmpty }
        #expect(errors() == [ErrorEvent(code: "capture_stopped", message: ClientSession.sharingStopped)])
        s.woke()
        try await Task.sleep(nanoseconds: 1_000_000_000)
        #expect(s.capturer === first && !s.capturing)
        s.setListening(true)
        await wait { s.capturer !== first }
        #expect(s.capturer !== first && s.capturing)
        s.close()
    }

    @Test func aFailedStartIsTriedAgainQuietlyThenSaid() async throws {
        let (s, errors) = session()
        s.startCapture()
        let failure = NSError(domain: "Test", code: 1)
        for turn in 1...3 {
            let c = try #require(s.capturer)
            s.captureStartFailed(c, error: failure, permitted: true)
            #expect(errors().count == (turn < 3 ? 0 : 1), "try \(turn)")
        }
        await wait { s.capturing }
        #expect(s.capturing, "and it goes on trying")
        s.close()
    }

    /// The real thing: this Mac's own screen, with nothing moving on it.
    /// Runs only where screen recording is allowed.
    @Test(.enabled(if: ScreenCapturer.hasPermission)) func theRealScreenStandingStillGivesPictures() async throws {
        let box = Box()
        var o = CaptureOptions()
        o.heartbeat = 1
        let c = ScreenCapturer(options: o, clock: SessionClock()) { box.add($0) }
        c.secureFields = { _ in .mask([]) }
        c.onEnd = { box.add($0) }
        c.need(true, now: true)
        do { try await c.start() } catch {
            // No display to capture on this machine: nothing to measure.
            print("still screen, real: could not start: \(ScreenCapturer.describe(error))")
            return
        }
        try await Task.sleep(nanoseconds: 6_000_000_000)
        let frames = box.all
        let gaps = zip(frames, frames.dropFirst()).map { $1.ts - $0.ts }
        print("still screen, real: \(frames.count) pictures in 6 s, longest gap \(gaps.max() ?? -1) s, ended \(box.ended)")
        c.stop()
        #expect(frames.count >= 4)
        #expect((gaps.max() ?? 99) < 2.5)
        #expect(box.ended.isEmpty)
    }
}
