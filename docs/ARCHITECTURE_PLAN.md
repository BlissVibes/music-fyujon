# Music Fyujon — Architecture Plan

> **Scope:** End-to-end system architecture, the **Multimodal "Listen & Look" DAW Critique Loop** (inspired by `@cocktailpeanut`'s Codex/Astra 6.3 DAW mashup workflow), prior-art integration & licensing strategy (`Nubaeon/epistemic-dj` and `Merserk/BeatSync-Engine`), the `arrangement.schema.json` v0.2.0 contract, and our phased roadmap from **Short-Term MVP (Phase 1–2)** to **Long-Term Vision (Phase 3–4)**.

---

## 1. End-to-End System Architecture

Music Fyujon separates **deterministic DSP/MIR & rendering** from **creative arrangement intelligence** — and treats the AI like a real DAW engineer rather than a one-shot JSON generator. Both **Gemini** and **ChatGPT/Codex (Astra 6.3, native audio + vision)** via `codex exec` receive the exact same ground-truth `analysis.json`, draft an `arrangement.schema.json` v0.2.0 timeline, **listen to rendered bar-range audition clips (`.wav`/`.mp3`) and visually inspect aligned stem waveform/spectrogram beatgrid PNGs**, and apply surgical DAW edits before the mixes ever enter blind A/B human audition.

```mermaid
flowchart TD
    subgraph INGEST["1. Ingest & Stem Acquisition (src/ingest/ + src/stems/)"]
        YT["yt-dlp + Stem Hunter\n(Audio + Official Music Videos + External Stems/Acapellas)"]
        SEP["Local GPU Stem Separation (RTX 3090 Ti)\nDemucs (htdemucs_ft / 6s) + BS-RoFormer Vocals"]
        ALIGN["Cross-Correlation Stem Aligner\n(Sample-accurate offset lock for found stems & MV audio)"]
        YT --> SEP
        YT --> ALIGN
        SEP --> ALIGN
    end

    subgraph ANALYZE["2. Musical & Mashability Analysis (src/analyze/)"]
        MIR["Beat / Downbeat / Structure Analyzer\n(allin1 + librosa/essentia key & Camelot + vocal activity + RMS energy)"]
        SCORE["Epistemic & AutoMashUpper Scorer\n(Camelot distance, rhythmic lock, spectral clash risk)"]
        PKT["Deterministic Song Analysis Packet\n(projects/<name>/analysis.json)"]
        ALIGN --> MIR
        MIR --> SCORE
        SCORE --> PKT
    end

    subgraph ARRANGE["3. AI Co-Producer & Multimodal DAW Critique Loop (src/arrange/)"]
        TASTE[("SQLite TasteStore & CalibrationStore\n(Brier-scored preference weights & model stats)")]
        PROMPT["Shared Prompt Builder\n(analysis.json + pinned moments + taste profile + schema v0.2.0)"]
        GEM["Gemini Arranger\n(Native Audio + Vision -> gemini_vN.json)"]
        GPT["ChatGPT / Codex Arranger (Astra 6.3 via codex exec)\n(Native Audio + Vision -> chatgpt_vN.json)"]
        VALID["Schema v0.2.0 Validator +\nSub-Bass Clash Guard Pass"]
        PKT --> PROMPT
        TASTE --> PROMPT
        TASTE --> SCORE
        PROMPT --> GEM
        PROMPT --> GPT
        GEM --> VALID
        GPT --> VALID
    end

    subgraph AUDIO_UI["4. Audio Render, Multimodal Self-Critique & Live Mixer (src/render/ + web/)"]
        RENDER["Deterministic Audio Renderer\n(Rubber Band tempo/pitch + tempo_automation + 3-band EQ/HPF + FX + LUFS norm)"]
        CRITIQUE["Multimodal DAW Critique Pack\n(Bar-range audition .wav/.mp3 + aligned stem waveform & spectrogram beatgrid PNGs)"]
        WEB["Interactive Timeline & Live Stem Mixer UI\n(DJ.Studio-style editor + Web Audio deck + Blind Mix A/B Audition)"]
        RATE["User Blind Rating & Pinned Moment Feedback\n(Resolves epistemic prediction -> updates CalibrationStore)"]
        VALID --> RENDER
        VALID --> WEB
        RENDER --> CRITIQUE
        CRITIQUE -->|"Listen & Look pass (surgical DAW edits)"| GEM
        CRITIQUE -->|"Listen & Look pass (surgical DAW edits)"| GPT
        RENDER --> WEB
        WEB --> RATE
        RATE --> TASTE
        RATE -->|"Round N+1 user notes"| PROMPT
    end

    subgraph VIDEO["5. Frame-Locked Synced Music Video Compiler (src/video/)"]
        SHOT["Source MV Shot-Boundary Scanner\n(Native cut table to block 1-frame flash glitches)"]
        VPLAN["Frame-Locked Beat/Vocal Video Planner\n(Integer frame quantization + lip-sync priority + dual-vocal split-screen + energy-wave cuts)"]
        NVENC["FFmpeg NVENC Filtergraph Compiler\n(h264_nvenc / hevc_nvenc on RTX 3090 Ti -> Final MP4)"]
        YT -. "Source MVs + offsets" .-> SHOT
        PKT --> VPLAN
        VALID --> VPLAN
        SHOT --> VPLAN
        RENDER --> NVENC
        VPLAN --> NVENC
    end
```

---

## 2. Prior-Art Integration, Multimodal DAW Critique Loop & Licensing Strategy

Two open-source repositories are especially influential to Music Fyujon's mashup DSP, taste calibration, and beat-synced video pipeline: **`Nubaeon/epistemic-dj`** and **`Merserk/BeatSync-Engine`**. Because they carry **very different licenses**, we enforce a strict architectural boundary.

### 2.1 Licensing Boundary Policy

| Reference Project | License | Integration Policy in Music Fyujon | Rationale |
| :--- | :--- | :--- | :--- |
| **`Nubaeon/epistemic-dj`** | **MIT** | **Direct Adaptation Permitted** (port/adapt Python modules, Camelot scoring, EQ-overlay DSP patterns, and SQLite calibration loops with attribution). | MIT is permissive and fully compatible with keeping Music Fyujon permissively licensed (MIT/Apache-2.0) or private. |
| **`Merserk/BeatSync-Engine`** | **GPL-3.0** | **Clean-Room Implementation (Primary)** OR **Optional External CLI Sidecar (Isolated Subprocess)**. **NEVER copy, vendor, or import GPL-3.0 source code into `src/`.** | GPL-3.0 is strong copyleft; incorporating its Python/Taichi source into Music Fyujon would force the entire codebase under GPL-3.0. |

**How the Optional BeatSync Sidecar Works (If Ever Needed):**
- Music Fyujon's primary video engine (`src/video/`) is a **100% clean-room Python + FFmpeg NVENC compiler** purpose-built for multi-song stem timelines (which BeatSync-Engine does not natively model anyway).
- For users who separately install `BeatSync-Engine` on their machine and want AMV/B-roll single-audio montage cutting, `src/video/backends/beatsync_sidecar.py` can optionally invoke the external `BeatSync-Engine` CLI over subprocess (`--video-backend beatsync-sidecar`), passing only our rendered stereo `.wav` and user-supplied footage paths. No GPL code is ever linked, imported, or distributed with Music Fyujon.

---

### 2.2 What We Adapt from `Nubaeon/epistemic-dj` (MIT)

`epistemic-dj` pairs Python audio analysis & Demucs mashup rendering with an epistemic **predict → measure → resolve** calibration engine backed by lightweight local SQLite stores (`TasteStore` and `CalibrationStore`). We adopt three core patterns:

1. **Camelot Wheel Harmonic Compatibility Scoring (`src/analyze/compatibility.py`)**
   - Compute exact Camelot wheel step distance (`0` = same key, `1` = relative major/minor or ±1 fifth, `2` = energy-boost modulation, `3–6` = pitch-shift required).
   - Recommend minimum-artifact semitone shifts (e.g., Adele's *Rolling in the Deep* in `C minor / 5A` shifted `+2` semitones to `D minor / 7A` to lock onto Bruno Mars's *Locked Out of Heaven*, using Rubber Band formant preservation on vocals).
   - Populate `compatibility_scores.harmonic`, `compatibility_scores.camelot_distance`, and `compatibility_scores.overall` directly in `arrangement.json` v0.2.0.

2. **Automatic Sub-Bass High-Pass Clash Prevention (`src/render/clash_guard.py`)**
   - Directly inspired by `epistemic-dj`'s EQ-aware overlay (`highpass_b_hz`), low-end phase mud is the #1 reason naive stem overlays sound amateurish.
   - Whenever clips from **2 or more source tracks** overlap on the timeline and both carry low-frequency energy (`bass`, `drums`, `instrumental`, or `full`), the deterministic renderer inspects each clip's `eq.highpass_hz` and `eq.low_db`:
     - Keep the primary groove/bass anchor track full-range (`highpass_hz: null` or `30 Hz`).
     - Automatically apply a clean 24 dB/oct high-pass filter (`120–180 Hz`, configurable per genre) to the secondary overlaid track(s) unless the arranger explicitly disabled or overrode it in `clips[].eq`.
     - Record `compatibility_scores.sub_bass_clash_guard_applied = true` and score residual overlap in `compatibility_scores.spectral_balance`.

3. **Epistemic Taste & Quality Calibration Loop (`benchmarks/calibration.db`)**
   - Adapt `epistemic-dj`'s local SQLite `TasteStore` + `CalibrationStore` (no external DB server required) into Music Fyujon's **Gemini vs. ChatGPT** showdown:
     - **Predict:** Before you listen, Music Fyujon scores each candidate arrangement (`compatibility_scores.predicted_user_rating` in `[0.0, 1.0]`) using current feature weights (harmonic tightness, tempo stretch ratio penalty, vocal overlap density, transition smoothness, dynamic contrast).
     - **Measure:** In `web/`, you audition **Mix A vs. Mix B blind** (model identities hidden), rate overall preference (`0–10`) plus quick axes (Groove Lock, Vocal Clarity, Transitions, Creative Surprise), and flag favorite or broken bar ranges.
     - **Resolve:** Once revealed, `CalibrationStore` logs the outcome, computes the **Brier score** `((predicted - actual)^2)` to measure how well our heuristics predict *your* taste, and updates two things:
       1. **Analyzer Weights:** Re-weights `compatibility_scores.overall` so future pre-screening surfaces mashup keys/BPM strategies you actually enjoy.
       2. **Prompt Taste Context:** Generates a compact 4–6 bullet **"Listener Taste Profile"** (e.g., *"Prefers clean call-and-response vocal alternation over simultaneous dual-vocals; tolerates up to ±12% tempo stretch on drums if vocals stay within ±2 semitones; loves 4-beat echo-out transitions before drops"*) injected identically into both Gemini and ChatGPT prompts on future projects.

---

### 2.3 What We Build Clean-Room Inspired by `Merserk/BeatSync-Engine` (GPL-3.0) + Mashup Upgrades

`BeatSync-Engine` excels at single-track beat-synced video cutting via frame-locked timelines, shot-boundary checking, energy-wave cut pacing, and hardware-accelerated FFmpeg encoding. In `src/video/`, we implement those architectural principles **clean-room in Python + FFmpeg** and extend them specifically for **multi-song stem mashups**:

1. **Frame-Locked Timeline Quantization (Zero Drift, Zero Flash Frames)**
   - Convert every arrangement cut boundary $t_k$ (accounting for piecewise-linear `master.tempo_automation` tempo ramps via exact bar-to-seconds integration) into an **integer output frame index**:
     $$f_k = \text{round}(t_k \cdot \text{fps})$$
   - Express every video segment strictly as half-open integer frame intervals $[f_k, f_{k+1})$ with exact duration $\Delta f_k = f_{k+1} - f_k$ frames. Because FFmpeg trims and concatenates exact frame counts rather than floating-point durations, A/V sync cannot drift over a 5-minute mashup or 45-minute DJ set.

2. **Native Shot-Boundary Awareness**
   - Pre-scan each source music video once during ingest using FFmpeg `scdet` / `PySceneDetect` and cache its shot-cut frame list (`projects/<name>/video_shots/<track_id>.json`).
   - When placing a cut, if a source clip starts or ends within a configurable guard window (default `±5 frames` at 30 fps) of a native camera cut in the original music video, clamp/shift the non-lip-synced B-roll window cleanly to the native boundary — eliminating jarring 1-to-3-frame "flash frames."

3. **Energy-Wave Cut Density (`video_plan.cut_density_mode = "energy_wave"`)**
   - Combine `sections[].energy` with per-bar onset density from `analysis.json`:
     - **Low energy (`0.0–0.4` — Intro, Verse, Breakdown):** Hold shots for `2–4 bars` to let performances breathe.
     - **Medium energy (`0.4–0.75` — Pre-Chorus, Build, Groove):** Cut on `1–2 bar` downbeats or vocal phrase handoffs.
     - **Peak energy (`0.75–1.0` — Chorus, Drop, Climax):** Rapid beat-locked cuts (`1–2 beats`) synchronized to kick/snare/impact anchors.

4. **Hardware-Accelerated NVENC FFmpeg Pipeline (RTX 3090 Ti)**
   - Generate deterministic FFmpeg filtergraphs targeting `h264_nvenc` / `hevc_nvenc` (`-preset p5 -rc vbr -cq 19`) with CUDA hardware decoding where supported, falling back automatically to `libx264` when `video_plan.encoder == "auto"` runs on non-NVIDIA hosts.

5. **Music Fyujon Mashup-Native Upgrades (Beyond BeatSync-Engine)**
   - **Vocal-Stem Lip-Sync Priority (`video_plan.lip_sync_vocal_priority: true`):**
     - BeatSync-Engine treats footage as decoupled B-roll. In a music mashup, when Adele or Billy Idol is singing, viewers expect **lip-synced footage of that exact line**.
     - Whenever a `vocals` clip is active with high `visual_priority` (8–10), the planner locks the video segment to `source_start_sec + track.video_audio_offset_sec` and computes the exact FFmpeg `setpts` speed-ramp factor matching the audio stretch ratio (including dynamic `tempo_automation` ramps!).
   - **Dual-Vocal Split-Screen Layouts (`video_plan.split_screen_on_dual_vocals: true`):**
     - When two vocal clips from different songs overlap simultaneously (e.g., Teen Titans hook colliding with Billy Idol's *"More, more, more!"*), the video planner automatically builds a clean side-by-side (`hstack`) or stacked (`vstack` for 9:16 vertical export) split-screen with both singers lip-synced in parallel — unless overridden per-clip via `visual_mode` (`fullscreen`, `split_screen`, `pip`, `none`).

---

### 2.4 Multimodal "Listen & Look" DAW Critique Loop (`@cocktailpeanut` Codex/Astra 6.3 Pattern)

One-shot text-to-JSON mashup prompts reliably hit a quality ceiling: numeric beat timestamps and key labels alone cannot reveal subtle vocal pocket drift, formant artifacts, mid-range vocal masking, or jarring transition seams. Inspired by **`@cocktailpeanut`'s Codex / Astra 6.3 DAW mashup workflow**, Music Fyujon treats the AI as an active DAW operator equipped with **ears and eyes**:

1. **Bar-Range Audition Slice Exporter (`src/render/critique_pack.py`)**
   - After rendering a model's initial `v1` arrangement, automatically bounce targeted **short audition clips** (`.wav`/`.mp3`, typically 8–16 bars each) focused on high-risk musical seams: every cross-song transition, dual-vocal hook overlay, tempo ramp, and drop impact (plus a 30-second highlight montage).
2. **Aligned Stem Waveform & Spectrogram Beatgrid Renderer**
   - Alongside each audio slice, render a high-contrast diagnostic **PNG** showing:
     - Stacked per-stem waveforms aligned vertically to exact bar/beat gridlines (`bar 16 | 17 | 18...`).
     - A combined mel-spectrogram highlighting **sub-bass energy (<150 Hz)** and **vocal presence bands (300 Hz–4 kHz)** so low-end mud, clipping, and vocal collisions jump out visually.
     - Annotated clip boundaries (`clip_id`, `gain_db`, `eq.highpass_hz`, `fade_in/out_beats`).
3. **Closed-Loop Multimodal Self-Critique (Both Gemini & Codex Astra 6.3)**
   - Feed the **exact same Multimodal Critique Pack** (audition `.wav`/`.mp3` clips + beatgrid waveform/spectrogram PNGs) back to **Gemini** (native audio + vision) and **ChatGPT/Codex via `codex exec` (Astra 6.3, native audio + vision)** with an identical DAW-engineer self-critique prompt.
   - Each model *listens* to its own mix, *inspects* the stem alignment and spectral balance, diagnoses concrete issues (e.g., *"Adele's vocal enters 0.5 beats early at bar 32 and clashes with Bruno's snare transients; shift `clip_04` to bar 32.5, duck `drums` -2.5 dB, and add 4-beat `echo_out_beats` on `clip_02`"*), and emits a surgical `v1.1` JSON patch.
   - Capped at a symmetric budget (default `1–2` self-critique passes per round) so our blind A/B benchmark stays strictly fair and can even score **Pass 0 (one-shot) vs. Pass 1–2 (Listen & Look polished)** improvement per model!

---

## 3. Short-Term MVP (Phase 1–2) vs. Long-Term Vision (Phase 3–4)

Music Fyujon is architected so **Phase 1–2 delivers an immediately usable, rock-solid mashup + Multimodal Listen & Look DAW Critique Loop + blind AI benchmark + synced video studio**, while **Phase 3–4 expands seamlessly on the exact same `arrangement.schema.json` v0.2.0 contract** into a full DJ-set workstation and live performance tool.

### 3.1 Side-by-Side Comparison Matrix

| Dimension | Short-Term MVP (Phase 1–2) | Long-Term Vision (Phase 3–4) |
| :--- | :--- | :--- |
| **1. Mashup Mode vs. Multi-Track DJ Set Mode** | **2-track `mashup` (and simple `hybrid`) mode:** Single target `master.bpm` (or 1–2 `step` BPM changes), global per-track semitone alignment, bar-aligned stem layering, and clean sub-bass HPF clash guard. Validated on our two anchor pairs (*Teen Titans × Rebel Yell* and *Locked Out of Heaven × Rolling in the Deep*). | **Multi-track `dj_set` & `hybrid` mode (3–20+ songs):** First-class piecewise-linear `master.tempo_automation` ramps (e.g., smoothly climbing 105 → 144 BPM across an 8-bar breakdown), automated Camelot key-journey setlist ordering, phrase-locked transition templates (EQ swaps, `echo_out_beats`, `loop_roll_division` builds, sidechain ducking), and embedded mini-mashups inside full DJ sets. |
| **2. Interactive Timeline & On-the-Fly Live Remixing** | **Audition & Feedback Web Deck (`web/`) + Multimodal DAW Critique Loop:** Browser multi-track stem player (Web Audio API) for solo/mute, section jumps, and blind **Mix A / Mix B** toggling — backed by automated bar-range `.wav`/`.mp3` + aligned stem waveform/spectrogram beatgrid PNG generation so Gemini and Codex (Astra 6.3) self-critique and apply surgical DAW edits before (and after) you pin problem bars. | **Full DJ.Studio-Style Editable Timeline & Live Deck:** Drag/trim/split/loop clips directly on a zoomable beatgrid canvas, tweak per-clip 3-band EQ / HPF / reverb / echo-out curves live, trigger real-time cue pads & stutter loop rolls via Web Audio `AudioWorklet`, and **"Multimodal AI Punch-In"** (select bars 33–48 to automatically bounce audio + before/after spectrogram diffs for Gemini or Codex to surgically re-engineer and re-verify). |
| **3. Blind Gemini vs. ChatGPT A/B Harness + Calibration** | **Fair Blind A/B Runner (One-Shot + Multimodal Critique):** Single CLI command generates `analysis.json`, invokes **Gemini** and **ChatGPT/Codex (`codex exec`, Astra 6.3)** with identical prompts, schema v0.2.0, and identical Multimodal Critique Packs (audio clips + spectrogram PNGs), renders both through the identical DSP chain, shuffles them as Mix A / Mix B in `web/`, and logs blinded ratings + win rates into `benchmarks/`. | **Epistemic Calibration & Multi-Round Suite:** SQLite `TasteStore` + `CalibrationStore` tracking Brier-scored predictions across genres and tempo gaps; automatic taste-profile injection into Round 1 & Round 2 prompts; standardized 10-pair benchmark suite measuring **Pass-0 one-shot**, **Pass-1/2 Listen & Look self-correction gain**, and **Round-2 human edit obedience**. |
| **4. Synced Music Video Assembly** | **Clean-Room Frame-Locked NVENC Compiler (`src/video/`):** Integer frame quantization (`frame_locked: true`), native shot-boundary flash-frame guard, vocal-stem lip-sync speed ramping, automatic dual-vocal `hstack` split-screen, and fast 1080p `h264_nvenc` export on the RTX 3090 Ti. | **Energy-Wave Director & Multi-Format Export:** Full energy-wave B-roll/action-peak library, optional local VLM scene-emotion tagging on RTX 3090 Ti (avoiding burned-in lyric text / matching visual mood to section energy), beat-synced visual transitions (whip-pan/flash/zoom on drops), smart 9:16 vertical auto-reframing for Shorts/Reels, and optional external `BeatSync-Engine` CLI sidecar backend. |

---

### 3.2 Concrete Phase Breakdown

- **Phase 1 — Core Mashup Pipeline, Multimodal Critique Loop & Blind Showdown (MVP Audio):**
  - `src/ingest/` (`yt-dlp` audio+video download + external stem/acapella hunter) & `src/stems/` (Demucs `htdemucs_ft` + BS-RoFormer on RTX 3090 Ti + cross-correlation stem alignment).
  - `src/analyze/` (`allin1` beats/downbeats/sections + key/Camelot + vocal activity + `epistemic-dj`-inspired compatibility scoring).
  - `src/arrange/` (prompt packet builder + Gemini runner + ChatGPT/Codex `codex exec` Astra 6.3 runner + schema v0.2.0 validator).
  - `src/render/` (Rubber Band time-stretch/formant-preserved pitch-shift + automatic sub-bass HPF clash guard + stem mixdown + LUFS normalization + **`critique_pack.py` bar-range `.wav`/`.mp3` slicer & aligned stem waveform/spectrogram beatgrid PNG plotter** for 1–2 automated Multimodal "Listen & Look" DAW self-critique passes).
  - `web/` v1 (synchronized Mix A / Mix B blind audition player + stem solo/mute + rating capture).
- **Phase 2 — Frame-Locked Synced Music Video & User-Guided Multimodal Refinement:**
  - `src/video/` clean-room FFmpeg NVENC compiler (shot-boundary scanner, integer frame-locked planner, vocal lip-sync `setpts`, dual-vocal split-screen, `energy_wave` pacing).
  - Round-2 user-guided Listen & Look loop (pin moments or problem bar ranges in `web/` → auto-export targeted `.wav`/`.mp3` + spectrogram PNGs + user notes → Gemini & Codex apply surgical DAW edits).
  - `benchmarks/calibration.db` initial SQLite `TasteStore` & `CalibrationStore` logging blind scores, Pass-0 vs. Pass-1 critique gains, and Brier errors.
- **Phase 3 — Multi-Track DJ Set Engine & Editable Timeline UI:**
  - Piecewise-linear `master.tempo_automation` renderer (smooth tempo ramps via Rubber Band variable-ratio time maps).
  - Per-clip `fx` DSP chain (`echo_out_beats`, `reverb_send`, `loop_roll_division`, `sidechain_duck_db`).
  - DJ.Studio-style interactive timeline editing in `web/` with bidirectional sync to `arrangement.json` and bar-range AI punch-in regeneration.
- **Phase 4 — Live Performance Deck, Epistemic Auto-Tuning & Director-Grade Video:**
  - Real-time AudioWorklet live stem remixing & loop-roll performance controls.
  - Closed-loop epistemic taste weighting feeding both song-pair retrieval/setlist ordering and AI arranger prompts.
  - Optional local VLM scene-semantic matching, 9:16 auto-reframe, beat-synced visual FX, and optional external `BeatSync-Engine` CLI sidecar mode.

---

## 4. Schema Contract v0.2.0 (`schemas/arrangement.schema.json`)

`schemas/arrangement.schema.json` v0.2.0 preserves full backward readability with `0.1.0` arrangements while adding first-class support for DJ sets, epistemic scoring, clash-free EQ/FX, and frame-locked video assembly:

| Field Path | Purpose |
| :--- | :--- |
| `mode` | `"mashup" \| "dj_set" \| "hybrid"` — tells both the AI arranger and renderer whether to prioritize dense stem layering, seamless sequential transitions, or both. |
| `master.tempo_automation[]` | Bar-indexed `{ bar, bpm, curve: "step" \| "linear" }` keyframes so tempo ramps (e.g., 105 → 144 BPM across bars 32–40 in *Rolling in the Deep × Locked Out of Heaven*) are declarative and frame-lockable. |
| `clips[].eq` | `{ low_db, mid_db, high_db, highpass_hz, lowpass_hz }` — enables surgical vocal carving and automatic sub-bass high-pass clash prevention (supersedes legacy `filter`). |
| `clips[].fx` | `{ echo_out_beats, reverb_send, loop_roll_division, sidechain_duck_db }` — standardized DJ transition and groove effects shared between offline renderer and live UI. |
| `video_plan` | `{ fps, resolution, cut_density_mode, split_screen_on_dual_vocals, frame_locked, lip_sync_vocal_priority, encoder }` — drives the clean-room NVENC video compiler. |
| `compatibility_scores` | `{ harmonic, rhythmic, spectral_balance, overall, camelot_distance, predicted_user_rating, sub_bass_clash_guard_applied }` — connects MIR analysis to the SQLite `CalibrationStore`. |

### Example v0.2.0 Fragment (Hybrid Tempo-Ramp Transition + Sub-Bass Clash Guard)

```json
{
  "schema_version": "0.2.0",
  "project_name": "adele_x_bruno_hybrid",
  "mode": "hybrid",
  "master": {
    "bpm": 105,
    "key": "D minor",
    "camelot": "7A",
    "time_signature": "4/4",
    "total_bars": 80,
    "tempo_automation": [
      { "bar": 0, "bpm": 105, "curve": "step" },
      { "bar": 32, "bpm": 105, "curve": "step" },
      { "bar": 40, "bpm": 144, "curve": "linear" }
    ]
  },
  "compatibility_scores": {
    "harmonic": 0.92,
    "rhythmic": 0.78,
    "spectral_balance": 0.88,
    "overall": 0.86,
    "camelot_distance": 0,
    "predicted_user_rating": 0.84,
    "sub_bass_clash_guard_applied": true
  },
  "video_plan": {
    "fps": 30,
    "resolution": "1920x1080",
    "cut_density_mode": "energy_wave",
    "split_screen_on_dual_vocals": true,
    "frame_locked": true,
    "lip_sync_vocal_priority": true,
    "encoder": "auto"
  }
}
```
