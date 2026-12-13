import SwiftUI

// MARK: - Notes

struct NotesView: View {
    @Environment(Store.self) private var store
    @State private var search = ""
    @State private var editing: Note?

    private var filtered: [Note] {
        let q = search.trimmingCharacters(in: .whitespaces).lowercased()
        guard !q.isEmpty else { return store.notes }
        return store.notes.filter { $0.title.lowercased().contains(q) || $0.content.lowercased().contains(q) }
    }

    var body: some View {
        NavigationStack {
            List {
                if filtered.isEmpty {
                    Text(search.isEmpty ? "No notes yet. Tap + to capture an idea." : "No notes match.")
                        .foregroundStyle(Color.textSecondary)
                        .listRowBackground(Color.clear)
                }
                ForEach(filtered) { note in
                    Button { editing = note } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(note.title.isEmpty ? "Untitled note" : note.title).font(.body.weight(.semibold)).lineLimit(1)
                            Text(note.content.isEmpty ? "Empty note" : note.content)
                                .font(.subheadline).foregroundStyle(Color.textSecondary).lineLimit(2)
                            HStack(spacing: 6) {
                                Text(note.workspace.capitalized)
                                Text("·")
                                Text(note.updated.formatted(.relative(presentation: .named)))
                                if note.dirty { Image(systemName: "arrow.triangle.2.circlepath").accessibilityLabel("Not yet synced") }
                            }
                            .font(.caption2).foregroundStyle(.tertiary)
                        }
                        .padding(.vertical, 4)
                    }
                    .foregroundStyle(.primary)
                    .listRowBackground(Color.card)
                }
                .onDelete { offsets in
                    for index in offsets { store.deleteNote(filtered[index]) }
                }
            }
            .scrollContentBackground(.hidden)
            .background(Color.midnight)
            .searchable(text: $search, prompt: "Search notes")
            .navigationTitle("Notes")
            .toolbar {
                Button { editing = store.addNote() } label: { Image(systemName: "plus") }
                    .accessibilityLabel("New note")
            }
            .sheet(item: $editing) { note in
                NoteEditor(note: note)
            }
        }
    }
}

struct NoteEditor: View {
    @Environment(Store.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State var note: Note
    private static let workspaces = ["personal", "academics", "career", "finance", "projects", "productivity", "knowledge"]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    TextField("Title", text: $note.title, axis: .vertical)
                        .font(.system(size: 30, weight: .bold)).tracking(-0.8)
                    TextField("Start writing…", text: $note.content, axis: .vertical)
                        .font(.body)
                        .lineSpacing(4)
                        .frame(minHeight: 300, alignment: .top)
                }
                .padding(20)
            }
            .background(Color.midnight)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Picker("Workspace", selection: $note.workspace) {
                            ForEach(Self.workspaces, id: \.self) { Text($0.capitalized).tag($0) }
                        }
                    } label: { Label(note.workspace.capitalized, systemImage: "folder") }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { save(); dismiss() }.fontWeight(.semibold)
                }
            }
        }
        .onDisappear(perform: save)
    }

    private func save() {
        guard let current = store.library.notes.first(where: { $0.id == note.id }) else { return }
        if current.title != note.title || current.content != note.content || current.workspace != note.workspace {
            store.updateNote(note)
        }
    }
}

// MARK: - Tasks

struct TasksView: View {
    @Environment(Store.self) private var store
    @State private var adding = false
    @State private var showDone = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    if store.openTasks.isEmpty {
                        Text("All clear. Tap + to add a task.").foregroundStyle(Color.textSecondary)
                    }
                    ForEach(store.openTasks) { task in TaskRow(task: task) }
                        .onDelete { offsets in for i in offsets { store.deleteTask(store.openTasks[i]) } }
                } header: { Text("Open · \(store.openTasks.count)") }
                .listRowBackground(Color.card)

                if !store.doneTasks.isEmpty {
                    Section(isExpanded: $showDone) {
                        ForEach(store.doneTasks) { task in TaskRow(task: task) }
                            .onDelete { offsets in for i in offsets { store.deleteTask(store.doneTasks[i]) } }
                    } header: { Text("Done · \(store.doneTasks.count)") }
                    .listRowBackground(Color.card)
                }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)
            .background(Color.midnight)
            .navigationTitle("Tasks")
            .toolbar {
                Button { adding = true } label: { Image(systemName: "plus") }.accessibilityLabel("Add task")
            }
            .sheet(isPresented: $adding) { AddTaskSheet() }
        }
    }
}

struct TaskRow: View {
    @Environment(Store.self) private var store
    let task: TaskItem

    var body: some View {
        HStack(spacing: 12) {
            Button {
                withAnimation(.spring(response: 0.35, dampingFraction: 0.7)) { store.toggle(task) }
            } label: {
                ZStack {
                    Circle().strokeBorder(ringColor, lineWidth: 1.6).frame(width: 22, height: 22)
                    if task.done {
                        Circle().fill(Color.ember).frame(width: 22, height: 22)
                        Image(systemName: "checkmark").font(.system(size: 11, weight: .heavy)).foregroundStyle(.white)
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityLabel(task.done ? "Mark as not done" : "Mark as done")

            VStack(alignment: .leading, spacing: 2) {
                Text(task.title)
                    .strikethrough(task.done)
                    .foregroundStyle(task.done ? Color.textSecondary : Color.primary)
                HStack(spacing: 6) {
                    if let due = task.dueDate {
                        Text(Self.dueText(due)).foregroundStyle(isOverdue ? Color.red : Color.textSecondary)
                    }
                    if task.priority == "urgent" || task.priority == "high" {
                        Text(task.priority.capitalized).foregroundStyle(Color.ember)
                    }
                }
                .font(.caption)
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, 2)
    }

    private var isOverdue: Bool {
        guard let due = task.dueDate, !task.done else { return false }
        return due < Calendar.current.startOfDay(for: Date())
    }

    private var ringColor: Color {
        switch task.priority {
        case "urgent": return .red
        case "high": return .orange
        default: return Color.white.opacity(0.3)
        }
    }

    static func dueText(_ date: Date) -> String {
        let calendar = Calendar.current
        if calendar.isDateInToday(date) { return "Today" }
        if calendar.isDateInTomorrow(date) { return "Tomorrow" }
        if calendar.isDateInYesterday(date) { return "Yesterday" }
        return date.formatted(.dateTime.day().month(.abbreviated))
    }
}

struct AddTaskSheet: View {
    @Environment(Store.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var priority = "medium"
    @State private var hasDue = false
    @State private var due = Date()
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
            Form {
                TextField("What needs to get done?", text: $title).focused($focused)
                Picker("Priority", selection: $priority) {
                    Text("Low").tag("low"); Text("Medium").tag("medium"); Text("High").tag("high"); Text("Urgent").tag("urgent")
                }
                Toggle("Due date", isOn: $hasDue.animation())
                if hasDue { DatePicker("Due", selection: $due, displayedComponents: .date) }
            }
            .scrollContentBackground(.hidden)
            .background(Color.midnight)
            .navigationTitle("New task")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add") {
                        store.addTask(title: title.trimmingCharacters(in: .whitespaces), priority: priority, due: hasDue ? due : nil)
                        dismiss()
                    }
                    .disabled(title.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
            .onAppear { focused = true }
        }
        .presentationDetents([.medium])
    }
}
