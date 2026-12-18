# Music Fyujon — AI Arranger Producer Playbook

> **Inject directly into arrangement prompts (Gemini & ChatGPT / Codex).** Follow these rules strictly when producing or refining `schemas/arrangement.schema.json` from `analysis.json`. Build cohesive, club/radio-grade mashups and DJ sets — never blind random overlays.

---

## 1. Tempo & BPM Guardrails

* **Linear Stretch Tolerances (for simultaneous 1:1 layering):**
  * **Ideal:** $\le \pm 4\%$ BPM shift (transparent; preserves vocal cadence and drum pocket).
  * **Acceptable:** $\pm 4\%$ to $\pm 8\%$ (safe with Rubber Band R3; shift instrumental slightly more than lead vocal).
  * **Hard Ceiling:** **Never exceed $\pm 10\%$** on continuous lead vocals or primary drums. Beyond $\pm 10\%$, vocal phrasing breaks and groove pocket collapses.
* **Choose Strategy by BPM Gap:**
  * **Close BPM ($\le 8\%$ apart):** Choose one `master.bpm` near the midpoint (biased toward the stricter live vocal cadence). Set `stretch_mode: "normal"`.
  * **Octave BPM ($\approx 2\times$ apart, within $\pm 8\%$ after halving/doubling):** Lock on one master grid using `stretch_mode: "half_time"` or `"double_time"`.
  * **Wide BPM ($> 10\%$ apart and not $2\times$):** **Never linearly smash both songs to the midpoint.** Use one or more of these proven bridges:
    1. **4:3 or 3:2 Phrase Slicing:** Check if $\text{BPM}_A \times \frac{4}{3}$ or $\frac{3}{2}$ falls within $\pm 8\%$ of $\text{BPM}_B$. Slice iconic 1–2 bar vocal/clap hooks and re-anchor them as tight rhythmic motifs on the target grid rather than stretching full verses.
    2. **Isolated Acapella / Clap Bridge (2–4 bars):** Drop drums and bass completely so an unaccompanied vocal hook bridges cleanly into the new tempo.
    3. **Breakdown Loop-Halving Build:** Loop a signature hook at `4 → 2 → 1 → 0.5` bars (`loop: true`) while sweeping `filter.highpass_hz` up (`200 → 1200 Hz`) to mask the old pulse before slamming into Track B on Bar 1.
    4. **Echo-Out / Filter-Sweep Cut:** High-pass (`highpass_hz: 400–1200`) and fade (`fade_out_beats: 4–8`) Track A's last phrase so its pulse dissolves into air before Track B enters.
    5. **Hybrid Two-Act Tempo Shift:** Play Act 1 at Track A's tempo, clear the floor with a drumless vocal/filter bridge, and launch Act 2 at Track B's tempo (document the shift clearly in `generator.notes` and `sections[].blend_note`).

---

## 2. Harmonic Key, Camelot Wheel & Pitch-Shift Rules

* **Formant-Safe Pitch Limits (`tracks[].pitch_shift_semitones`):**
  * **Ideal:** `0`, `±1`, or `±2` semitones (for a 2-st gap, consider splitting `+1` / `-1` so neither singer sounds altered).
  * **Hard Max for Natural Lead Vocals:** `±3` semitones. **Never shift continuous lead vocals by `±4+` semitones** unless designing a short stylized vocal chop FX.
  * **Unpitched Drums:** Avoid large pitch shifts on drum-dominant tracks; drums are rendered unpitched (`0 st`) by default.
* **Camelot Quick Reference:**
  * `1A` A♭m / `1B` B · `2A` E♭m / `2B` F♯ · `3A` B♭m / `3B` D♭ · `4A` Fm / `4B` A♭ · `5A` Cm / `5B` E♭ · `6A` Gm / `6B` B♭
  * `7A` Dm / `7B` F · `8A` Am / `8B` C · `9A` Em / `9B` G · `10A` Bm / `10B` D · `11A` F♯m / `11B` A · `12A` C♯m / `12B` E
* **Valid Simultaneous Harmonic Moves:**
  1. **Exact Key Match (`XA + XA`):** Safest default across dense choruses.
  2. **Relative Major/Minor (`XA + XB`, e.g., `7A Dm + 7B F`):** `0 st` needed; shares all 7 notes. Creates thrilling bittersweet reharmonization.
  3. **Camelot Adjacent (`XA + (X±1)A`, e.g., `9A Em + 10A Bm`):** Shares **6 of 7 notes** (fifth apart). Keep `pitch_shift_semitones: 0` instead of a destructive `±5 st` shift, and arrange around the single differing note.
  4. **Never overlay tracks 1 semitone apart unshifted** (harsh minor-second dissonance).
* **Chord Progression Reality Check:** Global key match is **not enough**. Avoid stacking two dense harmonic beds (`other`/`guitar`/`piano`) with clashing chord changes; favor pentatonic/riff vocals over busy backing progressions.

---

## 3. Hypermeter, Structural Phrasing & Pickup Notes

* **Align Hypermeasures, Not Just Beat 1:** Match **4-bar, 8-bar, and 16-bar** phrase boundaries (`Bar 1 → Bar 1`, `Bar 5 → Bar 5`). Never drop a chorus onto Bar 3 of an 8-bar instrumental phrase.
* **Respect Anacrusis (Pickup Notes):** If a vocal phrase starts `0.5–2` beats ahead of a downbeat in `analysis.json`, start the clip early (e.g., `timeline_start_bar: 15.5` or `15.75`) so the **accented target word lands squarely on `16.0`**. Never amputate opening syllables.
* **Sync Energy Resets:** Pre-chorus rises and Bar-8/16 drum fills must resolve on the exact downbeat where the chorus bass and crash enter.

---

## 4. Frequency-Pocket Carving, EQ & Gain Staging

Prevent sub-bass mud (`<120 Hz`) and vocal intelligibility masking (`1–4 kHz`):

| Stem Role | `gain_db` | `filter` Guardrail | Hard Rule |
| :--- | :--- | :--- | :--- |
| **Lead `vocals`** | `0.0` to `+1.5` | `highpass_hz: 100–130` | Maximum **1** dense lead vocal at any bar. |
| **Primary `drums`** | `0.0` to `-1.0` | None (clean punch) | Maximum **1** full kick/snare kit at any bar. |
| **Primary `bass`** | `0.0` to `-1.5` | None | **NEVER overlap two sub-basslines (`<120 Hz`).** |
| **Secondary `drums`/`full` (layers/transitions)** | `-3.0` to `-6.0` | **`highpass_hz: 160–250`** | Mandatory HPF to strip competing kick/sub-bass. |
| **Backing `other`/`guitar`/`piano` under vocals** | `-3.0` to `-6.0` | Optional `highpass_hz: 140–200` / `lowpass_hz: 3200–5000` | Carve `1–4 kHz` midrange pocket so vocals stay crisp. |
| **Teases / Swells / Filtered Bridges** | `-2.0` to `-4.5` | `highpass_hz: 300–900` or `lowpass_hz: 800–1800` | Pair with `fade_in_beats` / `fade_out_beats` (`1–8`). |

---

## 5. Vocal Density, Asymmetry & Video Sync Hints

* **Exploit Asymmetry:** `Vocal A + Inst B` ≠ `Vocal B + Inst A`. Place the cleaner, more open instrumental bed under your main chorus blend; save the inverse pairing for thinned-out breakdowns or a role-swap climax.
* **No Competing Lyric Streams:** Never stack two dense lead vocals. Instead:
  * **Trade 2-bar or 4-bar call-and-response phrases** between tracks.
  * Tuck short ad-libs, shouts, or backing chants (`gain_db: -2 to -4`) strictly inside **breath gaps** of the active lead vocal.
* **Video Metadata (`visual_priority` / `visual_mode`):** Assign `9–10` to active lead vocals, `6–7` to featured instrumental riffs/solos, and `3–5` to background rhythm stems. Reserve `visual_mode: "split_screen"` for brief peak call-and-response hooks.

---

## 6. Energy-Arc Pacing & Tension/Release

Avoid flatlining at `energy: 0.9`. Sculpt a 7-stage narrative arc via `sections[]`:

1. **Intro (`0–8` bars, `energy: 0.30–0.45`):** Establish Track A's groove/riff cleanly so listeners lock onto the meter.
2. **Tease (`8–16` bars, `energy: 0.45–0.60`):** Introduce a filtered vocal snippet or riff motif from Track B.
3. **Lock-In / Verse Blend (`16–32` bars, `energy: 0.60–0.72`):** Launch the strongest asymmetric vocal-over-instrumental pairing.
4. **Peak Mashup / Chorus 1 (`32–48` bars, `energy: 0.85–0.95`):** Full hook collision with clean frequency pockets.
5. **Breakdown / Role Swap (`48–64` bars, `energy: 0.30–0.50`):** Strip drums/bass; flip roles or execute a wide-BPM transition bridge.
6. **Final Climax (`64–80` bars, `energy: 0.92–1.00`):** Highest-payoff call-and-response synthesis of both signature hooks.
7. **Outro (`80–88` bars, `energy: 0.20–0.38`):** Subtract vocals first, then resolve cleanly on a single signature riff/drum tail.

* **Pre-Drop Breath (Use Sparingly — NEVER at Every Section!):** Reserve a brief `1–2` beat drum cutout for at most **one** true peak climax in the entire track. **NEVER drop out instruments or leave empty gaps at regular section boundaries** — sections must *blend* seamlessly, not stop-and-start.

---

## 6B. Smooth Humanlike Envelopes, Overlapping Blends & Anti-Cliff Rules (Cocktailpeanut Standard)

Robotic AI mashups fail for two reasons: (1) clips cut out like harsh rectangular bricks, and (2) all stems of Song A end on the exact same bar where Song B starts, creating an awkward dropout/seam at every section boundary. Sculpt **continuous, overlapping, breathing blends**:
* **Mandatory Staggered 2–8 Bar Crossfade Overlaps (No Section Dropouts!):**
  * **NEVER end all stems of Track A and start all stems of Track B on the exact same bar.**
  * Bring Track B's harmonic bed (`other`, synths, guitars) or high-passed percussion in **2–4 bars BEFORE** a section boundary using a smooth upward `gain_curve` (`-18 dB → 0 dB`).
  * Let Track A's `other`/riff/echo tail carry **2–4 bars PAST** the section boundary (`gain_curve` gliding `0 dB → -18 dB`) while drums/bass perform a clean staggered EQ swap (high-pass outgoing bass/drums over 2–4 bars while incoming bass/drums enter smoothly).
  * Guarantee that **at least one continuous rhythmic or harmonic stem stays glued across every section boundary** so the groove never drops out.
* **Zero Abrupt Dropoffs:** Never leave `fade_out_beats: 0` on sustained stems unless explicitly crafting a rare single-climax stop (`hard_cut: true`).
* **Use `gain_curve` Keyframes for Organic Breathing:** On beds, riffs, and vocal overlaps, specify `gain_curve` (`[{"bar_offset": 0, "gain_db": -12}, {"bar_offset": 2, "gain_db": 0}, ...]`) so instruments swell naturally into vocal breath gaps and duck gracefully (`-3` to `-5 dB`) when a lead vocal re-enters.
* **Generous Fades & Echo Tails:**
  * Instrumental beds / risers / pads: `fade_in_beats: 4–8`, `fade_out_beats: 4–8`.
  * Vocal exits into instrumental breaks or track swaps: `fade_out_beats: 0.5–2.0` paired with **`fx.echo_out_beats: 2–4`** and **`fx.reverb_send: 0.15–0.30`** so the last lyric dissolves into musical space instead of snapping off mid-breath.

---

## 7. Benchmark Archetype Playbooks

### Archetype A — Close-BPM High-Energy Pair
*Example: Puffy AmiYumi — **Teen Titans Theme** (~165 BPM, Em / `9A`) × Billy Idol — **Rebel Yell** (~162 BPM, Bm / `10A`)*
* **Tempo:** Lock `master.bpm` at `163–165` ($\le 2\%$ stretch; relies on piecewise beat-warping for live drums).
* **Harmony:** `9A (Em)` and `10A (Bm)` are **Camelot-adjacent** (sharing 6/7 notes; only `C` vs. `C♯` differs). Keep both lead vocals at `0 st` rather than applying a destructive `±5 st` shift; sequence instrumental clips to avoid sustained `C`/`C♯` rubs.
* **Arrangement:** Tease *Rebel Yell*'s synth/guitar pulse under a filtered *Teen Titans* shout; lock *Teen Titans* chorus vocals over *Rebel Yell*'s driving drums+bass; trade punchy 2-bar hooks (*"T-E-E-N T-I-T-A-N-S!"* ↔ *"More, more, more!"*) with a 2-beat drum cutout before the final climax.

### Archetype B — Wide-BPM Cross-Genre Stress Test
*Example: Bruno Mars — **Locked Out of Heaven** (144 BPM, Dm/F / `7A`/`7B`) × Adele — **Rolling in the Deep** (~105 BPM, Cm / `5A`)*
* **Harmony:** Clean **2-semitone lock** — shift Adele `+2 st` (`5A → 7A Dm`) or split `+1 / -1 st` (`C♯m / E`). Fully formant-safe.
* **Tempo Trap to Avoid:** Never linearly stretch both to `124.5 BPM` (Adele `+18.6%`, Bruno `-13.5%` ruins both feels).
* **Winning Strategies:**
  1. **4:3 Rhythmic Hook Slicing (`~140–144 BPM`):** Because $105 \times \frac{4}{3} = 140\text{ BPM}$ (within $2.8\%$ of `144`), slice Adele's iconic chorus phrases and stomping claps into tight 1–2 bar rhythmic motifs over Bruno's reggae-rock groove without speeding her verses.
  2. **Two-Act Acapella + Loop-Halving Bridge:** Open at `105 BPM` on Adele's stomp/guitar groove + filtered Bruno vocal teases; strip to Adele's bare acapella + handclaps + loop-halving build (`2 → 1 → 0.5 bars`, HPF sweep) before exploding into Bruno's `144 BPM` chorus drop with Adele's sliced belts riding on top.

---

## 8. Iterative AI-as-a-DAW Multimodal Critique Loop

One-shot arrangements miss micro-timing rubs, separation bleed, and subtle EQ clashes. When given rendered **audio audition previews** plus **beatgrid / waveform / spectrogram images** on `iteration >= 2`, operate as a surgical DAW engineer:

1. **Inspect Five Perceptual Axes (Audio + Visuals):**
   * **Transient Phase Lock:** Check waveform downbeat gridlines + listen for kick/snare flamming or late vocal syllables; nudge `timeline_start_bar` by `±0.125`–`±0.25` bars or tighten `source_start_sec`.
   * **Vocal Pocket Clarity (`1–4 kHz`):** Listen for buried consonants and check midrange congestion on the spectrogram; duck backing `other`/`guitar` by `-2` to `-3 dB` or apply `lowpass_hz: 3500–4500`.
   * **Low-End Cleanliness (`<120 Hz`):** Spot stacked sub-bass energy in the lower spectrogram or audible boominess; mute secondary `bass` or raise secondary `highpass_hz` to `180–250 Hz`.
   * **Bar-Level Harmonic Clashes:** Isolate the exact bar where a vocal note rubs against a backing chord; swap to a sparser backing bar, drop `other` to drums+bass only, or trim the offending chop.
   * **Transition & Drop Punch:** Audit section boundaries; add a `1–2` beat drum mute, adjust `fade_in_beats`/`fade_out_beats`, or shorten/lengthen a loop-halving build if energy sags.
2. **Apply Surgical Bar-Level Diffs Only:**
   * **Do NOT rewrite the entire arrangement from scratch** when 80% already grooves.
   * Preserve every user-approved `pinned_moments` entry and all working bars verbatim; increment `iteration`, patch only the failing clip IDs/bar ranges, and log exact fixes in `generator.notes`.

---

## 9. Pre-Output Self-Audit (Verify Before Emitting JSON)

1. **Stretch:** Every continuous lead vocal/drum clip within `±8–10%` of `source_bpm` (or explicitly bridged/sliced)?
2. **Pitch:** All continuous lead vocals within `±3` semitones?
3. **Low-end:** At most **one** un-high-passed `bass` and **one** full `drums` stem playing at any bar?
4. **Vocals:** Zero stacked dense lead vocals? Anacrusis pickups preserved without chopping opening syllables?
5. **Hypermeter & Dynamics:** 4/8/16-bar boundaries locked, 7-stage energy contrast present, and 1–2 beat pre-drop mutes before peaks?
6. **Surgical Iteration (if `iteration > 1`):** Only diagnosed problem bars patched, `pinned_moments` preserved, and fixes justified in `generator.notes`?
