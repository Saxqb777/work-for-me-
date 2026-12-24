import CoreImage
import CoreMedia
import Foundation
import WorkForMeCore
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

/// One encoded screen frame, ready for the wire.
public struct CapturedFrame: Sendable {
    public var jpeg: Data
    public var seq: UInt32
    public var ts: Double
    public var width: Int
    public var height: Int
    /// The screen area this frame shows: the whole display, or (when cropped
    /// to the target app) the app's windows, as a display-like geometry so
    /// `Mapping` works unchanged.
    public var display: DisplayGeometry
    public var changedRect: [Int]?
    public var cropped = false
    /// Target-app capture: how many of the app's windows the frame shows.
    public var windows: Int?
    /// When ScreenCaptureKit captured the pixels (session clock, at most `ts`);
    /// nil when unknown, e.g. the gray placeholder frame.
    public var captured: Double?

    public var mapping: Mapping { Mapping(shotW: width, shotH: height, display: display) }
    public var meta: FrameMeta {
        FrameMeta(seq: seq, width: width, height: height, display: display.id, scale: display.scale, changedRect: changedRect,
                  region: cropped ? [display.x, display.y, display.widthPt, display.heightPt] : nil, windows: windows,
                  captured: captured.map { min($0, ts) })
    }
}

public struct CaptureOptions: Sendable {
    public var maxFPS: Double = 4
    public var maxEdge: Int = 1280
    public var jpegQuality: Double = 0.7
    /// Send at least one frame this often even when nothing changed (s),
    /// while a job may need one; `asleepHeartbeat` while nothing does.
    public var heartbeat: Double = 1.0
    public var asleepHeartbeat: Double = 10.0
    /// Let the model see Work For Me's own windows (overlay, popover).
    public var includeOwnWindows = false
    /// `screen`: the whole display, every window. `app` (Private mode): only
    /// `targetApp`'s windows, masked; nothing at all without a target app.
    public var mode: CaptureMode = .defaultMode
    /// The app input is aimed at (name, bundle id or pid). In `app` mode
    /// only its windows are captured, at their screen positions.
    public var targetApp: String?
    /// Private mode with a target app: mask, crop and bind to its process.
    public var guardsFrames: Bool { mode.guardsFrames(targetApp: targetApp) }
    /// How long a just-launched target app gets to appear on screen.
    public var targetWait: Double = 5
    /// With a target app, crop frames to the bounding box of its windows
    /// instead of sending the whole display with everything else black.
    /// Fewer pixels to encode and upload, fewer image tokens, and larger
    /// targets for the model to point at. The window mask still applies.
    public var cropToTarget = true
    public var displayID: CGDirectDisplayID = CGMainDisplayID()
    public init() {}
}

/// Continuous ScreenCaptureKit capture of one display, change-gated by
/// SCFrameStatus plus a cheap luma diff, downscaled, JPEG, session-clock
/// timestamped, with strictly increasing sequence numbers. While the screen
/// stands still the stream says nothing, so pictures are taken by hand
/// (`PictureWatch`).
public final class ScreenCapturer: NSObject, SCStreamOutput, SCStreamDelegate {
    public let options: CaptureOptions
    let clock: SessionClock
    let onFrame: (CapturedFrame) -> Void
    public var onError: ((String) -> Void)?
    /// Diagnostics (target window changes, region switches), logged only,
    /// never sent to the brain.
    public var onLog: ((String) -> Void)?
    var stream: SCStream?
    let queue = DispatchQueue(label: "workforme.capture")
    var gate = FrameGate()
    var seq: UInt32 = 0
    var lastSent: Double = -1
    let ci = CIContext(options: [.cacheIntermediates: false])
    var display: DisplayGeometry
    public private(set) var framesSeen = 0
    public private(set) var framesSent = 0

    public init(options: CaptureOptions, clock: SessionClock, onFrame: @escaping (CapturedFrame) -> Void) {
        self.options = options
        self.clock = clock
        self.onFrame = onFrame
        self.display = Displays.geometry(for: options.displayID)
        self.fullDisplay = display
        self.watch = PictureWatch(every: options.heartbeat, asleepEvery: options.asleepHeartbeat)
    }

    // MARK: - Pictures by hand

    /// How the capture ended by itself.
    public enum End: Equatable, Sendable {
        /// The user pressed Stop in macOS's own screen sharing menu.
        case user
        /// It broke, or went silent while the screen moved. Start again.
        case broken(String)
    }

    /// The capture ended by itself: it sends nothing more and is to be
    /// replaced. At most once.
    public var onEnd: ((End) -> Void)?

    // Capture-queue state.
    var watch: PictureWatch
    var ticker: DispatchSourceTimer?
    /// What the stream shows (own windows left out, the shared app only).
    var filter: SCContentFilter?
    /// When the stream last sent new pixels (session clock).
    var streamAt: Double = -1
    /// Takes one picture of `area` now. Replaceable in tests.
    lazy var still: (DisplayGeometry, @escaping (CVPixelBuffer?, String?) -> Void) -> Void = { [weak self] area, done in
        guard let self, let filter = self.filter else { return done(nil, "no filter yet") }
        ScreenCapturer.picture(filter, self.configuration(for: area), done)
    }

    /// Whether something may need a picture (the switch is on, a job runs),
    /// and whether it needs one now.
    public func need(_ needed: Bool, now: Bool = false) {
        queue.async { [weak self] in
            guard let self else { return }
            self.watch.needed = needed
            if now {
                self.watch.want()
                self.tick()
            }
        }
    }

    /// Look every quarter of a second whether a picture is due.
    func startTicking() {
        queue.async { [weak self] in
            guard let self, !self.stopped, self.ticker == nil else { return }
            let t = DispatchSource.makeTimerSource(queue: self.queue)
            t.schedule(deadline: .now() + .milliseconds(500), repeating: .milliseconds(250), leeway: .milliseconds(50))
            t.setEventHandler { [weak self] in self?.tick() }
            self.ticker = t
            t.resume()
        }
    }

    /// On the capture queue.
    func tick() {
        guard !stopped, !regionPending, filter != nil || stillReplaced else { return }
        let area = display, asked = clock.now()
        if watch.take(now: asked, lastSent: lastSent) {
            still(area) { [weak self] pb, why in
                self?.queue.async { self?.took(pb, why: why, area: area, asked: asked) }
            }
        }
        endIfDead()
    }

    /// Tests set `still` themselves and have no filter.
    var stillReplaced = false

    /// A picture taken by hand came back. On the capture queue.
    func took(_ pb: CVPixelBuffer?, why: String?, area: DisplayGeometry, asked: Double) {
        guard !stopped else { return }
        guard let pb else {
            watch.failed()
            onLog?("picture failed: \(why ?? "?")")
            return endIfDead()
        }
        // The area moved meanwhile, or the stream was faster: its pixels are
        // newer than these.
        guard streamAt < asked, let now = geometry(of: pb, displayTime: nil), now == area, let grid = Self.grid(pb) else {
            watch.dropped()
            return
        }
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb)
        let changed = gate.feed(grid, width: w, height: h)
        // The first picture of all is new to the gate, not to the stream.
        watch.took(changed: changed != nil && framesSeen > 0)
        framesSeen += 1
        emit(pb, width: w, height: h, changed: changed ?? [], area: area, captured: asked)
        endIfDead()
    }

    private var ended = false

    func endIfDead() {
        if watch.dead { end(.broken("the stream went silent")) }
    }

    func end(_ how: End) {
        guard !stopped, !ended else { return }
        ended = true
        ticker?.cancel()
        ticker = nil
        onLog?("capture ended: \(how)")
        onEnd?(how)
    }

    /// One picture through ScreenCaptureKit, in the stream's own format.
    static func picture(_ filter: SCContentFilter, _ cfg: SCStreamConfiguration, _ done: @escaping (CVPixelBuffer?, String?) -> Void) {
        SCScreenshotManager.captureSampleBuffer(contentFilter: filter, configuration: cfg) { sb, error in
            if let pb = sb?.imageBuffer { return done(pb, nil) }
            if let error { return done(nil, describe(error)) }
            // No pixels in the buffer: ask for an image instead.
            SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg) { image, error in
                done(image.flatMap { pixels(of: $0) }, error.map { describe($0) } ?? "no pixels")
            }
        }
    }

    /// "SCStreamErrorDomain -3801": never the system's text, which can name an app.
    static func describe(_ error: Error) -> String {
        let e = error as NSError
        return "\(e.domain) \(e.code)"
    }

    static func pixels(of image: CGImage) -> CVPixelBuffer? {
        var made: CVPixelBuffer?
        CVPixelBufferCreate(nil, image.width, image.height, kCVPixelFormatType_32BGRA, nil, &made)
        guard let pb = made else { return nil }
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb), width: image.width, height: image.height,
                                  bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pb),
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        else { return nil }
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        return pb
    }

    static func grid(_ pb: CVPixelBuffer) -> [UInt8]? {
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        return CVPixelBufferGetBaseAddress(pb).map {
            FrameGate.grid(bytes: $0, width: CVPixelBufferGetWidth(pb), height: CVPixelBufferGetHeight(pb),
                           bytesPerRow: CVPixelBufferGetBytesPerRow(pb))
        }
    }

    /// The user ended the sharing from macOS's own menu (SCStreamErrorUserStopped).
    static func userStopped(_ error: Error) -> Bool {
        let e = error as NSError
        return e.domain == SCStreamErrorDomain && e.code == -3817
    }

    /// The screen it captures was unplugged, or its size or place changed.
    var displayMoved: Bool { Displays.geometry(for: fullDisplay.id) != fullDisplay }

    public static var hasPermission: Bool { CGPreflightScreenCaptureAccess() }

    /// The running process for `targetApp`: a pid, or the same lookup the
    /// executor uses (bundle id, then name), so capture and input agree on
    /// one process even when a second instance of the app is running.
    static func targetProcess(_ target: String) -> NSRunningApplication? {
        if let pid = Int32(target) { return NSRunningApplication(processIdentifier: pid) }
        return Apps.find(target)
    }

    /// The target's SCRunningApplication, matched by pid, when that process
    /// has a normal window on screen (all of its windows are searched).
    static func capturableApp(pid: pid_t, in content: SCShareableContent) -> SCRunningApplication? {
        let wins = content.windows.compactMap { w in
            w.owningApplication.map { CaptureSource.Window(pid: $0.processID, onScreen: w.isOnScreen, layer: w.windowLayer) }
        }
        guard CaptureSource.capturable(pid: pid, windows: wins) else { return nil }
        return content.applications.first { $0.processID == pid }
    }

    public func start() async throws {
        wireMaskLog()
        var content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        // A just-launched app can take a moment to appear in the shareable
        // content. Wait for it; never fall back to the whole display, or the
        // model would see everything else on screen.
        var targetApp: SCRunningApplication?
        var running: NSRunningApplication?
        if options.mode == .app, let target = options.targetApp {
            let deadline = Date().addingTimeInterval(options.targetWait)
            while true {
                running = Self.targetProcess(target)
                if let pid = running?.processIdentifier { targetApp = Self.capturableApp(pid: pid, in: content) }
                if targetApp != nil || Date() >= deadline { break }
                try await Task.sleep(nanoseconds: 250_000_000)
                content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            }
        }
        if stopped { throw Self.stoppedError }  // stop() during the startup wait
        let plan = CaptureSource.choose(mode: options.mode, targetApp: options.targetApp, appCapturable: targetApp != nil)
        if plan == .refuse {
            let why = options.targetApp.map { "target app '\($0)' has no capturable window; not capturing anything else" }
                ?? "Private mode needs an app to share; not capturing anything"
            throw NSError(domain: "WorkForMe", code: 2, userInfo: [NSLocalizedDescriptionKey: why])
        }
        // With a target app, capture the display that holds its first
        // on-screen window (it may live on a secondary display).
        var displayID = options.displayID
        if let app = targetApp, let w = content.windows.first(where: {
            $0.owningApplication?.processID == app.processID && $0.isOnScreen && $0.windowLayer == 0
        }), let d = content.displays.first(where: { $0.frame.contains(CGPoint(x: w.frame.midX, y: w.frame.midY)) }) {
            displayID = d.displayID
        }
        guard let scDisplay = content.displays.first(where: { $0.displayID == displayID }) ?? content.displays.first else {
            throw NSError(domain: "WorkForMe", code: 1, userInfo: [NSLocalizedDescriptionKey: "no display to capture"])
        }
        fullDisplay = Displays.geometry(for: scDisplay.displayID)
        display = fullDisplay
        let me = ProcessInfo.processInfo.processIdentifier
        let filter: SCContentFilter
        switch plan {
        case .targetApp:
            // Bind to this process instance (pid + start time) for the whole
            // capture; a later owner of the same pid is never captured.
            guard let app = targetApp, let id = ProcessIdentity.of(app.processID) else { throw Self.stoppedError }
            filter = SCContentFilter(display: scDisplay, including: [app], exceptingWindows: [])
            bound = id
            // Crop only here, to the process matched and bound above.
            if options.cropToTarget {
                targetPID = id.pid
                if let r = Self.appRegion(pid: id.pid, in: fullDisplay) { display = r }
                onLog?("capture region \(Self.describe(display)); windows: \(Self.regionWindows(pid: id.pid))")
            }
        case .display:
            // Whole display: only in screen mode, never in Private mode.
            guard options.mode == .screen else { throw Self.stoppedError }
            filter = Self.displayFilter(scDisplay, content: content, includeOwn: options.includeOwnWindows, me: me)
            followDrawLayer(scDisplay)
        case .refuse:
            throw Self.stoppedError  // handled above; never capture on refuse
        }
        queue.async { self.filter = filter }
        let s = SCStream(filter: filter, configuration: configuration(for: display), delegate: self)
        try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        if stopped { throw Self.stoppedError }
        startTicking()  // before the stream: after a sleep its start can take long, or hang
        try await s.startCapture()
        stream = s
        lastRegionCheck = clock.now()
        if stopped { stop() }  // stop() raced the asynchronous start
    }

    static let stoppedError = NSError(domain: "WorkForMe", code: 3, userInfo: [NSLocalizedDescriptionKey: "capture stopped"])

    /// Set once by stop() (or when the bound process goes away); no frame is
    /// emitted afterwards.
    private let stopLock = NSLock()
    private var _stopped = false
    var stopped: Bool {
        stopLock.lock(); defer { stopLock.unlock() }
        return _stopped
    }

    var fullDisplay: DisplayGeometry
    var targetPID: pid_t?
    var lastRegionCheck: Double = 0

    func configuration(for area: DisplayGeometry) -> SCStreamConfiguration {
        let cfg = SCStreamConfiguration()
        let (w, h) = Mapping.frameSize(widthPt: area.widthPt, heightPt: area.heightPt, scale: area.scale, maxEdge: options.maxEdge)
        cfg.width = w
        cfg.height = h
        if area != fullDisplay {
            cfg.sourceRect = CGRect(x: area.x - fullDisplay.x, y: area.y - fullDisplay.y, width: area.widthPt, height: area.heightPt)
        }
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(max(1, options.maxFPS.rounded())))
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.showsCursor = true
        cfg.queueDepth = 3
        return cfg
    }

    /// The crop for `pid`: the bounding box of exactly the windows the mask
    /// keeps (on-screen, layer 0; `windowBounds`), padded and clipped to the
    /// display. Nil when the app shows no such window there.
    ///
    /// It used to take every window of the process in any state and most
    /// layers, so a popup opened by typing, the capture indicator or a window
    /// on another Space could stretch the crop (872x776, 1280x439 seen live)
    /// while the mask still blacked those windows out.
    public static func appRegion(pid: pid_t, in display: DisplayGeometry, pad: Double = 8) -> DisplayGeometry? {
        CaptureSource.cropRegion(windows: windowBounds(pid: pid), display: display, pad: pad)
    }

    /// Follow the target app's windows (moved, resized, a dialog opened).
    /// Runs on the capture queue at most once a second.
    func refreshRegionIfDue() {
        guard let pid = targetPID, let s = stream, !regionPending, clock.now() - lastRegionCheck >= 1 else { return }
        lastRegionCheck = clock.now()
        if let onLog {
            // Diagnostics: every change in the process's windows (any layer,
            // on screen or not), even when the crop does not move.
            let wins = Self.regionWindows(pid: pid)
            if wins != lastWindowsLogged {
                lastWindowsLogged = wins
                onLog("capture windows: \(wins)")
            }
        }
        // No window to crop to (closed, minimised, screen locked): keep the
        // current crop instead of widening to the whole display. The mask
        // drops frames that show no window anyway.
        guard let next = Self.appRegion(pid: pid, in: fullDisplay), next != display else { return }
        onLog?("capture region \(Self.describe(display)) -> \(Self.describe(next))")
        // Until the new configuration is live, frames are dropped; afterwards
        // only frames captured after the switch (and of the new size) are
        // used, so no frame is masked or mapped with the other geometry.
        regionPending = true
        s.updateConfiguration(configuration(for: next)) { [weak self] error in
            guard let self else { return }
            let applied = mach_absolute_time()
            self.queue.async {
                if error == nil {
                    self.display = next
                    self.regionSince = applied
                    self.gate.reset()
                }
                self.regionPending = false
            }
        }
    }

    static func describe(_ g: DisplayGeometry) -> String {
        "\(Int(g.x)),\(Int(g.y)) \(Int(g.widthPt))x\(Int(g.heightPt))pt"
    }

    var lastWindowsLogged = ""

    /// Diagnostics: every window of `pid` (any layer, on screen or not), with
    /// the fields that decide whether the mask and crop (windowBounds) count it.
    static func regionWindows(pid: pid_t) -> String {
        guard let list = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        else { return "?" }
        return list.compactMap { w -> String? in
            guard (w[kCGWindowOwnerPID as String] as? Int).map(pid_t.init) == pid,
                  let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: b as CFDictionary), r.width >= 8, r.height >= 8 else { return nil }
            let layer = w[kCGWindowLayer as String] as? Int ?? -1
            let on = w[kCGWindowIsOnscreen as String] as? Bool ?? false
            let alpha = w[kCGWindowAlpha as String] as? Double ?? 1
            return "[layer \(layer) onscreen \(on) alpha \(alpha) \(Int(r.minX)),\(Int(r.minY)) \(Int(r.width))x\(Int(r.height))]"
        }.joined(separator: " ")
    }

    /// Capture-queue state for region switches (see refreshRegionIfDue).
    var regionPending = false
    var regionSince: UInt64 = 0

    /// The geometry `pb` was captured with, or nil when the frame may belong
    /// to a configuration other than the current one.
    func geometry(of pb: CVPixelBuffer, displayTime: UInt64?) -> DisplayGeometry? {
        if regionPending { return nil }
        if let t = displayTime, t < regionSince { return nil }
        let (w, h) = Mapping.frameSize(widthPt: display.widthPt, heightPt: display.heightPt, scale: display.scale, maxEdge: options.maxEdge)
        guard CVPixelBufferGetWidth(pb) == w, CVPixelBufferGetHeight(pb) == h else { return nil }
        return display
    }

    /// The whole display, with Work For Me's own windows left out except the
    /// drawing layer while the model may see its drawings (OwnWindowFilter).
    static func displayFilter(_ d: SCDisplay, content: SCShareableContent, includeOwn: Bool, me: pid_t) -> SCContentFilter {
        let layer = OwnWindows.drawLayer()
        let choice = OwnWindowFilter.choose(includeOwn: includeOwn, drawVisible: layer.visible, drawWindows: layer.ids)
        switch choice {
        case .excludeApp(let except):
            let own = content.applications.filter { $0.processID == me }
            let keep = content.windows.filter { except.contains($0.windowID) }
            return SCContentFilter(display: d, excludingApplications: own, exceptingWindows: keep)
        case .excludeWindows(let ids):
            return SCContentFilter(display: d, excludingWindows: content.windows.filter { ids.contains($0.windowID) })
        }
    }

    var drawObserver: NSObjectProtocol?

    /// The drawing panels were rebuilt or the user hid or showed them to the
    /// model: rebuild the filter of a running full-display capture.
    func followDrawLayer(_ d: SCDisplay) {
        guard drawObserver == nil else { return }
        let includeOwn = options.includeOwnWindows
        drawObserver = NotificationCenter.default.addObserver(forName: DrawOverlayController.windowsChanged, object: nil,
                                                              queue: .main) { [weak self] _ in
            guard let self, let s = self.stream else { return }
            Task {
                guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
                else { return }
                let me = ProcessInfo.processInfo.processIdentifier
                let next = Self.displayFilter(d, content: content, includeOwn: includeOwn, me: me)
                self.queue.async { self.filter = next }
                try? await s.updateContentFilter(next)
            }
        }
    }

    public func stop() {
        if let o = drawObserver { NotificationCenter.default.removeObserver(o); drawObserver = nil }
        stopLock.lock()
        _stopped = true
        stopLock.unlock()
        let s = stream
        stream = nil
        queue.async {
            self.ticker?.cancel()
            self.ticker = nil
            self.filter = nil
        }
        Task { try? await s?.stopCapture() }
    }

    /// The target process instance this capture is bound to (nil without a target app).
    var bound: ProcessIdentity?

    /// Password fields to black out of every frame (SecureFieldMask): the
    /// shared app's in Private mode, the whole screen's otherwise. A held
    /// verdict sends nothing. Replaceable in tests.
    var secureFields: (SecureFieldMask.Scope) -> SecureFieldMask.Verdict = { SecureFieldMask.shared.verdict($0) }
    /// The last reason frames were held, so the log says it once per change.
    var lastHold: SecureFieldMask.Hold?
    /// When the current hold began (session clock), and whether it was
    /// reported: after `holdReportAfter` s of holding, `onHold` tells the
    /// session (reason, since), and again with nil once frames flow.
    var holdSince: Double?
    var holdReported: SecureFieldMask.Hold?
    var holdReportAfter = 2.0
    public var onHold: ((SecureFieldMask.Hold?, Double) -> Void)?
    /// The mask's own log lines go to this capturer's log.
    func wireMaskLog() {
        SecureFieldMask.shared.onLog = { [weak self] in self?.onLog?($0) }
    }
    public static let needsAccessibility = "Work For Me needs Accessibility access to hide password fields, so no screen is sent until it is allowed in System Settings > Privacy & Security > Accessibility."

    /// The fields to mask, or nil when this frame is held.
    func maskFields(_ scope: SecureFieldMask.Scope) -> [CGRect]? {
        switch secureFields(scope) {
        case .mask(let fields):
            if lastHold != nil { onLog?("frames resumed: password fields can be hidden again") }
            lastHold = nil
            if holdReported != nil { onHold?(nil, holdSince ?? 0) }
            holdSince = nil
            holdReported = nil
            return fields
        case .hold(let why):
            let now = clock.now()
            let since = holdSince ?? now
            holdSince = since
            if now - since >= holdReportAfter, holdReported != why {
                holdReported = why
                onHold?(why, since)
            }
            if lastHold != why {
                lastHold = why
                onLog?(why.rawValue)
                if why == .noAccess { onError?(Self.needsAccessibility) }
            }
            return nil
        }
    }

    public func stream(_ stream: SCStream, didStopWithError error: Error) {
        queue.async { self.end(Self.userStopped(error) ? .user : .broken(Self.describe(error))) }
    }

    public func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sb.isValid, let pb = sb.imageBuffer else { return }
        refreshRegionIfDue()
        let info = (CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first
        // This frame's own geometry: masking and mapping never use another config's.
        let displayTime = (info?[.displayTime] as? NSNumber)?.uint64Value
        guard let area = geometry(of: pb, displayTime: displayTime) else { return }
        // When these pixels were on screen (an idle frame: nothing changed
        // since), so the brain can place the frame after an input it saw
        // posted even when the frame beats that input's acknowledgement.
        let captured = displayTime.flatMap { clock.at(hostTicks: $0) }
        // Only complete frames carry new pixels; idle/blank/suspended do not.
        if let raw = info?[.status] as? Int, let status = SCFrameStatus(rawValue: raw), status != .complete {
            if status != .idle { return }
            heartbeatIfDue(pb, area: area, captured: captured)
            return
        }
        framesSeen += 1
        streamAt = clock.now()
        watch.streamSpoke()
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb)
        guard let grid = Self.grid(pb) else { return }
        let changed = gate.feed(grid, width: w, height: h)
        if changed != nil || watch.wanted || clock.now() - lastSent >= options.heartbeat {
            // An empty rect marks a heartbeat: same picture, nothing to re-check.
            emit(pb, width: w, height: h, changed: changed ?? [], area: area, captured: captured)
        }
    }

    func heartbeatIfDue(_ pb: CVPixelBuffer, area: DisplayGeometry, captured: Double? = nil) {
        guard clock.now() - lastSent >= options.heartbeat else { return }
        emit(pb, width: CVPixelBufferGetWidth(pb), height: CVPixelBufferGetHeight(pb), changed: [], area: area, captured: captured)
    }

    func emit(_ pb: CVPixelBuffer, width: Int, height: Int, changed: [Int]?, area: DisplayGeometry, captured: Double? = nil) {
        guard !stopped else { return }
        let jpeg: Data?
        var windows: Int?
        if options.guardsFrames {
            // Private mode: only while the bound process instance is
            // alive, and only the pixels inside its own window rectangles,
            // whatever the capture filter returned. No window here: send nothing.
            guard let id = bound, boundAlive(id), let fields = maskFields(.app(id.pid)) else { return }
            let image = Self.redacted(CIImage(cvPixelBuffer: pb), fields: fields, width: width, height: height, area: area)
            guard let out = Self.maskedJPEG(image, windows: Self.windowBounds(pid: id.pid),
                                            width: width, height: height, area: area, quality: options.jpegQuality, context: ci)
            else { return }
            windows = out.windows
            jpeg = out.jpeg
            // The process may have exited while encoding: drop the frame.
            guard boundAlive(id) else { return }
        } else {
            guard let fields = maskFields(.screen(front: Apps.frontmost?.processIdentifier)) else { return }
            let image = Self.redacted(CIImage(cvPixelBuffer: pb), fields: fields, width: width, height: height, area: area)
            jpeg = Self.jpeg(image, quality: options.jpegQuality, context: ci)
        }
        guard let jpeg, !stopped else { return }
        send(jpeg, width: width, height: height, changed: changed, area: area, windows: windows, captured: captured)
    }

    /// True while the bound process still runs under its pid. Once it exits
    /// (or the pid now belongs to another process) capture stops for good:
    /// a relaunch needs an explicit new session.
    func boundAlive(_ id: ProcessIdentity) -> Bool {
        if ProcessIdentity.stillBound(id, current: ProcessIdentity.of(id.pid)) { return true }
        stop()
        onError?("capture stopped: the target app exited")
        return false
    }

    /// On-screen normal windows of one process, Quartz global points.
    static func windowBounds(pid: pid_t) -> [(x: Double, y: Double, w: Double, h: Double)] {
        guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        return info.compactMap { w in
            guard (w[kCGWindowOwnerPID as String] as? pid_t) == pid, (w[kCGWindowLayer as String] as? Int) == 0,
                  let b = w[kCGWindowBounds as String] as? [String: CGFloat] else { return nil }
            return (Double(b["X"] ?? 0), Double(b["Y"] ?? 0), Double(b["Width"] ?? 0), Double(b["Height"] ?? 0))
        }
    }

    /// The pure part of emit() for target-app capture: black out everything
    /// outside the app's window rectangles (Quartz points) in a frame showing
    /// `area`, then encode. Nil when no window is in the frame (send nothing).
    static func maskedJPEG(_ img: CIImage, windows: [(x: Double, y: Double, w: Double, h: Double)], width: Int, height: Int,
                           area: DisplayGeometry, quality: Double, context: CIContext) -> (jpeg: Data, windows: Int)? {
        let rects = CaptureSource.maskRects(windows: windows, mapping: Mapping(shotW: width, shotH: height, display: area))
        guard !rects.isEmpty, let data = jpeg(masked(img, rects: rects, height: height), quality: quality, context: context) else {
            return nil
        }
        return (data, rects.count)
    }

    /// Black out `fields` (Quartz global points) in a frame showing `area`,
    /// rounded outward with a 2 px margin; fields off this frame are ignored.
    static func redacted(_ img: CIImage, fields: [CGRect], width: Int, height: Int, area: DisplayGeometry) -> CIImage {
        guard !fields.isEmpty, area.widthPt > 0, area.heightPt > 0 else { return img }
        let sx = Double(width) / area.widthPt, sy = Double(height) / area.heightPt
        var out = img
        for f in fields where [f.origin.x, f.origin.y, f.size.width, f.size.height].allSatisfy(\.isFinite) && f.size.width > 0 && f.size.height > 0 {
            let top = (Double(f.minY) - area.y) * sy
            let px = CGRect(x: (Double(f.minX) - area.x) * sx, y: Double(height) - top - Double(f.height) * sy,
                            width: Double(f.width) * sx, height: Double(f.height) * sy)  // CI is bottom-left
            let r = px.insetBy(dx: -2, dy: -2).integral.intersection(img.extent)
            if !r.isNull && !r.isEmpty { out = CIImage(color: .black).cropped(to: r).composited(over: out) }
        }
        return out
    }

    /// Black frame with only `rects` (frame pixels, top-left origin) copied in.
    static func masked(_ img: CIImage, rects: [[Int]], height: Int) -> CIImage {
        var out = CIImage(color: .black).cropped(to: img.extent)
        for r in rects {
            let ci = CGRect(x: r[0], y: height - r[1] - r[3], width: r[2], height: r[3])  // CI is bottom-left
            out = img.cropped(to: ci).composited(over: out)
        }
        return out
    }

    func send(_ jpeg: Data, width: Int, height: Int, changed: [Int]?, area: DisplayGeometry, windows: Int?, captured: Double? = nil) {
        seq &+= 1
        let ts = clock.now()
        lastSent = ts
        watch.sent()
        framesSent += 1
        onFrame(CapturedFrame(jpeg: jpeg, seq: seq, ts: ts, width: width, height: height, display: area, changedRect: changed,
                              cropped: area != fullDisplay, windows: windows, captured: captured))
    }

    static func jpeg(_ pb: CVPixelBuffer, quality: Double, context: CIContext) -> Data? {
        jpeg(CIImage(cvPixelBuffer: pb), quality: quality, context: context)
    }

    static func jpeg(_ img: CIImage, quality: Double, context: CIContext) -> Data? {
        guard let cg = context.createCGImage(img, from: img.extent) else { return nil }
        return jpeg(cg, quality: quality)
    }

    static func jpeg(_ cg: CGImage, quality: Double) -> Data? {
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, cg, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        return CGImageDestinationFinalize(dest) ? data as Data : nil
    }
}
