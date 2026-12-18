# Remix Theory, Psychoacoustics & MIR Synchronization

> Technical and musicological foundation for **Music Fyujon** — bridging modern Music Information Retrieval (MIR) audio synchronization with auditory perception, harmony, and cognitive science so automated and AI-assisted mashups sound intentional, musical, and punchy rather than like overlapping MP3s.

---

## Table of Contents

1. [Pillar 1: Machine Learning & MIR Sound Synchronization Across Songs & BPMs](#pillar-1-machine-learning--mir-sound-synchronization-across-songs--bpms)
   - [1.1 Beat & Downbeat Tracking: Electronic Grids vs. Drifting Live Drummers](#11-beat--downbeat-tracking-electronic-grids-vs-drifting-live-drummers)
   - [1.2 Piecewise Beat-Synchronous Warping, DTW & Formant-Preserving DSP](#12-piecewise-beat-synchronous-warping-dtw--formant-preserving-dsp)
   - [1.3 Algorithmic & ML Mashability Models (and Why Mashability Is Asymmetric)](#13-algorithmic--ml-mashability-models-and-why-mashability-is-asymmetric)
   - [1.4 Bridging Large BPM Gaps (Case Study: 105 BPM vs. 144 BPM)](#14-bridging-large-bpm-gaps-case-study-105-bpm-vs-144-bpm)
2. [Pillar 2: Musicology, Psychoacoustics & Cognitive Science — Why Great Remixes Work](#pillar-2-musicology-psychoacoustics--cognitive-science--why-great-remixes-work)
   - [2.1 Auditory Scene Analysis (ASA) & Spectral Masking](#21-auditory-scene-analysis-asa--spectral-masking)
   - [2.2 Hypermeter, Structural Alignment & Anacrusis (Pickups)](#22-hypermeter-structural-alignment--anacrusis-pickups)
   - [2.3 Harmonic Compatibility, Reharmonization & Pitch-Shift Limits](#23-harmonic-compatibility-reharmonization--pitch-shift-limits)
   - [2.4 Cognitive Expectation, Surprise & Conceptual Blending](#24-cognitive-expectation-surprise--conceptual-blending)
   - [2.5 Arrangement Dynamics, Vocal Spacing & Tension/Release](#25-arrangement-dynamics-vocal-spacing--tensionrelease)
3. [Closed-Loop "AI-as-a-DAW" Multimodal Critique (Why One-Shot Prompts Fail)](#closed-loop-ai-as-a-daw-multimodal-critique-why-one-shot-prompts-fail)
4. [Engineering Synthesis: Mapping Theory Directly to Music Fyujon](#engineering-synthesis-mapping-theory-directly-to-music-fyujon)
5. [References](#references)

---

## Pillar 1: Machine Learning & MIR Sound Synchronization Across Songs & BPMs

Layering two independent commercial recordings requires solving three sequential MIR/DSP problems: **(1)** locating exact metrical and structural anchors in each recording, **(2)** warping audio onto a shared timeline without audible DSP artifacts, and **(3)** evaluating whether two stems actually belong together musically before attempting to force them into lockstep.

### 1.1 Beat & Downbeat Tracking: Electronic Grids vs. Drifting Live Drummers

A persistent failure mode in naive mashup pipelines is assuming every song obeys a single constant scalar BPM. Modern pop, EDM, and hip-hop are typically recorded to a DAW click track (inter-beat interval variance $< 2\text{ ms}$), whereas classic rock, funk, soul, punk, and live-band recordings (e.g., Billy Idol's *Rebel Yell* or vintage Motown/soul tracks) exhibit continuous micro-tempo drift of $\pm 2\text{–}6\text{ BPM}$ between verses and choruses. A drift of just $1.5\text{ BPM}$ at $160\text{ BPM}$ accumulates over $110\text{ ms}$ of phase error in a single 8-bar phrase — turning tight locked kicks into an audible "flam" or trainwreck.

Modern MIR systems solve this at distinct tiers of fidelity:

| System | Key Paper / Release | Architecture & Core Mechanism | Strengths | Limitations / Caveats |
| :--- | :--- | :--- | :--- | :--- |
| **`CPJKU/beat_this`** | Foscarin, Schlüter & Widmer (*ISMIR 2024*, arXiv:2407.21658) | Alternating Conv + **Rotary Transformer (RoPE)** over frequency and time axes; trained with a shift-tolerant loss and simple peak-picking — **no Dynamic Bayesian Network (DBN) postprocessing**. | State-of-the-art beat & downbeat F1 across quantized and expressive/drifting recordings; handles tempo changes, rubato, and non-4/4 meters cleanly; MIT license. | Predicts beats and downbeats only (no structural section labels like verse/chorus). |
| **`mir-aidj/all-in-one` (`allin1`)** | Kim & Nam (*IEEE WASPAA 2023*, arXiv:2307.16425) | Multi-task network operating on **demixed (source-separated) spectrograms** using dilated + non-dilated neighborhood attentions. | Jointly outputs **beats, downbeats, structural boundaries, and functional labels** (`intro`, `verse`, `chorus`, `bridge`, `breakdown`, `outro`) in one pass; multi-task synergy sharpens both downbeats and phrase cuts. | Relies on demixed inputs (fast on RTX 3090 Ti, slower on CPU); can still benefit from `beat_this` cross-checking on heavily drifting live drummers. |
| **`madmom`** | Böck et al. (*ACM Multimedia 2016*) | Recurrent / TCN beat activation networks followed by a **DBN bar-pointer postprocessor**. | Historically strong, rock-solid on steady 4/4 pop/electronic grids. | Rigid DBN transition model struggles with abrupt tempo shifts, live rubato, or meter changes; aging Python/NumPy ecosystem & licensing nuances for commercial DBN usage. |
| **`librosa.beat`** | McFee et al. (*SciPy 2015*); Ellis (*JNMR 2007*) | Onset-strength autocorrelation + dynamic programming beat tracker. | Zero deep-learning dependencies; ultra-fast lightweight sanity fallback. | **No native downbeat (bar-1) estimation**; frequent octave errors (detecting 82 BPM instead of 164 BPM); unstable on syncopated or drumless intros. |

**Music Fyujon Engineering Takeaway:**
1. Run **`allin1`** as the primary structural + metrical analyzer to populate `analysis.json` (beats, downbeats, and labeled functional sections).
2. Cross-validate beat/downbeat timestamps with **`beat_this`** whenever inter-beat interval (IBI) standard deviation exceeds $12\text{ ms}$ (live-drummer detector) or when a track has drumless intros/breakdowns where DBN-style priors drift.
3. Always record **per-bar local BPM** alongside global median BPM so the renderer knows whether a track can be globally stretched or requires piecewise beat-synchronous warping.

---

### 1.2 Piecewise Beat-Synchronous Warping, DTW & Formant-Preserving DSP

#### Global Stretching vs. Piecewise Beat-Synchronous Warping
* **Global scalar stretching** applies a single time-scale factor $\alpha = \text{BPM}_{\text{source}} / \text{BPM}_{\text{target}}$ across the entire clip. It is acceptable **only** when source IBI drift stays tight enough that cumulative timing error never exceeds $\sim 15\text{–}20\text{ ms}$ across the clip's duration (roughly the perceptual flam threshold for percussive onsets).
* **Piecewise beat-synchronous warping** constructs an explicit sample-level time map $\{(s_k^{\text{src}}, s_k^{\text{tgt}})\}$ mapping every detected source beat (or downbeat) $k$ onto its exact target beat on the master grid. Inside each beat interval, the local stretch ratio adapts subtly (often $\pm 1\text{–}3\%$) to absorb live-drummer drift while preserving intra-beat micro-swing.
* **Dynamic Time Warping (DTW)** (Müller, *Fundamentals of Music Processing*, 2015) solves the complementary problem of **sub-beat alignment between two performances or external studio stems**: given chroma or onset-strength sequences from a master mix and an externally downloaded acapella/instrumental, DTW (or generalized cross-correlation for constant offsets) computes the minimum-cost monotonic warp path so external studio stems lock sample-accurately to the separated baseline.

#### Time-Stretch & Pitch-Shift DSP: Rubber Band R3 vs. Naive Phase Vocoders
Standard STFT phase vocoders (such as `librosa.effects.time_stretch` and `librosa.effects.pitch_shift`) modify hop lengths in the frequency domain without enforcing vertical phase coherence across frequency bins or resetting phase at percussive transients. The audible consequences are severe in mashups:
* **Transient smearing ("pre-echo"):** crisp kick drums, snares, and consonant plosives (`/p/`, `/t/`, `/k/`) turn soft and "watery."
* **Phasiness / metallic coloration:** harmonic partials lose cross-bin phase lock, making vocals sound hollowed out or reverberant.
* **Formant distortion ("chipmunk" / "Darth Vader" effect):** naively resampling or shifting all frequencies uniformly moves the vocal-tract **formants** (fixed resonant peaks $F_1, F_2, F_3$ determined by mouth/throat geometry) along with fundamental pitch $f_0$.

**Rubber Band Library (`pyrubberband` / `rubberband-r3`)** — specifically its **R3 ("finer") engine** (`OptionEngineFiner` / `-3`) — resolves these failures through multi-resolution windowing, vertical phase-locking ("lamination"), transient detection with phase resets, and **spectral-envelope formant preservation** (`OptionFormantPreserved` / `-F`), which estimates and re-applies the original vocal-tract envelope after shifting $f_0$.

**Stem-Specific DSP Profiles for `src/render/`:**

| Stem Type | Time-Stretch Profile | Pitch-Shift Policy | Why |
| :--- | :--- | :--- | :--- |
| **`vocals`** | Rubber Band **R3 (`--fine`) + Formant Preservation (`-F`)** | Allowed within **$\pm 2\text{ st}$** (hard ceiling $\pm 3\text{ st}$). | Preserves singer identity, vibrato, and consonant crispness without chipmunk artifacts. |
| **`drums`** | Rubber Band **R3 (`--fine`) + Crisp Transient Mode** (or beat-sliced transient warping) | **Never pitch-shift (`0 st`)** by default. | Kicks/snares/cymbals are mostly inharmonic; pitch-shifting smears transients and adds metallic ring. *(Exception: pitched 808 sub-basslines isolated in `bass`, not `drums`.)* |
| **`bass`** | Rubber Band **R3 (`--fine`)** | Shift to master key (watch for sub-bass dropping below $35\text{ Hz}$ when shifting downward). | Low frequencies need long analysis windows to prevent phase wobble and amplitude beating. |
| **`other` / `guitar` / `piano`** | Rubber Band **R3 (`--fine`)** | Shift to master key; formant preservation optional (helpful on acoustic guitars/horns). | Preserves polyphonic chord clarity and stereo image. |

---

### 1.3 Algorithmic & ML Mashability Models (and Why Mashability Is Asymmetric)

Before arranging clips, an intelligent mashup system must answer: *Which song should supply the vocals, which should supply the instrumental, and which phrases actually fit together?*

#### AutoMashUpper (Davies, Hamel, Yoshii & Goto — ISMIR 2013; *IEEE/ACM TASLP* 2014)
**AutoMashUpper** formalized algorithmic **"mashability"** not as static similarity between two unaltered audio files, but as **post-transformation compatibility** evaluated across permissible key transpositions $\Delta p$ and tempo shifts $\Delta \tau$ at the **phrase level** (allowing different sections to pair differently). Its composite score combines three beat-synchronous pillars:
1. **Harmonic Compatibility:** Correlation of beat-synchronous chromagrams (pitch-class profiles per beat) under cyclic semitone transpositions — rewarding songs whose bar-by-bar chord progressions align, not merely their global key labels.
2. **Rhythmic Compatibility:** Similarity of beat-synchronous onset/rhythmic-accent patterns so syncopations and snare backbeats reinforce rather than fight one another.
3. **Spectral Balance:** Ensuring the summed spectral energy distribution across low, mid, and high frequency bands resembles a well-balanced commercial recording rather than piling all energy into one congested band.

#### COCOLA (Ciranni et al., 2024 / *ICASSP 2025*)
Hand-crafted chroma and onset correlations still miss timbral synergy, groove pocket, and micro-rhythmic interplay. **COCOLA** (*Coherence-Oriented Contrastive Learning of Musical Audio Representations*) trains a neural encoder via contrastive learning on real stem mixtures (positive pairs: true vocal/accompaniment stems from the same track/window; negative pairs: mismatched stems or time-shifted windows) to produce a learned **harmonic + rhythmic coherence score** directly from audio embeddings.

#### Asymmetric Mashability (`AutoMashup`, Delabaere, Marmoret et al., *GRETSI 2025*, arXiv:2508.06516)
Recent evaluation in *AutoMashup: Automatic Music Mashups Creation* (comparing COCOLA against general-purpose audio embeddings like CLAP and MERT) underscores a crucial empirical truth:

$$\text{Mashability}(\text{Vocal}_A, \text{Instrumental}_B) \neq \text{Mashability}(\text{Vocal}_B, \text{Instrumental}_A)$$

**Why mashability is inherently asymmetric:**
* **Melodic Harmonic Flexibility:** Pentatonic, blues, or rap/rhythmic vocals (e.g., Adele's soul phrasing or hip-hop verses) contain fewer scale-degree tensions and therefore "sit" cleanly over many different chord progressions. By contrast, chromatic or dense arpeggiated vocals tightly constrain the underlying chords.
* **Mid-Range Spectral Vacancy:** Instrumental B may have an open, scooped midrange (punchy drums + bass + sparse offbeat guitar stabs, like *Locked Out of Heaven*) that welcomes a powerhouse vocal, whereas Instrumental A may be packed with wall-to-wall fuzz guitars or dense piano chords occupying $1\text{–}4\text{ kHz}$ that bury Vocal B.
* **Phrasing Density & Groove Authority:** A stark, hypnotic groove with strong downbeat clarity anchors almost any vocal hook; a rhythmically ambiguous or rubato backing track fails to anchor a syncopated vocal.

**Takeaway for Music Fyujon:** Never assume symmetry. Both automated pre-scoring and LLM arrangers must explicitly test **both directions** (Track A vocals over Track B backing **and** Track B vocals over Track A backing) per section, selecting the stronger directional pairing for peaks and reserving the inverse pairing for breakdowns or role-swap climaxes where the backing can be thinned out.

---

### 1.4 Bridging Large BPM Gaps (Case Study: 105 BPM vs. 144 BPM)

#### Why Linear Tempo-Stretching Fails Beyond $\pm 8\text{–}10\%$
Human rhythm perception is tightly anchored to absolute physical tempo (optimal dance pulse sits near $115\text{–}130\text{ BPM}$, and natural vocal articulation rates live in narrow biomechanical windows). When you stretch a song linearly past **$\pm 8\text{–}10\%$**:
1. **Vocal Naturalness Collapses:** Speeding a soulful vocal up by $+18\%$ turns deliberate emotional phrasing into frantic breathlessness; slowing an energetic punk vocal by $-15\%$ makes it sound lethargic or intoxicated.
2. **Groove Micro-Timing Breaks:** Swing ratios, snare pocket, and reverb decay tails scale abnormally — drums lose weight when sped up and sound flabby/ringy when slowed down.
3. **DSP Artifacts Escalate:** Even Rubber Band R3 accumulates audible spectral smearing and metallic grain past $\sim 12\text{–}15\%$ stretch on dense polyphonic stems.

Consider Music Fyujon's stress-test pair:
* **Adele — *Rolling in the Deep*:** $\sim 105\text{ BPM}$, C minor (`5A`)
* **Bruno Mars — *Locked Out of Heaven*:** $\sim 144\text{ BPM}$, D minor / F major (`7A`/`7B`)

The raw tempo ratio is $144 / 105 = 1.371$ ($+37.1\%$ up / $-27.1\%$ down). Naively meeting halfway at $124.5\text{ BPM}$ forces Adele to **+18.6%** and Bruno Mars to **-13.5%** — wrecking both grooves simultaneously.

#### Six Proven DJ & Remix Techniques for Wide BPM Gaps

1. **Half-Time / Double-Time Feel (`stretch_mode: "half_time"` / `"double_time"`):**
   - If $\text{BPM}_B \approx 2 \times \text{BPM}_A$ (e.g., $140\text{ BPM}$ vs. $72\text{ BPM}$), lock one track in half-time or double-time so the actual time-stretch stays inside $\pm 3\%$.
   - For $144\text{ BPM}$ vs. $105\text{ BPM}$, half-time Bruno is $72\text{ BPM}$ (still too far from $105\text{ BPM}$ for straight 1:1 locking, so combine with techniques 2–6 below).
2. **Polyrhythmic / Metric-Modulation Ratios (4:3 and 3:2):**
   - Check integer beat ratios before giving up! At $105\text{ BPM}$ vs. $144\text{ BPM}$:
     - **4:3 ratio:** $105 \times \frac{4}{3} = 140\text{ BPM}$ — within **$2.8\%$** of $144\text{ BPM}$! In wall-clock time, **3 beats of Adele ($1.714\text{ s}$)** nearly equal **4 beats of Bruno ($1.667\text{ s}$)**. That means a 1-bar/3-beat vocal motif or handclap phrase from *Rolling in the Deep* can be sliced and re-anchored onto Bruno's 4-beat bar with almost **zero vocal speed distortion**, creating an intoxicating triplet/syncopated feel.
     - **3:2 ratio:** $105 \times \frac{3}{2} = 157.5\text{ BPM}$ ($+9.4\%$ above $144$, or meet at $148\text{ BPM}$ where Bruno is $+2.8\%$ and Adele in dotted-eighth/triplet phrasing is $-6.0\%$).
3. **Breakdown Loops & Loop-Halving Builds:**
   - Capture an iconic 4-bar vocal or instrumental hook at Tempo A ($105\text{ BPM}$), then progressively halve the loop length: **4 bars $\to$ 2 bars $\to$ 1 bar $\to$ ½ bar $\to$ ¼ bar** while sweeping a high-pass filter up (`200 Hz → 1200 Hz`). The accelerating repetition masks the metrical pulse long enough to drop cleanly into Tempo B ($144\text{ BPM}$) on Beat 1.
4. **Echo-Out / Filter-Sweep Bridges:**
   - Apply a rhythmic fade/high-pass sweep (`highpass_hz: 300 → 1800`) and tail decay to the outgoing track's last vocal word or snare hit, dissolving its tempo grid into an ambient wash so the incoming track enters sharply at its native BPM with zero rhythmic collision.
5. **Isolated Acapella / Percussion-Only Bridges:**
   - Strip drums and bass completely to expose 2–4 bars of unaccompanied vocal (e.g., Adele's belted chorus hook + stomping handclaps). Without competing kick/snare grids, listeners effortlessly accept a tempo jump or re-entry into Bruno's crisp reggae-rock guitar/drum drop.
6. **Gradual Tempo Ramps Across Drumless Bars (DJ-Set / Hybrid Mode):**
   - Transition from $105\text{ BPM} \to 144\text{ BPM}$ smoothly across **8–16 drumless bars** (pads, sustained strings, vocal echoes, or filtered risers) at roughly $+2.5\text{–}5\text{ BPM/bar}$. Because there is no rigid kick-drum grid to sound "warped," the acceleration feels like an exhilarating build into a faster second act.

---

## Pillar 2: Musicology, Psychoacoustics & Cognitive Science — Why Great Remixes Work

Synchronized beats and matching keys only eliminate *errors*; they do not by themselves create magic. Great mashups exploit how the human auditory cortex segregates sound streams, predicts meter and harmony, and rewards conceptual surprise.

### 2.1 Auditory Scene Analysis (ASA) & Spectral Masking

In *Auditory Scene Analysis* (1990), Albert Bregman showed that the brain continuously parses complex waveforms into coherent "auditory streams" using **primitive grouping cues** — most notably **common onset** (sounds starting at the exact same millisecond fuse), **harmonicity** (partials sharing integer frequency ratios fuse), and **spectral continuity** — alongside **schema-based cues** (learned recognition of a singer's voice or familiar riff).

In a mashup, ASA explains why tiny alignment errors destroy immersion: if Song A's vocal consonants and Song B's snare backbeats align within $< 15\text{ ms}$ and share a harmonic grid, the auditory cortex **fuses both tracks into one unified virtual ensemble**. If they clash spectrally or temporally, stream fusion fails and listeners hear irritating clutter.

Simultaneously, the cochlea analyzes frequency through overlapping **critical bands** (Equivalent Rectangular Bandwidths / ERB; Moore, 2012). When two signals compete inside the same critical band, **simultaneous masking** occurs — the louder signal buries the quieter one or creates harsh intermodulation roughness.

#### Frequency-Pocket Carving Rules

| Frequency Band | Acoustic Role | What Goes Wrong in Naive Mashups | Fix (Frequency-Pocket Carving) |
| :--- | :--- | :--- | :--- |
| **Sub & Low Bass (`20–120 Hz`)** | Kick fundamental, sub-bass weight. | Two basslines or two kicks overlap $\to$ severe phase cancellation, muddy boom, and headroom collapse. | **Hard rule: ONLY ONE bass + kick foundation at a time.** Mute secondary `bass`/`drums`, or apply `highpass_hz: 150–250` on any secondary stem kept for texture. |
| **Low-Mid Warmth (`120–400 Hz`)** | Vocal chest resonance, snare body, rhythm guitars, bass harmonics. | "Boxy" muddiness when backing `other` + `vocals` + `bass` all stack here. | High-pass lead vocals around `90–130 Hz` to clear bass room; attenuate backing `other` by `-2 to -4 dB`. |
| **Vocal Presence & Intelligibility (`1–4 kHz`)** | Vocal formants, consonant articulation, Fletcher–Munson peak ear sensitivity ($\sim 3\text{ kHz}$). | Two dense lead vocals or distorted guitars fighting at $1\text{–}4\text{ kHz}$ cause instant cognitive overload and unintelligible lyrics. | Never stack two dense lead vocals. Carve space by ducking backing `other`/`guitar` by `-3 to -6 dB` (or gentle low-pass/mid-scoop) whenever a lead vocal enters. |
| **Air & Transients (`5–14 kHz`)** | Hi-hats, cymbals, vocal sibilance (`/s/`, `/t/`). | Double-layered hi-hat patterns from two drum kits sound splashy and fatiguing. | Keep one primary `drums` stem; if layering percussion from Track B for texture, band-pass or low-pass it cleanly. |

---

### 2.2 Hypermeter, Structural Alignment & Anacrusis (Pickups)

Western popular music is organized hierarchically into **hypermeter** (Lerdahl & Jackendoff, 1983; Rothstein, 1989):
* **Beat level:** 4 beats per bar (in 4/4).
* **Hypermeasure (Phrase) level:** 4-bar phrases, 8-bar periods, and 16-bar sections (verse, pre-chorus, chorus).
* **Metric Weight Hierarchy:** Bar 1 of an 8-bar phrase carries vastly more structural weight than Bar 5, which carries more weight than Bar 3, which carries more weight than Bars 2, 4, 6, 8.

**Why aligning Beat 1 is never enough:**
If you align Beat 1 of Song A's chorus (Hypermetric Bar 1) onto Bar 3 of Song B's chorus (Hypermetric Bar 3), the beats match perfectly on the waveform — yet the mashup feels disorienting and "broken." Chord progressions resolve two bars out of phase, drum fills happen in the middle of lyric lines, and downbeat cymbal crashes land on weak bars. Every clip placement should preserve **hypermetric phase alignment** (Bar 1 $\to$ Bar 1, Bar 5 $\to$ Bar 5, 4/8/16-bar boundaries locked).

#### Handling Anacrusis (Pickup Notes)
Vocal hooks rarely begin cleanly on Beat 1 of Bar 1. Singers routinely anticipate the downbeat by 1–3 beats (an **anacrusis** or pickup — e.g., *"When there's trouble you know who to..."* leading into the stressed downbeat).
* **Naive failure:** Slicing `source_start_sec` strictly at `downbeats[k]` amputates the opening syllable.
* **Correct alignment:** Start the vocal clip ahead of the section downbeat by the exact pickup duration (e.g., `timeline_start_bar: 15.5` or `15.75` for a 2-beat or 1-beat pickup) while keeping the **accented target word** locked dead-center on `timeline_start_bar: 16.0`.

#### Matching Downbeat Energy Resets
Listeners expect coordinated energy trajectories across stems: pre-chorus rising tension (snare rolls, ascending vocal pitch) must culminate on the **same Bar 1 downbeat** where the backing track's chorus bass and crash cymbal detonate.

---

### 2.3 Harmonic Compatibility, Reharmonization & Pitch-Shift Limits

#### Camelot Wheel & Circle of Fifths
The **Camelot Wheel** (popularized by Mark Davis / Mixed In Key) maps the 24 major and minor keys onto a 12-hour clock where adjacent codes share maximal pitch-class overlap:

| Camelot | Minor (`A`) | Major (`B`) | Shared Pitch Classes with Same Hour |
| :---: | :--- | :--- | :--- |
| `1` | A♭m / G♯m | B | Identical 7 notes (`1A ↔ 1B`) |
| `2` | E♭m / D♯m | F♯ / G♭ | Identical 7 notes (`2A ↔ 2B`) |
| `3` | B♭m / A♯m | D♭ / C♯ | Identical 7 notes (`3A ↔ 3B`) |
| `4` | Fm | A♭ | Identical 7 notes (`4A ↔ 4B`) |
| `5` | **Cm** *(Rolling in the Deep)* | E♭ | Identical 7 notes (`5A ↔ 5B`) |
| `6` | Gm | B♭ | Identical 7 notes (`6A ↔ 6B`) |
| `7` | **Dm** *(Locked Out of Heaven)* | **F** *(Locked Out of Heaven)* | Identical 7 notes (`7A ↔ 7B`) |
| `8` | Am | C | Identical 7 notes (`8A ↔ 8B`) |
| `9` | **Em** *(Teen Titans Theme)* | G | Identical 7 notes (`9A ↔ 9B`) |
| `10` | **Bm** *(Rebel Yell)* | D | Identical 7 notes (`10A ↔ 10B`) |
| `11` | F♯m | A | Identical 7 notes (`11A ↔ 11B`) |
| `12` | C♯m / D♭m | E | Identical 7 notes (`12A ↔ 12B`) |

**Valid Simultaneous Mashup Harmonic Moves:**
1. **Exact Key Match (`X → X`):** Safest default (e.g., shifting Adele's C minor `5A` up **+2 semitones** to D minor `7A` to lock directly onto *Locked Out of Heaven*).
2. **Relative Major / Minor (`XA ↔ XB`):** Zero pitch-shift needed because they share all 7 diatonic notes (e.g., D minor `7A` vocal over F major `7B` chords). Often produces thrilling bittersweet reharmonization!
3. **Adjacent Camelot (`XA ↔ (X±1)A`):** Shares **6 of 7 pitch classes** (a fifth apart). Example: *Teen Titans Theme* (E minor, `9A`: E–F♯–G–A–B–C–D) vs. *Rebel Yell* (B minor, `10A`: B–C♯–D–E–F♯–G–A) differ by **only one note (`C` vs. `C♯`)**! Pitch-shifting one track by $\pm 5$ semitones to force exact tonic match would destroy vocal naturalness; instead, because 6/7 notes already agree, carefully aligning phrases where `C`/`C♯` don't clash (or shifting only a non-vocal instrumental riff/chord loop where safe) preserves raw vocal energy cleanly.
4. **Energy-Boost Shift (`+2 Camelot hours = +1 semitone` or `+7 hours = +1 semitone`? Careful!):** Moving $+1$ semitone corresponds to **$+7$ hours** (or $-5$ hours) on the Camelot Wheel (e.g., `5A` Cm $\to$ `12A` C♯m); moving $+2$ semitones corresponds to **$+2$ hours** (`5A` Cm $\to$ `7A` Dm). These semitone lifts work great as **sequential DJ-set energy boosts** on a drop, **never** as simultaneous unshifted overlays (minor-second clashes are brutally dissonant).

#### Why Global Key Is Necessary But Not Sufficient: Chord-Progression Compatibility
Two songs both tagged `C minor (5A)` can still clash terribly if Track A's chorus cycles `i – ♭VI – ♭III – ♭VII` while Track B holds `iv – V7` underneath it (creating harsh minor-second rubs like `A♭` against `G` or `E♭` against `E♮`).
* Always inspect **bar-by-bar chord/chroma progression** (as AutoMashUpper does) and phrase-level harmonic rhythm (chords changing every 1 bar vs. every 2 bars).
* **Modal Interchange & Reharmonization:** Deliberately placing a vocal built around the minor pentatonic scale over its relative major or Dorian/Mixolydian backing chords turns familiar hooks into fresh emotional revelations without introducing chromatic clashes.

#### Formant-Safe Pitch-Shift Guardrails
* **`0` to `±2 semitones`:** Virtually transparent with Rubber Band R3 formant preservation (`-F`). Ideal target zone — e.g., shifting Track A `+1 st` and Track B `-1 st` splits a 2-semitone gap cleanly so neither singer sounds altered.
* **`±3 semitones`:** Maximum acceptable stretch for natural lead vocals; audible timbre softening begins on sustained belts.
* **`±4+ semitones`:** Avoid on lead vocals unless an explicit stylized/pitched-vocal chop effect is intended. Prefer Camelot-adjacent / relative-key matching, instrumental-only transposition (within $\pm 4\text{ st}$), or sequential DJ transitions over extreme vocal pitch shifts.

---

### 2.4 Cognitive Expectation, Surprise & Conceptual Blending

Why does a great mashup give listeners goosebumps that neither original track produces alone? Three converging frameworks from music cognition explain the reward loop:

1. **Expectation & Delayed Gratification (Leonard Meyer, *Emotion and Meaning in Music*, 1956):**
   Musical emotion is generated when learned stylistic expectations are temporarily **inhibited, deflected, or suspended** before resolving. Pure predictability breeds boredom; pure chaos breeds alienation. A mashup sits on the razor edge between the two: the listener knows Song A's melody by heart (high predictability), yet Song B's harmony and groove continuously deflect how that melody resolves.
2. **The ITPRA Theory & Contrastive Valence (David Huron, *Sweet Anticipation*, 2006):**
   Huron decomposes musical anticipation into five neuropsychological stages:
   - **I — Imagination:** anticipating a future climax/drop.
   - **T — Tension:** physiological arousal immediately before an expected event (amplified by filter risers, loop-halving, or 2-beat drum mutes).
   - **P — Prediction:** dopamine reward when an anticipated musical pattern arrives on time (e.g., Beat 1 drop hitting right on Bar 17).
   - **R — Reaction:** fast, reflexive surprise response when an unexpected element enters (e.g., Billy Idol's *"More, more, more!"* slamming into the *Teen Titans* break).
   - **A — Appraisal:** slower conscious reflection realizing *"wait — that actually fits!"*
   Crucially, Huron's **contrastive valence** principle shows that a brief negative/uncertain tension phase (a breakdown, a half-bar silence, an ambiguous chord) magnifies the perceived euphoria of the ensuing resolution.
3. **Double-Scope Conceptual Blending (Fauconnier & Turner, 2002; Lawrence Zbikowski, *Conceptualizing Music*, 2002):**
   A mashup is a textbook **conceptual blend**:
   - **Input Space 1:** Song A's vocal hook, lyrical story, cultural memory, and nostalgia.
   - **Input Space 2:** Song B's instrumental groove, genre codes, and harmonic mood.
   - **Generic Space:** The shared structural skeleton (tempo grid, 4/4 hypermeter, compatible tonal center).
   - **Blended Space (Emergent Meaning):** Combining them produces an emotional meaning that exists in **neither original track** — e.g., Adele's brooding soul-ballad vengeance suddenly feels electric and dancefloor-triumphant over Bruno Mars's kinetic reggae-pop groove. That cognitive **"Aha!" moment** of simultaneous recognition and recontextualization is why mashups feel uniquely exhilarating (consistent with Berlyne's 1971 inverted-U *Wundt curve* balancing familiarity and novelty).

---

### 2.5 Arrangement Dynamics, Vocal Spacing & Tension/Release

Even with flawless beatgrid, key lock, and EQ carving, flat arrangements fail. Great producers sculpt **time and attention**:

* **Call-and-Response Vocal Spacing:** Human working memory cannot parse two simultaneous dense lyric streams (the "cocktail party" ceiling). Rules:
  - Keep **one lead vocal active** per bar during verses and choruses.
  - Use **call-and-response trading** across 2-bar or 4-bar phrases (e.g., *Teen Titans* shout hook $\to$ *Rebel Yell* guitar riff + *"More, more, more!"* response).
  - Restrict overlapping vocals strictly to **sparse ad-libs, wordless backing harmonies, or short 1–2 beat rhythmic chants** tucked cleanly into the lead singer's breath gaps.
* **Micro-Silence & Drum-Mute Drops:** Dropping `drums` and `bass` out for **1–2 beats** (e.g., beats 3–4 of Bar 16) — leaving only a bare vocal pickup or snare flam before Bar 17's chorus — triggers Huron's Tension $\to$ Reaction $\to$ Appraisal spike. Psychoacoustically, the sudden drop in RMS level resets cochlear adaptation so the returning drop hits **perceptually much louder** without clipping the master limiter.
* **Macro Energy-Arc Pacing:** A mashup stuck at `energy = 0.9` from start to finish induces rapid ear fatigue and robs the chorus of impact. Structure arrangements as a 7-stage dramatic arc:
  1. **Intro (`0.25–0.45`):** Establish primary groove/riff cleanly so the listener locks onto the meter.
  2. **Tease (`0.45–0.60`):** Introduce a short recognizable motif or filtered vocal phrase from Song B (foreshadowing the conceptual blend).
  3. **Lock-In / Verse Blend (`0.55–0.70`):** First full vocal-over-instrumental pairing (stronger asymmetric direction).
  4. **Peak Mashup / Chorus 1 (`0.85–0.95`):** Full arrangement lock with a 1–2 beat pre-drop mute for maximum impact.
  5. **Breakdown / Role Swap (`0.30–0.50`):** Strip drums/bass, flip roles (bring in Song B's lead vocal or bridge over thinned Song A chords/claps), or execute a wide-BPM transition bridge.
  6. **Final Climax (`0.90–1.00`):** Highest-payoff call-and-response hook synthesis combining both tracks' signature moments.
  7. **Outro (`0.20–0.40`):** Gradual stem subtraction (vocals out $\to$ harmonic tail $\to$ clean drum/riff resolve) over 4–8 bars.

---

## Closed-Loop "AI-as-a-DAW" Multimodal Critique (Why One-Shot Prompts Fail)

A critical practical lesson from modern agentic audio workflows (notably `@cocktailpeanut`'s Codex / Astra 6.3 DAW mashup workflow) is that **one-shot "make me a mashup" prompts consistently underperform**, even when fed accurate `analysis.json` metadata. Symbolic metadata cannot capture every micro-timing rub, vocal formant bloom, bleed artifact from stem separation, or unexpected chord clash on Beat 3 of Bar 22.

Human remix producers never arrange blind in a single pass — they operate in a tight **render $\to$ audition $\to$ diagnose $\to$ surgical patch** loop inside a DAW. With native multimodal models (Gemini and Codex / Astra 6.3), Music Fyujon mirrors this exact studio workflow:

1. **Draft Pass (`iteration: 1`):** Generate an initial bar-aligned `arrangement.json` strictly grounded in `analysis.json` and `prompts/ARRANGER_PLAYBOOK.md`.
2. **Targeted Audition Render (`src/render/`):** Render short, high-signal 8–16 bar preview slices around the critical transitions, hooks, and dense peak bars, alongside **aligned visual diagnostics** (stacked stem waveforms with vertical downbeat gridlines + combined log-mel spectrogram highlighting `20–150 Hz` sub-bass energy and `1–4 kHz` vocal presence).
3. **Multimodal Audit (Audio + Visual Inspection):** The AI listens to the rendered audio clip *and* inspects the beatgrid/spectrogram image across five concrete failure axes:
   * **Transient Phase Lock:** Do kick/snare transients align cleanly to downbeat markers visually and audibly without flamming or drift?
   * **Vocal Pocket Clarity (`1–4 kHz`):** Does the lead vocal sit intelligibly above backing guitars/synths, or does the spectrogram show midrange masking?
   * **Low-End Cleanliness (`<120 Hz`):** Is the sub-bass tight and mono-coherent, or do overlapping basslines/kicks smear the bottom of the spectrogram?
   * **Harmonic / Bar-Level Clashes:** Does any specific bar introduce a harsh rub (e.g., `C` vs. `C♯` on a Camelot-adjacent pair, or a mismatched passing chord) that global key labels missed?
   * **Transition & Energy Payoff:** Do filter sweeps, pre-drop drum mutes, and loop-halving builds actually create palpable release on Bar 1?
4. **Surgical Bar-Level Diffs (`iteration: N+1`):** Instead of discarding a promising arrangement and rewriting from scratch, the AI locks every working bar (and all user `pinned_moments`) and emits targeted edits — shifting a vocal clip by `-0.25` bars to rescue a clipped pickup, raising `highpass_hz` on a muddy transition layer, ducking `other` by `-2.5 dB`, or tightening a 2-beat drum cutout before the drop.

This closed multimodal feedback loop turns the LLM from a blind JSON generator into an actual **iterative DAW engineer**, closing the last-mile perceptual gap between MIR numbers and human musicality.

---

## Engineering Synthesis: Mapping Theory Directly to Music Fyujon

| Research Principle | Music Fyujon Component | Concrete Implementation Contract |
| :--- | :--- | :--- |
| Live-drummer drift vs. click grid | `src/analyze/` (`allin1` + `beat_this`) | Emit per-beat & per-bar timestamps + `ibi_std_ms` in `analysis.json`; trigger piecewise beat-synchronous warping when `ibi_std_ms > 12 ms`. |
| Formant-safe pitch & clean transients | `src/render/` (`pyrubberband` / `rubberband-r3`) | Use R3 `--fine -F` for `vocals`, transient-crisp R3 (0 st pitch shift) for `drums`, and beat-map warping for drifting live tracks. |
| Asymmetric mashability & chord fit | `src/arrange/` + `prompts/ARRANGER_PLAYBOOK.md` | Evaluate both `Vocal A + Inst B` and `Vocal B + Inst A` per section; score bar-level chroma fit, not just global key. |
| Wide BPM gaps ($> \pm 10\%$) | `schemas/arrangement.schema.json` + Playbook | Enforce stretch guardrails; use `stretch_mode` (`half_time`/`double_time`), 4:3/3:2 vocal phrase slicing, breakdown loops, echo-outs, or drumless tempo-ramp bridges. |
| ASA & frequency-pocket carving | `clips[].filter` & `clips[].gain_db` | Single active `bass`/`drums` foundation; `highpass_hz` on secondary low-end (`150–250 Hz`) and vocals (`100–130 Hz`); duck backing `other` `-3 to -6 dB` under vocals. |
| Hypermeter & pickups (anacrusis) | `clips[].timeline_start_bar`, `sections[]` | Align 4/8/16-bar hypermetric boundaries; allow fractional pickup entries (e.g., `15.75`) so accented syllables land on Bar 1. |
| Cognitive expectation & dynamics | `sections[].energy`, `fade_in_beats`, `fade_out_beats` | Enforce 7-stage energy arc, call-and-response vocal spacing, and 1–2 beat pre-drop drum mutes before peak choruses. |
| Closed-loop AI-as-a-DAW critique | `src/render/` previews + `src/arrange/` iteration passes | Audition rendered slices + beatgrid/spectrogram plots; patch specific bars/stems surgically across `iteration` passes while preserving `pinned_moments`. |

---

## References

1. **Foscarin, F., Schlüter, J., & Widmer, G. (2024).** *Beat This! Accurate Beat Tracking Without DBN Postprocessing.* Proceedings of the 25th International Society for Music Information Retrieval Conference (ISMIR 2024), arXiv:2407.21658.
2. **Kim, T., & Nam, J. (2023).** *All-In-One Metrical and Functional Structure Analysis with Neighborhood Attentions on Demixed Audio.* IEEE Workshop on Applications of Signal Processing to Audio and Acoustics (WASPAA 2023), arXiv:2307.16425.
3. **Böck, S., Korzeniowski, F., Schlüter, J., Krebs, F., & Widmer, G. (2016).** *madmom: A New Python Audio and Music Signal Processing Library.* ACM International Conference on Multimedia (ACM MM 2016).
4. **McFee, B., et al. (2015).** *librosa: Audio and Music Signal Analysis in Python.* Proceedings of the 14th Python in Science Conference (SciPy 2015); beat tracker based on **Ellis, D. P. W. (2007)**, *Beat Tracking by Dynamic Programming*, Journal of New Music Research, 36(1), 51–60.
5. **Müller, M. (2015).** *Fundamentals of Music Processing: Audio, Analysis, Algorithms, Applications.* Springer (Dynamic Time Warping, beat-synchronous chroma, structural analysis).
6. **Cannam, C. / Breakfast Quay (2022–2024).** *Rubber Band Library v3 (R3 "Finer" Engine & Formant Preservation).* https://breakfastquay.com/rubberband/
7. **Davies, M. E. P., Hamel, P., Yoshii, K., & Goto, M. (2013, 2014).** *AutoMashUpper: An Automatic Multi-Song Mashup System* (ISMIR 2013) & *AutoMashUpper: Automatic Creation of Multi-Song Music Mashups* (*IEEE/ACM Transactions on Audio, Speech, and Language Processing*, 22(12), 1726–1737, Dec. 2014).
8. **Ciranni, R., Mariani, G., Mancusi, M., Postolache, E., Fabbro, G., Rodolà, E., & Cosmo, L. (2024/2025).** *COCOLA: Coherence-Oriented Contrastive Learning of Musical Audio Representations.* arXiv:2404.16969 / IEEE ICASSP 2025.
9. **Delabaere, M., Miqueu, L., Moreno, M., Bigois, G., Duong, H., Fernandez, E., Manent, F., Salgado-Herrera, M., Pasdeloup, B., Farrugia, N., & Marmoret, A. (2025).** *AutoMashup: Automatic Music Mashups Creation.* GRETSI 2025, arXiv:2508.06516.
10. **Bregman, A. S. (1990).** *Auditory Scene Analysis: The Perceptual Organization of Sound.* MIT Press.
11. **Moore, B. C. J. (2012).** *An Introduction to the Psychology of Hearing* (6th ed.). Brill (Critical bands, ERB scale, simultaneous masking).
12. **Lerdahl, F., & Jackendoff, R. (1983).** *A Generative Theory of Tonal Music.* MIT Press; **Rothstein, W. (1989).** *Phrase Rhythm in Tonal Music.* Schirmer Books.
13. **Meyer, L. B. (1956).** *Emotion and Meaning in Music.* University of Chicago Press.
14. **Huron, D. (2006).** *Sweet Anticipation: Music and the Psychology of Expectation.* MIT Press (ITPRA theory & contrastive valence).
15. **Fauconnier, G., & Turner, M. (2002).** *The Way We Think: Conceptual Blending and the Mind's Hidden Complexities.* Basic Books; **Zbikowski, L. M. (2002).** *Conceptualizing Music: Cognitive Structure, Theory, and Analysis.* Oxford University Press.
16. **Berlyne, D. E. (1971).** *Aesthetics and Psychobiology.* Appleton-Century-Crofts (Inverted-U familiarity/novelty Wundt curve).
