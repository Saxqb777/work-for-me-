import AppKit
import WorkForMeClient
import WorkForMeCore
import SwiftUI

// Decorative art for the onboarding top band (flat paper).
// All of it is hidden from VoiceOver; every fact it shows is also in text.

private let paper = Color(nsColor: NSColor(hex: 0xF7F8F9))
private let paperInk = Color(nsColor: NSColor(hex: 0x1C2030))
private let paperInk2 = Color(nsColor: NSColor(hex: 0x50566A))
private let paperLine = Color(nsColor: NSColor(hex: 0xD3D7DE))
private let ballpoint = Color(nsColor: NSColor(hex: 0x2140B8))

/// Paper chip on the band, with an optional selected ring and check.
private struct SkyChip: View {
    let text: String
    var icon: String?
    var on = false
    var body: some View {
        HStack(spacing: 6) {
            if let icon { Image(systemName: icon).font(.system(size: 12, weight: .semibold)) }
            Text(text).font(.system(size: 13, weight: .semibold))
            if on { Image(systemName: "checkmark.circle.fill").font(.system(size: 12, weight: .bold)).foregroundStyle(ballpoint) }
        }
        .foregroundStyle(paperInk)
        .padding(.horizontal, 13).frame(height: 32)
        .background(Capsule().fill(paper.opacity(on ? 1 : 0.88)))
        .overlay(Capsule().stroke(on ? ballpoint : paperLine, lineWidth: on ? 2 : 1))
        .shadow(color: .black.opacity(0.12), radius: 1.5, y: 1)
        .fixedSize()
    }
}

/// A small app window on the band.
private struct MiniWindow<Content: View>: View {
    var width: CGFloat
    var height: CGFloat
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 5) {
                ForEach([0xFF5F57, 0xFEBC2E, 0x28C840] as [UInt32], id: \.self) {
                    Circle().fill(Color(nsColor: NSColor(hex: $0))).frame(width: 8, height: 8)
                }
            }
            .padding(.leading, 10).padding(.top, 9)
            content.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .frame(width: width, height: height)
        .background(RoundedRectangle(cornerRadius: 6).fill(paper))
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(paperLine, lineWidth: 1))
        .shadow(color: .black.opacity(0.10), radius: 6, y: 4)
    }
}

private func lines(_ widths: [CGFloat]) -> some View {
    VStack(alignment: .leading, spacing: 7) {
        ForEach(widths.indices, id: \.self) { i in Capsule().fill(Color.black.opacity(0.10)).frame(width: widths[i], height: 5) }
    }
}

struct ShareArt: View {
    let recipients: [String]
    let privateApp: String?
    var body: some View {
        HStack(spacing: 22) {
            ZStack {
                if privateApp != nil {
                    // Every other window is blacked out before anything is sent.
                    RoundedRectangle(cornerRadius: 6).fill(Color.black.opacity(0.82))
                        .frame(width: 150, height: 96).offset(x: -46, y: -18)
                    RoundedRectangle(cornerRadius: 6).fill(Color.black.opacity(0.82))
                        .frame(width: 120, height: 80).offset(x: 62, y: 26)
                }
                MiniWindow(width: 190, height: 112) {
                    HStack(alignment: .top, spacing: 8) {
                        RoundedRectangle(cornerRadius: 5).fill(Color.black.opacity(0.06)).frame(width: 56, height: 72)
                        lines([96, 80, 104, 60])
                    }
                    .padding(10)
                }
                Text(privateApp.map { "Only \($0)" } ?? "Your screen")
                    .font(.system(size: 12, weight: .bold)).foregroundStyle(paperInk)
                    .padding(.horizontal, 9).frame(height: 22)
                    .background(Capsule().fill(paper)).overlay(Capsule().stroke(paperLine))
                    .offset(y: 64)
            }
            HStack(spacing: 6) {
                ForEach(0..<5) { _ in Circle().fill(Color.white.opacity(0.9)).frame(width: 5, height: 5) }
                Image(systemName: "arrowtriangle.right.fill").font(.system(size: 12)).foregroundStyle(.white)
            }
            VStack(alignment: .leading, spacing: 8) {
                if recipients.isEmpty {
                    SkyChip(text: "This Mac only", icon: "desktopcomputer", on: true)
                } else {
                    ForEach(recipients.prefix(3), id: \.self) { SkyChip(text: $0, icon: "building.2.fill") }
                }
            }
        }
        .environment(\.colorScheme, .light)
    }
}

struct PermissionsArt: View {
    let granted: [Bool]
    var body: some View {
        HStack(spacing: 26) {
            tile("hand.tap.fill", "Act", granted[0])
            tile("rectangle.dashed.badge.record", "See", granted[1])
            tile("mic.fill", "Hear", granted[2])
        }
        .environment(\.colorScheme, .light)
    }

    func tile(_ icon: String, _ word: String, _ on: Bool) -> some View {
        VStack(spacing: 8) {
            Image(systemName: icon).font(.system(size: 30, weight: .semibold)).foregroundStyle(paperInk)
                .frame(width: 78, height: 78)
                .background(RoundedRectangle(cornerRadius: 8).fill(paper))
                .overlay(alignment: .topTrailing) {
                    Image(systemName: on ? "checkmark.circle.fill" : "circle.dashed")
                        .font(.system(size: 20, weight: .bold))
                        .foregroundStyle(on ? Color(nsColor: NSColor(hex: 0x1F3AA8)) : paperInk2)
                        .background(Circle().fill(paper))
                        .offset(x: 7, y: -7)
                }
                .shadow(color: .black.opacity(0.10), radius: 5, y: 3)
            Text(word).font(.system(size: 13, weight: .bold)).foregroundStyle(paperInk)
                .padding(.horizontal, 9).frame(height: 22).background(Capsule().fill(paper.opacity(0.9)))
        }
    }
}

/// The practice directory with the Drop doing the search (first try).
struct PracticeStage: View {
    let phase: GuidePhase

    // Stage coordinates (720 x 168): the card's search field and button
    // (header 14 + 17, gap 10, field 28 high).
    static let card = CGRect(x: 150, y: 22, width: 380, height: 126)
    static let field = CGPoint(x: 150 + 16 + 150, y: 22 + 14 + 17 + 10 + 14)
    /// Near the button's right edge, so the Drop does not hide its label.
    static let search = CGPoint(x: 150 + 16 + 230 + 8 + 66, y: 22 + 14 + 17 + 10 + 20)
    static let rest = CGPoint(x: 610, y: 116)

    var query: String { phase.rawValue >= GuidePhase.typing.rawValue ? "Jev" : "" }
    var result: String { phase == .done ? "Results for Jev: Jev Lindqvist" : "No search yet" }

    var target: CGPoint {
        switch phase {
        case .idle, .asked: return Self.rest
        case .clickField, .typing: return Self.field
        case .pressSearch, .done: return Self.search
        }
    }

    var buddy: BuddyState {
        switch phase {
        case .idle: return .idle
        case .asked: return .thinking
        case .clickField, .typing, .pressSearch: return .working
        case .done: return .done
        }
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 5) {
                    ForEach([0xFF5F57, 0xFEBC2E, 0x28C840] as [UInt32], id: \.self) {
                        Circle().fill(Color(nsColor: NSColor(hex: $0))).frame(width: 9, height: 9)
                    }
                    Text("Practice: Directory").font(.system(size: 13, weight: .semibold)).foregroundStyle(paperInk).padding(.leading, 8)
                }
                HStack(spacing: 8) {
                    HStack(spacing: 6) {
                        Image(systemName: "magnifyingglass").font(.system(size: 11)).foregroundStyle(paperInk2)
                        Text(query.isEmpty ? "Search people" : query).font(.system(size: 13))
                            .foregroundStyle(query.isEmpty ? paperInk2 : paperInk)
                        Spacer()
                    }
                    .padding(.horizontal, 9).frame(width: 230, height: 28)
                    .background(RoundedRectangle(cornerRadius: 5).fill(paper))
                    .overlay(RoundedRectangle(cornerRadius: 5).stroke(phase == .clickField || phase == .typing ? ballpoint : paperLine,
                                                                      lineWidth: phase == .clickField || phase == .typing ? 2 : 1))
                    Text("Search").font(.system(size: 13, weight: .semibold)).foregroundStyle(paperInk)
                        .frame(width: 76, height: 28)
                        .background(RoundedRectangle(cornerRadius: 5).fill(Color(nsColor: NSColor(hex: 0xECEEF1))))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(phase == .pressSearch ? ballpoint : paperLine,
                                                                          lineWidth: phase == .pressSearch ? 2 : 1))
                }
                HStack(spacing: 6) {
                    if phase == .done {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(Color(nsColor: NSColor(hex: 0x1F3AA8)))
                    }
                    Text(result).font(.system(size: 12, design: .monospaced)).foregroundStyle(paperInk2)
                }
            }
            .padding(.horizontal, 16).padding(.top, 14)
            .frame(width: Self.card.width, height: Self.card.height, alignment: .topLeading)
            .background(RoundedRectangle(cornerRadius: 8).fill(paper))
            .shadow(color: .black.opacity(0.10), radius: 8, y: 5)
            .offset(x: Self.card.minX, y: Self.card.minY)

            if phase == .asked {
                Text("\u{201C}Search the directory for Jev\u{201D}")
                    .font(.system(size: 13, weight: .semibold)).foregroundStyle(paperInk)
                    .padding(.horizontal, 12).frame(height: 32)
                    .background(Capsule().fill(paper))
                    .shadow(color: .black.opacity(0.10), radius: 4, y: 2)
                    .fixedSize()
                    .offset(x: 470, y: 64)
            }
            // The ink circle around what it is about to click, with its step tag.
            if phase.running && phase != .asked {
                // Round the whole field, or the whole button (the field row is centred at y 77).
                let ring: (center: CGPoint, rx: CGFloat) = target == Self.field
                    ? (CGPoint(x: 281, y: 77), 128) : (CGPoint(x: 442, y: 77), 52)
                Canvas { ctx, _ in
                    ctx.stroke(InkLoop.path(center: ring.center, rx: ring.rx, ry: 22), with: .color(ballpoint),
                               style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))
                }
                .frame(width: 720, height: OnboardingView.practiceHeight)
                .allowsHitTesting(false)
                Text(phase.caption).font(.system(size: 11.5, weight: .bold, design: .monospaced)).foregroundStyle(.white)
                    .padding(.horizontal, 8).frame(height: 22)
                    .background(RoundedRectangle(cornerRadius: 3).fill(ballpoint))
                    .fixedSize()
                    .offset(x: ring.center.x + ring.rx * 0.4, y: ring.center.y + 26)
            }
        }
        .frame(width: 720, height: OnboardingView.practiceHeight)
        .environment(\.colorScheme, .light)
    }
}
