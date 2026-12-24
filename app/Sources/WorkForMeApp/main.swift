import AppKit
import Carbon
import Combine
import WorkForMeClient
import WorkForMeCore
import SwiftUI

// Work For Me: menu-bar app. A command bar to give it a job, a receipt under
// the menu-bar icon that prints each step, an ink circle on screen around what
// it is about to click, and one Jobs window for everything else.
//
//   WorkForMe.app                      normal launch
//   WorkForMeApp --shot bar|receipt|receipt-ok|jobs-…|onboarding|… [--theme light|dark] [--frame-file PATH]
//                                     render one window with sample data for screenshots
//                                     (no brain connection, no microphone, no prompts)
//   Work For Me --self-test DIR          onboarding to the Demo model and a dry run with the
//                                     app's own brain, settings isolated (see SelfTest.swift)
//   WorkForMeApp --render-onboarding DIR
//                                     every onboarding screen to PNG (ImageRenderer, light
//                                     and dark); needs no visible screen

final class AppDelegate: NSObject, NSApplicationDelegate {
    let state = AppState.shared
    var statusItem: NSStatusItem?
    var windows: [String: NSWindow] = [:]
    private var check: MacCheck?
    private var checkClosed: NSObjectProtocol?
    var hotkey: Hotkey?
    var stopHotkey: Hotkey?
    var openHotkey: Hotkey?
    /// The job receipt under the menu-bar icon, and the command bar.
    lazy var receipt = ReceiptController(state: state)
    lazy var bar = CommandBarController(state: state)
    /// The Jobs window's tab (Jobs, Scheduled, ..., Settings).
    let jobsTab = JobsSelection()
    private var indicatorObserver: AnyCancellable?
    private var listeningObserver: AnyCancellable?
    /// Built-in updates (design: src/workforme/update.py): nothing is asked until the user clicks
    /// "Check for Updates…" or turns on the daily check.
    var updates: UpdateController?
    let updateItem = NSMenuItem(title: "Check for Updates…", action: nil, keyEquivalent: "")

    /// An accessory app shows no menu bar, but AppKit still finds the editing shortcuts
    /// (Cmd+V, Cmd+C, Cmd+A, Cmd+Z) through the main menu's key equivalents. Without one,
    /// nothing sends them to the focused field, so a key could not be pasted.
    func installMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        updateItem.target = updates
        updateItem.action = #selector(UpdateController.menuAction)
        appMenu.addItem(updateItem)
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Work For Me", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)
        NSApp.mainMenu = main
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        // Apps a crashed or killed run asked for their accessibility tree go back first.
        try? FileManager.default.createDirectory(at: UpdateController.profile, withIntermediateDirectories: true)
        SecureFieldMask.manualStateFile = UpdateController.profile.appendingPathComponent("manual-accessibility.json")
        SecureFieldMask.restoreAfterCrash()
        let u = UpdateController(state: state)
        u.changed = { [weak self] in self?.refreshUpdateItem() }
        state.openUpdate = { [weak self, weak u] in
            self?.receipt.close()
            u?.menuAction()
        }
        updates = u
        installMenu()
        u.start()
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = StatusIcon.image(on: false, working: false)
        item.button?.target = self
        item.button?.action = #selector(statusClicked)
        item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        item.button?.setAccessibilityLabel("Work For Me")
        statusItem = item

        receipt.statusItem = item
        receipt.openJobs = { [weak self] tab in self?.openJobs(tab) }
        receipt.openSettings = { [weak self] pane in
            self?.jobsTab.settings = pane
            self?.openJobs(.settings)
        }
        receipt.newJob = { [weak self] in
            guard let self else { return }
            if self.state.current == nil { self.receipt.close() }
            self.openCommandBox()
        }
        bar.submitted = { [weak self] in
            // The small bar follows the job; while the brain starts, it says so there.
            self?.receipt.show(for: .asked)
            self?.receipt.hideSoon(after: 12)
        }

        state.openVoiceSettings = { [weak self] in
            self?.jobsTab.settings = .voice
            self?.openJobs(.settings)
        }

        state.overlay.model.visible = state.showBuddy
        state.overlay.model.followPointer = false  // nothing follows the pointer any more
        state.overlay.show()
        indicatorObserver = state.$status.combineLatest(state.$live, state.$captureMode, state.$privateApp)
            .combineLatest(state.$label, state.$listening)
            .sink { [weak self] _ in
                // Published emits before the properties are set.
                DispatchQueue.main.async { self?.refreshIndicator() }
            }
        // On, off, and what it acts on show on the small bar for a moment; it
        // never takes the keyboard from the app you are in.
        listeningObserver = state.$listening.removeDuplicates().dropFirst().map { ($0 ? 6.0 : 2.5, ReceiptManners.Reason.asked) }
            .merge(with: state.$heard.compactMap { $0 }.map { _ in (6.0, ReceiptManners.Reason.heard) })
            .sink { [weak self] seconds, why in
                DispatchQueue.main.async {
                    guard let self else { return }
                    self.receipt.show(for: why)
                    self.receipt.hideSoon(after: seconds)
                }
            }
        watchTheScreen()
        state.showDisclosure = { [weak self] in
            guard let self, self.windows["onboarding"]?.isVisible != true else { return }
            self.show("disclosure")
        }

        state.runOnboarding = { [weak self] in self?.rerunOnboarding() }
        state.openCheck = { [weak self] in self?.openCheckWindow() }
        state.shortcutsChanged = { [weak self] in self?.registerShortcuts() }
        registerShortcuts()
        // Look for a signed-in Codex CLI up front, so a user on the Demo model
        // or without a key is offered the ChatGPT plan without opening Settings.
        if state.modelOffer != nil { state.checkChatGPTPlan() }
        if state.onboarded {
            state.connect()
            // A permission is off (switched off by hand, or an older version
            // asked for it). Say so instead of failing at the first job.
            if !PermissionsModel.canWork { show("onboarding", from: .permissions) }
        } else {
            show("onboarding")
        }
    }

    /// Nobody is there to talk to it once the Mac is locked, asleep or in
    /// another user's hands: it goes off. When only the screen went dark, a
    /// job in hand finishes first.
    func watchTheScreen() {
        let workspace = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.willSleepNotification, NSWorkspace.sessionDidResignActiveNotification] {
            workspace.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in self?.state.switchOff() }
        }
        DistributedNotificationCenter.default().addObserver(forName: Notification.Name("com.apple.screenIsLocked"), object: nil,
                                                            queue: .main) { [weak self] _ in self?.state.switchOff() }
        workspace.addObserver(forName: NSWorkspace.screensDidSleepNotification, object: nil,
                              queue: .main) { [weak self] _ in self?.state.screenWentDark() }
        workspace.addObserver(forName: NSWorkspace.screensDidWakeNotification, object: nil,
                              queue: .main) { [weak self] _ in self?.state.screenIsBack() }
    }

    /// Settings > General > Run onboarding again: a fresh flow from the welcome.
    /// The consent already given stays; the disclosure page asks again only for a new company.
    func rerunOnboarding() {
        windows["jobs"]?.close()
        windows["onboarding"]?.close()
        windows["onboarding"] = nil
        show("onboarding")
    }

    /// Opening Work For Me again (Dock, Finder, Spotlight) opens the command
    /// bar, so it is reachable even when the menu-bar icon hides behind the notch.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !state.onboarded { show("onboarding") } else { openCommandBox() }
        return false
    }

    /// The open shortcut, the receipt's New job, and reopening the app.
    func openCommandBox() {
        bar.show()
    }

    /// macOS acts on this shortcut itself: an input-source shortcut
    /// (symbolic hotkeys 60 and 61) with more than one keyboard input source.
    func systemHolds(_ s: Shortcut) -> Bool {
        SystemShortcuts.holds(s, symbolicHotKeys: AppState.symbolicHotKeys, keyboardSources: AppState.keyboardSources)
    }

    /// The switch, open the command bar, and the optional extra stop
    /// shortcut, from Settings. Esc twice is separate (the input tap) and always on.
    func registerShortcuts() {
        hotkey = nil
        stopHotkey = nil
        openHotkey = nil
        var taken: [String] = []
        let talk = state.companion.talk
        refreshIndicator()  // the tooltip names the chosen talk shortcut
        let h = Hotkey(id: 1, talk, down: { [weak self] in self?.toggleSwitch() })
        if h.registered { hotkey = h } else { taken.append(talk.display) }
        if let stop = state.companion.stop {
            let s = Hotkey(id: 2, stop, down: { [weak self] in self?.state.stopEverything() })
            if s.registered { stopHotkey = s } else { taken.append(stop.display) }
        }
        // The open shortcut: refused when it is the talk or stop shortcut, or
        // one macOS holds itself; said so in Settings and onboarding.
        let c = state.companion
        var openProblem = CommandBox.openShortcutProblem(open: c.open, talk: c.talk, stop: c.stop,
                                                         systemHeld: c.open.map(systemHolds) ?? false)
        if let open = c.open, openProblem == nil {
            let o = Hotkey(id: 3, open, down: { [weak self] in self?.openCommandBox() })
            if o.registered {
                openHotkey = o
            } else {
                openProblem = CommandBox.openShortcutProblem(open: open, talk: c.talk, stop: c.stop,
                                                             systemHeld: false, registered: false)
            }
        }
        state.openShortcutNote = openProblem
        let held = systemHolds(talk)
        state.shortcutNote = !taken.isEmpty
            ? "\(taken.joined(separator: " and ")) is already used by another app. Pick another shortcut."
            : (held ? SystemShortcuts.note(talk) : nil)
    }

    func applicationWillTerminate(_ n: Notification) {
        state.session?.close()
        state.brain.stop()  // only stops a brain this app started
        SecureFieldMask.restoreManualAccessibility()  // Electron apps and browsers go back as they were
    }

    /// On or off, by click or shortcut. Before the setup is done, the setup.
    func toggleSwitch() {
        if state.onboarded { state.toggleListening() } else { show("onboarding") }
    }

    /// Off: the empty loop alone. On: the filled loop and "Listening". While
    /// a job sends the screen: a dot, and "Screen → Anthropic". The tooltip
    /// and VoiceOver say the same in full.
    func refreshIndicator() {
        guard let item = statusItem, let b = item.button else { return }
        let activity = state.menuBarActivity
        let on = activity.microphoneOpen
        let connected = state.status == .connected
        b.image = StatusIcon.image(on: on, working: activity.isActive)
        let title = connected && activity.isActive ? state.menuBarTitle : on ? (connected ? "Listening" : "Starting") : ""
        item.length = title.isEmpty ? NSStatusItem.squareLength : NSStatusItem.variableLength
        b.imagePosition = title.isEmpty ? .imageOnly : .imageLeading
        b.title = title.isEmpty ? "" : " " + title
        let key = state.companion.talk.display
        let sends = connected ? state.sendingText : "Not sending anything"
        let what = on ? "On: just talk. Click or press \(key) to switch it off." : "Off. Click or press \(key) to switch it on, then just talk."
        b.toolTip = "\(what)\n\(sends). Right-click for the menu."
        let label = activity.displayLabel
        let doing = label == .idle || label == .listening ? "" : ", \(label.word)"
        let position = on ? "on, listening" : "off"
        b.setAccessibilityLabel("Work For Me, \(position)\(doing). \(sends)")
    }

    /// Left click: the switch. Right click (or Control-click): the menu.
    @objc func statusClicked() {
        guard let b = statusItem?.button else { return }
        if let e = NSApp.currentEvent, e.type == .rightMouseUp || e.modifierFlags.contains(.control) {
            receipt.stepAside()
            statusMenu().popUp(positioning: nil, at: NSPoint(x: 0, y: b.bounds.height + 4), in: b)
            return
        }
        toggleSwitch()
    }

    /// Right-click (or Control-click) on the menu-bar icon.
    func statusMenu() -> NSMenu {
        let m = NSMenu()
        m.autoenablesItems = false
        if let u = updates {
            let check = NSMenuItem(title: u.menuTitle, action: #selector(UpdateController.menuAction), keyEquivalent: "")
            check.target = u
            check.isEnabled = u.menuEnabled
            m.addItem(check)
            if let old = u.installer.rollbackVersion {
                let back = NSMenuItem(title: "Go back to Work For Me \(old)…", action: #selector(UpdateController.rollbackAction),
                                      keyEquivalent: "")
                back.target = u
                m.addItem(back)
            }
            m.addItem(.separator())
        }
        let turn = NSMenuItem(title: state.listening ? "Switch Off" : "Switch On", action: #selector(switchAction), keyEquivalent: "")
        turn.target = self
        m.addItem(turn)
        let slip = NSMenuItem(title: "Show Receipt", action: #selector(showReceiptAction), keyEquivalent: "")
        slip.target = self
        m.addItem(slip)
        m.addItem(.separator())
        let job = NSMenuItem(title: "New Job…", action: #selector(newJobAction), keyEquivalent: "")
        job.target = self
        m.addItem(job)
        let jobs = NSMenuItem(title: "Jobs…", action: #selector(openJobsWindow), keyEquivalent: "")
        jobs.target = self
        m.addItem(jobs)
        let settings = NSMenuItem(title: "Settings…", action: #selector(openSettingsWindow), keyEquivalent: ",")
        settings.target = self
        m.addItem(settings)
        let check = NSMenuItem(title: "Check My Mac…", action: #selector(openCheckWindow), keyEquivalent: "")
        check.target = self
        m.addItem(check)
        m.addItem(.separator())
        m.addItem(withTitle: "Quit Work For Me", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        return m
    }

    @objc func openSettingsWindow() { openJobs(.settings) }
    @objc func openCheckWindow() { MainActor.assumeIsolated { openCheck() } }
    @objc func openJobsWindow() { openJobs(.jobs) }
    @objc func newJobAction() { openCommandBox() }
    @objc func switchAction() { toggleSwitch() }
    /// What it is doing, and the last jobs. Stays until you click elsewhere.
    @objc func showReceiptAction() { receipt.pin() }

    /// The one Jobs window, on `tab`.
    func openJobs(_ tab: JobsTab) {
        receipt.close()
        bar.close()
        jobsTab.tab = tab
        let w = windows["jobs"] ?? {
            let w = JobsWindow.make(state: state, selection: jobsTab)
            w.center()
            windows["jobs"] = w
            return w
        }()
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// "Check my Mac": a few small real jobs and how long each takes.
    @MainActor func openCheck() {
        receipt.close()
        windows["jobs"]?.orderOut(nil)
        let w = windows["check"] ?? {
            let c = MacCheck(work: RealMacCheck(state: state), facts: MacFacts.lines(model: "\(state.provider) \(state.model)"))
            let state = state
            let w = NSWindow(contentViewController: NSHostingController(rootView: MacCheckView(check: c, busy: {
                if !state.disclosureAccepted { return "Finish the setup first." }
                if state.live { return "Live is on. Switch it off first." }
                return state.current != nil ? "A job is running. Check when it is done." : nil
            })))
            w.styleMask = [.titled, .closable]
            w.title = "Check my Mac"
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
            w.backgroundColor = NSColor(P.surfaceSunken)  // the bar above the page too
            w.isReleasedWhenClosed = false
            w.center()
            c.ended = { [weak self, weak w] in
                guard let w, w.isVisible else { return }
                self?.receipt.close()
                w.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            }
            // Closed in the middle: it stops, and puts back what it changed.
            checkClosed = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { [weak c] _ in
                MainActor.assumeIsolated { c?.stop() }
            }
            check = c
            windows["check"] = w
            return w
        }()
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// The app menu's update item follows the update phase (title, progress, enabled).
    func refreshUpdateItem() {
        guard let u = updates else { return }
        updateItem.title = u.menuTitle
        updateItem.isEnabled = u.menuEnabled
    }

    /// `page`: the setup's page to open on, once the setup was done before.
    func show(_ name: String, from page: OnboardingStep? = nil) {
        // Settings and History are tabs of the Jobs window.
        if name == "settings" { openJobs(.settings); return }
        if name == "history" { openJobs(.jobs); return }
        receipt.close()
        if let w = windows[name] {
            w.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let w = AppWindows.make(name, state: state, from: page) { [weak self] in
            self?.windows[name]?.close()
            if name != "disclosure" { self?.state.connect() }  // accepting connects by itself
        }
        w.isReleasedWhenClosed = false
        w.center()
        windows[name] = w
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

enum AppWindows {
    static func make(_ name: String, state: AppState, from page: OnboardingStep? = nil,
                     onboardingDone: @escaping () -> Void = {}) -> NSWindow {
        let view: AnyView
        var style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable]
        var title = "Work For Me"
        switch name {
        case "onboarding":
            // A first run picks up where it left off (a relaunch for Screen
            // Recording); Run onboarding again starts from the agent page,
            // or from `page`.
            let flow = OnboardingFlow.resume(saved: state.onboarded ? page?.key : state.onboardingResumeStep,
                                             .init(consentCovered: state.disclosureAccepted,
                                                   permissionsGranted: PermissionsModel.allGranted))
            view = AnyView(OnboardingView(state: state, flow: flow, finish: onboardingDone))
            style.insert(.fullSizeContentView)
        case "settings":
            view = AnyView(SettingsView(state: state))
            title = "Settings"
            style.insert(.fullSizeContentView)
        case "history":
            view = AnyView(HistoryView(state: state))
            title = "History"
            style.insert(.fullSizeContentView)
        case "disclosure":
            view = AnyView(DisclosureView(state: state, done: onboardingDone))
            title = "What Work For Me sends"
        default:
            view = AnyView(ReceiptView(state: state))
        }
        let host = NSHostingController(rootView: view)
        let w = NSWindow(contentViewController: host)
        w.styleMask = style
        w.title = title
        if name == "onboarding" {
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
        }
        if name == "settings" || name == "history" {
            // Quiet chrome like the mock: no visible title, content runs under the bar.
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
        }
        return w
    }
}

/// Menu-bar icon: the hand-drawn ink loop, always a template image so it
/// follows the menu bar's light or dark look. Off it is empty, on it is
/// filled in; a dot inside it means a job is running.
enum StatusIcon {
    static func image(on: Bool, working: Bool) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: true) { _ in
            let center = CGPoint(x: 9, y: 9.3)
            let dot = NSRect(x: 6.6, y: 6.9, width: 4.8, height: 4.8)
            NSColor.black.set()
            if on {
                // One turn, so the ends of the loop do not cut holes in it;
                // the dot is left out of the ink.
                let ink = NSBezierPath(cgPath: InkLoop.path(center: center, rx: 7.0, ry: 5.4, turns: 1).cgPath)
                ink.close()
                if working { ink.append(NSBezierPath(ovalIn: dot)) }
                ink.windingRule = .evenOdd
                ink.fill()
            } else if working {
                NSBezierPath(ovalIn: dot).fill()
            }
            let p = NSBezierPath(cgPath: InkLoop.path(center: center, rx: 7.0, ry: 5.4).cgPath)
            p.lineWidth = 1.5
            p.lineCapStyle = .round
            p.lineJoinStyle = .round
            p.stroke()
            return true
        }
        img.isTemplate = true
        return img
    }
}

/// Global hotkey with press and release, via Carbon.
final class Hotkey {
    var ref: EventHotKeyRef?
    var handler: EventHandlerRef?
    let id: UInt32
    let shortcut: Shortcut
    let down: () -> Void
    let up: () -> Void
    /// False when another app already registered the same shortcut.
    private(set) var registered = false

    init(id: UInt32, _ shortcut: Shortcut, down: @escaping () -> Void, up: @escaping () -> Void = {}) {
        self.id = id
        self.shortcut = shortcut
        self.down = down
        self.up = up
        var types = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
                     EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, data in
            guard let data, let event else { return OSStatus(eventNotHandledErr) }
            let hk = Unmanaged<Hotkey>.fromOpaque(data).takeUnretainedValue()
            var hid = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
                              MemoryLayout<EventHotKeyID>.size, nil, &hid)
            // Each shortcut has its own handler: pass the others' events on.
            guard hid.id == hk.id else { return OSStatus(eventNotHandledErr) }
            if GetEventKind(event) == UInt32(kEventHotKeyPressed) {
                // Pressed by Work For Me itself to do a job: not the user.
                if !OwnPresses.shared.mine(hk.shortcut) { hk.down() }
            } else {
                hk.up()
            }
            return noErr
        }, 2, &types, me, &handler)
        let status = RegisterEventHotKey(UInt32(shortcut.keyCode), shortcut.carbonModifiers, EventHotKeyID(signature: OSType(0x4646_4C4C), id: id),
                                         GetApplicationEventTarget(), 0, &ref)
        registered = status == noErr
    }

    deinit {
        if let ref { UnregisterEventHotKey(ref) }
        if let handler { RemoveEventHandler(handler) }
    }
}

// MARK: - Entry

let argv = CommandLine.arguments
let app = NSApplication.shared
// The ticket typeface; the bundle also lists it (ATSApplicationFontsPath).
Theme.Fonts.register()
if let i = argv.firstIndex(of: "--render-onboarding"), i + 1 < argv.count {
    exit(MainActor.assumeIsolated { OnboardingRender.run(to: argv[i + 1]) } ? 0 : 1)
} else if let i = argv.firstIndex(of: "--shot"), i + 1 < argv.count {
    Shots.run(name: argv[i + 1], argv: argv)
} else if let i = argv.firstIndex(of: "--self-test"), i + 1 < argv.count {
    SelfTest.run(outDir: argv[i + 1])
} else {
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    withExtendedLifetime(delegate) { app.run() }
}
