import Foundation
import Observation
import MLXLLM
import MLXLMCommon

/// On-device language model (Apple MLX on the iPhone's GPU).
///
/// The model is downloaded once from Hugging Face while online and stored in
/// the app's container. After that it is always loaded from local files, so
/// chatting works with no internet at all.
@MainActor
@Observable
final class LLMEngine {
    enum State: Equatable {
        case notDownloaded
        case downloading(Double)
        case loading
        case ready
        case failed(String)
    }

    var state: State = .notDownloaded
    var model: LocalModel
    var lastTokensPerSecond: Double?

    private var container: ModelContainer?
    private var sessions: [UUID: ChatSession] = [:]

    init() {
        let saved = UserDefaults.standard.string(forKey: "nexus.model")
        model = LocalModel.all.first { $0.id == saved } ?? LocalModel.recommended
        state = Self.localDirectory(for: model) == nil ? .notDownloaded : .loading
    }

    var isReady: Bool { state == .ready }
    var isDownloaded: Bool { Self.localDirectory(for: model) != nil }

    // MARK: Local files

    /// Where the Hugging Face downloader stores a model inside the app.
    static func candidateDirectories(for model: LocalModel) -> [URL] {
        let fm = FileManager.default
        let bases = [
            fm.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("huggingface"),
            fm.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("huggingface"),
            fm.urls(for: .cachesDirectory, in: .userDomainMask)[0],
            fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("huggingface"),
        ]
        return bases.map { $0.appendingPathComponent("models").appendingPathComponent(model.id) }
    }

    static func localDirectory(for model: LocalModel) -> URL? {
        let fm = FileManager.default
        for dir in candidateDirectories(for: model) {
            let config = dir.appendingPathComponent("config.json")
            guard fm.fileExists(atPath: config.path),
                  let files = try? fm.contentsOfDirectory(atPath: dir.path),
                  files.contains(where: { $0.hasSuffix(".safetensors") }) else { continue }
            return dir
        }
        return nil
    }

    func deleteDownloadedModel() {
        unload()
        for dir in Self.candidateDirectories(for: model) {
            try? FileManager.default.removeItem(at: dir)
        }
        state = .notDownloaded
    }

    // MARK: Loading

    func select(_ newModel: LocalModel) {
        guard newModel != model else { return }
        unload()
        model = newModel
        UserDefaults.standard.set(newModel.id, forKey: "nexus.model")
        state = isDownloaded ? .loading : .notDownloaded
        if isDownloaded { Task { await load() } }
    }

    func unload() {
        container = nil
        sessions.removeAll()
    }

    /// Loads the model, downloading it first if needed (the only step that needs internet).
    func load() async {
        if container != nil { state = .ready; return }
        let target = model
        do {
            let configuration: ModelConfiguration
            if let directory = Self.localDirectory(for: target) {
                state = .loading
                configuration = ModelConfiguration(directory: directory)
            } else {
                state = .downloading(0)
                configuration = ModelConfiguration(id: target.id)
            }
            let loaded = try await LLMModelFactory.shared.loadContainer(configuration: configuration) { progress in
                let fraction = progress.fractionCompleted
                Task { @MainActor [weak self] in
                    guard let self, case .downloading = self.state else { return }
                    self.state = .downloading(fraction)
                }
            }
            guard target == model else { return }   // user switched models meanwhile
            container = loaded
            sessions.removeAll()
            state = .ready
        } catch {
            state = .failed(Self.explain(error))
        }
    }

    static func explain(_ error: Error) -> String {
        let text = error.localizedDescription
        if text.localizedCaseInsensitiveContains("offline") || text.localizedCaseInsensitiveContains("internet")
            || text.localizedCaseInsensitiveContains("network") {
            return "The model isn't downloaded yet. Connect to the internet once and tap Download."
        }
        return text
    }

    // MARK: Generation

    /// Streams the visible reply text (reasoning removed) for a conversation.
    func reply(in conversation: Conversation, to prompt: String, instructions: String) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let task = Task { @MainActor in
                do {
                    guard let container else { throw EngineError.notReady }
                    let session: ChatSession
                    if let existing = sessions[conversation.id] {
                        session = existing
                    } else {
                        session = ChatSession(
                            container,
                            instructions: instructions + Self.recap(of: conversation),
                            generateParameters: GenerateParameters(temperature: 0.6)
                        )
                        sessions[conversation.id] = session
                    }

                    // Qwen3 reasons before answering unless asked not to.
                    let message = model.id.contains("Qwen3") ? prompt + " /no_think" : prompt
                    var raw = ""
                    var pieces = 0
                    let started = Date()
                    for try await chunk in session.streamResponse(to: message) {
                        try Task.checkCancellation()
                        raw += chunk
                        pieces += 1
                        continuation.yield(Self.visible(raw))
                        if raw.count > 12_000 { break }   // safety cap for runaway replies
                    }
                    let seconds = Date().timeIntervalSince(started)
                    if seconds > 0 { lastTokensPerSecond = Double(pieces) / seconds }
                    continuation.finish()
                } catch is CancellationError {
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    func forget(_ conversationId: UUID) {
        sessions[conversationId] = nil
    }

    /// When a saved conversation is reopened, give the fresh session a short recap.
    private static func recap(of conversation: Conversation) -> String {
        let earlier = conversation.messages.suffix(8)
        guard !earlier.isEmpty else { return "" }
        let lines = earlier.map { "\($0.role == .user ? "User" : "Nexus"): \($0.text.prefix(600))" }
        return "\n\nEarlier in this conversation:\n" + lines.joined(separator: "\n")
    }

    /// Removes <think>…</think> reasoning, including an unclosed or orphaned block.
    static func visible(_ raw: String) -> String {
        var text = raw
        if let close = text.range(of: "</think>"), text.range(of: "<think>").map({ $0.lowerBound > close.lowerBound }) ?? true {
            text = String(text[close.upperBound...])
        }
        while let open = text.range(of: "<think>") {
            if let close = text.range(of: "</think>", range: open.upperBound..<text.endIndex) {
                text.removeSubrange(open.lowerBound..<close.upperBound)
            } else {
                text = String(text[..<open.lowerBound])
                break
            }
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    enum EngineError: LocalizedError {
        case notReady
        var errorDescription: String? { "The on-device model isn't loaded yet. Open Settings → On-device AI." }
    }
}
