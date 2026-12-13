import SwiftUI

struct HomeView: View {
    @Environment(Store.self) private var store
    @Environment(LLMEngine.self) private var engine
    @Environment(SyncService.self) private var sync
    let startChat: (String?) -> Void
    let goTo: (Tab) -> Void

    @State private var draft = ""
    @State private var quote = Quote.next()
    @State private var appeared = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    hero
                    askBar.reveal(appeared, delay: 0.1)
                    statusCard.reveal(appeared, delay: 0.16)
                    stats.reveal(appeared, delay: 0.22)
                    priorities.reveal(appeared, delay: 0.28)
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 30)
            }
            .background(
                ZStack {
                    Color.midnight
                    RadialGradient(colors: [Color.ember.opacity(0.14), .clear], center: .init(x: 0.85, y: 0.05), startRadius: 0, endRadius: 420)
                }.ignoresSafeArea()
            )
            .scrollDismissesKeyboard(.interactively)
            .onAppear { appeared = true }
            .refreshable { if sync.isPaired { await sync.sync(store) } }
        }
    }

    // MARK: Sections

    private var hero: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(Date.now.formatted(.dateTime.weekday(.wide).day().month(.wide)))
                .font(.footnote).foregroundStyle(Color.textSecondary)
                .padding(.top, 8)
            Text("Welcome back,")
                .font(.system(size: 42, weight: .bold)).tracking(-1.4)
            Text(store.library.profile.firstName.isEmpty ? "to Nexus." : "\(store.library.profile.firstName).")
                .font(.system(size: 42, weight: .bold)).tracking(-1.4)
                .foregroundStyle(LinearGradient.emberText)

            ZStack(alignment: .bottom) {
                EmberCreature()
                    .frame(height: 290)
                    .frame(maxWidth: .infinity)
                quoteCard
            }
            .padding(.top, -6)
        }
    }

    private var quoteCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("“\(quote.text)”")
                .font(.system(size: 17, weight: .semibold))
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                Text(quote.by).font(.footnote.weight(.semibold)).foregroundStyle(Color.ember)
                Spacer()
                Button { withAnimation(.easeInOut) { quote = Quote.next() } } label: {
                    Image(systemName: "arrow.triangle.2.circlepath").font(.footnote)
                }
                .foregroundStyle(Color.textSecondary)
                .accessibilityLabel("Another quote")
            }
        }
        .padding(16)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(Color.white.opacity(0.12)))
        .padding(.horizontal, 6)
        .id(quote)
        .transition(.opacity)
    }

    private var askBar: some View {
        HStack(spacing: 10) {
            Orb(size: 20)
            TextField("Ask Nexus anything…", text: $draft)
                .submitLabel(.send)
                .onSubmit(send)
            Button(action: send) {
                Image(systemName: "arrow.up").font(.system(size: 15, weight: .bold))
                    .frame(width: 34, height: 34)
                    .background(Circle().fill(draft.isEmpty ? Color.cardRaised : Color.ember))
                    .foregroundStyle(.white)
            }
            .disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty)
        }
        .padding(.leading, 16).padding(.trailing, 6).padding(.vertical, 6)
        .background(Capsule().fill(Color.cardRaised))
        .overlay(Capsule().strokeBorder(Color.hairline))
    }

    private var statusCard: some View {
        HStack(spacing: 12) {
            Circle().fill(engine.isReady ? Color.ember : Color.textSecondary).frame(width: 8, height: 8)
                .shadow(color: engine.isReady ? .ember : .clear, radius: 6)
            VStack(alignment: .leading, spacing: 2) {
                Text(aiStatus).font(.subheadline.weight(.semibold))
                Text(syncStatus).font(.caption).foregroundStyle(Color.textSecondary)
            }
            Spacer()
            if !engine.isReady {
                Button("Set up") { goTo(.settings) }.buttonStyle(EmberButtonStyle())
            }
        }
        .card(padding: 14)
    }

    private var stats: some View {
        HStack(spacing: 12) {
            statTile(value: store.openTasks.count, label: "Open tasks", tab: .tasks)
            statTile(value: store.library.notes.count, label: "Notes", tab: .notes)
            statTile(value: store.library.conversations.count, label: "Chats", tab: .chat)
        }
    }

    private func statTile(value: Int, label: String, tab: Tab) -> some View {
        Button { goTo(tab) } label: {
            VStack(alignment: .leading, spacing: 4) {
                Text(label).font(.caption).foregroundStyle(Color.textSecondary)
                Text("\(value)").font(.system(size: 36, weight: .semibold)).tracking(-1.5).monospacedDigit()
            }
            .card(padding: 14)
        }
        .buttonStyle(.plain)
    }

    private var priorities: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                SectionLabel(text: "Today's priorities")
                Spacer()
                Button("All tasks") { goTo(.tasks) }.font(.footnote.weight(.semibold))
            }
            if store.openTasks.isEmpty {
                Text("Nothing open. Add a task from the Tasks tab.").font(.subheadline).foregroundStyle(Color.textSecondary)
            } else {
                ForEach(store.openTasks.prefix(5)) { task in
                    TaskRow(task: task)
                    if task.id != store.openTasks.prefix(5).last?.id { Divider().overlay(Color.hairline) }
                }
            }
        }
        .card()
    }

    // MARK: Helpers

    private var aiStatus: String {
        switch engine.state {
        case .ready: return "On-device AI ready · \(engine.model.name)"
        case .loading: return "Loading \(engine.model.name)…"
        case .downloading(let p): return "Downloading \(engine.model.name) · \(Int(p * 100))%"
        case .notDownloaded: return "On-device AI not set up"
        case .failed: return "On-device AI needs attention"
        }
    }

    private var syncStatus: String {
        guard sync.isPaired else { return "Not paired with your Mac" }
        if case .syncing = sync.status { return "Syncing with your Mac…" }
        if let last = store.library.lastSync { return "Synced with Mac \(last.formatted(.relative(presentation: .named)))" }
        return "Paired with your Mac"
    }

    private func send() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        startChat(text)
    }
}

// One orchestrated entrance: sections rise in sequence.
extension View {
    func reveal(_ shown: Bool, delay: Double) -> some View {
        modifier(RevealModifier(shown: shown, delay: delay))
    }
}

struct RevealModifier: ViewModifier {
    let shown: Bool
    let delay: Double
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func body(content: Content) -> some View {
        content
            .opacity(shown || reduceMotion ? 1 : 0)
            .offset(y: shown || reduceMotion ? 0 : 16)
            .animation(.easeOut(duration: 0.55).delay(delay), value: shown)
    }
}
