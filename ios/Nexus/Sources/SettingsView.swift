import SwiftUI
import UIKit

struct SettingsView: View {
    @Environment(Store.self) private var store
    @Environment(LLMEngine.self) private var engine
    @Environment(SyncService.self) private var sync
    @AppStorage("nexus.quotes") private var quotesOn = true

    @State private var pairingLink = ""
    @State private var pairingError: String?
    @State private var newMemory = ""
    @State private var confirmDelete = false

    var body: some View {
        NavigationStack {
            Form {
                modelSection
                macSection
                memoriesSection
                Section("Appearance") {
                    Toggle("Motivational quote when Nexus opens", isOn: $quotesOn)
                }
                Section("Privacy") {
                    LabeledContent("AI runs on", value: "This iPhone")
                    LabeledContent("Cloud services", value: "None")
                    LabeledContent("Your data", value: "Stored on this iPhone")
                    LabeledContent("Sync", value: "Local Wi-Fi only")
                }
            }
            .scrollContentBackground(.hidden)
            .background(Color.midnight)
            .navigationTitle("Settings")
            .confirmationDialog("Delete the downloaded model?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Delete \(engine.model.name)", role: .destructive) { engine.deleteDownloadedModel() }
            } message: {
                Text("Frees \(engine.model.size). You'll need internet to download it again.")
            }
        }
    }

    // MARK: On-device AI

    private var modelSection: some View {
        Section {
            ForEach(LocalModel.all) { option in
                Button { engine.select(option) } label: {
                    HStack(alignment: .top, spacing: 12) {
                        Image(systemName: option == engine.model ? "largecircle.fill.circle" : "circle")
                            .foregroundStyle(option == engine.model ? Color.ember : Color.textSecondary)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(option.name) · \(option.size)").font(.body.weight(.medium))
                            Text(option.detail).font(.caption).foregroundStyle(Color.textSecondary)
                        }
                    }
                }
                .foregroundStyle(.primary)
                .disabled(isBusy)
            }

            switch engine.state {
            case .notDownloaded:
                Button("Download \(engine.model.name) (\(engine.model.size))") { Task { await engine.load() } }
                    .fontWeight(.semibold)
                Text("Needs internet once. Use Wi-Fi — after this, Nexus works with no connection.")
                    .font(.caption).foregroundStyle(Color.textSecondary)
            case .downloading(let progress):
                VStack(alignment: .leading, spacing: 8) {
                    Text("Downloading \(engine.model.name)… \(Int(progress * 100))%").font(.subheadline)
                    ProgressView(value: progress).tint(.ember)
                    Text("Keep Nexus open until this finishes.").font(.caption).foregroundStyle(Color.textSecondary)
                }
            case .loading:
                HStack { ProgressView(); Text("Loading into memory…") }
            case .ready:
                LabeledContent("Status", value: "Ready · works offline")
                if let tps = engine.lastTokensPerSecond {
                    LabeledContent("Last reply speed", value: "\(Int(tps)) pieces/s")
                }
                Button("Delete downloaded model", role: .destructive) { confirmDelete = true }
            case .failed(let message):
                Text(message).font(.footnote).foregroundStyle(.red)
                Button("Try again") { Task { await engine.load() } }
            }
        } header: {
            Text("On-device AI")
        } footer: {
            Text("Runs on the iPhone's GPU with Apple MLX. Smaller than your Mac's models, so best for quick questions, rewriting and planning.")
        }
    }

    private var isBusy: Bool {
        switch engine.state {
        case .downloading, .loading: return true
        default: return false
        }
    }

    // MARK: Mac sync

    private var macSection: some View {
        Section {
            if sync.isPaired {
                LabeledContent("Mac", value: sync.baseURL?.host() ?? "Paired")
                LabeledContent("Last sync", value: store.library.lastSync?.formatted(.relative(presentation: .named)) ?? "Never")
                switch sync.status {
                case .syncing:
                    HStack { ProgressView(); Text("Syncing…") }
                case .failed(let message):
                    Text(message).font(.footnote).foregroundStyle(.orange)
                default:
                    EmptyView()
                }
                Button("Sync now") { Task { await sync.sync(store) } }
                    .disabled(sync.status == .syncing)
                Button("Unpair this iPhone", role: .destructive) { sync.unpair() }
            } else {
                TextField("Paste the link from Mac Settings → iPhone", text: $pairingLink, axis: .vertical)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(.footnote.monospaced())
                HStack {
                    Button("Paste") { pairingLink = UIPasteboard.general.string ?? "" }
                    Spacer()
                    Button("Pair") {
                        if sync.pair(with: pairingLink) {
                            pairingError = nil
                            Task { await sync.sync(store) }
                        } else {
                            pairingError = "That doesn't look like a Nexus pairing link. Copy it again from your Mac."
                        }
                    }
                    .fontWeight(.semibold)
                    .disabled(pairingLink.isEmpty)
                }
                if let pairingError { Text(pairingError).font(.footnote).foregroundStyle(.red) }
            }
        } header: {
            Text("Sync with your Mac")
        } footer: {
            Text("Notes, tasks, memories and your profile sync over your home Wi-Fi when both devices are on it. No internet needed. Everything keeps working on the phone while you're away.")
        }
    }

    // MARK: Memories

    private var memoriesSection: some View {
        Section {
            ForEach(store.library.memories) { memory in
                VStack(alignment: .leading, spacing: 2) {
                    Text(memory.content).font(.subheadline)
                    Text(memory.category).font(.caption2).foregroundStyle(Color.ember)
                }
            }
            .onDelete { offsets in
                for index in offsets { store.deleteMemory(store.library.memories[index]) }
            }
            HStack {
                TextField("Something Nexus should remember", text: $newMemory, axis: .vertical)
                Button("Add") {
                    store.addMemory(newMemory.trimmingCharacters(in: .whitespacesAndNewlines))
                    newMemory = ""
                }
                .disabled(newMemory.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        } header: {
            Text("Memory · \(store.library.memories.count)")
        } footer: {
            Text("Nexus only remembers what you add here or on your Mac. Swipe to forget something.")
        }
    }
}
