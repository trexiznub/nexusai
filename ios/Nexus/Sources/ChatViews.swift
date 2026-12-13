import SwiftUI
import UIKit

struct ChatListView: View {
    @Environment(Store.self) private var store
    @Binding var openChat: UUID?
    @Binding var pendingPrompt: String?

    var body: some View {
        NavigationStack {
            Group {
                if store.conversations.isEmpty {
                    ContentUnavailableView {
                        Label("No chats yet", systemImage: "bubble.left.and.bubble.right")
                    } description: {
                        Text("Conversations stay on this iPhone. The AI runs here too — no internet needed.")
                    } actions: {
                        Button("Start a chat") { openChat = store.newConversation().id }
                            .buttonStyle(EmberButtonStyle())
                    }
                } else {
                    List {
                        ForEach(store.conversations) { conversation in
                            Button { openChat = conversation.id } label: {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(conversation.title).font(.body.weight(.medium)).lineLimit(1)
                                    Text(conversation.messages.last?.text ?? "Empty chat")
                                        .font(.caption).foregroundStyle(Color.textSecondary).lineLimit(1)
                                }
                                .padding(.vertical, 4)
                            }
                            .foregroundStyle(.primary)
                            .listRowBackground(Color.card)
                        }
                        .onDelete { offsets in
                            for index in offsets { store.deleteConversation(store.conversations[index].id) }
                        }
                    }
                    .scrollContentBackground(.hidden)
                }
            }
            .background(Color.midnight)
            .navigationTitle("Chats")
            .toolbar {
                Button { openChat = store.newConversation().id } label: { Image(systemName: "square.and.pencil") }
                    .accessibilityLabel("New chat")
            }
            .navigationDestination(item: $openChat) { id in
                ChatView(conversationId: id, pendingPrompt: $pendingPrompt)
            }
        }
    }
}

struct ChatView: View {
    @Environment(Store.self) private var store
    @Environment(LLMEngine.self) private var engine
    @Environment(Speech.self) private var speech
    let conversationId: UUID
    @Binding var pendingPrompt: String?

    @State private var draft = ""
    @State private var generating = false
    @State private var generation: Task<Void, Never>?
    @AppStorage("nexus.speakReplies") private var speakReplies = false
    @FocusState private var focused: Bool

    private var conversation: Conversation? { store.conversation(conversationId) }

    var body: some View {
        VStack(spacing: 0) {
            if !engine.isReady { setupBanner }
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 18) {
                        if conversation?.messages.isEmpty ?? true { welcome }
                        ForEach(conversation?.messages ?? []) { message in
                            MessageRow(message: message, isStreaming: generating && message.id == conversation?.messages.last?.id)
                                .id(message.id)
                        }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(16)
                }
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: conversation?.messages.last?.text) { _, _ in
                    proxy.scrollTo("bottom", anchor: .bottom)
                }
            }
            if speech.isListening { voiceBar }
            composer
        }
        .background(Color.midnight)
        .navigationTitle(conversation?.title ?? "Chat")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            Button { speakReplies.toggle(); if !speakReplies { speech.stopSpeaking() } } label: {
                Image(systemName: speakReplies ? "speaker.wave.2.fill" : "speaker.slash")
            }
            .accessibilityLabel(speakReplies ? "Stop reading replies aloud" : "Read replies aloud")
        }
        .onAppear {
            if let prompt = pendingPrompt {
                pendingPrompt = nil
                send(prompt)
            }
        }
        .onDisappear { speech.stop() }
    }

    // MARK: Pieces

    private var setupBanner: some View {
        HStack(spacing: 10) {
            Image(systemName: "cpu").foregroundStyle(Color.ember)
            Text(bannerText).font(.footnote)
            Spacer()
        }
        .padding(12)
        .background(Color.ember.opacity(0.12))
    }

    private var bannerText: String {
        switch engine.state {
        case .downloading(let p): return "Downloading the on-device model · \(Int(p * 100))%"
        case .loading: return "Loading the on-device model…"
        case .failed(let message): return message
        default: return "Set up the on-device model in Settings → On-device AI."
        }
    }

    private var welcome: some View {
        VStack(spacing: 14) {
            Orb(size: 40)
            Text("What are we working on?").font(.title2.weight(.bold))
            Text("Runs entirely on this iPhone. Uses your synced notes and memories when they're relevant.")
                .font(.subheadline).foregroundStyle(Color.textSecondary).multilineTextAlignment(.center)
            VStack(spacing: 8) {
                ForEach(["Plan my study session for today", "Explain the triple bottom line simply", "Give me 3 interview questions for an ESG analyst role"], id: \.self) { prompt in
                    Button { send(prompt) } label: {
                        Text(prompt).font(.subheadline).frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(.plain)
                    .card(padding: 12)
                }
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 30)
    }

    private var voiceBar: some View {
        HStack(spacing: 12) {
            Orb(size: 26, level: speech.level)
            Text(speech.transcript.isEmpty ? "Listening… (on-device)" : speech.transcript)
                .font(.subheadline).lineLimit(2)
            Spacer()
            Button("Done") { finishDictation() }.buttonStyle(EmberButtonStyle())
        }
        .padding(12)
        .background(Color.cardRaised)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }

    private var composer: some View {
        VStack(spacing: 6) {
            if let error = speech.error {
                Text(error).font(.caption).foregroundStyle(.red).frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField("Message Nexus", text: $draft, axis: .vertical)
                    .lineLimit(1...6)
                    .focused($focused)
                    .padding(.vertical, 10)
                    .padding(.leading, 16)
                Button {
                    if speech.isListening { finishDictation() } else { Task { await speech.start() } }
                } label: {
                    Image(systemName: speech.isListening ? "mic.fill" : "mic")
                        .frame(width: 34, height: 34)
                        .foregroundStyle(speech.isListening ? Color.ember : Color.textSecondary)
                }
                .accessibilityLabel(speech.isListening ? "Stop dictation" : "Dictate")
                .disabled(generating)
                Button {
                    if generating { generation?.cancel() } else { send(draft) }
                } label: {
                    Image(systemName: generating ? "stop.fill" : "arrow.up")
                        .font(.system(size: 15, weight: .bold))
                        .frame(width: 34, height: 34)
                        .background(Circle().fill(generating ? Color.white : (canSend ? Color.ember : Color.cardRaised)))
                        .foregroundStyle(generating ? Color.black : Color.white)
                }
                .disabled(!generating && !canSend)
                .accessibilityLabel(generating ? "Stop" : "Send")
                .padding(.trailing, 6)
                .padding(.bottom, 4)
            }
            .background(RoundedRectangle(cornerRadius: 24, style: .continuous).fill(Color.cardRaised))
            .overlay(RoundedRectangle(cornerRadius: 24, style: .continuous).strokeBorder(focused ? Color.ember.opacity(0.5) : Color.hairline))
            Text("Runs on this iPhone. Nothing is sent to the internet.")
                .font(.caption2).foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 12)
        .padding(.top, 6)
        .padding(.bottom, 8)
        .animation(.easeOut(duration: 0.25), value: speech.isListening)
    }

    private var canSend: Bool {
        engine.isReady && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    // MARK: Actions

    private func finishDictation() {
        speech.stop()
        let text = speech.transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.isEmpty { draft = draft.isEmpty ? text : draft + " " + text }
    }

    private func send(_ raw: String) {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !generating, engine.isReady, let conversation else { return }
        draft = ""
        speech.stopSpeaking()
        store.append(ChatMessage(role: .user, text: text), to: conversationId)
        store.append(ChatMessage(role: .assistant, text: ""), to: conversationId)
        generating = true

        let prompt = Assistant.prompt(for: text, store: store)
        let instructions = Assistant.instructions(profile: store.library.profile)
        generation = Task {
            var final = ""
            do {
                for try await visible in engine.reply(in: conversation, to: prompt, instructions: instructions) {
                    final = visible
                    store.updateLastAssistant(in: conversationId, text: visible)
                }
                if final.isEmpty { store.updateLastAssistant(in: conversationId, text: "_Stopped._") }
            } catch {
                store.updateLastAssistant(in: conversationId, text: "Something went wrong: \(error.localizedDescription)")
            }
            store.save()
            generating = false
            if speakReplies, !final.isEmpty { speech.speak(final) }
        }
    }
}

struct MessageRow: View {
    @Environment(Store.self) private var store
    @Environment(Speech.self) private var speech
    let message: ChatMessage
    let isStreaming: Bool

    var body: some View {
        if message.role == .user {
            HStack {
                Spacer(minLength: 50)
                Text(message.text)
                    .padding(.horizontal, 15).padding(.vertical, 10)
                    .background(UnevenRoundedRectangle(topLeadingRadius: 20, bottomLeadingRadius: 20, bottomTrailingRadius: 6, topTrailingRadius: 20, style: .continuous).fill(Color.ember))
                    .foregroundStyle(.white)
                    .textSelection(.enabled)
            }
        } else {
            HStack(alignment: .top, spacing: 12) {
                Orb(size: 22, thinking: isStreaming)
                    .padding(.top, 2)
                if message.text.isEmpty && isStreaming {
                    Text("Thinking…").foregroundStyle(Color.textSecondary)
                } else {
                    Text(Self.markdown(message.text))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .contextMenu {
                Button { UIPasteboard.general.string = message.text } label: { Label("Copy", systemImage: "doc.on.doc") }
                Button { speech.speak(message.text) } label: { Label("Read aloud", systemImage: "speaker.wave.2") }
                Button {
                    let title = message.text.split(separator: "\n").first.map { String($0.prefix(60)) } ?? "Saved answer"
                    store.addNote(title: title.replacingOccurrences(of: "#", with: "").trimmingCharacters(in: .whitespaces),
                                  content: message.text, workspace: "knowledge")
                } label: { Label("Save as note", systemImage: "note.text.badge.plus") }
            }
        }
    }

    static func markdown(_ text: String) -> AttributedString {
        (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
    }
}

/// Builds what the on-device model sees.
enum Assistant {
    static func instructions(profile: Profile) -> String {
        var parts = [
            """
            You are Nexus, a private personal assistant running entirely on the user's iPhone. \
            Nothing leaves the device. Be warm, practical and concise; phones have small screens, so prefer short \
            paragraphs and short lists. Never claim to have looked anything up online. If you are unsure, say so.
            For greetings and small talk, reply in one or two sentences without reciting the user's background.
            """,
            "Today is \(Date.now.formatted(date: .complete, time: .omitted)).",
        ]
        let about = [profile.name.isEmpty ? nil : "Name: \(profile.name)",
                     profile.about.isEmpty ? nil : profile.about].compactMap { $0 }
        if !about.isEmpty {
            parts.append("About the user (use only when relevant, don't recite it):\n" + about.joined(separator: "\n"))
        }
        return parts.joined(separator: "\n\n")
    }

    static let smallTalk: Set<String> = [
        "hi", "hii", "hello", "hey", "thanks", "thank you", "ok", "okay", "bye", "cool", "nice",
        "good morning", "good afternoon", "good evening", "good night", "how are you",
    ]

    static func prompt(for text: String, store: Store) -> String {
        let normalised = text.lowercased().trimmingCharacters(in: CharacterSet.alphanumerics.union(.whitespaces).inverted)
            .trimmingCharacters(in: .whitespaces)
        if smallTalk.contains(normalised) { return text }
        let memories = store.relevantMemories(for: text)
        let notes = store.relevantNotes(for: text)
        guard !memories.isEmpty || !notes.isEmpty else { return text }
        var context: [String] = []
        if !memories.isEmpty {
            context.append("Things you know about me:\n" + memories.map { "- \($0.content)" }.joined(separator: "\n"))
        }
        if !notes.isEmpty {
            context.append("My relevant notes:\n" + notes.map { "- \($0.title): \($0.content.prefix(500))" }.joined(separator: "\n"))
        }
        return "<context>\n" + context.joined(separator: "\n\n") + "\n</context>\n\n" + text
    }
}
