import Foundation
import Testing
@testable import WorkForMeCore

/// Only the user's own press switches Work For Me on or off.
@Suite struct OwnPressesTests {
    static let cmd: UInt64 = 0x0010_0000
    static let cmdL = Shortcut("cmd+l")!

    @Test func aKeyItPressedItselfIsNotTheUser() {
        let own = OwnPresses()
        #expect(!own.mine(Self.cmdL, at: 10))
        own.note(keyCode: Self.cmdL.keyCode, flags: Self.cmd, at: 10)
        #expect(own.mine(Self.cmdL, at: 10.2))
        #expect(!own.mine(Shortcut("cmd+k")!, at: 10.2), "another key")
        #expect(!own.mine(Shortcut("shift+cmd+l")!, at: 10.2), "another combination")
        #expect(!own.mine(Self.cmdL, at: 11.1), "a second later it is the user")
    }

    @Test func otherFlagBitsDoNotMatter() {
        let own = OwnPresses()
        // The left-Command and non-coalesced bits real events carry.
        own.note(keyCode: Self.cmdL.keyCode, flags: Self.cmd | 0x8 | 0x100, at: 1)
        #expect(own.mine(Self.cmdL, at: 1))
    }

    @Test func keysOfTheAppInFrontAreRefusedAsShortcuts() {
        for combo in ["cmd+l", "cmd+k", "cmd+r", "shift+cmd+t", "shift+cmd+n", "cmd+1"] {
            let s = Shortcut(combo)!
            #expect(!ShortcutRules.allowed(s), "\(combo)")
            #expect(ShortcutRules.conflict(s)?.message.contains("belongs to the app you are in") == true, "\(combo)")
        }
        for combo in ["control+l", "option+cmd+l", "control+cmd+l", "control+shift+space", "option+space"] {
            #expect(ShortcutRules.allowed(Shortcut(combo)!), "\(combo)")
        }
        #expect(ShortcutRules.conflict(.defaultOpen) == nil, "⇧⌘Space stays")
        #expect(ShortcutRules.allowed(Shortcut(keyCode: 96, modifiers: [.cmd])), "⌘F5: function keys are free")
    }

    /// Saved by an older version: the switch moves to the one that works on
    /// this Mac, also when a ⌃Space clash was handled before, and it is said once.
    @Test func aSavedCommandLMovesToOneThatWorks() throws {
        let d = MemoryDefaults()
        struct Old: Encodable {
            var talk = OwnPressesTests.cmdL
            var memoryEnabled = false
        }
        d.set(try JSONEncoder().encode(Old()), forKey: CompanionSettings.defaultsKey)
        d.set(true, forKey: CompanionSettings.talkMovedKey)
        let got = CompanionSettings.load(from: d, symbolicHotKeys: nil, keyboardSources: 2)
        #expect(got.refused == Self.cmdL && !got.moved)
        #expect(got.settings.talk == SystemShortcuts.fallbackTalk)
        #expect(got.settings.memoryEnabled == false, "the rest is kept")
        let note = SystemShortcuts.refusedNote(from: Self.cmdL, to: got.settings.talk)
        #expect(note.contains("⌘L") && note.contains("⌃⇧Space"))
        let next = CompanionSettings.load(from: d, symbolicHotKeys: nil, keyboardSources: 2)
        #expect(next.refused == nil && next.settings.talk == SystemShortcuts.fallbackTalk)
    }

    @Test func withOneKeyboardItMovesToControlSpace() throws {
        let d = MemoryDefaults()
        struct Old: Encodable { var talk = OwnPressesTests.cmdL }
        d.set(try JSONEncoder().encode(Old()), forKey: CompanionSettings.defaultsKey)
        let got = CompanionSettings.load(from: d, symbolicHotKeys: nil, keyboardSources: 1)
        #expect(got.settings.talk == Shortcut.defaultTalk && got.refused == Self.cmdL)
    }
}
