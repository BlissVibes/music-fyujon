# Music Fyujon

**AI-assisted mashup, stem-blending, and live-remixing studio** — pull any songs & YouTube studio stems onto your own computer, separate them locally with GPU Demucs, arrange cohesive blends with **Gemini** (via GitHub repo chat) or **ChatGPT / Codex**, and edit/export in real time in Web Studio.

---

## 1. Quick Start — Standalone Windows Desktop App

1. **Get the app:**
   - Download **`MusicFyujon-v1.1.0-windows.zip`** from [Releases](https://github.com/BlissVibes/music-fyujon/releases) and unzip it, **or** `git clone https://github.com/BlissVibes/music-fyujon.git`
2. **One-click launch:**
   - **Windows:** double-click **`MusicFyujon.exe`** (or `start.bat`) — opens a **frameless standalone desktop app window** on dedicated port **`17420+`** (never conflicts with port `8000`, `3000`, `5000`, `8080`, or other local tools like Roach Watcher).
   - Optional: right-click `windows/CreateDesktopShortcut.ps1` → **Run with PowerShell** to add a Desktop & Start Menu icon.
   - **macOS / Linux:** run `chmod +x start.sh && ./start.sh` (also uses port `17420`).
   - First launch automatically creates `.venv`, installs PyTorch (CUDA if an NVIDIA GPU is detected, otherwise CPU/MPS) + `requirements.txt`.
   - **Prerequisite:** Python `3.10–3.12` and **`ffmpeg`** on PATH (Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`).
3. **Pull songs & stems in the UI:**
   - Click **`＋ New`** in the top bar.
   - Paste **2 to 4 YouTube URLs or song names** (e.g. `Kanye West - Runaway` + `The Cranberries - Zombie`).
   - Click **Pull Stems & Build Project** — Music Fyujon downloads audio/video, separates `vocals / drums / bass / other / instrumental` locally on your GPU/CPU, hunts & FFT-aligns studio acapellas/instrumentals from YouTube, analyzes BPM/key/Camelot/sections, and opens your timeline.

*(You can also import and re-arrange any public mashup URL via **`🎬 Rave.dj`**.)*

---

## 2. Included Example Remixes (1-Click Stem Pull)

Six curated example mashups are bundled in `projects/` (arrangements + musical analysis, lightweight JSON only):

- `i_love_it_x_ghosts_n_stuff` — Icona Pop × Deadmau5
- `teen_titans_x_rebel_yell` — Puffy AmiYumi × Billy Idol
- `shiver_instrumental_x_dopamine` — John Summit × Purple Disco Machine
- `runaway_x_zombie` — Kanye West × The Cranberries (`172.27 BPM` lock)
- `call_me_maybe_x_i_love_it_x_party_rock_x_ghosts` — 4-Song Combo
- `the_cure_x_yellow_line` — Olivia Rodrigo × James Shimoji

Open any example in Web Studio and click **`⬇ Pull Stems Locally`** in the top banner — Music Fyujon downloads the audio, separates all stems locally, hunts studio acapellas/instrumentals, and loads the full mix onto your timeline ready to play, tweak, and export.

---

## 3. Using with Gemini Chat (Directly from GitHub)

You don't need any paid API key to arrange mixes with Gemini:

1. In **Gemini**, attach this GitHub repository: `https://github.com/BlissVibes/music-fyujon` (Gemini automatically reads [`GEMINI.md`](GEMINI.md), `schemas/arrangement.schema.json`, and `prompts/ARRANGER_PLAYBOOK.md`).
2. In your local Music Fyujon Web Studio, select your project and click **`✨ Gemini`**.
3. Click **Copy Brief for Gemini Chat**, paste it into Gemini, and send.
4. Copy Gemini's returned JSON, paste it into Step 2 of the **`✨ Gemini`** modal, and click **Import & Load on Timeline**.

---

## 3. Optional: ChatGPT / Codex CLI Automation

If you have a ChatGPT subscription with [Codex CLI](https://github.com/openai/codex) installed and authenticated (`codex login`), select **`Auto-arrange with Astra (Codex CLI)`** inside **`＋ New`** or run:

```powershell
.\.venv\Scripts\python.exe -m src.arrange_runner <project_slug> --provider chatgpt --model gpt-6.3-astra --version 1 --reasoning-effort medium
```

---

## 4. Repository Layout

```text
Music Fyujon/
├── GEMINI.md                     # Instructions loaded when attaching this repo in Gemini Chat
├── start.bat / start.ps1 / start.sh  # One-click local standalone launchers
├── schemas/arrangement.schema.json   # Shared v0.2.0 timeline & video-sync contract
├── prompts/ARRANGER_PLAYBOOK.md      # Producer mixing, harmony & overlap rules
├── src/                          # FastAPI backend, ingest, CUDA Demucs, MIR analysis, renderer, scoring
├── web/                          # Zero-build Web Audio Studio (live deck, Premiere trim/stretch, exact export)
├── docs/roadmap/                 # Multi-user Firebase, BYO key & crowdsourced remix roadmap
└── projects/                     # Local per-mashup workspaces (audio/stems/renders are gitignored)
```
