import Foundation
import WorkForMeCore

/// Exact names published by the application, including those for locales
/// other than the current user's. No substring or frontmost-app fallback.
enum ApplicationNames {
    /// How a name matched a bundle. `identity`: its filename, bundle
    /// identifier, or a name in its own Info.plist. `localized`: only a
    /// translated name from one of its InfoPlist.strings.
    enum Match: Equatable { case identity, localized }

    static func match(_ query: String, url: URL) -> Match? {
        if isIdentity(query, url: url) { return .identity }
        guard let bundle = Bundle(url: url) else { return nil }
        return isTranslated(query, bundle: bundle, tags: bundle.localizations) ? .localized : nil
    }

    private static func equal(_ query: String, _ candidate: String?) -> Bool {
        candidate?.caseInsensitiveCompare(query) == .orderedSame
    }

    /// One Info.plist at most.
    static func isIdentity(_ query: String, url: URL) -> Bool {
        if equal(query, url.lastPathComponent) || equal(query, url.deletingPathExtension().lastPathComponent) { return true }
        guard let bundle = Bundle(url: url) else { return false }
        if equal(query, bundle.bundleIdentifier) { return true }
        return keys.contains { equal(query, bundle.infoDictionary?[$0] as? String) }
    }

    private static let keys = ["CFBundleDisplayName", "CFBundleName"]

    /// Reads a file for each language in `tags`.
    static func isTranslated(_ query: String, bundle: Bundle, tags: [String]) -> Bool {
        for key in keys {
            for tag in tags {
                let value: String?
                if #available(macOS 15.4, *), tag != "Base" {
                    value = bundle.localizedString(forKey: key, value: nil, table: "InfoPlist",
                                                   localizations: [Locale.Language(identifier: tag)])
                } else {
                    value = bundle.url(forResource: tag, withExtension: "lproj")
                        .flatMap { Bundle(url: $0) }?.localizedString(forKey: key, value: nil, table: "InfoPlist")
                }
                if value != key, equal(query, value) { return true }
            }
        }
        return false
    }

    static func matches(_ query: String, url: URL) -> Bool { match(query, url: url) != nil }

    /// What people call an app whose file has a longer name.
    static let makers = ["google", "microsoft", "adobe", "mozilla"]
    static let nicknames = ["vs code": "visual studio code", "vscode": "visual studio code", "settings": "system settings",
                            "system preferences": "system settings"]

    /// Fallback when the ordinary filename and running-app lookups miss.
    /// A localized name never wins over another app's identity: when any
    /// bundle matches by filename, bundle identifier or Info.plist name, only
    /// those count. Two matches at the deciding level resolve to nothing.
    ///
    /// The names every app has in every language are thousands of files, many
    /// seconds on a Mac with a normal number of apps ("open Chrome" took 20 s
    /// there). They are read last, and for `patience` seconds at most: a name
    /// not found by then is no app, and the brain tries a website or asks.
    static func installed(_ name: String, directories: [String] = OpenTarget.appDirectories(
        home: FileManager.default.homeDirectoryForCurrentUser.path
    ), patience: TimeInterval = 1) -> OpenTarget? {
        let fm = FileManager.default
        let query = name.trimmingCharacters(in: .whitespaces)
        guard !query.isEmpty, !query.contains("/"), !query.hasPrefix("~") else { return nil }
        let apps = directories.flatMap { dir in
            ((try? fm.contentsOfDirectory(at: URL(fileURLWithPath: dir), includingPropertiesForKeys: nil)) ?? [])
                .filter { $0.pathExtension.lowercased() == "app" }
        }
        func only(_ hits: [URL]) -> OpenTarget? { hits.count == 1 ? .app(path: hits[0].path) : nil }
        let identity = apps.filter { isIdentity(query, url: $0) }
        if !identity.isEmpty { return only(identity) }
        // "Teams" is Microsoft Teams, "VS Code" is Visual Studio Code.
        let low = query.lowercased()
        let called = Set(makers.map { "\($0) \(low)" } + [nicknames[low]].compactMap { $0 })
        let nicknamed = apps.filter { called.contains($0.deletingPathExtension().lastPathComponent.lowercased()) }
        if !nicknamed.isEmpty { return only(nicknamed) }
        let deadline = Date().addingTimeInterval(patience)
        var translated: [URL] = []
        for url in apps {
            if Date() > deadline { return nil }
            guard let bundle = Bundle(url: url) else { continue }
            if isTranslated(query, bundle: bundle, tags: bundle.localizations) { translated.append(url) }
        }
        return only(translated)
    }
}
