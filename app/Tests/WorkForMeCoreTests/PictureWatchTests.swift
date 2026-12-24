import Testing
@testable import WorkForMeCore

/// #expect cannot call a mutating function: a class around the value can.
private final class Watch {
    var w: PictureWatch
    init(_ w: PictureWatch = PictureWatch(), needed: Bool = false) {
        self.w = w
        self.w.needed = needed
    }
    func take(_ now: Double, lastSent: Double) -> Bool { w.take(now: now, lastSent: lastSent) }
}

/// When a picture of a still screen is taken by hand, and when the stream
/// counts as dead.
@Suite struct PictureWatchTests {
    @Test func aStillScreenGetsAPictureEverySecondWhileOneIsNeeded() {
        let c = Watch(PictureWatch(every: 1, asleepEvery: 10), needed: true)
        var pictures = 0
        var last = -1.0
        for tick in 0..<40 {  // ten seconds, four looks a second
            let now = Double(tick) * 0.25
            guard c.take(now, lastSent: last) else { continue }
            pictures += 1
            last = now
            c.w.sent()
            c.w.took(changed: false)
        }
        #expect(pictures == 10)
        #expect(!c.w.dead, "nothing moved: the stream is fine")
    }

    @Test func asleepItTakesFew() {
        let c = Watch(PictureWatch(every: 1, asleepEvery: 10))
        #expect(!c.take(5, lastSent: 0))
        #expect(c.take(10, lastSent: 0))
    }

    @Test func oneThatIsWantedComesAtOnce() {
        let c = Watch(PictureWatch(every: 1, asleepEvery: 10))
        #expect(!c.take(1, lastSent: 0.9))
        c.w.want()
        #expect(c.take(1, lastSent: 0.9))
        #expect(!c.take(1.2, lastSent: 0.9), "one at a time")
        c.w.took(changed: false)
        #expect(!c.take(1.2, lastSent: 0.9), "not in a tight loop")
        #expect(c.take(1.3, lastSent: 0.9), "still wanted: nothing went out")
        c.w.sent()
        c.w.took(changed: false)
        #expect(!c.w.wanted && !c.take(2, lastSent: 1.9))
    }

    @Test func nothingIsTakenWhileTheStreamSpeaks() {
        let c = Watch(PictureWatch(), needed: true)
        for tick in 0..<20 {
            let now = Double(tick) * 0.25
            #expect(!c.take(now, lastSent: now - 0.2))
        }
    }

    @Test func aScreenThatMovesUnderASilentStreamMeansItIsDead() {
        let c = Watch(PictureWatch())
        c.w.took(changed: true)
        #expect(!c.w.dead, "the stream may only be a moment late")
        c.w.streamSpoke()
        c.w.took(changed: true)
        #expect(!c.w.dead)
        c.w.took(changed: true)
        #expect(c.w.dead)
    }

    @Test func picturesThatFailOrNeverComeBackMeanItIsDead() {
        let c = Watch(PictureWatch(every: 1), needed: true)
        #expect(c.take(10, lastSent: 0))
        #expect(!c.take(13, lastSent: 0) && !c.w.dead)
        #expect(c.take(14, lastSent: 0), "the first never came back")
        #expect(!c.w.dead)
        c.w.failed()
        #expect(c.w.dead)
        c.w.took(changed: false)
        #expect(!c.w.dead, "one that works settles it")
    }

    @Test func aBrokenCaptureStartsAgainAtOnceThenSlower() {
        var r = CaptureRetry()
        var waits: [Double] = [], told: [Bool] = []
        for _ in 0..<9 {
            waits.append(r.next())
            told.append(r.tell)
        }
        #expect(waits == [0.2, 1, 2, 5, 10, 30, 30, 30, 30], "it never gives up")
        #expect(told == [false, false] + Array(repeating: true, count: 7), "the third time the user is told")
        let after = r.next(ran: 3600)
        #expect(after == 0.2, "it ran for an hour: a new trouble")
        r.reset()
        #expect(r.tries == 0)
    }
}
