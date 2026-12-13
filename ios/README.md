# Nexus for iPhone

A native SwiftUI app that runs the AI **on the iPhone itself** (Apple MLX on the GPU).
After a one-time model download it works with **no internet and no Mac**. Notes, tasks,
memories and your profile sync with Nexus on the Mac whenever both are on the same Wi-Fi.

| | |
|---|---|
| Requires | iPhone on iOS 17 or later (iPhone 12 or newer recommended), Xcode 16 or later on the Mac |
| AI model | Qwen3 1.7B 4-bit (≈1 GB) by default · 0.6B (faster) · Llama 3.2 3B (stronger) |
| Voice | Apple on-device speech recognition + system voices |
| Data | One file in the app's private storage, protected by iPhone encryption |

---

## Build it (about 20 minutes the first time)

### 1. Install Xcode
Mac App Store → **Xcode** (free, large download). Open it once and let it install components.

### 2. Create the project
1. Xcode → **File → New → Project… → iOS → App → Next**.
2. Fill in:
   - Product Name: **Nexus**
   - Team: **Add Account…** → sign in with your Apple ID → choose *(Your Name) (Personal Team)*
   - Organization Identifier: **com.yourname** (the bundle id becomes `com.yourname.Nexus`)
   - Interface: **SwiftUI** · Language: **Swift** · Storage: **None** · untick tests
3. Save it inside the `ios/` folder of your Nexus download (next to this README).

### 3. Add the Nexus code
1. In Xcode's left sidebar, **delete** `NexusApp.swift` and `ContentView.swift` that Xcode created
   (choose *Move to Trash*). Keep `Assets.xcassets`.
2. In Finder, open the `ios/Nexus/` folder of your Nexus download and **drag the `Sources` folder** onto the yellow
   *Nexus* folder in Xcode's sidebar. In the dialog: untick *Copy items if needed*, choose
   *Create groups* (or *Create folder*), make sure the **Nexus** target is ticked → Finish.

### 4. Add Apple's MLX library
1. **File → Add Package Dependencies…**
2. Paste `https://github.com/ml-explore/mlx-swift-lm`
3. Dependency Rule: **Exact Version** → `2.31.3` → **Add Package**.
4. When asked which products to add, tick **MLXLLM** and **MLXLMCommon** for the Nexus target → **Add Package**.
   (It downloads MLX and its tokenizer libraries; this takes a few minutes.)

### 5. Permissions (Info tab)
Click the blue **Nexus** project → target **Nexus** → **Info** tab → hover a row → **+** and add:

| Key | Type | Value |
|---|---|---|
| Privacy - Microphone Usage Description | String | Nexus uses the microphone for on-device dictation. |
| Privacy - Speech Recognition Usage Description | String | Nexus turns your speech into text on this iPhone. |
| Privacy - Local Network Usage Description | String | Nexus syncs with Nexus on your Mac over your Wi-Fi. |
| App Transport Security Settings | Dictionary | *(then add inside it ↓)* |
| ↳ Allow Local Networking | Boolean | YES |

*Optional, only for the Llama 3.2 3B model:* **Signing & Capabilities → + Capability → Increased Memory Limit.**

### 6. Run it on your iPhone
1. Connect the iPhone with a cable and unlock it. Tap **Trust** if asked.
2. On the iPhone: **Settings → Privacy & Security → Developer Mode → On** (it restarts).
3. In Xcode's top bar, pick your iPhone as the destination (not a Simulator — MLX needs the real GPU).
4. Press **⌘R**. The first build takes a few minutes.
5. If the iPhone says *Untrusted Developer*: **Settings → General → VPN & Device Management →
   your Apple ID → Trust**, then press ⌘R again.

### 7. First launch
1. **Settings tab → On-device AI → Download Qwen3 1.7B** (on Wi-Fi, ≈1 GB, once).
2. **Settings tab → Sync with your Mac:** on the Mac turn on Nexus Settings → iPhone → "Allow iPhone",
   copy the link from Mac Settings → iPhone, then tap **Paste → Pair** on the phone.

From then on: turn on Airplane Mode and Nexus still chats, dictates, reads aloud, and keeps your
notes and tasks. Changes sync the next time the phone and Mac share a Wi-Fi (or pull down on Home).

---

## Good to know

- **Free Apple ID signing lasts 7 days.** After that the app won't open until you connect the
  iPhone and press ⌘R in Xcode again (your data and model are kept). An Apple Developer
  account ($99/year) extends this to a year.
- **Phone model vs Mac model.** The iPhone runs a ~1.7B model; your Mac runs 4B–8B. Use the phone
  for quick questions, rewriting, planning and notes; use the Mac for deep analysis and the
  15+ document reader.
- **Memory.** If Nexus closes unexpectedly while generating, switch to Qwen3 0.6B or close other apps.

## If the build fails

| Message | Fix |
|---|---|
| `No such module 'MLXLLM'` | Step 4: make sure MLXLLM and MLXLMCommon are ticked for the Nexus target (target → General → Frameworks, Libraries…) |
| Errors mentioning `ChatSession`, `loadContainer` or `GenerateParameters` | The package resolved a different version. File → Packages → Reset Package Caches, and check step 4 says **Exact 2.31.3** |
| Many *"Sendable"* / *"actor-isolated"* errors | Target → Build Settings → search *Swift Language Version* → set **Swift 5** |
| `Signing for "Nexus" requires a development team` | Target → Signing & Capabilities → Team → your Personal Team |
| `Invalid redeclaration of 'NexusApp'` | Step 3.1: delete Xcode's own `NexusApp.swift` |

If anything else comes up, open an issue on GitHub with the first red error from Xcode's Issue navigator (⌘5).

## Code map

| File | What it does |
|---|---|
| `NexusApp.swift` | App entry, tabs, launch screen with quote, sync on open |
| `LLMEngine.swift` | Download/load the MLX model, stream replies, strip reasoning, offline loading |
| `ChatViews.swift` | Chats list, chat screen, dictation bar, prompt building (memories + notes) |
| `HomeView.swift` | Ember hero, quote, status, stats, today's priorities |
| `NotesTasksViews.swift` | Notes list/editor, tasks with priorities and due dates |
| `SettingsView.swift` | Model choice/download, Mac pairing and sync, memories, privacy |
| `SyncService.swift` | Local-Wi-Fi sync with the Mac (push phone changes, then pull) |
| `Speech.swift` | On-device dictation and read-aloud |
| `Store.swift` / `Models.swift` | Local data and its JSON storage |
| `Theme.swift` | Ember colours, cards, buttons, the animated ember creature, quotes |
