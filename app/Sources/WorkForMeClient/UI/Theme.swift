import AppKit
import CoreText
import SwiftUI

/// Work For Me design tokens. Every colour, font,
/// radius, spring and timing used by the overlay and the app comes from here.
public enum Theme {
    /// Light/dark colour from two hex values (alpha optional).
    static func dynamic(_ light: UInt32, _ dark: UInt32, la: CGFloat = 1, da: CGFloat = 1) -> Color {
        Color(nsColor: NSColor(name: nil) { app in
            let isDark = app.bestMatch(from: [.darkAqua, .vibrantDark, .accessibilityHighContrastDarkAqua]) != nil
            return isDark ? NSColor(hex: dark, alpha: da) : NSColor(hex: light, alpha: la)
        })
    }

    /// "Work order": a job ticket on carbon-copy paper. Colour says what is
    /// happening: paper = what you asked, canary = what it is doing now,
    /// pink copy = it needs your OK, ballpoint = its marks on your screen.
    /// Dark mode is the carbon sheet. Flat colour only: no gradients, no glow.
    public enum Palette {
        /// Ballpoint blue: the accent, its marks, primary buttons.
        public static let canopy = dynamic(0x2140B8, 0x7B92F0)
        public static let canopyHi = dynamic(0x3A57CC, 0x95A8F4)
        public static let canopyDeep = dynamic(0x182F8C, 0x6079E6)
        public static let canopySoft = dynamic(0x2140B8, 0x7B92F0, la: 0.10, da: 0.16)
        public static let sky = dynamic(0x6F86D8, 0x8EA1EE)
        /// Needs you (waiting, paused): deep pink, readable as text and strokes.
        public static let hold = dynamic(0xB8325A, 0xF59AB2)
        public static let holdDeep = dynamic(0x9A2448, 0xF7B2C4)
        /// Red ballpoint: errors and failed steps.
        public static let cutaway = dynamic(0xC8312B, 0xFF7A6E)
        /// Done: the ink tick.
        public static let landed = dynamic(0x1F3AA8, 0x8FA3F3)
        public static let ink = dynamic(0x1C2030, 0xECEEF4)
        public static let ink2 = dynamic(0x50566A, 0xA7ADBF)
        public static let ink3 = dynamic(0x7E8496, 0x7A8196)
        public static let hairline = dynamic(0x1C2030, 0xFFFFFF, la: 0.12, da: 0.10)
        public static let hairlineStrong = dynamic(0x1C2030, 0xFFFFFF, la: 0.20, da: 0.18)
        /// Paper (light) and carbon (dark).
        public static let surface = dynamic(0xF7F8F9, 0x151A2E)
        public static let surfaceSunken = dynamic(0xECEEF1, 0x0F1324)
        public static let materialTint = dynamic(0xF7F8F9, 0x151A2E)
        public static let stratos = Color(nsColor: NSColor(hex: 0x151A2E))
        /// Canary copy: the step it is doing right now. The same sheet in both
        /// modes, so text on it is always `onCopy`.
        public static let canary = Color(nsColor: NSColor(hex: 0xF5D94A))
        /// Pink copy: the step that needs your OK.
        public static let pinkCopy = Color(nsColor: NSColor(hex: 0xF2A7B8))
        /// Text on a canary or pink sheet, in light and dark mode.
        public static let onCopy = Color(nsColor: NSColor(hex: 0x1C2030))
        public static let onCopy2 = Color(nsColor: NSColor(hex: 0x1C2030, alpha: 0.68))
    }

    /// Kept for call sites that took a gradient: every "gradient" is one flat colour now.
    public enum Gradient {
        public static func colors(for s: BuddyState) -> [Color] {
            switch s {
            case .waiting, .paused: return [Palette.hold, Palette.hold]
            case .error: return [Palette.cutaway, Palette.cutaway]
            default: return [Palette.canopy, Palette.canopy]
            }
        }
        public static func body(for s: BuddyState) -> LinearGradient {
            LinearGradient(colors: colors(for: s), startPoint: .top, endPoint: .bottom)
        }
        /// Onboarding and demo backdrops: plain paper.
        public static let altitude = LinearGradient(colors: [Palette.surfaceSunken, Palette.surfaceSunken],
                                                    startPoint: .top, endPoint: .bottom)
    }

    public enum Typography {
        public static let display = Font.system(size: 26, weight: .semibold)
        public static let title = Font.system(size: 15, weight: .semibold)
        public static let headline = Font.system(size: 13, weight: .semibold)
        public static let body = Font.system(size: 13)
        public static let bubble = Font.system(size: 13.5, weight: .medium)
        public static let label = Font.system(size: 12, weight: .semibold)
        public static let callout = Font.system(size: 12)
        public static let caption = Font.system(size: 11, weight: .medium)
        public static let mono = Font.system(size: 11, design: .monospaced)
        public static let monoStrong = Font.system(size: 11, weight: .semibold, design: .monospaced)
        /// Small printed form labels ("WORK ORDER", "NEEDS YOUR OK"): condensed, used sparingly.
        public static let formLabel = Font.system(size: 9.5, weight: .semibold).width(.condensed)
        /// The step list, typed onto the ticket (Courier Prime, bundled; a system
        /// monospaced face if it is missing). Computed, so the bundled font
        /// registered at launch is found.
        public static var ticket: Font { Fonts.ticket(size: 12.5) }
        public static var ticketStrong: Font { Fonts.ticket(size: 12.5, bold: true) }
    }

    /// The bundled typewriter face for the step list.
    public enum Fonts {
        public static let ticketFamily = "Courier Prime"
        nonisolated(unsafe) static var registered = false

        public static var hasTicketFace: Bool { NSFont(name: "CourierPrime-Regular", size: 12) != nil }

        public static func ticket(size: CGFloat, bold: Bool = false) -> Font {
            guard hasTicketFace else { return .system(size: size - 0.5, weight: bold ? .semibold : .regular, design: .monospaced) }
            return .custom(ticketFamily, size: size).weight(bold ? .bold : .regular)
        }

        /// Register the bundled fonts for this process: `Contents/Resources/Fonts`
        /// in the app, or `app/Resources/Fonts` next to a `swift build` binary.
        public static func register() {
            guard !registered else { return }
            registered = true
            var dirs: [URL] = []
            if let r = Bundle.main.resourceURL { dirs.append(r.appendingPathComponent("Fonts")) }
            if let exe = Bundle.main.executableURL?.resolvingSymlinksInPath() {
                var d = exe.deletingLastPathComponent()
                for _ in 0..<6 {
                    dirs.append(d.appendingPathComponent("Resources/Fonts"))
                    d = d.deletingLastPathComponent()
                }
            }
            let fm = FileManager.default
            for dir in dirs {
                guard let names = try? fm.contentsOfDirectory(atPath: dir.path) else { continue }
                let fonts = names.filter { $0.hasSuffix(".ttf") || $0.hasSuffix(".otf") }
                guard !fonts.isEmpty else { continue }
                for f in fonts {
                    _ = CTFontManagerRegisterFontsForURL(dir.appendingPathComponent(f) as CFURL, .process, nil)
                }
                return
            }
        }
    }

    public enum Radius {
        public static let bubble: CGFloat = 8, popover: CGFloat = 10, window: CGFloat = 10, card: CGFloat = 6
        public static let field: CGFloat = 6, button: CGFloat = 6, segment: CGFloat = 5, keycap: CGFloat = 5
    }

    public enum Space {
        public static let s4: CGFloat = 4, s6: CGFloat = 6, s8: CGFloat = 8, s12: CGFloat = 12
        public static let s16: CGFloat = 16, s20: CGFloat = 20, s24: CGFloat = 24, s32: CGFloat = 32
        public static let popoverPadding: CGFloat = 14
    }

    public enum Motion {
        public static var reduce: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }
        static func spring(_ r: Double, _ d: Double) -> Animation {
            reduce ? .easeOut(duration: 0.2) : .spring(response: r, dampingFraction: d)
        }
        public static var snappy: Animation { spring(0.28, 0.82) }
        public static var buddy: Animation { spring(0.42, 0.72) }
        public static var soft: Animation { spring(0.55, 0.90) }
        public static var pop: Animation { spring(0.32, 0.60) }
    }

    public enum Duration {
        public static let micro = 0.12, fast = 0.18, base = 0.24, slow = 0.40
    }

    public enum Buddy {
        public static let size: CGFloat = 28
        public static let tip = CGPoint(x: 3, y: 3)
        public static let tipToCenter = CGSize(width: 13, height: 13)
        public static let restOffset = CGSize(width: 24, height: 20)
        public static let breathPeriod: Double = 3.6
        public static func flightDuration(_ d: CGFloat) -> Double { min(max(Double(d) / 900, 0.55), 1.2) / speed.factor }

        /// How fast the companion glides to a target (Settings > Drawings).
        public enum Speed: String, CaseIterable, Sendable {
            case slow, normal, fast
            public var factor: Double { self == .slow ? 0.65 : self == .fast ? 1.6 : 1 }
        }
        nonisolated(unsafe) public static var speed: Speed = .normal
        public static func arcLift(_ d: CGFloat) -> CGFloat { min(d * 0.22, 110) }
        public static let trailSamples = 12
        public static let trailStep: Double = 0.022
        public static let maxTilt: Double = 40
        public static let pillGap: CGFloat = 22
    }

    public enum Accessibility {
        public static var increaseContrast: Bool { NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast }
        public static var reduceTransparency: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency }
    }
}

/// What the Drop shows. One mapping from protocol labels, in one place.
public enum BuddyState: String, CaseIterable, Sendable {
    case idle, listening, thinking, working, waiting, paused, error, done

    public init(label: String) {
        switch label {
        case "Listening": self = .listening
        case "Thinking": self = .thinking
        case "Working": self = .working
        case "Paused": self = .paused
        case "Waiting for you": self = .waiting
        default: self = .idle
        }
    }

    public var word: String {
        switch self {
        case .idle: return ""
        case .listening: return "Listening"
        case .thinking: return "Thinking"
        case .working: return "Working"
        case .waiting: return "Waiting for you"
        case .paused: return "Paused"
        case .error: return "Error"
        case .done: return "Done"
        }
    }

    public var dot: Color {
        switch self {
        case .waiting, .paused: return Theme.Palette.hold
        case .error: return Theme.Palette.cutaway
        case .done: return Theme.Palette.landed
        default: return Theme.Palette.canopy
        }
    }

    /// The coloured edge of the label tab: canary while it works, pink when it
    /// needs you, ballpoint while it listens.
    public var stripe: Color {
        switch self {
        case .thinking, .working: return Theme.Palette.canary
        case .waiting, .paused: return Theme.Palette.pinkCopy
        case .error: return Theme.Palette.cutaway
        case .done: return Theme.Palette.landed
        case .listening: return Theme.Palette.canopy
        case .idle: return Theme.Palette.ink3
        }
    }
}

extension NSColor {
    convenience init(hex: UInt32, alpha: CGFloat = 1) {
        self.init(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
                  blue: CGFloat(hex & 0xFF) / 255, alpha: alpha)
    }
}

/// A sheet of paper (carbon in dark mode) lifted off the desk: solid fill,
/// a hairline edge and a short, crisp shadow. No blur, no glass.
public struct FloatingSurface<S: Shape>: ViewModifier {
    let shape: S
    let material: Material
    public func body(content: Content) -> some View {
        let contrast = Theme.Accessibility.increaseContrast
        content
            .background { shape.fill(Theme.Palette.surface) }
            .overlay(shape.stroke(contrast ? Theme.Palette.ink.opacity(0.35) : Theme.Palette.hairlineStrong,
                                  lineWidth: contrast ? 1 : 0.75))
            .shadow(color: .black.opacity(0.14), radius: 1.5, y: 1)
            .shadow(color: .black.opacity(0.08), radius: 8, y: 5)
    }
}

extension View {
    public func floatingSurface<S: Shape>(_ shape: S, material: Material = .ultraThinMaterial) -> some View {
        modifier(FloatingSurface(shape: shape, material: material))
    }
}
