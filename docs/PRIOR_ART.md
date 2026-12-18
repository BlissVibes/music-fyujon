# Open-Source Rave.dj & AI Mashup/DJ Prior Art

Landscape review of open-source projects tackling automated mashups, stem separation, structural analysis, AI DJ transitions, and beat-synced music video assembly — and what Music Fyujon takes from them vs. where it goes further.

---

## Closest Open-Source "Rave.dj" Equivalents

| Project | Stack / Models | What It Does | Gap vs. Music Fyujon |
| :--- | :--- | :--- | :--- |
| **`ax-le/automashup`** (*AutoMashup* paper) | Demucs + `allin1` + `pyrubberband` + COCOLA/CLAP/MERT + Streamlit | Closest open-source Rave.dj research pipeline: splits stems, detects downbeats/sections/key, scores harmonic/rhythmic compatibility, and blends songs. | Black-box one-shot mashup; no interactive timeline editor, no multi-track DJ set mode, no LLM creative iteration or video sync. |
| **`darinchau/AutoMasher`** | MIR + deep learning retrieval | Finds compatible songs from YouTube and blends them automatically. | Focused on song retrieval + simple blending rather than granular moment/loop arranging. |
| **`VertexSelection/automix-engine`** | Demucs + beatgrid engine | Stem-aware DJ transitions and beat alignment. | Focused on automated transitions rather than creative multi-song mashup timelines. |
| **`kckDeepak/AI-DJ-Mixing-System`** | Python + `librosa` + LLMs | Natural-language-prompted DJ mixes analyzing BPM/key/energy and outputting mixed MP3 + JSON setlist. | Set-level crossfades/EQ sweeps rather than stem-level mashup overlays & loop sculpting. |
| **`Nubaeon/epistemic-dj`** | Demucs + Camelot wheel + EQ-aware overlays | Stem-separated mashup rendering with sub-bass high-passing to avoid low-end mud. | No interactive DAW-style timeline or multi-model LLM A/B benchmark. |
| **`amamenko/auto-mashup-mix`** | Node.js + FFmpeg + YouTube/Spotify/Genius | End-to-end automated mashup + video publishing pipeline. | Scripted automation, not interactive creative co-editing. |
| **`Merserk/BeatSync-Engine`** | Frame-locked beat-synced video timeline | Cuts video footage to audio rhythm, drops, and energy curves. | Great inspiration for Phase 2 music video cutting, though not tied to multi-song stem timelines. |

---

## Best-in-Class Open-Source Building Blocks for Music Fyujon

No single open-source project combines **Rave.dj-style auto-mashup + DJ-set transitions + editable timeline with loops/moments + LLM co-producer (Gemini vs. ChatGPT) + synced music video** — which is exactly the gap Music Fyujon fills.

Instead of reinventing low-level MIR/DSP wheels, we stand on the strongest proven building blocks:

1. **Stem Separation:** `python-audio-separator` (BS-RoFormer / Mel-Band RoFormer for studio-grade vocals) + Meta's **Demucs (`htdemucs_ft` / `htdemucs_6s`)** for 4-stem and 6-stem (`vocals, drums, bass, guitar, piano, other`) separation on RTX 3090 Ti — combined with `yt-dlp` hunting for clean official stems/acapellas.
2. **Beatgrid, Downbeats & Song Structure:** **`mir-aidj/all-in-one` (`allin1`)** — jointly predicts BPM, exact beat/downbeat timestamps, and functional sections (`intro`, `verse`, `chorus`, `bridge`, `breakdown`, `outro`) using demixed audio! *(Fallback/cross-check with `librosa` + `essentia` / key estimation.)*
3. **Time-Stretching & Pitch-Shifting:** **Rubber Band (`pyrubberband` / `rubberband-cli`)** — vastly cleaner than basic phase vocoders (`librosa.effects.time_stretch`) for vocals and transients, supporting formant preservation so pitch-shifted singers don't sound like chipmunks.
4. **Interactive Timeline & Live Mixing (`web/`):** Browser-based **DAW / DJ.Studio-style timeline** (Web Audio API + Tone.js or custom AudioWorklet/WebAudio scheduler) where:
   - The AI populates an initial editable mashup or DJ-set timeline (`arrangement.json`).
   - You drag clips, stretch loops, pin signature moments, solo/mute stems, audition EQ/filter transitions live, and ask Gemini or ChatGPT to refine specific bar ranges.
5. **Synced Music Video (`src/video/`):** FFmpeg filtergraph compiler that maps every timeline clip back to its source music video timestamp & stretch ratio, cutting on downbeats with lip-synced speed ramping and split-screen overlays when vocals from two tracks collide.

---

## Initial Benchmark Track Pairs

### Pair 1: Hi Hi Puffy AmiYumi — *Teen Titans Theme* × Billy Idol — *Rebel Yell*
- **Why it's killer:** Both sit right around the **~162–166 BPM** high-octane punk/pop-rock pocket (almost zero tempo distortion needed!). High-energy live drums, driving basslines, and iconic call-and-response hooks ("When there's trouble you know who to call" ↔ "In the midnight hour she cried more, more, more!").
- **Note:** Verify whether we're using the original *Teen Titans* TV theme by Puffy AmiYumi (~164 BPM) or the *Teen Titans Go!* remix version (or even grabbing both!).

### Pair 2: Bruno Mars — *Locked Out of Heaven* × Adele — *Rolling in the Deep*
- **Why it's a great stress test for AI arrangers:** Classic pop/soul vocal powerhouse pairing, **but** with a bigger tempo gap (*Locked Out of Heaven* ~144 BPM reggae-rock/police-groove vs. *Rolling in the Deep* ~105 BPM stomping soul-pop).
- **What it tests:** Forces Gemini vs. ChatGPT to make smart musical decisions — e.g., meeting in the middle (~120–125 BPM), using half-time/double-time grooves, tempo-ramping transitions (DJ-set style!), or isolating Adele's acapella/claps over Bruno's upbeat groove + formant-preserved pitch shifting so the keys lock cleanly (D minor / F major vs. C minor — only **2 semitones** apart!).
