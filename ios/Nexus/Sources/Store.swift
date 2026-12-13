import Foundation
import Observation

/// All of Nexus's data on the phone, saved as one JSON file in the app's
/// private Documents folder (included in your encrypted iPhone backups).
@MainActor
@Observable
final class Store {
    var library = Library()

    private let fileURL: URL = {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Nexus", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return folder.appendingPathComponent("library.json")
    }()

    init() {
        load()
    }

    // MARK: Persistence

    func load() {
        guard let data = try? Data(contentsOf: fileURL),
              let decoded = try? JSONDecoder().decode(Library.self, from: data) else { return }
        library = decoded
    }

    func save() {
        let encoder = JSONEncoder()
        guard let data = try? encoder.encode(library) else { return }
        try? data.write(to: fileURL, options: [.atomic, .completeFileProtection])
    }

    // MARK: Conversations

    var conversations: [Conversation] {
        library.conversations.sorted { $0.updated > $1.updated }
    }

    func conversation(_ id: UUID) -> Conversation? {
        library.conversations.first { $0.id == id }
    }

    @discardableResult
    func newConversation(firstMessage: String = "") -> Conversation {
        let title = firstMessage.isEmpty ? "New chat" : Self.title(from: firstMessage)
        let conversation = Conversation(title: title)
        library.conversations.append(conversation)
        save()
        return conversation
    }

    func append(_ message: ChatMessage, to id: UUID) {
        guard let index = library.conversations.firstIndex(where: { $0.id == id }) else { return }
        if library.conversations[index].messages.isEmpty, message.role == .user {
            library.conversations[index].title = Self.title(from: message.text)
        }
        library.conversations[index].messages.append(message)
        library.conversations[index].updated = Date()
        save()
    }

    func updateLastAssistant(in id: UUID, text: String) {
        guard let index = library.conversations.firstIndex(where: { $0.id == id }),
              let last = library.conversations[index].messages.indices.last,
              library.conversations[index].messages[last].role == .assistant else { return }
        library.conversations[index].messages[last].text = text
    }

    func deleteConversation(_ id: UUID) {
        library.conversations.removeAll { $0.id == id }
        save()
    }

    static func title(from text: String) -> String {
        let flat = text.split(whereSeparator: \.isNewline).joined(separator: " ")
        return flat.count > 48 ? String(flat.prefix(47)) + "…" : flat
    }

    // MARK: Notes

    var notes: [Note] { library.notes.sorted { $0.updated > $1.updated } }

    @discardableResult
    func addNote(title: String = "", content: String = "", workspace: String = "personal") -> Note {
        let note = Note(title: title, content: content, workspace: workspace, dirty: true)
        library.notes.append(note)
        save()
        return note
    }

    func updateNote(_ note: Note) {
        guard let index = library.notes.firstIndex(where: { $0.id == note.id }) else { return }
        var changed = note
        changed.updated = Date()
        changed.dirty = true
        library.notes[index] = changed
        save()
    }

    func deleteNote(_ note: Note) {
        if let rid = note.remoteId { library.pendingDeletes.append(PendingDelete(kind: "notes", remoteId: rid)) }
        library.notes.removeAll { $0.id == note.id }
        save()
    }

    // MARK: Tasks

    var openTasks: [TaskItem] {
        library.tasks.filter { !$0.done }.sorted(by: Self.taskOrder)
    }

    var doneTasks: [TaskItem] {
        library.tasks.filter(\.done).sorted { $0.updated > $1.updated }
    }

    static func taskOrder(_ a: TaskItem, _ b: TaskItem) -> Bool {
        let rank = ["urgent": 0, "high": 1, "medium": 2, "low": 3]
        let ra = rank[a.priority] ?? 2, rb = rank[b.priority] ?? 2
        if ra != rb { return ra < rb }
        switch (a.dueDate, b.dueDate) {
        case let (x?, y?): return x < y
        case (.some, .none): return true
        case (.none, .some): return false
        default: return a.updated > b.updated
        }
    }

    func addTask(title: String, priority: String = "medium", due: Date? = nil) {
        library.tasks.append(TaskItem(title: title, priority: priority, dueDate: due, dirty: true))
        save()
    }

    func updateTask(_ task: TaskItem) {
        guard let index = library.tasks.firstIndex(where: { $0.id == task.id }) else { return }
        var changed = task
        changed.updated = Date()
        changed.dirty = true
        library.tasks[index] = changed
        save()
    }

    func toggle(_ task: TaskItem) {
        var changed = task
        changed.done.toggle()
        updateTask(changed)
    }

    func deleteTask(_ task: TaskItem) {
        if let rid = task.remoteId { library.pendingDeletes.append(PendingDelete(kind: "tasks", remoteId: rid)) }
        library.tasks.removeAll { $0.id == task.id }
        save()
    }

    // MARK: Memories

    func addMemory(_ content: String, category: String = "General") {
        library.memories.append(Memory(content: content, category: category, dirty: true))
        save()
    }

    func deleteMemory(_ memory: Memory) {
        if let rid = memory.remoteId { library.pendingDeletes.append(PendingDelete(kind: "memories", remoteId: rid)) }
        library.memories.removeAll { $0.id == memory.id }
        save()
    }

    // MARK: Lightweight relevance search (keyword overlap — no embedding model on the phone)

    private static let stopwords: Set<String> = [
        "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "is", "are", "was", "it", "my", "me",
        "i", "you", "what", "how", "can", "do", "with", "about", "this", "that", "be", "please", "tell",
    ]

    static func terms(_ text: String) -> Set<String> {
        Set(text.lowercased()
            .components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { $0.count > 2 && !stopwords.contains($0) })
    }

    func relevantMemories(for query: String, limit: Int = 4) -> [Memory] {
        let q = Self.terms(query)
        guard !q.isEmpty else { return [] }
        return library.memories
            .map { ($0, Self.terms($0.content).intersection(q).count) }
            .filter { $0.1 > 0 }
            .sorted { $0.1 > $1.1 }
            .prefix(limit).map(\.0)
    }

    func relevantNotes(for query: String, limit: Int = 2) -> [Note] {
        let q = Self.terms(query)
        guard !q.isEmpty else { return [] }
        return library.notes
            .map { ($0, Self.terms($0.title + " " + $0.content).intersection(q).count) }
            .filter { $0.1 >= 2 }
            .sorted { $0.1 > $1.1 }
            .prefix(limit).map(\.0)
    }
}
