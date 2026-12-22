import WorkForMeClient
import WorkForMeCore
import SwiftUI

/// History: tasks by day, each action with its six clocks
/// (See, Send, Think, Act, App, Check), which model did it and what it cost.
struct HistoryView: View {
    @ObservedObject var state: AppState
    @ViewState var selection: String?
    @ViewState var query = ""
    @FocusState private var listFocused: Bool

    var filtered: [TaskRecord] {
        Self.filter(state.tasks, matching: query)
    }

    private static func searchTerm(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func filter(_ tasks: [TaskRecord], matching query: String) -> [TaskRecord] {
        let term = searchTerm(query)
        return term.isEmpty ? tasks : tasks.filter { $0.title.localizedCaseInsensitiveContains(term) }
    }

    var groups: [(String, [TaskRecord])] {
        let cal = Calendar.current
        var today: [TaskRecord] = [], yesterday: [TaskRecord] = [], earlier: [TaskRecord] = []
        for t in filtered {
            if cal.isDateInToday(t.started) { today.append(t) } else if cal.isDateInYesterday(t.started) { yesterday.append(t) } else { earlier.append(t) }
        }
        return [("Today", today), ("Yesterday", yesterday), ("Earlier", earlier)].filter { !$0.1.isEmpty }
    }

    static func detailTask(from tasks: [TaskRecord], matching query: String, selection: String?) -> TaskRecord? {
        let visible = filter(tasks, matching: query)
        return visible.first { $0.id == selection } ?? visible.first { $0.state != "active" } ?? visible.first
    }

    var body: some View {
        HStack(spacing: 0) {
            SideColumn(width: 248) {
                search.padding(.horizontal, 12).padding(.top, 14).padding(.bottom, 6)
                list
                if let usd = state.todaysSpend { today(usd) }
            }
            Group {
                if let t = Self.detailTask(from: state.tasks, matching: query, selection: selection) {
                    detail(t)
                } else {
                    Text(Self.searchTerm(query).isEmpty ? "No jobs yet. The first one you give it shows up here." : "No jobs match your search")
                        .font(T.body).foregroundStyle(P.ink2)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(P.surface)
        }
        .tint(P.canopy)
        .frame(minWidth: 780, maxWidth: .infinity, minHeight: 520, maxHeight: .infinity)
        .onAppear {
            if selection == nil { selection = Self.detailTask(from: state.tasks, matching: query, selection: nil)?.id }
            listFocused = true  // the arrow keys work at once; the search waits for a click
        }
    }

    private var search: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass").font(.system(size: 11)).foregroundStyle(P.ink3)
            TextField("Search jobs", text: $query, prompt: Text("Search jobs"))
                .textFieldStyle(.plain).font(T.body).foregroundStyle(P.ink)
            if !query.isEmpty {
                Button { query = "" } label: {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 11)).foregroundStyle(P.ink3)
                }
                .buttonStyle(.plain).accessibilityLabel("Clear the search")
            }
        }
        .padding(.horizontal, 8).frame(height: 28)
        .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(P.surface))
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).stroke(P.hairlineStrong, lineWidth: 0.5))
    }

    /// The jobs by day. Up and down move through them once the list has the keyboard.
    private var list: some View {
        let shown = Self.detailTask(from: state.tasks, matching: query, selection: selection)?.id
        return ScrollViewReader { scroller in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    ForEach(groups, id: \.0) { g in
                        FormHeader(g.0).padding(.leading, 10).padding(.top, 10).padding(.bottom, 2)
                        ForEach(g.1) { t in
                            Button { selection = t.id; listFocused = true } label: { row(t) }
                                .buttonStyle(SideRow(on: t.id == shown))
                                .accessibilityAddTraits(t.id == shown ? .isSelected : [])
                                .id(t.id)
                        }
                    }
                }
                .padding(.horizontal, 10).padding(.bottom, 10)
            }
            .focusable().focusEffectDisabled().focused($listFocused)
            .onMoveCommand { way in
                guard way == .up || way == .down, let next = Self.next(in: groups.flatMap(\.1), after: shown, down: way == .down) else { return }
                selection = next
                scroller.scrollTo(next)
            }
        }
    }

    /// The job above or below the one shown; nil at either end.
    static func next(in tasks: [TaskRecord], after id: String?, down: Bool) -> String? {
        guard let i = tasks.firstIndex(where: { $0.id == id }) else { return tasks.first?.id }
        let n = i + (down ? 1 : -1)
        return tasks.indices.contains(n) ? tasks[n].id : nil
    }

    private func today(_ usd: Double) -> some View {
        HStack(alignment: .firstTextBaseline) {
            FormHeader("Today")
            Spacer()
            Text(Spend.about(usd)).font(T.ticketStrong).foregroundStyle(P.ink)
            if state.dailyCap > 0 {
                Text("of \(Spend.money(state.dailyCap))").font(T.ticket).foregroundStyle(P.ink2)
            }
        }
        .padding(.horizontal, 14).frame(height: 38)
        .overlay(alignment: .top) { Rectangle().fill(P.hairline).frame(height: 0.5) }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Spend.today(usd, cap: state.dailyCap))
        .help("What Claude cost today: an estimate from its public prices")
    }

    func row(_ t: TaskRecord) -> some View {
        HStack(spacing: 8) {
            StepGlyph(status: t.state == "active" ? .active : t.landed ? .done : .failed)
            VStack(alignment: .leading, spacing: 1) {
                Text(t.title).font(T.body).foregroundStyle(P.ink).lineLimit(1)
                Text([t.started.formatted(date: .omitted, time: .shortened), t.cost.map(Spend.about)].compactMap { $0 }.joined(separator: " · "))
                    .font(T.caption).foregroundStyle(P.ink3)
            }
            Spacer(minLength: 4)
            Text(formatDuration(t.duration)).font(T.caption.monospacedDigit()).foregroundStyle(P.ink3)
        }
        .frame(height: 40)
        .accessibilityElement(children: .combine)
    }

    func detail(_ t: TaskRecord) -> some View {
        let scale = max(1, t.steps.map(\.totalMs).max() ?? 1)
        let waited = t.steps.compactMap(\.waitedMs).reduce(0, +)
        return ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(t.title).font(T.title).foregroundStyle(P.ink)
                    Text(meta(t, waited: waited)).font(T.caption).foregroundStyle(P.ink2)
                    if let line = Spend.line(model: t.model, usd: t.cost) {
                        Text(line).font(T.ticket).foregroundStyle(P.ink2)
                    }
                }
                if !t.notes.isEmpty {
                    Text(t.notes.joined(separator: " ")).font(T.body).foregroundStyle(P.ink2)
                        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                }
                legend
                VStack(spacing: 0) {
                    ForEach(Array(t.steps.enumerated()), id: \.1.id) { i, s in
                        actionRow(i + 1, s, scale: scale)
                        if i < t.steps.count - 1 { Divider().overlay(P.hairline) }
                    }
                }
                HStack(spacing: 8) {
                    Button("Replay as practice") {
                        state.mode = .dryRun
                        state.ask(t.title, replay: true)  // never remembered: the title may be model text
                    }.buttonStyle(SecondaryButton())
                    Button("Copy log") {
                        let log = t.steps.map { "\($0.line)\t\(String(format: "%.2f s", $0.totalMs / 1000))" }.joined(separator: "\n")
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(log, forType: .string)
                    }.buttonStyle(SecondaryButton())
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(P.surface)
    }

    func meta(_ t: TaskRecord, waited: Double) -> String {
        let cal = Calendar.current
        let day = cal.isDateInToday(t.started) ? "Today" : cal.isDateInYesterday(t.started) ? "Yesterday"
            : t.started.formatted(.dateTime.day().month(.abbreviated))
        let mode = InputMode(rawValue: t.mode)?.title ?? t.mode.capitalized
        let actions = t.steps.count == 1 ? "1 action" : "\(t.steps.count) actions"
        var s = "\(day) \(t.started.formatted(date: .omitted, time: .shortened)) · \(mode) · \(actions) · \(String(format: "%.1f s", t.duration))"
        if waited > 0 { s += String(format: ", %.1f s of it waiting for you", waited / 1000) }
        return s
    }

    static let clockNames = ["See", "Send", "Think", "Act", "App", "Check"]
    static let clockColors: [Color] = [P.ink3, P.ink3.opacity(0.45), P.canopy, P.sky, P.canary, P.sky.opacity(0.4)]

    var legend: some View {
        HStack(spacing: 12) {
            ForEach(0..<6) { i in
                HStack(spacing: 4) {
                    RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[i]).frame(width: 8, height: 8)
                    Text(Self.clockNames[i]).font(T.caption).foregroundStyle(P.ink2)
                }
            }
            HStack(spacing: 4) {
                Hatch().frame(width: 8, height: 8).clipShape(RoundedRectangle(cornerRadius: 2))
                Text("Waited for you").font(T.caption).foregroundStyle(P.ink2)
            }
        }
        .accessibilityHidden(true)
    }

    func actionRow(_ n: Int, _ s: Step, scale: Double) -> some View {
        let values = [s.see, s.send, s.think, s.act, s.app, s.check].map { $0 ?? 0 }
        // Fits the 550 pt detail column with its padding (16 + 170 + bar + 58 and gaps).
        let width: Double = 190
        return HStack(spacing: 10) {
            Text("\(n)").font(T.mono).foregroundStyle(P.ink3).frame(width: 16, alignment: .leading)
            VStack(alignment: .leading, spacing: 2) {
                Text(s.line).font(T.mono).foregroundStyle(P.ink).lineLimit(1)
                Text(s.text).font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
            }
            .frame(width: 170, alignment: .leading)
            Image(systemName: s.ok ? "checkmark" : "xmark").font(.system(size: 9, weight: .bold)).foregroundStyle(s.ok ? P.canopy : P.cutaway)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 1) {
                    ForEach(0..<6) { i in
                        let w = max(0, values[i] / scale * width)
                        if w > 0 {
                            if i == 3, let waited = s.waitedMs, waited > 0 {
                                let ww = min(w, waited / scale * width)
                                HStack(spacing: 0) {
                                    RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[3]).frame(width: max(1, w - ww))
                                    Hatch().frame(width: ww).clipShape(RoundedRectangle(cornerRadius: 2))
                                }
                            } else {
                                RoundedRectangle(cornerRadius: 2).fill(Self.clockColors[i]).frame(width: max(1.5, w))
                            }
                        }
                    }
                }
                .frame(width: width, height: 10, alignment: .leading)
                if let waited = s.waitedMs, waited > 0 {
                    Text(String(format: "waited %.1f s for you", waited / 1000)).font(.system(size: 9.5)).foregroundStyle(P.hold)
                }
            }
            .help(zip(Self.clockNames, values).map { "\($0) \(Int($1)) ms" }.joined(separator: "  "))
            Spacer()
            Text(String(format: "%.2f s", s.totalMs / 1000)).font(T.monoStrong.monospacedDigit()).foregroundStyle(P.ink)
                .fixedSize().frame(width: 58, alignment: .trailing)
        }
        .padding(.vertical, 9)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Action \(n), \(s.text), \(String(format: "%.1f", s.totalMs / 1000)) seconds: think \(Int(s.think ?? 0)) milliseconds, act \(Int(s.act ?? 0))")
    }
}

/// Pink-copy diagonal stripes for time spent waiting on a confirmation.
struct Hatch: View {
    var body: some View {
        Canvas { ctx, size in
            ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(P.hold.opacity(0.25)))
            var x: CGFloat = -size.height
            while x < size.width {
                var p = Path()
                p.move(to: CGPoint(x: x, y: size.height))
                p.addLine(to: CGPoint(x: x + size.height, y: 0))
                ctx.stroke(p, with: .color(P.hold), lineWidth: 1.6)
                x += 4
            }
        }
    }
}
