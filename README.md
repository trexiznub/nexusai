# Nexus

**A private AI assistant that runs entirely on your Mac.** Chat, read your documents, keep notes and tasks, talk to it by voice, and let it handle small jobs on your Mac. No account, no subscription, and nothing you type leaves your computer.

- **Chat with a local AI.** Qwen3.5 models run on your Mac through Ollama, with instant answers for quick questions and step-by-step reasoning in Thorough mode.
- **Ask questions about your files.** Add PDFs, Word, Excel, CSV or text files and ask about them. Nexus can read and compare 15 or more documents at once, and shows which file each answer came from.
- **Notes, tasks and a daily dashboard.** Workspaces for academics, career, projects and more, with priorities and due dates.
- **Memory and profile.** Tell Nexus about yourself once and its answers fit you.
- **Voice mode.** Press ⌘J and just talk. Parakeet understands speech in about a tenth of a second, and Kokoro answers in a natural voice. Both run offline.
- **Mac control.** "Open YouTube", "play lo-fi", "set a 25 minute timer", "remind me to call mom at 6", "open my latest BRSR pdf", "what's my battery?". Anything risky, such as locking or sleeping the Mac, asks you first.
- **Works offline.** After a one-time download, you can turn Wi-Fi off and everything still works.
- **iPhone.** Use Nexus from your iPhone over your Wi-Fi, or build the experimental on-device iPhone app in [`ios/`](ios/README.md).

---

## What you need

| | |
|---|---|
| Mac | Apple Silicon (M1 or newer), macOS 14 Sonoma or later |
| Memory | 16 GB recommended. 8 GB works with the smaller model, picked automatically |
| Disk space | About 15 GB free for the models |
| Internet | Only once, for the install |

You also need three free apps. The installer checks for them and tells you if one is missing:

1. **Ollama**, which runs the AI models: [ollama.com/download](https://ollama.com/download). Open it once after installing.
2. **Python 3.11 or newer**: [python.org/downloads/macos](https://www.python.org/downloads/macos/)
3. **Node.js LTS**: [nodejs.org](https://nodejs.org)

## Install

### 1. Download Nexus

**Option A, no Git:** on this page click the green **Code** button, then **Download ZIP**. Unzip it, rename the folder to `NexusAI`, and move it into your **home folder** (in Finder, Go → Home).

**Option B, with Git:**

```bash
git clone https://github.com/trexiznub/nexusai.git ~/NexusAI
```

> **Don't keep it on your Desktop or in Documents or Downloads.** macOS blocks background apps from those folders, so Nexus couldn't start by itself at login.

### 2. Run the installer

Open **Terminal** (⌘Space, type Terminal) and run:

```bash
cd ~/NexusAI
bash install.command
```

It takes 15–30 minutes, mostly downloading. It:

1. sets up Nexus's Python and interface packages;
2. picks the best AI model for your Mac's memory and downloads it, along with the voice models;
3. creates **Nexus Engine** in your Applications folder and sets it to start by itself at login;
4. opens Nexus in Safari.

### 3. Add Nexus to your Dock

In the Safari window that opens, choose **File → Add to Dock…**, name it **Nexus** and click **Add**. From now on, click Nexus in your Dock like any other app. You won't need Terminal again.

### 4. Make it yours

Open **Settings** in Nexus:

- **Profile:** your name, studies or work, and goals.
- **Data access:** the folders Nexus may search, such as Documents. Nexus never looks anywhere else.
- **Voice:** choose a voice and try voice mode with ⌘J.

---

## Use it on your iPhone

**Over Wi-Fi (quick).** In Nexus on the Mac, open **Settings → iPhone**, turn on iPhone access, and click **Copy** next to the pairing link. With the same Apple ID on both devices, Universal Clipboard carries it to your iPhone. Paste it into Safari on the iPhone, then tap **Share → Add to Home Screen**. The Mac needs to be awake and on the same network.

> Campus, office and hotel Wi-Fi often block devices from reaching each other. If the phone can't connect, turn on the iPhone's **Personal Hotspot**, join it from the Mac, and copy the new link from Settings → iPhone.

**On-device app (experimental, works with no internet).** The SwiftUI app in [`ios/`](ios/README.md) runs a small model directly on the iPhone and syncs with the Mac. It hasn't been built and tested yet, so expect to fix a few build errors in Xcode. See [`ios/README.md`](ios/README.md) for the steps.

## Models

Nexus picks a model for your Mac automatically. You can change it any time in **Settings → AI models**, where you can also download the others with one click:

| Model | Download | Best for |
|---|---|---|
| Qwen3.5 4B | 2.7 GB | 8 GB Macs, or saving memory and battery |
| Qwen3.5 9B | 5.7 GB | 16 GB Macs: better answers, a bit slower |
| Qwen3.6 35B-A3B | 22 GB | Macs with 32 GB or more |

Speech recognition uses [Parakeet TDT 0.6B](https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v3), with Whisper as a fallback. The voice is [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), and document search uses `nomic-embed-text`.

## Privacy

- Everything runs on your Mac. The interface only accepts connections from this Mac, unless you turn on iPhone access, which needs a pairing code.
- Your chats, notes, tasks, memories and documents are stored in `backend/nexus_memory.db` and `backend/documents/`. Neither is ever uploaded, and `.gitignore` keeps them out of Git.
- Nexus only reads folders you add in **Settings → Data access**, and only for reading. It asks before anything that can't be undone.
- The internet is used only when you choose to: downloading models, or opening a website you asked for.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Nexus Engine isn't running" | Open **Nexus Engine** from Applications. If macOS asks for access, allow it in System Settings → Privacy & Security. |
| A blank window after an update | Click into the window and press **⌘R**. |
| Slow replies, or the Mac feels sluggish | Switch to Qwen3.5 4B in Settings → AI models and close heavy browser tabs. Activity Monitor → Memory shows how much is in use. |
| The iPhone can't connect | Use the Personal Hotspot tip above. If macOS asks whether Python may accept incoming connections, click **Allow**. |
| Anything else | Run `bash nexus-engine.sh restart` in the Nexus folder, and check `backend/logs/server.log`. |

**Useful commands** (run inside the Nexus folder):

```bash
bash nexus-engine.sh status      # is Nexus running?
bash nexus-engine.sh restart     # restart after changing files
backend/.venv/bin/python -m backend.setup_offline --upgrade   # switch to the best model for this Mac
```

## Uninstall

1. In System Settings → General → Login Items, remove **Nexus Engine**.
2. Run `bash nexus-engine.sh stop` in the Nexus folder.
3. Delete `~/Applications/Nexus Engine.app`, the Nexus app in your Dock, and the Nexus folder. Deleting the folder also deletes all your Nexus data.
4. Optional: remove the models with `ollama rm qwen3.5:9b` (and the others listed by `ollama list`).

## How it's built

| Part | Tech |
|---|---|
| `backend/` | Python · FastAPI with streaming · SQLite with full-text and vector search · Ollama |
| `frontend/` | React 19 · Vite |
| `ios/` | SwiftUI · Apple MLX (on-device models) |
| `nexus-engine.sh`, `install*.command` | Start Nexus, install it and keep it running |

The API docs are at `http://127.0.0.1:8000/docs` while Nexus is running.

## License

[MIT](LICENSE) © 2026 Ujwal Raj K.P.
