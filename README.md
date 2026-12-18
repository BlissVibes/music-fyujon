# Music Fyujon

AI-assisted mashup, stem-blending, and live-remixing studio — designed to combine multiple songs into cohesive remixes, iterate collaboratively on specific moments and loops, benchmark **Gemini vs. ChatGPT** head-to-head on identical musical inputs, and assemble beat-synced **music video edits** from the source videos.

---

## Core Workflow

1. **Ingest & Stem Acquisition (`src/ingest/`)**
   - Fetch full audio + official music video sources (via `yt-dlp`) and hunt for existing clean stems/acapellas/instrumentals on YouTube and the wider web.
   - Run local GPU stem separation on your RTX 3090 Ti (Demucs / BS-RoFormer) as a sample-accurate baseline and align any externally found studio stems to the master track via cross-correlation.
2. **Musical Analysis (`src/analyze/`)**
   - Extract exact BPM, beatgrid / downbeats, musical key + Camelot code, structural sections (Intro, Verse, Chorus, Breakdown, Drop, Outro), energy curves, and vocal activity / lyric phrase timestamps.
   - Package everything into a single deterministic **Song Analysis Packet** (`analysis.json`) so any AI model sees the exact same musical ground truth.
3. **AI Blend Proposal & Iterative Refinement (`src/arrange/`)**
   - Feed the Analysis Packet + your optional **pinned moments / loop ideas** ("blend the vocal hook from Song A at `1:14–1:28` over the drop of Song B") to **Gemini** and/or **ChatGPT**.
   - Each model outputs a strict **Fyujon Arrangement JSON** (`schemas/arrangement.schema.json`) containing:
     - Target master BPM & harmonic key strategy (pitch-shift semitones per track).
     - Bar-aligned stem clips, loop slices, crossfades, EQ/filter transitions, and gain envelopes.
     - Rationale notes explaining *why* each blend point works musically.
   - You mark moments you love (or want changed) and let the AI cook another pass.
4. **Live On-The-Fly Remixing & Rendering (`web/` & `src/render/`)**
   - **Live Mixer UI**: Load the time-stretched & pitch-aligned stems into a browser-based multi-track deck (Web Audio API) to solo/mute stems, trigger loops, audition transitions on the fly, and A/B switch between Gemini's and ChatGPT's arrangements in real time.
   - **Deterministic Audio Renderer**: High-quality offline mixdown (`rubberband` / `pydub` / `ffmpeg`) to stereo `.wav`/`.mp3`.
5. **Synced Music Video Assembly (`src/video/` — Phase 2)**
   - Every audio clip in `arrangement.schema.json` carries its exact `source_start_sec`, `source_end_sec`, `stretch_ratio`, and `visual_priority`.
   - `ffmpeg` automatically cuts, speed-ramps (for lip-synced vocals), crossfades, and optionally split-screens the source music videos right onto the remix beatgrid.

---

## Gemini vs. ChatGPT Showdown

See [docs/CHATGPT_VS_GEMINI.md](docs/CHATGPT_VS_GEMINI.md) for how we loop in your existing **ChatGPT subscription** (via `codex login` — no extra API billing required) and run fair, blind A/B mashup benchmarks using the exact same analysis data and render engine.

---

## Repository Layout

```text
Music Fyujon/
├── schemas/
│   └── arrangement.schema.json   # Shared mashup + video-sync timeline contract
├── docs/
│   └── CHATGPT_VS_GEMINI.md      # How to connect ChatGPT sub & run A/B tests
├── src/                          # Python pipeline (ingest, stems, analyze, arrange, render, video)
├── web/                          # Live interactive stem mixer & A/B audition UI
├── projects/                     # Per-mashup workspaces (analysis, arrangements, notes; media gitignored)
└── benchmarks/                   # Side-by-side Gemini vs. ChatGPT evaluation logs & ratings
```
