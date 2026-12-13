import Foundation

// MARK: - Chat

enum Role: String, Codable {
    case user, assistant
}

struct ChatMessage: Codable, Identifiable, Hashable {
    var id = UUID()
    var role: Role
    var text: String
    var date = Date()
}

struct Conversation: Codable, Identifiable, Hashable {
    var id = UUID()
    var title: String
    var messages: [ChatMessage] = []
    var updated = Date()
}

// MARK: - Personal data (synced with the Mac when on the same Wi-Fi)

struct Note: Codable, Identifiable, Hashable {
    var id = UUID()
    var remoteId: Int?
    var title: String
    var content: String
    var workspace: String = "personal"
    var updated = Date()
    var dirty = false          // changed on the phone, not yet sent to the Mac
}

struct TaskItem: Codable, Identifiable, Hashable {
    var id = UUID()
    var remoteId: Int?
    var title: String
    var notes: String = ""
    var priority: String = "medium"   // low · medium · high · urgent
    var dueDate: Date?
    var done = false
    var workspace: String = "productivity"
    var updated = Date()
    var dirty = false
}

struct Memory: Codable, Identifiable, Hashable {
    var id = UUID()
    var remoteId: Int?
    var content: String
    var category: String = "General"
    var dirty = false
}

/// Something deleted on the phone that the Mac still has.
struct PendingDelete: Codable, Hashable {
    var kind: String   // "notes" · "tasks" · "memories"
    var remoteId: Int
}

struct Profile: Codable, Hashable {
    var name = ""
    var preferredName = ""
    var about = ""

    var firstName: String {
        let source = preferredName.isEmpty ? name : preferredName
        return source.split(separator: " ").first.map(String.init) ?? ""
    }
}

/// Everything the app stores, written to a single JSON file on the phone.
struct Library: Codable {
    var conversations: [Conversation] = []
    var notes: [Note] = []
    var tasks: [TaskItem] = []
    var memories: [Memory] = []
    var pendingDeletes: [PendingDelete] = []
    var profile = Profile()
    var lastSync: Date?
}

// MARK: - On-device models

struct LocalModel: Identifiable, Hashable {
    let id: String        // Hugging Face repo id
    let name: String
    let size: String
    let detail: String

    static let all: [LocalModel] = [
        LocalModel(id: "mlx-community/Qwen3-1.7B-4bit", name: "Qwen3 1.7B", size: "≈1 GB",
                   detail: "Recommended. Good balance of quality and speed on iPhone 14 Pro."),
        LocalModel(id: "mlx-community/Qwen3-0.6B-4bit", name: "Qwen3 0.6B", size: "≈0.4 GB",
                   detail: "Fastest and lightest. Best for quick questions and rewriting."),
        LocalModel(id: "mlx-community/Llama-3.2-3B-Instruct-4bit", name: "Llama 3.2 3B", size: "≈1.8 GB",
                   detail: "Stronger writing, slower, uses more memory. Close other apps first."),
    ]

    static let recommended = all[0]
}
