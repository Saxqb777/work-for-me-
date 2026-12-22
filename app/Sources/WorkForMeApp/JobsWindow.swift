import AppKit
import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// The tabs of the Jobs window, in the order they sit on the strip.
enum JobsTab: String, CaseIterable, Identifiable {
    case jobs = "Jobs", scheduled = "Scheduled", people = "People", routines = "Routines"
    case apps = "Apps", browser = "Browser", phone = "Phone", settings = "Settings"
    var id: String { rawValue }
    /// ⌘1 to ⌘8, in strip order.
    var key: KeyEquivalent {
        KeyEquivalent(Character(String((Self.allCases.firstIndex(of: self) ?? 0) + 1)))
    }

    /// One plain line under the tab name, so each page says what it is for.
    var blurb: String {
        switch self {
        case .jobs: return "Every job it did, step by step, with how long each part took."
        case .scheduled: return "Jobs that start on their own at a time you pick. Off until you turn it on."
        case .people: return "Who is who and what you prefer, so \u{201C}email Sam\u{201D} finds the right Sam."
        case .routines: return "Jobs you saved to repeat with new words."
        case .apps: return "Apps it can work in directly, without clicking through them."
        case .browser: return "Read and act on web pages directly, through the browser extension."
        case .phone: return "Send jobs and answer its questions from your phone, on your home Wi-Fi."
        case .settings: return ""
        }
    }
}

/// What the window shows; the receipt and the menu open it on a tab, and on
/// a page of Settings.
final class JobsSelection: ObservableObject {
    @Published var tab: JobsTab = .jobs
    @Published var settings: SettingsView.Pane = .general
}

/// One window for everything that is not the job in hand: past jobs, the
/// features that run on their own, and Settings. Tabs sit on top like the
/// tabs of index cards.
struct JobsView: View {
    @ObservedObject var state: AppState
    @ObservedObject var selection: JobsSelection
    @StateObject private var schedules = SchedulesModel()
    @StateObject private var memory = MemoryModel()
    @StateObject private var routines = RoutinesModel()
    @StateObject private var skills = SkillsModel()
    @StateObject private var browser = BrowserModel()
    @StateObject private var phone = PhoneModel()

    static let size = CGSize(width: 880, height: 620)

    var body: some View {
        VStack(spacing: 0) {
            strip
            page
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(P.surface)
        }
        .frame(minWidth: Self.size.width, minHeight: Self.size.height)
        .background(P.surfaceSunken)
        .ignoresSafeArea(.container, edges: .top)
        .tint(P.canopy)
    }

    /// The tab strip runs along the title bar, right of the window buttons.
    private var strip: some View {
        HStack(alignment: .bottom, spacing: 2) {
            ForEach(JobsTab.allCases) { tab in
                let on = selection.tab == tab
                Button { selection.tab = tab } label: {
                    Text(tab.rawValue)
                        .font(.system(size: 12, weight: on ? .semibold : .regular))
                        .foregroundStyle(on ? P.ink : P.ink2)
                        .padding(.horizontal, 12)
                        .frame(height: 28)
                        .background {
                            if on {
                                CardTab().fill(P.surface)
                                CardTab().stroke(P.hairlineStrong, lineWidth: 0.5)
                            }
                        }
                        .overlay(alignment: .top) {
                            if on { Rectangle().fill(P.canopy).frame(height: 2).padding(.horizontal, 6) }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(tab.rawValue)
                .accessibilityAddTraits(on ? .isSelected : [])
                .keyboardShortcut(tab.key, modifiers: .command)
            }
            Spacer(minLength: 0)
        }
        .padding(.leading, 84)  // clear of the window buttons
        .padding(.top, 8)
        .frame(height: 44, alignment: .bottom)
        .overlay(alignment: .bottom) { Rectangle().fill(P.hairlineStrong).frame(height: 0.5) }
    }

    @ViewBuilder private var page: some View {
        switch selection.tab {
        case .jobs: HistoryView(state: state)
        case .settings: SettingsView(state: state, selection: selection)
        case .scheduled: FeaturePage(tab: .scheduled) { ScheduledPane(model: schedules) }
        case .people: FeaturePage(tab: .people) { PeoplePane(model: memory) }
        case .routines: FeaturePage(tab: .routines) { RoutinesPane(model: routines) }
        case .apps: FeaturePage(tab: .apps) { AppsPane(model: skills) }
        case .browser: FeaturePage(tab: .browser) { BrowserPane(model: browser) }
        case .phone: FeaturePage(tab: .phone) { PhonePane(model: phone) }
        }
    }
}

/// An index-card tab: rounded at the top, open at the bottom where it joins the page.
struct CardTab: Shape {
    var radius: CGFloat = 5
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.maxY + 1))
        p.addLine(to: CGPoint(x: r.minX, y: r.minY + radius))
        p.addQuadCurve(to: CGPoint(x: r.minX + radius, y: r.minY), control: CGPoint(x: r.minX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX - radius, y: r.minY))
        p.addQuadCurve(to: CGPoint(x: r.maxX, y: r.minY + radius), control: CGPoint(x: r.maxX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.maxY + 1))
        return p
    }
}

/// A feature page: its name and what it is for, then its form.
struct FeaturePage<Content: View>: View {
    let tab: JobsTab
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 3) {
                Text(tab.rawValue).font(T.title).foregroundStyle(P.ink)
                Text(tab.blurb).font(T.callout).foregroundStyle(P.ink2)
            }
            .padding(.top, 18).padding(.bottom, 4)
            .overForm()
            content()
                .formStyle(.grouped)
                .toggleStyle(CanopySwitch())
                .scrollContentBackground(.hidden)
        }
    }
}

/// The Jobs window itself: one per app, opened on a tab.
enum JobsWindow {
    static func make(state: AppState, selection: JobsSelection) -> NSWindow {
        let host = NSHostingController(rootView: JobsView(state: state, selection: selection))
        let w = NSWindow(contentViewController: host)
        w.styleMask = [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
        w.title = "Work For Me"
        w.titleVisibility = .hidden
        w.titlebarAppearsTransparent = true
        w.setContentSize(JobsView.size)
        w.contentMinSize = JobsView.size
        w.isReleasedWhenClosed = false
        w.setFrameAutosaveName("WorkForMeJobs")
        return w
    }
}
