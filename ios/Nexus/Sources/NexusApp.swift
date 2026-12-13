import SwiftUI

@main
struct NexusApp: App {
    @State private var store = Store()
    @State private var engine = LLMEngine()
    @State private var sync = SyncService()
    @State private var speech = Speech()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(store)
                .environment(engine)
                .environment(sync)
                .environment(speech)
                .preferredColorScheme(.dark)
                .tint(.ember)
        }
    }
}

enum Tab: Hashable { case home, chat, notes, tasks, settings }

struct RootView: View {
    @Environment(Store.self) private var store
    @Environment(LLMEngine.self) private var engine
    @Environment(SyncService.self) private var sync
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage("nexus.quotes") private var quotesOn = true

    @State private var tab: Tab = .home
    @State private var launching = true
    @State private var launchQuote = Quote.next()
    @State private var openChat: UUID?
    @State private var pendingPrompt: String?

    var body: some View {
        ZStack {
            TabView(selection: $tab) {
                HomeView(startChat: startChat, goTo: { tab = $0 })
                    .tag(Tab.home)
                    .tabItem { Label("Home", systemImage: "house.fill") }
                ChatListView(openChat: $openChat, pendingPrompt: $pendingPrompt)
                    .tag(Tab.chat)
                    .tabItem { Label("Chat", systemImage: "bubble.left.and.bubble.right.fill") }
                NotesView()
                    .tag(Tab.notes)
                    .tabItem { Label("Notes", systemImage: "note.text") }
                TasksView()
                    .tag(Tab.tasks)
                    .tabItem { Label("Tasks", systemImage: "checkmark.circle.fill") }
                SettingsView()
                    .tag(Tab.settings)
                    .tabItem { Label("Settings", systemImage: "gearshape.fill") }
            }

            if launching {
                LaunchView(quote: quotesOn ? launchQuote : nil) {
                    withAnimation(.easeOut(duration: 0.5)) { launching = false }
                }
                .transition(.opacity)
                .zIndex(1)
            }
        }
        .background(Color.midnight)
        .task {
            if engine.isDownloaded { await engine.load() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active, sync.isPaired {
                Task { await sync.sync(store) }
            }
        }
    }

    private func startChat(_ prompt: String?) {
        let conversation = store.newConversation(firstMessage: prompt ?? "")
        pendingPrompt = prompt
        openChat = conversation.id
        tab = .chat
    }
}

struct LaunchView: View {
    let quote: Quote?
    let onDone: () -> Void
    @State private var shown = false

    var body: some View {
        ZStack {
            Color.midnight.ignoresSafeArea()
            RadialGradient(colors: [Color.ember.opacity(0.16), .clear], center: .init(x: 0.5, y: 0.38), startRadius: 0, endRadius: 360)
                .ignoresSafeArea()
            VStack(spacing: 26) {
                EmberCreature(tendrils: 12)
                    .frame(width: 280, height: 320)
                    .scaleEffect(shown ? 1 : 0.6)
                    .opacity(shown ? 1 : 0)
                if let quote {
                    VStack(spacing: 12) {
                        Text("“\(quote.text)”")
                            .font(.system(size: 24, weight: .semibold))
                            .multilineTextAlignment(.center)
                        Text(quote.by).font(.subheadline).foregroundStyle(Color.textSecondary)
                    }
                    .padding(.horizontal, 28)
                    .opacity(shown ? 1 : 0)
                    .offset(y: shown ? 0 : 12)
                    .animation(.easeOut(duration: 0.8).delay(0.35), value: shown)
                }
            }
            VStack {
                Spacer()
                Text("Tap to begin").font(.caption).foregroundStyle(.tertiary).padding(.bottom, 24)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture(perform: onDone)
        .onAppear {
            withAnimation(.spring(response: 0.9, dampingFraction: 0.75)) { shown = true }
            DispatchQueue.main.asyncAfter(deadline: .now() + (quote == nil ? 1.0 : 3.4), execute: onDone)
        }
    }
}
