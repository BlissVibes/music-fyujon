# Premiere-Lite Web NLE Audio Patterns for Music Fyujon

Research synthesis from open-source / web NLEs (**OpenCut**, **OpenTimelineIO**, **Twick**, **Remotion Studio**, **Motionity**, **Shotcut**, **Kdenlive**, **Waveform Playlist**, **LosslessCut**, **AudioMass**) and desktop NLE conventions (**Premiere Pro**, **DaVinci Resolve**, **Reaper**, **FCPX**), mapped to Music Fyujon's Web Studio (`web/app.js` + `arrangement.schema.json`).

---

## 1. Per-Track / Per-Source Clip Bins & Parking Unused Takes

- **Prior Art:**
  - **LosslessCut:** Keeps a toggleable *Segments* sidebar list (keep/discard/invert) so cut chunks stay intact and recallable.
  - **Premiere / FCPX / Reaper:** *Pancake timelines* (top selects lane, bottom edit lane), *Auditions* (cycle alternate takes in-place inside one clip slot), and *track lanes / parking past timeline end* or on a muted scratch track.
  - **OTIO (`OpenTimelineIO`):** Separates `Clip.available_range()` (full source) from `source_range` (active trim window) and stores unplaced selects in `SerializableCollection` / metadata.
- **Music Fyujon UX Recommendations:**
  - **Source Stem Bin (Left/Bottom Drawer):** Auto-populate per `track_id` + `stem` from `analysis.json` sections and `pinned_moments`, showing duration/bars and a 1-click preview play button; drag-and-drop onto any matching lane.
  - **Clip Stash ("Park" Action, `Alt+Backspace` or `S` context action):** Instead of hard-deleting a clip from `clips[]`, move it to a collapsible **Parked / Stashed** tray per `(track_id, stem)` (or `arrangement.stashed_clips[]` in schema) with thumbnail waveform + bar origin badge so users can A/B swap or drag it back non-destructively.
  - **In-Place Take Cycling (Lite Auditions):** When two clips share a `clip_group` or overlap in the stash, show a compact `‹ 1/3 ›` pill on the clip header to cycle alternate vocal/drum takes at the exact same `timeline_start_bar` without re-dragging.

---

## 2. Disabling/Muting Individual Clips vs. Whole Tracks

- **Prior Art:**
  - **Premiere (`Shift+E`) & DaVinci Resolve (`D`) / Kdenlive (`Enabled`):** Separate **track Mute (`M`)** (silences the lane bus, overrides nothing inside clips) from **clip Enable/Disable** (bypasses a single clip non-destructively; dimmed/hatched visual state, excluded from audio playback & video cut compilation).
  - **OpenCut / Waveform Playlist:** Track headers own `M`/`S` + bus gain; clips carry an independent `muted`/`disabled` flag evaluated during scheduler/render pass.
- **Music Fyujon UX Recommendations:**
  - Add optional `disabled: boolean` (default `false`) on `clips[]` in `arrangement.schema.json`—distinct from lane `M`/`S` in `mixerLanesList`.
  - **Shortcuts & Controls:** `Shift+E` (or `D`) toggles `disabled` on selected clip(s) (plus a tiny eye/speaker toggle on clip hover).
  - **Visual & DSP Behavior:** Render disabled clips at ~35% opacity with diagonal hatch + strikethrough title; skip them in Web Audio scheduling, `renderMixRibbon()`, and `src/video/` lip-sync priority without losing `gain_curve`, `eq`, or `pinned_moments` links.

---

## 3. Lite Volume Keyframe Rubberbands & Trim Tools

- **Prior Art:**
  - **Premiere / Resolve / Kdenlive:** Inline horizontal **rubberband** line (`0 dB` baseline) directly over the waveform. Rather than forcing a separate Pen tool (`P`) mode, lite web editors use **Selection-first gestures**: `Alt+Click` or `Double-Click` on the line adds a node; dragging a node moves `(time, dB)`; dragging the **segment between two nodes** shifts that whole span uniformly; dragging near `0 dB` magnetically snaps (`±0.8 dB` threshold) with a live dB tooltip.
  - **Shotcut / Kdenlive / Remotion Studio:** Top-left & top-right **corner circular fade handles** drag horizontally to adjust cosine/S-curve fade-in and fade-out durations without adding keyframes; Remotion toggles volume curve focus with `V`.
  - **Slip & Rate-Stretch:** In Premiere/Kdenlive, **Slip** (`Alt+Drag` clip interior) shifts `source_start_sec`/`source_end_sec` inside the source file while keeping `timeline_start_bar` and `timeline_duration_bars` locked; **Ripple Delete** (`Shift+Del`) closes gaps on the lane; **Rate-Stretch** stretches source duration to fit timeline bounds.
- **Music Fyujon UX Recommendations:**
  - **Upgrade `drawClipEnvelopeOverlay()` to Interactive Rubberband:** Keep `V` (or an `Env` pill) to show/edit `clip.gain_curve` (`[{bar_offset, gain_db}]`):
    - Click/drag line segment = adjust flat `clip.gain_db` (when no curve) or shift adjacent segment.
    - `Double-Click` or `Alt+Click` on line = insert `gain_curve` node; `Delete`/`Right-Click` on node = remove; snap to `0 dB` (show dashed unity line) and snap `bar_offset` to active `snapSelect` grid (`1 Bar`, `1/2 Bar`, `1 Beat`).
  - **Draggable Corner Fade Handles:** Expose two 8 px circular handles at top-left/top-right of each clip bound directly to `fade_in_beats` and `fade_out_beats` (displaying beat readout on drag).
  - **Modifier-First Trim Tools (Zero Toolbar Bloat):**
    - `Edge drag` = trim `timeline_duration_bars` (and `source_end_sec` when `loop: false`).
    - `Alt + Drag interior` = **Slip** `source_start_sec` / `source_end_sec` (great for sliding a vocal pocket 1 beat without moving clip placement!).
    - `Shift + Edge drag` = **Rate-Stretch** (`stretch_mode: "fit_to_clip"`).

---

## 4. Audio Timeline Performance Patterns (Web Audio + Canvas)

- **Prior Art:**
  - **Waveform Playlist / AudioMass / OpenCut:** Keep `AudioBuffer` **immutable**; clips are lightweight metadata views (`offset`, `sourceStart`, `duration`, `gain`, `disabled`). Precompute **multi-resolution min/max peak mipmaps** (`Float32Array`, e.g., 64 / 256 / 1024 samples-per-bin) off the main thread (Web Worker) once on decode.
  - **Canvas Rendering:** Render only the **visible scroll viewport** (`scrollLeft .. scrollLeft + clientWidth`) scaled by `window.devicePixelRatio`; use `requestAnimationFrame` coalescing on zoom/scroll and separate the static waveform canvas from the interactive playhead/rubberband overlay so scrubbing never repaints waveforms.
  - **Web Audio Scheduling:** `AudioBufferSourceNode` is one-shot; schedule short lookahead windows (`~150–300 ms` scheduler tick) or only clips overlapping `[playhead, end]` and drive fades/rubberbands via `GainNode.gain` (`setValueAtTime` + `linearRampToValueAtTime` / `setValueCurveAtTime`) instead of JS `requestAnimationFrame` gain polling.
- **Music Fyujon UX Recommendations:**
  - **Replace Fixed 256-Bin Peaks:** Compute a 3-tier min/max `Float32Array` mipmap (`~256`, `~1024`, `~4096` bins) per stem in a small Web Worker on load so zoomed-in vocal edits stay crisp without slowing zoomed-out overview renders.
  - **Decouple Layers & Avoid Full DOM Rebuilds:** During drag/slip/rubberband edits, update only the active clip's canvas + envelope overlay (or use a single shared timeline `<canvas>` layer under lightweight clip hit-targets) rather than calling full `renderMixerAndTimeline()` on every pointer move.
  - **Deterministic `GainNode` Scheduling:** Compile `clip.gain_curve` + `fade_in_beats`/`fade_out_beats` directly to `AudioParam` ramps (`setValueCurveAtTime` for cosine fades, `linearRampToValueAtTime` for `gain_curve` segments) and skip `disabled` clips at schedule time.
