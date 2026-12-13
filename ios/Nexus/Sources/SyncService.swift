import Foundation
import Observation

/// Two-way sync with Nexus on the Mac over the local network (no internet).
///
/// Pairing uses the link from Mac Settings → iPhone
/// (http://<mac>.local:8000/?token=…). Phone-side changes are pushed first,
/// then notes, tasks, memories and the profile are pulled from the Mac.
@MainActor
@Observable
final class SyncService {
    enum Status: Equatable {
        case unpaired, idle, syncing, failed(String)
    }

    var status: Status = .unpaired
    var baseURL: URL?
    var token: String?

    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 6
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    init() {
        if let base = UserDefaults.standard.string(forKey: "nexus.mac.base"),
           let token = UserDefaults.standard.string(forKey: "nexus.mac.token") {
            baseURL = URL(string: base)
            self.token = token
            status = .idle
        }
    }

    var isPaired: Bool { baseURL != nil && token != nil }

    /// Accepts the pairing link copied from the Mac.
    func pair(with link: String) -> Bool {
        guard let components = URLComponents(string: link.trimmingCharacters(in: .whitespacesAndNewlines)),
              let host = components.host,
              let token = components.queryItems?.first(where: { $0.name == "token" })?.value,
              !token.isEmpty else { return false }
        var base = URLComponents()
        base.scheme = components.scheme ?? "http"
        base.host = host
        base.port = components.port ?? 8000
        guard let url = base.url else { return false }
        baseURL = url
        self.token = token
        UserDefaults.standard.set(url.absoluteString, forKey: "nexus.mac.base")
        UserDefaults.standard.set(token, forKey: "nexus.mac.token")
        status = .idle
        return true
    }

    func unpair() {
        baseURL = nil
        token = nil
        UserDefaults.standard.removeObject(forKey: "nexus.mac.base")
        UserDefaults.standard.removeObject(forKey: "nexus.mac.token")
        status = .unpaired
    }

    // MARK: HTTP

    private func request(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> Any {
        guard let baseURL, let token else { throw SyncError.unpaired }
        var components = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        components.queryItems = [URLQueryItem(name: "token", value: token)]
        var req = URLRequest(url: components.url!)
        req.httpMethod = method
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await session.data(for: req)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        if code == 401 { throw SyncError.badToken }
        if code == 404, method == "DELETE" || method == "PUT" { return [:] }   // already gone on the Mac
        guard (200..<300).contains(code) else { throw SyncError.http(code) }
        return try JSONSerialization.jsonObject(with: data)
    }

    // MARK: Sync

    func sync(_ store: Store) async {
        guard isPaired else { status = .unpaired; return }
        status = .syncing
        do {
            try await push(store)
            try await pull(store)
            store.library.lastSync = Date()
            store.save()
            status = .idle
        } catch let error as SyncError {
            status = .failed(error.message)
        } catch {
            status = .failed("Can't reach your Mac. Make sure both are on the same Wi-Fi and Nexus is running in iPhone mode.")
        }
    }

    private func push(_ store: Store) async throws {
        // Deletions
        for pending in store.library.pendingDeletes {
            _ = try await request("api/\(pending.kind)/\(pending.remoteId)", method: "DELETE")
        }
        store.library.pendingDeletes.removeAll()

        // Notes
        for index in store.library.notes.indices where store.library.notes[index].dirty {
            let note = store.library.notes[index]
            let body: [String: Any] = ["title": note.title, "content": note.content, "workspace": note.workspace]
            if let rid = note.remoteId {
                _ = try await request("api/notes/\(rid)", method: "PUT", body: body)
            } else if let created = try await request("api/notes", method: "POST", body: body) as? [String: Any],
                      let remote = created["note"] as? [String: Any] {
                store.library.notes[index].remoteId = remote["id"] as? Int
            }
            store.library.notes[index].dirty = false
        }

        // Tasks
        for index in store.library.tasks.indices where store.library.tasks[index].dirty {
            let task = store.library.tasks[index]
            var body: [String: Any] = [
                "title": task.title, "description": task.notes, "priority": task.priority,
                "status": task.done ? "completed" : "todo", "workspace": task.workspace,
            ]
            body["due_date"] = task.dueDate.map { Self.dayFormatter.string(from: $0) } ?? NSNull()
            if let rid = task.remoteId {
                _ = try await request("api/tasks/\(rid)", method: "PUT", body: body)
            } else if let created = try await request("api/tasks", method: "POST", body: body) as? [String: Any],
                      let remote = created["task"] as? [String: Any] {
                store.library.tasks[index].remoteId = remote["id"] as? Int
            }
            store.library.tasks[index].dirty = false
        }

        // Memories (added on the phone)
        for index in store.library.memories.indices where store.library.memories[index].dirty && store.library.memories[index].remoteId == nil {
            let memory = store.library.memories[index]
            if let created = try await request("api/memories", method: "POST",
                                               body: ["content": memory.content, "category": memory.category]) as? [String: Any] {
                store.library.memories[index].remoteId = created["id"] as? Int
            }
            store.library.memories[index].dirty = false
        }
        store.save()
    }

    private func pull(_ store: Store) async throws {
        if let data = try await request("api/notes") as? [String: Any], let rows = data["notes"] as? [[String: Any]] {
            let localOnly = store.library.notes.filter { $0.remoteId == nil || $0.dirty }
            let existing = Dictionary(store.library.notes.compactMap { n in n.remoteId.map { ($0, n.id) } }, uniquingKeysWith: { first, _ in first })
            let remote: [Note] = rows.compactMap { row in
                guard let rid = row["id"] as? Int else { return nil }
                return Note(id: existing[rid] ?? UUID(), remoteId: rid,
                            title: row["title"] as? String ?? "", content: row["content"] as? String ?? "",
                            workspace: row["workspace"] as? String ?? "personal",
                            updated: Self.date(row["updated_at"]) ?? Date())
            }
            store.library.notes = remote.filter { r in !localOnly.contains { $0.remoteId == r.remoteId } } + localOnly
        }

        if let data = try await request("api/tasks") as? [String: Any], let rows = data["tasks"] as? [[String: Any]] {
            let localOnly = store.library.tasks.filter { $0.remoteId == nil || $0.dirty }
            let existing = Dictionary(store.library.tasks.compactMap { t in t.remoteId.map { ($0, t.id) } }, uniquingKeysWith: { first, _ in first })
            let remote: [TaskItem] = rows.compactMap { row in
                guard let rid = row["id"] as? Int, let title = row["title"] as? String else { return nil }
                return TaskItem(id: existing[rid] ?? UUID(), remoteId: rid, title: title,
                                notes: row["description"] as? String ?? "",
                                priority: row["priority"] as? String ?? "medium",
                                dueDate: (row["due_date"] as? String).flatMap { Self.dayFormatter.date(from: $0) },
                                done: (row["status"] as? String) == "completed",
                                workspace: row["workspace"] as? String ?? "productivity",
                                updated: Self.date(row["updated_at"]) ?? Date())
            }
            store.library.tasks = remote.filter { r in !localOnly.contains { $0.remoteId == r.remoteId } } + localOnly
        }

        if let data = try await request("api/memories") as? [String: Any], let rows = data["memories"] as? [[String: Any]] {
            let localOnly = store.library.memories.filter { $0.remoteId == nil }
            store.library.memories = rows.compactMap { row in
                guard let rid = row["id"] as? Int, let content = row["content"] as? String else { return nil }
                return Memory(remoteId: rid, content: content, category: row["category"] as? String ?? "General")
            } + localOnly
        }

        if let data = try await request("api/profile") as? [String: Any], let p = data["profile"] as? [String: Any] {
            store.library.profile = Profile(
                name: p["name"] as? String ?? "",
                preferredName: p["preferred_name"] as? String ?? "",
                about: [p["academic_background"], p["career_objectives"], p["preferences"]]
                    .compactMap { $0 as? String }.filter { !$0.isEmpty }.joined(separator: "\n")
            )
        }
    }

    // MARK: Helpers

    static let dayFormatter: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    /// Parses the Mac's ISO timestamps (microsecond precision, UTC).
    static func date(_ value: Any?) -> Date? {
        guard let text = value as? String, text.count >= 19 else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f.date(from: String(text.prefix(19)))
    }

    enum SyncError: Error {
        case unpaired, badToken, http(Int)
        var message: String {
            switch self {
            case .unpaired: return "Not paired with your Mac yet."
            case .badToken: return "Your Mac no longer recognises this iPhone. Copy a fresh link from Mac Settings → iPhone."
            case .http(let code): return "Your Mac returned an error (\(code))."
            }
        }
    }
}
