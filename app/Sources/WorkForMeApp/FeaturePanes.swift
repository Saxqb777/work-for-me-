import AppKit
import CoreImage.CIFilterBuiltins
import WorkForMeClient
import WorkForMeCore
import SwiftUI

// The pages of the Jobs window for the features that keep their own data in
// the brain (schedules, the memory book, routines, skill packs, the browser
// link, the phone remote). Each runs `workforme <feature> --json` through
// its model and shows what it answered; nothing here decides anything.

/// A failed command, in the brain's own words.
private struct PaneError: View {
    let text: String?
    var body: some View {
        if let text {
            HStack(alignment: .top, spacing: 6) {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 10.5)).foregroundStyle(P.cutaway)
                Text(text).font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
    }
}

/// An empty list says what to do, not that it is empty.
private struct EmptyLine: View {
    let text: String
    var body: some View {
        Text(text).font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
    }
}

private enum When {
    static let relative: RelativeDateTimeFormatter = {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .full
        return f
    }()

    static func from(_ d: Date?) -> String? { d.map { relative.localizedString(for: $0, relativeTo: Date()) } }
    static func iso(_ s: String?) -> Date? {
        guard let s else { return nil }
        let f = ISO8601DateFormatter()
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: s)
    }
}

// MARK: - Scheduled

struct ScheduledPane: View {
    @ObservedObject var model: SchedulesModel
    @ViewState private var phrase = ""
    @ViewState private var removing: Schedules.Item?

    var body: some View {
        Form {
            Section {
                Toggle(isOn: Binding(get: { model.answer.enabled }, set: { model.setEnabled($0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Run scheduled jobs")
                        Text("A scheduled job runs like one you typed, in the mode you picked for new jobs. If it needs your OK it asks and waits; it never says yes by itself. Runs missed while the Mac slept are skipped, not done late.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                .disabled(model.working)
            }
            Section(header: FormHeader("New")) {
                HStack(spacing: 8) {
                    TextField("", text: $phrase, prompt: Text("every weekday at 9, clear my inbox"))
                        .font(T.ticket).textFieldStyle(.roundedBorder)
                        .onSubmit(add)
                    Button("Add", action: add).buttonStyle(PrimaryButton())
                        .disabled(phrase.trimmingCharacters(in: .whitespaces).isEmpty || model.working)
                }
                Text("Say when, then the job: \u{201C}in 20 minutes, check the build\u{201D}, \u{201C}every Friday at 5, send the timesheet\u{201D}."
                     + (model.answer.zone.map { " Times are \($0)." } ?? ""))
                    .font(T.callout).foregroundStyle(P.ink2)
            }
            Section(header: FormHeader("Schedule")) {
                if model.answer.items.isEmpty {
                    EmptyLine(text: "Nothing scheduled. Add one above.")
                }
                ForEach(model.answer.items) { item in row(item) }
            }
            PaneError(text: model.error)
        }
        .onAppear { model.refresh() }
        .alert("Remove this schedule?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            Button("Remove", role: .destructive) { if let r = removing { model.remove(r.id) }; removing = nil }
            Button("Cancel", role: .cancel) { removing = nil }
        } message: {
            Text(removing?.task ?? "")
        }
    }

    private func add() {
        let p = phrase.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !p.isEmpty else { return }
        model.add(p) { ok in if ok { phrase = "" } }
    }

    private func row(_ item: Schedules.Item) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: item.paused ? "pause.circle" : "clock").font(.system(size: 13))
                .foregroundStyle(item.paused ? P.ink3 : P.canopy).frame(width: 18)
            VStack(alignment: .leading, spacing: 3) {
                Text(item.task).font(T.ticketStrong).foregroundStyle(P.ink).lineLimit(2)
                Text(item.when + (item.paused ? " · paused" : When.from(item.nextDate).map { " · next \($0)" } ?? ""))
                    .font(T.caption).foregroundStyle(P.ink2)
                if let last = item.last {
                    Text("Last: \(last.outcome)\(last.detail.isEmpty ? "" : ", \(last.detail)")"
                         + (When.from(When.iso(last.at)).map { " (\($0))" } ?? ""))
                        .font(T.caption).foregroundStyle(last.outcome == "done" ? P.ink3 : P.hold).lineLimit(2)
                }
            }
            Spacer(minLength: 8)
            Button("Run now") { model.runNow(item.id) }.buttonStyle(LinkButton(color: P.canopy))
            Button(item.paused ? "Resume" : "Pause") { item.paused ? model.resume(item.id) : model.pause(item.id) }
                .buttonStyle(LinkButton())
            Button("Remove") { removing = item }.buttonStyle(LinkButton(color: P.cutaway))
        }
        .disabled(model.working)
        .padding(.vertical, 2)
        .accessibilityElement(children: .contain)
    }
}

// MARK: - People

struct PeoplePane: View {
    @ObservedObject var model: MemoryModel
    @ViewState private var name = ""
    @ViewState private var email = ""
    @ViewState private var handle = ""
    @ViewState private var org = ""
    @ViewState private var fact = ""
    @ViewState private var clearing = false

    var body: some View {
        Form {
            Section {
                Toggle(isOn: Binding(get: { model.answer.enabled }, set: { model.setEnabled($0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Use what it knows about people")
                        Text("Kept on this Mac only. When a job names someone, just that person's details go to the model with the job. You can also say \u{201C}remember that Sam is sam@example.com\u{201D}.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                .disabled(model.working)
            }
            Section(header: FormHeader("People")) {
                if model.people.isEmpty { EmptyLine(text: "No one yet. Add someone below, or tell it while you work.") }
                ForEach(model.people) { p in
                    HStack(alignment: .top, spacing: 10) {
                        Text(initials(p.name)).font(.system(size: 10.5, weight: .bold)).foregroundStyle(P.canopy)
                            .frame(width: 26, height: 26)
                            .background(Circle().stroke(P.canopy.opacity(0.5), lineWidth: 1))
                        VStack(alignment: .leading, spacing: 2) {
                            Text(p.name + (p.org.isEmpty ? "" : " · \(p.org)")).font(T.headline).foregroundStyle(P.ink)
                            let reach = [p.email, p.handle, p.phone].filter { !$0.isEmpty }.joined(separator: "  ")
                            if !reach.isEmpty { Text(reach).font(T.ticket).foregroundStyle(P.ink2).textSelection(.enabled) }
                            if !p.aliases.isEmpty { Text("Also: " + p.aliases.joined(separator: ", ")).font(T.caption).foregroundStyle(P.ink3) }
                            if !p.notes.isEmpty { Text(p.notes).font(T.caption).foregroundStyle(P.ink3).lineLimit(2) }
                        }
                        Spacer()
                        Button("Remove") { model.remove(id: p.id) }.buttonStyle(LinkButton(color: P.cutaway))
                    }
                    .padding(.vertical, 2)
                }
                HStack(spacing: 6) {
                    TextField("", text: $name, prompt: Text("Name")).textFieldStyle(.roundedBorder).frame(width: 130)
                    TextField("", text: $email, prompt: Text("Email")).textFieldStyle(.roundedBorder)
                    TextField("", text: $handle, prompt: Text("@handle")).textFieldStyle(.roundedBorder).frame(width: 110)
                    TextField("", text: $org, prompt: Text("Company")).textFieldStyle(.roundedBorder).frame(width: 110)
                    Button("Add", action: addPerson).buttonStyle(PrimaryButton())
                        .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty || model.working)
                }
            }
            Section(header: FormHeader("Things to remember")) {
                if model.facts.isEmpty { EmptyLine(text: "Preferences and facts, like \u{201C}I sign emails with Best, Sam\u{201D}.") }
                ForEach(model.facts) { f in
                    HStack(spacing: 10) {
                        Text(f.text).font(T.body).foregroundStyle(P.ink).textSelection(.enabled)
                        Spacer()
                        Button("Remove") { model.remove(id: f.id) }.buttonStyle(LinkButton(color: P.cutaway))
                    }
                }
                HStack(spacing: 6) {
                    TextField("", text: $fact, prompt: Text("I prefer meetings after 10")).textFieldStyle(.roundedBorder)
                        .onSubmit(addFact)
                    Button("Add", action: addFact).buttonStyle(PrimaryButton())
                        .disabled(fact.trimmingCharacters(in: .whitespaces).isEmpty || model.working)
                }
            }
            Section {
                Button("Forget everyone and everything") { clearing = true }
                    .buttonStyle(LinkButton(color: P.cutaway))
                    .disabled(model.isEmpty || model.working)
            }
            PaneError(text: model.error)
        }
        .onAppear { model.refresh() }
        .alert("Forget everyone and everything?", isPresented: $clearing) {
            Button("Forget all", role: .destructive) { model.clear() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Every person and fact is deleted from this Mac. This can't be undone.")
        }
    }

    private func initials(_ name: String) -> String {
        String(name.split(separator: " ").prefix(2).compactMap(\.first)).uppercased()
    }

    private func addPerson() {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !n.isEmpty else { return }
        func clean(_ s: String) -> String? {
            let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
            return t.isEmpty ? nil : t
        }
        let fields = MemoryBookCommand.Fields(email: clean(email), handle: clean(handle), org: clean(org))
        model.addPerson(name: n, fields: fields) { ok in
            if ok { name = ""; email = ""; handle = ""; org = "" }
        }
    }

    private func addFact() {
        let f = fact.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !f.isEmpty else { return }
        model.addFact(f) { ok in if ok { fact = "" } }
    }
}

// MARK: - Routines

struct RoutinesPane: View {
    @ObservedObject var model: RoutinesModel
    @ViewState private var renaming: TaughtRoutines.Routine?
    @ViewState private var newName = ""
    @ViewState private var clearing = false

    var body: some View {
        Form {
            Section(header: FormHeader("How to teach it")) {
                VStack(alignment: .leading, spacing: 6) {
                    teachLine("1", "Ask for a job once, for example \u{201C}send the weekly report to maria@example.com\u{201D}.")
                    teachLine("2", "When it is done, say \u{201C}save that as weekly report\u{201D}.")
                    teachLine("3", "Next time, say \u{201C}do the weekly report for Omar\u{201D}. It repeats the steps with the new words.")
                }
                .padding(.vertical, 2)
            }
            Section(header: FormHeader("Saved")) {
                if model.routines.isEmpty { EmptyLine(text: "No routines yet.") }
                ForEach(model.routines) { r in
                    HStack(alignment: .top, spacing: 10) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(r.name).font(T.headline).foregroundStyle(P.ink)
                            Text(r.usage).font(T.ticket).foregroundStyle(P.canopy).textSelection(.enabled)
                            Text(r.summary).font(T.caption).foregroundStyle(P.ink2).lineLimit(2)
                            if r.runs > 0 {
                                Text("Run \(r.runs) time\(r.runs == 1 ? "" : "s")").font(T.caption).foregroundStyle(P.ink3)
                            }
                        }
                        Spacer()
                        Button("Rename") { newName = r.name; renaming = r }.buttonStyle(LinkButton())
                        Button("Remove") { model.remove(name: r.name) }.buttonStyle(LinkButton(color: P.cutaway))
                    }
                    .padding(.vertical, 2)
                }
            }
            if !model.routines.isEmpty {
                Section {
                    Button("Remove all routines") { clearing = true }.buttonStyle(LinkButton(color: P.cutaway))
                }
            }
            PaneError(text: model.error)
        }
        .disabled(model.working)
        .onAppear { model.refresh() }
        .alert("Rename routine", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField("Name", text: $newName)
            Button("Rename") {
                if let r = renaming, !newName.trimmingCharacters(in: .whitespaces).isEmpty {
                    model.rename(name: r.name, to: newName.trimmingCharacters(in: .whitespaces))
                }
                renaming = nil
            }
            Button("Cancel", role: .cancel) { renaming = nil }
        }
        .alert("Remove all routines?", isPresented: $clearing) {
            Button("Remove all", role: .destructive) { model.clear() }
            Button("Cancel", role: .cancel) {}
        }
    }

    private func teachLine(_ n: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(n).font(T.ticketStrong).foregroundStyle(P.canopy).frame(width: 12)
            Text(text).font(T.callout).foregroundStyle(P.ink).fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: - Apps

struct AppsPane: View {
    @ObservedObject var model: SkillsModel

    var body: some View {
        Form {
            Section(header: FormHeader("Skill packs")) {
                if !model.answer.enabled {
                    EmptyLine(text: "Skill packs are off in the brain's settings, so jobs click through apps instead.")
                }
                if model.packs.isEmpty && model.error == nil { EmptyLine(text: "Loading the packs…") }
                ForEach(model.packs) { pack in
                    Toggle(isOn: Binding(get: { pack.enabled }, set: { model.set(pack.id, enabled: $0) })) {
                        HStack(spacing: 8) {
                            Text(pack.name).font(T.body).foregroundStyle(P.ink)
                            if pack.web {
                                Text("WEB").font(T.formLabel).tracking(0.6).foregroundStyle(P.ink3)
                                    .padding(.horizontal, 4).frame(height: 14)
                                    .overlay(RoundedRectangle(cornerRadius: 3).stroke(P.hairlineStrong, lineWidth: 0.5))
                            }
                            Text(pack.apps.joined(separator: ", ")).font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
                        }
                    }
                }
            }
            Section {
                Text("A pack lets a job use the app's own commands (AppleScript, Shortcuts, links) instead of clicking. It is faster, and the same safety checks apply: it still asks before it sends, deletes or pays.")
                    .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            }
            PaneError(text: model.error)
        }
        .disabled(model.working)
        .onAppear { model.refresh() }
    }
}

// MARK: - Browser

struct BrowserPane: View {
    @ObservedObject var model: BrowserModel

    /// The extension ships inside the app (bundle.sh); a build from source has it in clients/.
    static var extensionFolder: URL? {
        guard let u = Bundle.main.resourceURL?.appendingPathComponent("browser-extension"),
              FileManager.default.fileExists(atPath: u.appendingPathComponent("manifest.json").path) else { return nil }
        return u
    }

    var body: some View {
        Form {
            Section(header: FormHeader("Connect a browser")) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("1. In Chrome, Edge, Brave or Arc, open the extensions page and turn on Developer mode.")
                    Text("2. Choose Load unpacked and pick the browser-extension folder.")
                    Text("3. Press Pair below and type the code into the extension.")
                }
                .font(T.callout).foregroundStyle(P.ink).fixedSize(horizontal: false, vertical: true)
                if let folder = Self.extensionFolder {
                    Button("Show the browser-extension folder") { NSWorkspace.shared.activateFileViewerSelecting([folder]) }
                        .buttonStyle(LinkButton(color: P.canopy))
                }
                if let code = model.code {
                    HStack(spacing: 14) {
                        Text(code).font(Theme.Fonts.ticket(size: 26, bold: true)).foregroundStyle(P.ink)
                            .textSelection(.enabled)
                            .padding(.horizontal, 14).frame(height: 48)
                            .background(RoundedRectangle(cornerRadius: 5).fill(P.canary.opacity(0.85)))
                            .accessibilityLabel("Pairing code \(code.map { String($0) }.joined(separator: " "))")
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Type this into the extension.").font(T.callout).foregroundStyle(P.ink2)
                            if let s = model.answer.expires_in { Text("Works once, for \(max(1, s / 60)) min.").font(T.caption).foregroundStyle(P.ink3) }
                            Button("Cancel") { model.cancel() }.buttonStyle(LinkButton())
                        }
                    }
                } else {
                    Button("Pair a browser") { model.pair() }.buttonStyle(PrimaryButton())
                }
            }
            Section(header: FormHeader("Paired")) {
                if model.answer.devices.isEmpty { EmptyLine(text: "No browser yet.") }
                ForEach(model.answer.devices) { d in
                    HStack(spacing: 10) {
                        Circle().fill(d.connected ? P.landed : P.ink3).frame(width: 7, height: 7)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(d.name).font(T.body).foregroundStyle(P.ink)
                            Text(d.connected ? "Connected" : "Last seen \(When.from(Date(timeIntervalSince1970: d.last_seen)) ?? "never")")
                                .font(T.caption).foregroundStyle(P.ink2)
                        }
                        Spacer()
                        Button("Unpair") { model.unpair(device: d.id) }.buttonStyle(LinkButton(color: P.cutaway))
                    }
                }
            }
            Section {
                Text("The extension only talks to Work For Me on this Mac. A job can read the page and act on it; the same safety checks apply.")
                    .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            }
            PaneError(text: model.error)
        }
        .disabled(model.working)
        .onAppear { model.refresh() }
    }
}

// MARK: - Phone

struct PhonePane: View {
    @ObservedObject var model: PhoneModel
    @ViewState private var revokingAll = false

    var body: some View {
        Form {
            Section {
                Toggle(isOn: Binding(get: { model.answer.enabled }, set: { model.setEnabled($0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Phone remote")
                        Text("A page on your home Wi-Fi only. Your phone must be paired with a code first. It turns itself off when it has not been used for a while.")
                            .font(T.callout).foregroundStyle(P.ink2)
                    }
                }
                if model.answer.enabled {
                    LabeledContent("Address") {
                        Text(model.answer.url ?? "Starting…").font(T.ticket).foregroundStyle(P.ink).textSelection(.enabled)
                    }
                    if let f = model.answer.fingerprint {
                        LabeledContent("Certificate") {
                            Text(f).font(T.mono).foregroundStyle(P.ink2).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                        }
                    }
                    Toggle(isOn: Binding(get: { model.answer.preview }, set: { model.setPreview($0) })) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Show my screen on the phone")
                            Text("Off: the phone sees the steps and questions, never the screen.").font(T.callout).foregroundStyle(P.ink2)
                        }
                    }
                }
                if let e = model.answer.brain_error { PaneError(text: e) }
            }
            .disabled(model.working)
            if model.answer.enabled {
                Section(header: FormHeader("Pair a phone")) {
                    if let code = model.answer.spacedCode {
                        HStack(alignment: .top, spacing: 16) {
                            if let url = model.answer.pair_url, let img = QRCode.image(url, side: 132) {
                                Image(nsImage: img).interpolation(.none).resizable().frame(width: 132, height: 132)
                                    .padding(6).background(Color.white).clipShape(RoundedRectangle(cornerRadius: 4))
                                    .accessibilityLabel("QR code to pair your phone")
                            }
                            VStack(alignment: .leading, spacing: 6) {
                                Text("Scan it with the phone's camera, or open the address and type:").font(T.callout).foregroundStyle(P.ink2)
                                Text(code).font(Theme.Fonts.ticket(size: 26, bold: true)).foregroundStyle(P.ink).textSelection(.enabled)
                                Text("Works for one phone, for 5 minutes.").font(T.caption).foregroundStyle(P.ink3)
                            }
                        }
                    } else {
                        Button("Pair a phone") { model.pair() }.buttonStyle(PrimaryButton())
                    }
                }
                .disabled(model.working)
            }
            Section(header: FormHeader("Paired phones")) {
                if model.answer.devices.isEmpty { EmptyLine(text: "No phone yet.") }
                ForEach(model.answer.devices) { d in
                    HStack(spacing: 10) {
                        Image(systemName: "iphone").font(.system(size: 13)).foregroundStyle(P.ink2).frame(width: 18)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(d.name).font(T.body).foregroundStyle(P.ink)
                            if let seen = When.from(When.iso(d.last_seen)) {
                                Text("Last used \(seen)").font(T.caption).foregroundStyle(P.ink2)
                            }
                        }
                        Spacer()
                        Button("Remove") { model.revoke(d.id) }.buttonStyle(LinkButton(color: P.cutaway))
                    }
                }
                if model.answer.devices.count > 1 {
                    Button("Remove all phones") { revokingAll = true }.buttonStyle(LinkButton(color: P.cutaway))
                }
            }
            .disabled(model.working)
            PaneError(text: model.error)
        }
        .onAppear { model.refresh() }
        .alert("Remove all phones?", isPresented: $revokingAll) {
            Button("Remove all", role: .destructive) { model.revokeAll() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Each phone has to be paired again to send jobs.")
        }
    }
}

/// A QR code for the pairing address, drawn on this Mac (nothing is fetched).
enum QRCode {
    static func image(_ text: String, side: CGFloat) -> NSImage? {
        let f = CIFilter.qrCodeGenerator()
        f.message = Data(text.utf8)
        f.correctionLevel = "M"
        guard let out = f.outputImage, out.extent.width > 0 else { return nil }
        let k = side / out.extent.width
        let scaled = out.transformed(by: CGAffineTransform(scaleX: k, y: k))
        let rep = NSCIImageRep(ciImage: scaled)
        let img = NSImage(size: rep.size)
        img.addRepresentation(rep)
        return img
    }
}
