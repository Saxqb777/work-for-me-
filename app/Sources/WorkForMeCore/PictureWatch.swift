import Foundation

/// When to take a picture of the screen by hand, and when the screen stream
/// is dead.
///
/// The stream speaks only when something on the screen moves, and after a
/// sleep or an error it may never speak again. A job needs a picture that is
/// new, also of a screen that stands still. So when nothing was sent for a
/// while, one is taken by hand. If those keep showing something new while the
/// stream says nothing, or none can be taken at all, the stream is dead and
/// has to be started again.
///
/// Pure: the caller tells it the time and what came back.
public struct PictureWatch: Equatable, Sendable {
    /// Seconds between two pictures while something may need one (the switch
    /// is on, a job runs), and while Work For Me sleeps.
    public var every: Double
    public var asleepEvery: Double
    public var needed = false
    /// One is wanted now, whatever the time.
    public private(set) var wanted = false

    /// A picture that never comes back counts as failed after this long.
    static let patience = 4.0
    /// Two wanted pictures are at least this far apart (one is held back
    /// while a password field cannot be hidden).
    static let soonest = 0.25
    /// Pictures in a row that say the stream is dead.
    static let limit = 2

    private var asked: Double?
    private var taking = false
    private var missed = 0
    private var failures = 0

    public init(every: Double = 1, asleepEvery: Double = 10) {
        self.every = every
        self.asleepEvery = asleepEvery
    }

    public mutating func want() { wanted = true }

    /// A picture went out, from the stream or by hand.
    public mutating func sent() { wanted = false }

    /// True when one is to be taken now, which counts it as asked for.
    /// `lastSent`: when a picture last went out.
    public mutating func take(now: Double, lastSent: Double) -> Bool {
        if taking {
            guard now - (asked ?? now) >= Self.patience else { return false }
            failed()
        }
        let since = now - (asked ?? -.infinity)
        guard since >= Self.soonest else { return false }
        guard wanted || min(since, now - lastSent) >= (needed ? every : asleepEvery) else { return false }
        asked = now
        taking = true
        return true
    }

    /// The stream sent new pixels: it lives.
    public mutating func streamSpoke() { missed = 0 }

    /// The picture came back. `changed`: it differs from the last one seen,
    /// which the stream should have said first.
    public mutating func took(changed: Bool) {
        taking = false
        failures = 0
        missed = changed ? missed + 1 : 0
    }

    /// The picture came back and is of no use (the shown area just changed,
    /// or the stream was faster).
    public mutating func dropped() { taking = false }

    public mutating func failed() {
        taking = false
        failures += 1
    }

    /// The stream is to be started again.
    public var dead: Bool { missed >= Self.limit || failures >= Self.limit }
}

/// How long to wait before the screen capture is started again: at once the
/// first time, then longer each time it fails, and from the start again once
/// it ran for a while.
public struct CaptureRetry: Equatable, Sendable {
    public static let delays: [Double] = [0.2, 1, 2, 5, 10, 30]
    /// A capture that ran this long (s) was fine.
    public static let fine = 30.0
    /// Failures in a row the user is not told about.
    public static let quiet = 2
    public private(set) var tries = 0

    public init() {}

    /// Seconds to wait before the next start. `ran`: how long the capture
    /// that just ended worked.
    public mutating func next(ran: Double = 0) -> Double {
        if ran >= Self.fine { tries = 0 }
        let d = Self.delays[min(tries, Self.delays.count - 1)]
        tries += 1
        return d
    }

    public mutating func reset() { tries = 0 }
    /// True once it failed often enough to say so.
    public var tell: Bool { tries > Self.quiet }
}
