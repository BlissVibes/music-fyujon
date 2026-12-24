/**
 * Music Fyujon — Live Stem Mixer, Interactive Bar-Grid Timeline & Blind A/B Studio
 * Zero-build modern ES Module (Web Audio API + HTML5 Canvas)
 */

const DEMO_SLUG = "__demo_teen_titans_rebel_yell__";
const DEFAULT_STEMS = ["vocals", "drums", "bass", "other"];

const STEM_META = {
  vocals: { label: "Vocals", color: "#22d3ee", bg: "rgba(34, 211, 238, 0.22)" },
  drums: { label: "Drums", color: "#f43f8e", bg: "rgba(244, 63, 142, 0.22)" },
  bass: { label: "Bass", color: "#f59e0b", bg: "rgba(245, 158, 11, 0.22)" },
  other: { label: "Other / Gtr", color: "#10b981", bg: "rgba(16, 185, 129, 0.22)" },
  guitar: { label: "Guitar", color: "#10b981", bg: "rgba(16, 185, 129, 0.22)" },
  piano: { label: "Piano", color: "#a78bfa", bg: "rgba(167, 139, 250, 0.22)" },
  instrumental: { label: "Inst", color: "#38bdf8", bg: "rgba(56, 189, 248, 0.22)" },
  full: { label: "Full", color: "#94a3b8", bg: "rgba(148, 163, 184, 0.22)" },
};

const SECTION_COLORS = [
  { match: "intro", bg: "rgba(56, 189, 248, 0.22)", border: "#38bdf8", text: "#bae6fd" },
  { match: "verse", bg: "rgba(167, 139, 250, 0.22)", border: "#a78bfa", text: "#ddd6fe" },
  { match: "hook", bg: "rgba(245, 158, 11, 0.26)", border: "#f59e0b", text: "#fde68a" },
  { match: "chorus", bg: "rgba(245, 158, 11, 0.26)", border: "#f59e0b", text: "#fde68a" },
  { match: "break", bg: "rgba(16, 185, 129, 0.22)", border: "#10b981", text: "#a7f3d0" },
  { match: "drop", bg: "rgba(244, 63, 142, 0.28)", border: "#f43f8e", text: "#fbcfe8" },
  { match: "outro", bg: "rgba(148, 163, 184, 0.2)", border: "#94a3b8", text: "#e2e8f0" },
];

const TRAINING_SENTIMENTS = {
  cooked_gold: {
    label: "OMG I COOKED",
    icon: "🔥",
    color: "#facc15",
    bg: "rgba(250, 204, 21, 0.34)",
    border: "#facc15",
    text: "#fef9c3",
    tint: "rgba(250, 204, 21, 0.1)",
  },
  good: {
    label: "Good",
    icon: "✓",
    color: "#10b981",
    bg: "rgba(16, 185, 129, 0.3)",
    border: "#10b981",
    text: "#d1fae5",
    tint: "rgba(16, 185, 129, 0.08)",
  },
  interesting_good: {
    label: "Interesting +",
    icon: "✦",
    color: "#22d3ee",
    bg: "rgba(34, 211, 238, 0.26)",
    border: "#22d3ee",
    text: "#cffafe",
    tint: "rgba(34, 211, 238, 0.075)",
  },
  interesting: {
    label: "Middle",
    icon: "~",
    color: "#f59e0b",
    bg: "rgba(245, 158, 11, 0.28)",
    border: "#f59e0b",
    text: "#fef3c7",
    tint: "rgba(245, 158, 11, 0.075)",
  },
  interesting_bad: {
    label: "Interesting −",
    icon: "⚠",
    color: "#f97316",
    bg: "rgba(249, 115, 22, 0.3)",
    border: "#f97316",
    text: "#ffedd5",
    tint: "rgba(249, 115, 22, 0.085)",
  },
  bad: {
    label: "Bad",
    icon: "✕",
    color: "#ef4444",
    bg: "rgba(239, 68, 68, 0.3)",
    border: "#ef4444",
    text: "#fee2e2",
    tint: "rgba(239, 68, 68, 0.095)",
  },
};

const TRAINING_REASONS = [
  { key: "bpm_mismatch", label: "BPM mismatch", positive: false },
  { key: "voices_overlap", label: "Voices overlap", positive: false },
  { key: "hard_dropout", label: "Hard dropout", positive: false },
  { key: "changed_too_soon", label: "Changed too soon", positive: false },
  { key: "key_clash", label: "Key clash", positive: false },
  { key: "low_end_clash", label: "Low-end clash", positive: false },
  { key: "vocals_quiet", label: "Vocals quiet", positive: false },
  { key: "vocals_loud", label: "Vocals loud", positive: false },
  { key: "awkward_cut", label: "Awkward cut", positive: false },
  { key: "great_blend", label: "Great blend", positive: true },
  { key: "great_transition", label: "Great transition", positive: true },
];

const TRAINING_REASON_MAP = Object.fromEntries(TRAINING_REASONS.map((r) => [r.key, r]));

function createEmptyTrainingData() {
  return {
    verdict: null,
    reasons: [],
    overall_note: "",
    regions: [],
  };
}

// ===========================================================================
// Helpers (strict case-insensitive normalization)
// ===========================================================================

function norm(val) {
  return String(val ?? "").trim().toLowerCase();
}

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function clamp(val, min, max) {
  return Math.max(min, Math.min(max, val));
}

function dbToGain(db) {
  return Math.pow(10, Number(db || 0) / 20);
}

function gainToDb(g) {
  if (g <= 0.0001) return "-∞ dB";
  const db = 20 * Math.log10(g);
  return `${db >= 0 ? "+" : ""}${db.toFixed(1)} dB`;
}

function gainToSliderDb(g) {
  if (g <= 0.0001) return -48;
  return clamp(20 * Math.log10(g), -48, 10);
}

function openInlineDbEditor(labelEl, currentDb, { min = -48, max = 10, onCommit } = {}) {
  if (!labelEl || labelEl.querySelector(".lane-vol-db-input")) return;
  const origText = labelEl.textContent;
  const input = document.createElement("input");
  input.type = "text";
  input.className = "lane-vol-db-input";
  input.value = currentDb <= min && min === -48 ? "-inf" : Number(currentDb).toFixed(1);
  input.setAttribute("aria-label", `Enter gain in dB (${min} to ${max})`);

  let finished = false;
  const restore = () => {
    if (input.parentNode === labelEl) {
      labelEl.removeChild(input);
    }
    labelEl.textContent = origText;
  };
  const commit = () => {
    if (finished) return;
    finished = true;
    const raw = String(input.value || "").trim().toLowerCase().replace(/db$/i, "").trim();
    if (raw === "-inf" || raw === "-∞" || raw === "mute") {
      if (typeof onCommit === "function") onCommit(min);
      return;
    }
    const parsed = parseFloat(raw.replace(/^\+/, ""));
    if (!Number.isFinite(parsed)) {
      restore();
      return;
    }
    const clamped = clamp(parsed, min, max);
    if (typeof onCommit === "function") onCommit(clamped);
  };
  const cancel = () => {
    if (finished) return;
    finished = true;
    restore();
  };

  input.addEventListener("pointerdown", (e) => e.stopPropagation());
  input.addEventListener("click", (e) => e.stopPropagation());
  input.addEventListener("dblclick", (e) => e.stopPropagation());
  input.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancel();
    }
  });
  input.addEventListener("blur", commit);

  labelEl.textContent = "";
  labelEl.appendChild(input);
  input.focus();
  input.select();
}

function laneKey(trackId, stem) {
  return `${norm(trackId)}::${norm(stem)}`;
}

function getStemStyle(stem) {
  return STEM_META[norm(stem)] || { label: stem, color: "#38bdf8", bg: "rgba(56,189,248,0.22)" };
}

function getSectionStyle(name) {
  const lower = norm(name);
  for (const entry of SECTION_COLORS) {
    if (lower.includes(entry.match)) return entry;
  }
  return { bg: "rgba(34, 211, 238, 0.18)", border: "#22d3ee", text: "#cffafe" };
}

function scrubModelMentions(text) {
  if (!text) return "";
  return text.replace(/\b(gemini|chatgpt|openai|gpt-[0-9a-z.-]+|claude|codex)\b/gi, "[AI Model]");
}

function formatTime(sec) {
  const safe = Math.max(0, sec);
  const mins = Math.floor(safe / 60);
  const rem = safe - mins * 60;
  const whole = Math.floor(rem);
  const tenths = Math.floor((rem - whole) * 10);
  return `${String(mins).padStart(2, "0")}:${String(whole).padStart(2, "0")}.${tenths}`;
}

function formatBarBeat(barFloat) {
  const safe = Math.max(0, barFloat);
  const bar = Math.floor(safe) + 1;
  const beat = Math.floor((safe - Math.floor(safe)) * 4) + 1;
  return `${String(bar).padStart(2, "0")}:${beat}`;
}

function midiToFreq(midi) {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

const TRACK_RIBBON_COLORS = [
  { fill: "rgba(34, 211, 238, 0.78)", stroke: "#22d3ee", text: "#67e8f9" },
  { fill: "rgba(244, 63, 142, 0.78)", stroke: "#f43f8e", text: "#f9a8d4" },
  { fill: "rgba(245, 158, 11, 0.78)", stroke: "#f59e0b", text: "#fcd34d" },
  { fill: "rgba(16, 185, 129, 0.78)", stroke: "#10b981", text: "#6ee7b7" },
];

function evalGainCurveDb(clip, barOffset) {
  const curve = clip.gain_curve;
  if (!Array.isArray(curve) || curve.length === 0) return 0;
  const dur = Math.max(0.1, Number(clip.timeline_duration_bars || 1));
  const pts = curve
    .filter((p) => p && typeof p === "object")
    .map((p) => ({
      x: clamp(Number(p.bar_offset ?? 0), 0, dur),
      y: clamp(Number(p.gain_db ?? 0), -60, 12),
    }))
    .sort((a, b) => a.x - b.x);
  if (pts.length === 0) return 0;
  if (pts[0].x > 0.0001) pts.unshift({ x: 0, y: pts.length > 1 ? 0 : pts[0].y });
  if (pts[pts.length - 1].x < dur - 0.0001) pts.push({ x: dur, y: pts.length === 1 ? pts[0].y : 0 });

  const x = clamp(barOffset, 0, dur);
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    if (x >= a.x && x <= b.x) {
      const span = Math.max(0.0001, b.x - a.x);
      const t = (x - a.x) / span;
      const smooth = 0.5 * (1 - Math.cos(Math.PI * t));
      return a.y + (b.y - a.y) * smooth;
    }
  }
  return pts[pts.length - 1].y;
}

function evalClipEnvelopeLinear(clip, barPos) {
  const start = Number(clip.timeline_start_bar || 0);
  const dur = Math.max(0.1, Number(clip.timeline_duration_bars || 1));
  const end = start + dur;
  if (barPos < start || barPos > end) return 0;

  let gain = dbToGain(Number(clip.gain_db || 0) + evalGainCurveDb(clip, barPos - start));
  const beatsIn = (barPos - start) * 4;
  const beatsOut = (end - barPos) * 4;
  const fi = Math.max(0.05, Number(clip.fade_in_beats || 0));
  const rawFo = Number(clip.fade_out_beats || 0);
  const fo = rawFo > 0 ? rawFo : clip.hard_cut ? 0.02 : 0.4;

  if (beatsIn < fi) {
    gain *= 0.5 * (1 - Math.cos((Math.PI * clamp(beatsIn / fi, 0, 1))));
  }
  if (beatsOut < fo) {
    gain *= 0.5 * (1 - Math.cos((Math.PI * clamp(beatsOut / fo, 0, 1))));
  }
  return gain;
}

const KF_DB_MIN = -36;
const KF_DB_MAX = 6;
const KF_Y_TOP = 12;
const KF_Y_BOT = 88;

function kfDbToPctY(db) {
  const clamped = clamp(Number(db || 0), KF_DB_MIN, KF_DB_MAX);
  const frac = (KF_DB_MAX - clamped) / (KF_DB_MAX - KF_DB_MIN);
  return KF_Y_TOP + frac * (KF_Y_BOT - KF_Y_TOP);
}

function kfPctYToDb(pctY) {
  const frac = clamp((pctY - KF_Y_TOP) / (KF_Y_BOT - KF_Y_TOP), 0, 1);
  const raw = KF_DB_MAX - frac * (KF_DB_MAX - KF_DB_MIN);
  return Math.round(raw * 2) / 2;
}

function normalizeGainCurve(clip) {
  if (!Array.isArray(clip.gain_curve) || clip.gain_curve.length === 0) {
    delete clip.gain_curve;
    return [];
  }
  const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
  const cleaned = clip.gain_curve
    .filter((p) => p && typeof p === "object")
    .map((p) => ({
      bar_offset: Math.round(clamp(Number(p.bar_offset ?? 0), 0, dur) * 100) / 100,
      gain_db: Math.round(clamp(Number(p.gain_db ?? 0), KF_DB_MIN, KF_DB_MAX) * 2) / 2,
    }))
    .sort((a, b) => a.bar_offset - b.bar_offset);
  if (cleaned.length === 0) {
    delete clip.gain_curve;
    return [];
  }
  clip.gain_curve = cleaned;
  return cleaned;
}

function computeClipPlaybackRate(clip, arr, bufferDuration = null) {
  const bpm = Number(arr?.master?.bpm || 128);
  const secPerBar = (60 / bpm) * 4;
  const clipDur = Math.max(0.1, Number(clip?.timeline_duration_bars || 1));
  const clipTargetSec = Math.max(0.05, clipDur * secPerBar);

  const durLimit = bufferDuration != null
    ? bufferDuration
    : getStemDurationSec(clip.track_id, clip.stem, clip);
  const srcStart = Math.max(0, Number(clip.source_start_sec || 0));
  const rawEnd = Number(clip.source_end_sec || durLimit);
  const srcEnd = Math.min(durLimit, rawEnd > srcStart ? rawEnd : durLimit);
  const srcSpanSec = Math.max(0.05, srcEnd - srcStart);

  const trackMeta = (arr?.tracks || []).find((t) => norm(t.track_id) === norm(clip.track_id));
  const sourceBpm = Number(trackMeta?.source_bpm || bpm);
  const cStretch = norm(clip.stretch_mode || trackMeta?.stretch_mode || "normal");
  const isLooped = Boolean(clip.loop);

  if (cStretch === "fit_to_clip" && !isLooped) {
    return clamp(srcSpanSec / clipTargetSec, 0.5, 2.0);
  }
  if (cStretch === "metric_4_3") {
    const effSourceBpm = Math.max(20, sourceBpm * (4 / 3));
    return clamp(bpm / effSourceBpm, 0.5, 2.0);
  }
  const modeMult = cStretch === "half_time" ? 0.5 : cStretch === "double_time" ? 2.0 : 1.0;
  const effSourceBpm = Math.max(20, sourceBpm * modeMult);
  let rate = clamp(bpm / effSourceBpm, 0.5, 2.0);
  if (!isLooped && cStretch === "normal") {
    const directRate = srcSpanSec / clipTargetSec;
    if (directRate >= 0.5 && directRate <= 2.0 && Math.abs(directRate - rate) > 0.015) {
      rate = directRate;
    }
  }
  return rate;
}

let floatingReadoutEl = null;
function showFloatingReadout(clientX, clientY, text) {
  if (!floatingReadoutEl) {
    floatingReadoutEl = document.createElement("div");
    floatingReadoutEl.className = "daw-floating-readout";
    document.body.appendChild(floatingReadoutEl);
  }
  floatingReadoutEl.textContent = text;
  floatingReadoutEl.style.left = `${Math.round(clientX + 12)}px`;
  floatingReadoutEl.style.top = `${Math.round(Math.max(8, clientY - 28))}px`;
  floatingReadoutEl.style.display = "block";
}

function hideFloatingReadout() {
  if (floatingReadoutEl) {
    floatingReadoutEl.style.display = "none";
  }
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

// ===========================================================================
// Built-In Interactive Demo Data: Teen Titans × Rebel Yell (166 BPM, B minor / 10A)
// ===========================================================================

function createDemoProject() {
  const tracks = [
    {
      track_id: "track_a",
      title: "Teen Titans Theme",
      artist: "Puffy AmiYumi",
      source_bpm: 166,
      source_key: "B minor",
      source_camelot: "10A",
      pitch_shift_semitones: 0,
      stretch_mode: "normal",
    },
    {
      track_id: "track_b",
      title: "Rebel Yell",
      artist: "Billy Idol",
      source_bpm: 166,
      source_key: "B minor",
      source_camelot: "10A",
      pitch_shift_semitones: 0,
      stretch_mode: "normal",
    },
  ];

  const mixA = {
    schema_version: "0.1.0",
    project_name: "Teen Titans × Rebel Yell (Demo)",
    iteration: 1,
    generator: {
      provider: "gemini",
      model: "gemini-2.5-pro",
      notes:
        "Built around the shared 166 BPM B-minor (10A) energy pocket. Opens with Rebel Yell's iconic chugging guitar riff to establish tension, drops Teen Titans vocals cleanly over Billy Idol's driving bass & drums (with 140Hz HPF on overlapping guitars), peaks with a dual-vocal Hook Blend at bars 17–25, and resets via a 4-bar looped guitar breakdown before the final Drop.",
    },
    master: { bpm: 166, key: "B minor", camelot: "10A", time_signature: "4/4", total_bars: 40 },
    tracks,
    sections: [
      { name: "Intro · Riff Lock", start_bar: 0, end_bar: 8, energy: 0.48, blend_note: "Rebel Yell guitar riff + Titans drum fill pickup at bar 7." },
      { name: "Verse · Titans over Idol", start_bar: 8, end_bar: 16, energy: 0.74, blend_note: "Teen Titans lead vocals ride Rebel Yell's rock rhythm section." },
      { name: "Hook Blend · Anthem Clash", start_bar: 16, end_bar: 24, energy: 0.94, blend_note: "Call-and-response vocal hooks with stacked power chords and snare punch." },
      { name: "Breakdown · Guitar Loop", start_bar: 24, end_bar: 28, energy: 0.52, blend_note: "Drums drop out; 2-bar Rebel Yell riff loops under filtered Titans chant." },
      { name: "Final Drop · Full Ignition", start_bar: 28, end_bar: 36, energy: 1.0, blend_note: "Maximum energy: dual vocals, Titans kick/snare snap + Idol bass drive." },
      { name: "Outro · Tag", start_bar: 36, end_bar: 40, energy: 0.42, blend_note: "Clean 4-bar riff ride-out with gentle fade." },
    ],
    clips: [
      // Track A: Teen Titans
      { clip_id: "a_voc_1", track_id: "track_a", stem: "vocals", timeline_start_bar: 8, timeline_duration_bars: 8, source_start_sec: 11.5, source_end_sec: 23.0, loop: false, gain_db: 1.5, fade_in_beats: 1, fade_out_beats: 1, filter: { highpass_hz: 140 }, visual_priority: 9, visual_mode: "fullscreen", rationale: "Titans chorus lead sits right above Rebel Yell's bass & guitar pocket." },
      { clip_id: "a_voc_2", track_id: "track_a", stem: "vocals", timeline_start_bar: 16, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: true, gain_db: 2.0, fade_in_beats: 0.5, fade_out_beats: 1, filter: { highpass_hz: 180 }, visual_priority: 10, visual_mode: "split_screen", rationale: "Anthem hook trades bars with Rebel Yell chorus shout." },
      { clip_id: "a_voc_3", track_id: "track_a", stem: "vocals", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: 2.5, fade_in_beats: 0, fade_out_beats: 2, filter: { highpass_hz: 140 }, visual_priority: 9, visual_mode: "split_screen", rationale: "Full-throttle finale hook." },
      { clip_id: "a_drm_1", track_id: "track_a", stem: "drums", timeline_start_bar: 4, timeline_duration_bars: 4, source_start_sec: 5.8, source_end_sec: 11.5, loop: false, gain_db: -2.0, fade_in_beats: 4, fade_out_beats: 0, filter: { highpass_hz: 240 }, visual_priority: 4, visual_mode: "auto", rationale: "High-passed punk hi-hat & snare build into Verse." },
      { clip_id: "a_drm_2", track_id: "track_a", stem: "drums", timeline_start_bar: 16, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: 0.5, fade_in_beats: 0, fade_out_beats: 1, filter: {}, visual_priority: 5, visual_mode: "auto", rationale: "Swap to crisp pop-punk drum punch for the Hook Blend." },
      { clip_id: "a_drm_3", track_id: "track_a", stem: "drums", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: 1.0, fade_in_beats: 0, fade_out_beats: 2, filter: {}, visual_priority: 5, visual_mode: "auto", rationale: "Energetic punk kit anchors the Final Drop." },
      { clip_id: "a_bas_1", track_id: "track_a", stem: "bass", timeline_start_bar: 16, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: -1.0, fade_in_beats: 1, fade_out_beats: 1, filter: {}, visual_priority: 3, visual_mode: "auto", rationale: "B-G-D-A pop-punk bass lift lifts the hook harmony." },
      { clip_id: "a_oth_1", track_id: "track_a", stem: "other", timeline_start_bar: 16, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: -1.5, fade_in_beats: 1, fade_out_beats: 1, filter: { highpass_hz: 180 }, visual_priority: 6, visual_mode: "auto", rationale: "Bright power chords widen the stereo hook." },
      { clip_id: "a_oth_2", track_id: "track_a", stem: "other", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: -0.5, fade_in_beats: 0, fade_out_beats: 4, filter: { highpass_hz: 160 }, visual_priority: 6, visual_mode: "auto", rationale: "Layered power chords in the climax." },

      // Track B: Rebel Yell
      { clip_id: "b_voc_1", track_id: "track_b", stem: "vocals", timeline_start_bar: 18, timeline_duration_bars: 6, source_start_sec: 46.0, source_end_sec: 54.6, loop: false, gain_db: 0.5, fade_in_beats: 1, fade_out_beats: 1, filter: { highpass_hz: 160 }, visual_priority: 9, visual_mode: "pip", rationale: "Billy Idol chorus replies in the pocket between Titans lines." },
      { clip_id: "b_voc_2", track_id: "track_b", stem: "vocals", timeline_start_bar: 24, timeline_duration_bars: 4, source_start_sec: 46.0, source_end_sec: 51.8, loop: true, gain_db: -0.5, fade_in_beats: 1, fade_out_beats: 2, filter: { highpass_hz: 320 }, visual_priority: 8, visual_mode: "fullscreen", rationale: "Filtered 'More! More! More!' chant builds tension before bar 29." },
      { clip_id: "b_voc_3", track_id: "track_b", stem: "vocals", timeline_start_bar: 30, timeline_duration_bars: 6, source_start_sec: 46.0, source_end_sec: 54.6, loop: false, gain_db: 1.0, fade_in_beats: 0.5, fade_out_beats: 2, filter: { highpass_hz: 160 }, visual_priority: 9, visual_mode: "split_screen", rationale: "Dual-anthem vocal climax." },
      { clip_id: "b_drm_1", track_id: "track_b", stem: "drums", timeline_start_bar: 0, timeline_duration_bars: 16, source_start_sec: 0.0, source_end_sec: 23.0, loop: false, gain_db: 0.0, fade_in_beats: 2, fade_out_beats: 1, filter: {}, visual_priority: 5, visual_mode: "auto", rationale: "80s arena drums lock the first 16 bars." },
      { clip_id: "b_bas_1", track_id: "track_b", stem: "bass", timeline_start_bar: 8, timeline_duration_bars: 8, source_start_sec: 11.5, source_end_sec: 23.0, loop: false, gain_db: 0.5, fade_in_beats: 1, fade_out_beats: 1, filter: {}, visual_priority: 3, visual_mode: "auto", rationale: "Relentless octave rock bass under Titans verse." },
      { clip_id: "b_bas_2", track_id: "track_b", stem: "bass", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 11.5, source_end_sec: 23.0, loop: false, gain_db: 1.0, fade_in_beats: 0, fade_out_beats: 2, filter: {}, visual_priority: 3, visual_mode: "auto", rationale: "Single bass source in drop avoids low-end phase mud." },
      { clip_id: "b_oth_1", track_id: "track_b", stem: "other", timeline_start_bar: 0, timeline_duration_bars: 16, source_start_sec: 0.0, source_end_sec: 23.0, loop: true, gain_db: 0.5, fade_in_beats: 1, fade_out_beats: 1, filter: {}, visual_priority: 8, visual_mode: "fullscreen", rationale: "Signature chugging Rebel Yell guitar riff opens the mashup." },
      { clip_id: "b_oth_2", track_id: "track_b", stem: "other", timeline_start_bar: 24, timeline_duration_bars: 16, source_start_sec: 0.0, source_end_sec: 11.5, loop: true, gain_db: 1.0, fade_in_beats: 0.5, fade_out_beats: 6, filter: { highpass_hz: 120 }, visual_priority: 7, visual_mode: "auto", rationale: "Looped guitar riff carries breakdown through finale and outro." },
    ],
  };

  const mixB = {
    schema_version: "0.1.0",
    project_name: "Teen Titans × Rebel Yell (Demo)",
    iteration: 1,
    generator: {
      provider: "chatgpt",
      model: "gpt-5-codex",
      notes:
        "High-velocity club/festival flip. Flips the lead perspective early: Teen Titans drums & power chords hit at bar 1 while Billy Idol's gritty vocal verse cuts straight over the punk groove (bars 9–17), followed by rapid 4-bar vocal handoffs in the Hook Blend and an explosive double-layered Super Drop.",
    },
    master: { bpm: 166, key: "B minor", camelot: "10A", time_signature: "4/4", total_bars: 40 },
    tracks,
    sections: [
      { name: "Intro · Punk Launch", start_bar: 0, end_bar: 8, energy: 0.65, blend_note: "Teen Titans punk kit + Rebel Yell guitar stabs right out of the gate." },
      { name: "Verse · Idol over Titans", start_bar: 8, end_bar: 16, energy: 0.82, blend_note: "Flipped vocal polarity: Rebel Yell vocals ride Titans bass & drums." },
      { name: "Hook Blend · Rapid Cuts", start_bar: 16, end_bar: 24, energy: 0.95, blend_note: "4-bar alternating lead hooks with alternating drum fills." },
      { name: "Build · Filter Tension", start_bar: 24, end_bar: 28, energy: 0.6, blend_note: "High-passed percussion + looping Titans riff build." },
      { name: "Super Drop · Maximum Clash", start_bar: 28, end_bar: 36, energy: 1.0, blend_note: "Both hooks stacked over Idol arena drums and Titans chords." },
      { name: "Outro · Hard Cut", start_bar: 36, end_bar: 40, energy: 0.38, blend_note: "Stripped back drums + vocal echo out." },
    ],
    clips: [
      // Track A
      { clip_id: "b_a_voc_1", track_id: "track_a", stem: "vocals", timeline_start_bar: 16, timeline_duration_bars: 4, source_start_sec: 11.5, source_end_sec: 17.3, loop: false, gain_db: 2.0, fade_in_beats: 0, fade_out_beats: 0.5, filter: { highpass_hz: 150 }, visual_priority: 10, visual_mode: "fullscreen", rationale: "Tight 4-bar Titans hook burst." },
      { clip_id: "b_a_voc_2", track_id: "track_a", stem: "vocals", timeline_start_bar: 24, timeline_duration_bars: 12, source_start_sec: 23.0, source_end_sec: 34.5, loop: true, gain_db: 2.0, fade_in_beats: 2, fade_out_beats: 2, filter: { highpass_hz: 160 }, visual_priority: 9, visual_mode: "split_screen", rationale: "Builds through bar 25 into full drop payoff." },
      { clip_id: "b_a_drm_1", track_id: "track_a", stem: "drums", timeline_start_bar: 0, timeline_duration_bars: 16, source_start_sec: 0.0, source_end_sec: 23.0, loop: false, gain_db: 0.5, fade_in_beats: 0, fade_out_beats: 1, filter: {}, visual_priority: 6, visual_mode: "auto", rationale: "Immediate high-energy punk drum intro." },
      { clip_id: "b_a_drm_2", track_id: "track_a", stem: "drums", timeline_start_bar: 24, timeline_duration_bars: 4, source_start_sec: 5.8, source_end_sec: 11.5, loop: true, gain_db: -1.5, fade_in_beats: 1, fade_out_beats: 0, filter: { highpass_hz: 280 }, visual_priority: 4, visual_mode: "auto", rationale: "High-passed build drums before drop." },
      { clip_id: "b_a_bas_1", track_id: "track_a", stem: "bass", timeline_start_bar: 8, timeline_duration_bars: 16, source_start_sec: 11.5, source_end_sec: 34.5, loop: false, gain_db: 0.5, fade_in_beats: 0.5, fade_out_beats: 1, filter: {}, visual_priority: 3, visual_mode: "auto", rationale: "Bouncy Titans bassline drives Idol's vocal." },
      { clip_id: "b_a_oth_1", track_id: "track_a", stem: "other", timeline_start_bar: 0, timeline_duration_bars: 8, source_start_sec: 0.0, source_end_sec: 11.5, loop: true, gain_db: -0.5, fade_in_beats: 0, fade_out_beats: 1, filter: { highpass_hz: 140 }, visual_priority: 7, visual_mode: "fullscreen", rationale: "Instant cartoon-punk chord hook." },
      { clip_id: "b_a_oth_2", track_id: "track_a", stem: "other", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: 0.0, fade_in_beats: 0, fade_out_beats: 2, filter: { highpass_hz: 140 }, visual_priority: 6, visual_mode: "auto", rationale: "Power-chord wall in the Super Drop." },

      // Track B
      { clip_id: "b_b_voc_1", track_id: "track_b", stem: "vocals", timeline_start_bar: 8, timeline_duration_bars: 8, source_start_sec: 11.5, source_end_sec: 23.0, loop: false, gain_db: 1.5, fade_in_beats: 0.5, fade_out_beats: 1, filter: { highpass_hz: 150 }, visual_priority: 10, visual_mode: "fullscreen", rationale: "Rebel Yell verse vocal flipped onto Titans backing." },
      { clip_id: "b_b_voc_2", track_id: "track_b", stem: "vocals", timeline_start_bar: 20, timeline_duration_bars: 4, source_start_sec: 46.0, source_end_sec: 51.8, loop: false, gain_db: 1.5, fade_in_beats: 0, fade_out_beats: 1, filter: { highpass_hz: 150 }, visual_priority: 10, visual_mode: "fullscreen", rationale: "Answers the Titans 4-bar burst cleanly." },
      { clip_id: "b_b_voc_3", track_id: "track_b", stem: "vocals", timeline_start_bar: 28, timeline_duration_bars: 10, source_start_sec: 46.0, source_end_sec: 57.5, loop: false, gain_db: 1.5, fade_in_beats: 0, fade_out_beats: 4, filter: { highpass_hz: 150 }, visual_priority: 9, visual_mode: "split_screen", rationale: "Sustained rock chorus carries drop into outro echo." },
      { clip_id: "b_b_drm_1", track_id: "track_b", stem: "drums", timeline_start_bar: 16, timeline_duration_bars: 8, source_start_sec: 23.0, source_end_sec: 34.5, loop: false, gain_db: 0.5, fade_in_beats: 0, fade_out_beats: 1, filter: {}, visual_priority: 5, visual_mode: "auto", rationale: "Heavy 80s gated snare anchors the hook." },
      { clip_id: "b_b_drm_2", track_id: "track_b", stem: "drums", timeline_start_bar: 28, timeline_duration_bars: 12, source_start_sec: 23.0, source_end_sec: 40.3, loop: false, gain_db: 1.0, fade_in_beats: 0, fade_out_beats: 6, filter: {}, visual_priority: 5, visual_mode: "auto", rationale: "Arena drum drive through the finale." },
      { clip_id: "b_b_bas_1", track_id: "track_b", stem: "bass", timeline_start_bar: 28, timeline_duration_bars: 8, source_start_sec: 11.5, source_end_sec: 23.0, loop: false, gain_db: 1.5, fade_in_beats: 0, fade_out_beats: 2, filter: {}, visual_priority: 3, visual_mode: "auto", rationale: "Deep octave bass hits on bar 29 drop." },
      { clip_id: "b_b_oth_1", track_id: "track_b", stem: "other", timeline_start_bar: 4, timeline_duration_bars: 12, source_start_sec: 0.0, source_end_sec: 17.3, loop: true, gain_db: -0.5, fade_in_beats: 2, fade_out_beats: 1, filter: { highpass_hz: 160 }, visual_priority: 7, visual_mode: "pip", rationale: "Chugging riff weaves under the flipped verse." },
      { clip_id: "b_b_oth_2", track_id: "track_b", stem: "other", timeline_start_bar: 20, timeline_duration_bars: 16, source_start_sec: 0.0, source_end_sec: 11.5, loop: true, gain_db: 0.5, fade_in_beats: 0.5, fade_out_beats: 4, filter: { highpass_hz: 120 }, visual_priority: 7, visual_mode: "auto", rationale: "Guitar riff returns at bar 21 and rides to the end." },
    ],
  };

  return {
    slug: DEMO_SLUG,
    name: "Interactive Demo: Teen Titans × Rebel Yell (Synth Preview)",
    isDemo: true,
    stems: {},
    stems_list: [],
    blind_ab: [
      { blind_id: "mix_a", label: "Mix A", arrangement_id: "demo_gemini_v1", provider: "gemini", model: "gemini-2.5-pro", iteration: 1 },
      { blind_id: "mix_b", label: "Mix B", arrangement_id: "demo_chatgpt_v1", provider: "chatgpt", model: "gpt-5-codex", iteration: 1 },
    ],
    arrangementsMap: {
      mix_a: mixA,
      mix_b: mixB,
    },
    pinned_moments: [
      {
        moment_id: "pin_demo_1",
        track_id: "track_b",
        label: "Loop Rebel Yell guitar riff under Titans chorus",
        stems: ["vocals", "other"],
        start_bar: 8,
        end_bar: 16,
        source_start_sec: 11.5,
        source_end_sec: 23.0,
        pinned_by: "user",
        notes: "Love the tension here — keep Idol guitar chug locked tightly under Teen Titans lead.",
      },
    ],
  };
}

// ===========================================================================
// Web Audio Live Stem Mixer + Procedural Musical Synth Engine
// ===========================================================================

class FyujonAudioEngine {
  constructor(getState) {
    this.getState = getState;
    this.ctx = null;
    this.masterGain = null;
    this.compressor = null;
    this.analyser = null;
    this.meterData = null;

    this.laneNodes = new Map(); // laneKey -> { input, hpf, gain }
    this.stemBuffers = new Map(); // laneKey -> AudioBuffer (active project stems)
    this.stemCache = new Map(); // `${norm(slug)}::${laneKey}` -> AudioBuffer (LRU max 24)
    this.maxStemCacheSize = 24;
    this._loadToken = 0;
    this._abortController = null;
    this.activeSources = new Set();

    this.isPlaying = false;
    this.playheadBar = 0; // 0-indexed bar float
    this.lastStepBar = -1;
    this.schedulerTimer = null;
    this.lastTickTime = 0;
    this.noiseBuffer = null;
  }

  ensureContext() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AudioCtx();

      this.compressor = this.ctx.createDynamicsCompressor();
      this.compressor.threshold.value = -10;
      this.compressor.knee.value = 12;
      this.compressor.ratio.value = 4;
      this.compressor.attack.value = 0.004;
      this.compressor.release.value = 0.14;

      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = 0.85;

      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 256;
      this.meterData = new Uint8Array(this.analyser.frequencyBinCount);

      this.compressor.connect(this.masterGain);
      this.masterGain.connect(this.analyser);
      this.analyser.connect(this.ctx.destination);

      this.noiseBuffer = this._createNoiseBuffer();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume();
    }
  }

  _createNoiseBuffer() {
    const length = this.ctx.sampleRate * 0.5;
    const buffer = this.ctx.createBuffer(1, length, this.ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < length; i++) {
      data[i] = Math.random() * 2 - 1;
    }
    return buffer;
  }

  ensureLane(key) {
    this.ensureContext();
    const k = norm(key);
    if (!this.laneNodes.has(k)) {
      const hpf = this.ctx.createBiquadFilter();
      hpf.type = "highpass";
      hpf.frequency.value = 18; // effectively bypassed until HPF enabled
      hpf.Q.value = 0.707;

      const gain = this.ctx.createGain();
      gain.gain.value = 1.0;

      hpf.connect(gain);
      gain.connect(this.compressor);

      this.laneNodes.set(k, { input: hpf, hpf, gain });
    }
    return this.laneNodes.get(k);
  }

  syncMixerNodes() {
    if (!this.ctx) return;
    const state = this.getState();
    const lanes = state.mixer;
    const anySolo = Object.values(lanes).some((m) => m.solo);
    const now = this.ctx.currentTime;

    for (const [key, cfg] of Object.entries(lanes)) {
      const node = this.ensureLane(key);
      const audible = anySolo ? cfg.solo && !cfg.mute : !cfg.mute;
      const targetGain = audible ? cfg.volume : 0;
      const targetFreq = cfg.hpf ? 140 : 18;
      node.gain.gain.setTargetAtTime(targetGain, now, 0.015);
      node.hpf.frequency.setTargetAtTime(targetFreq, now, 0.015);
    }
  }

  resetActiveStems() {
    this._loadToken += 1;
    if (this._abortController) {
      this._abortController.abort();
      this._abortController = null;
    }
    this.stemBuffers.clear();
  }

  _getCachedStem(cacheKey) {
    if (!this.stemCache.has(cacheKey)) return null;
    const buf = this.stemCache.get(cacheKey);
    this.stemCache.delete(cacheKey);
    this.stemCache.set(cacheKey, buf);
    return buf;
  }

  _setCachedStem(cacheKey, buffer) {
    if (!buffer) return;
    if (this.stemCache.has(cacheKey)) {
      this.stemCache.delete(cacheKey);
    }
    this.stemCache.set(cacheKey, buffer);
    while (this.stemCache.size > this.maxStemCacheSize) {
      const oldestKey = this.stemCache.keys().next().value;
      this.stemCache.delete(oldestKey);
    }
  }

  async loadRealStems(slug, stemsGrouped, arrangements = [], options = {}) {
    const { onProgress, onStemReady, onComplete } = options;
    const token = ++this._loadToken;
    if (this._abortController) {
      this._abortController.abort();
      this._abortController = null;
    }
    this.stemBuffers.clear();

    if (!stemsGrouped || typeof stemsGrouped !== "object") {
      onComplete?.(0);
      return 0;
    }

    // Collect stems actually referenced in loaded arrangements (+ default 4-stem core)
    const referencedStems = new Set(DEFAULT_STEMS.map(norm));
    for (const arr of arrangements || []) {
      for (const clip of arr?.clips || []) {
        if (clip?.stem) {
          referencedStems.add(norm(clip.stem));
        }
      }
    }

    const slugNorm = norm(slug);
    const cachedHits = [];
    const toFetch = [];

    for (const [trackId, stemMap] of Object.entries(stemsGrouped)) {
      for (const [stemName, info] of Object.entries(stemMap || {})) {
        const fetchUrl = info?.web_url || info?.url;
        if (!fetchUrl) continue;
        const sNorm = norm(stemName);
        if (!referencedStems.has(sNorm)) continue;

        const lKey = laneKey(trackId, sNorm);
        const cKey = `${slugNorm}::${lKey}`;
        const cached = this._getCachedStem(cKey);
        if (cached) {
          this.stemBuffers.set(lKey, cached);
          cachedHits.push({ lKey, trackId: norm(trackId), stem: sNorm, buffer: cached });
        } else {
          toFetch.push({ lKey, cKey, fetchUrl, trackId: norm(trackId), stem: sNorm });
        }
      }
    }

    for (const hit of cachedHits) {
      onStemReady?.(hit.lKey, hit.trackId, hit.stem, hit.buffer);
    }

    const total = cachedHits.length + toFetch.length;
    if (toFetch.length === 0) {
      if (this.isPlaying && cachedHits.length > 0) {
        this.onArrangementSwapped();
      }
      onComplete?.(cachedHits.length);
      return cachedHits.length;
    }

    this.ensureContext();
    const controller = new AbortController();
    this._abortController = controller;

    let loaded = cachedHits.length;
    onProgress?.(loaded, total);

    const tasks = toFetch.map((item) =>
      fetch(item.fetchUrl, { signal: controller.signal })
        .then((r) => (r.ok ? r.arrayBuffer() : null))
        .then((buf) => {
          if (!buf || token !== this._loadToken) return null;
          return this.ctx.decodeAudioData(buf);
        })
        .then((decoded) => {
          if (!decoded || token !== this._loadToken) return;
          this._setCachedStem(item.cKey, decoded);
          this.stemBuffers.set(item.lKey, decoded);
          loaded += 1;
          onProgress?.(loaded, total);
          onStemReady?.(item.lKey, item.trackId, item.stem, decoded);
          if (this.isPlaying && token === this._loadToken) {
            this.onArrangementSwapped();
          }
        })
        .catch(() => {})
    );

    await Promise.all(tasks);
    if (this._abortController === controller) {
      this._abortController = null;
    }
    if (token !== this._loadToken) return 0;
    onComplete?.(this.stemBuffers.size);
    return this.stemBuffers.size;
  }

  hasRealStems() {
    return this.stemBuffers.size > 0;
  }

  start() {
    this.ensureContext();
    this.syncMixerNodes();
    if (this.isPlaying) return;
    this.isPlaying = true;
    this.lastTickTime = this.ctx.currentTime;
    this.lastStepBar = -1;

    // Trigger real stem buffers if available
    if (this.hasRealStems()) {
      this._scheduleRealClipsFromPlayhead();
    }

    this.schedulerTimer = window.setInterval(() => this._tick(), 25);
  }

  pause() {
    this.isPlaying = false;
    if (this.schedulerTimer) {
      clearInterval(this.schedulerTimer);
      this.schedulerTimer = null;
    }
    this._stopAllActiveSources();
  }

  stop(resetToZero = false) {
    this.pause();
    const state = this.getState();
    this.playheadBar = !resetToZero && state.loopEnabled ? state.loopStartBar : 0;
    this.lastStepBar = -1;
  }

  seek(barFloat) {
    const state = this.getState();
    const totalBars = state.arrangement?.master?.total_bars || 40;
    this.playheadBar = clamp(barFloat, 0, totalBars);
    this.lastStepBar = -1;
    if (this.isPlaying && this.hasRealStems()) {
      this._stopAllActiveSources();
      this._scheduleRealClipsFromPlayhead();
    }
  }

  onArrangementSwapped() {
    if (this.isPlaying && this.hasRealStems()) {
      this._stopAllActiveSources();
      this._scheduleRealClipsFromPlayhead();
    }
  }

  _stopAllActiveSources() {
    for (const src of this.activeSources) {
      try {
        src.stop();
        src.disconnect();
      } catch {
        // already stopped
      }
    }
    this.activeSources.clear();
  }

  _tick() {
    if (!this.isPlaying || !this.ctx) return;
    const state = this.getState();
    const arr = state.arrangement;
    if (!arr) return;

    const bpm = Number(arr.master?.bpm || 128);
    const secPerBar = (60 / bpm) * 4;
    const now = this.ctx.currentTime;
    const dt = Math.min(0.1, Math.max(0, now - this.lastTickTime));
    this.lastTickTime = now;

    const prevBar = this.playheadBar;
    this.playheadBar += dt / secPerBar;

    const totalBars = Number(arr.master?.total_bars || 40);
    if (state.loopEnabled && state.loopEndBar > state.loopStartBar) {
      if (this.playheadBar >= state.loopEndBar) {
        this.playheadBar = state.loopStartBar + (this.playheadBar - state.loopEndBar);
        this.lastStepBar = -1;
        if (this.hasRealStems()) {
          this._stopAllActiveSources();
          this._scheduleRealClipsFromPlayhead();
        }
      }
    } else if (this.playheadBar >= totalBars) {
      this.playheadBar = 0;
      this.lastStepBar = -1;
      if (this.hasRealStems()) {
        this._stopAllActiveSources();
        this._scheduleRealClipsFromPlayhead();
      }
    }

    // Drive musical synth preview on every 16th-note step when real stems aren't loaded
    if (!this.hasRealStems()) {
      const prevStep = Math.floor(prevBar * 16);
      const currStep = Math.floor(this.playheadBar * 16);
      if (currStep !== this.lastStepBar) {
        const stepsToRun = currStep > prevStep && currStep - prevStep <= 4 ? currStep - prevStep : 1;
        for (let s = currStep - stepsToRun + 1; s <= currStep; s++) {
          if (s >= 0) {
            this._triggerSynthStep(s, now + 0.015, bpm, arr);
          }
        }
        this.lastStepBar = currStep;
      }
    }
  }

  _scheduleRealClipsFromPlayhead() {
    const state = this.getState();
    const arr = state.arrangement;
    if (!arr || !this.ctx) return;

    const bpm = Number(arr.master?.bpm || 128);
    const secPerBar = (60 / bpm) * 4;
    const secPerBeat = 60 / bpm;
    const now = this.ctx.currentTime + 0.02;
    const currentBar = this.playheadBar;

    for (const clip of arr.clips || []) {
      if (clip.disabled) continue;
      const key = laneKey(clip.track_id, clip.stem);
      const buffer = this.stemBuffers.get(key);
      if (!buffer) continue;

      const clipStart = Number(clip.timeline_start_bar || 0);
      const clipDur = Number(clip.timeline_duration_bars || 4);
      const clipEnd = clipStart + clipDur;
      if (clipEnd <= currentBar) continue;

      const laneNode = this.ensureLane(key);
      const src = this.ctx.createBufferSource();
      src.buffer = buffer;

      const srcStart = Math.max(0, Number(clip.source_start_sec || 0));
      const srcEnd = Math.min(buffer.duration, Number(clip.source_end_sec || buffer.duration));
      const rate = computeClipPlaybackRate(clip, arr, buffer.duration);
      src.playbackRate.value = rate;

      if (clip.loop && srcEnd > srcStart + 0.05) {
        src.loop = true;
        src.loopStart = srcStart;
        src.loopEnd = srcEnd;
      }

      const clipHpf = this.ctx.createBiquadFilter();
      clipHpf.type = "highpass";
      clipHpf.frequency.value = Math.max(18, Number(clip.filter?.highpass_hz || 0));

      const clipGain = this.ctx.createGain();
      const baseGainDb = Number(clip.gain_db || 0);
      const baseGain = dbToGain(baseGainDb);

      const when = clipStart >= currentBar ? now + (clipStart - currentBar) * secPerBar : now;
      const offsetIntoClipSec = clipStart < currentBar ? (currentBar - clipStart) * secPerBar : 0;
      const remainingSec = Math.max(0.05, (clipEnd - Math.max(currentBar, clipStart)) * secPerBar);

      const loopLen = Math.max(0.1, srcEnd - srcStart);
      const offsetIntoSourceSec = offsetIntoClipSec * rate;
      const playOffset = clip.loop ? srcStart + (offsetIntoSourceSec % loopLen) : srcStart + offsetIntoSourceSec;

      const fadeInSec = Math.max(0.015, Number(clip.fade_in_beats || 0) * secPerBeat);
      const rawFoBeats = Number(clip.fade_out_beats || 0);
      const fadeOutSec = (rawFoBeats > 0 ? rawFoBeats : clip.hard_cut ? 0.04 : 0.4) * secPerBeat;

      const hasCurve = Array.isArray(clip.gain_curve) && clip.gain_curve.length > 0;
      if (hasCurve) {
        const startRelBar = Math.max(0, currentBar - clipStart);
        const stepBars = 0.125;
        const initEnv = Math.max(0.0001, evalClipEnvelopeLinear(clip, clipStart + startRelBar));
        clipGain.gain.setValueAtTime(initEnv, when);
        for (let b = startRelBar + stepBars; b <= clipDur + 0.001; b += stepBars) {
          const clampedB = Math.min(clipDur, b);
          const tAt = when + (clampedB - startRelBar) * secPerBar;
          const val = Math.max(0.0001, evalClipEnvelopeLinear(clip, clipStart + clampedB));
          clipGain.gain.linearRampToValueAtTime(val, tAt);
        }
      } else {
        if (fadeInSec > 0.01 && offsetIntoClipSec < fadeInSec) {
          clipGain.gain.setValueAtTime(0.0001, when);
          clipGain.gain.linearRampToValueAtTime(baseGain, when + (fadeInSec - offsetIntoClipSec));
        } else {
          clipGain.gain.setValueAtTime(baseGain, when);
        }

        if (fadeOutSec > 0.01 && remainingSec > fadeOutSec) {
          clipGain.gain.setValueAtTime(baseGain, when + remainingSec - fadeOutSec);
          clipGain.gain.linearRampToValueAtTime(0.0001, when + remainingSec);
        }
      }

      src.connect(clipHpf);
      clipHpf.connect(clipGain);
      clipGain.connect(laneNode.input);

      src.start(when, Math.min(playOffset, Math.max(0, buffer.duration - 0.05)), remainingSec);
      this.activeSources.add(src);
      src.onended = () => this.activeSources.delete(src);
    }
  }

  async renderOfflineWebMix() {
    const state = this.getState();
    const arr = state.arrangement;
    if (!arr) throw new Error("No arrangement loaded.");
    if (this.stemBuffers.size === 0) {
      throw new Error("Stems are still loading — wait for LIVE STEM DECK to finish before exporting.");
    }

    const bpm = Number(arr.master?.bpm || 128);
    const secPerBeat = 60 / bpm;
    const secPerBar = secPerBeat * 4;
    const maxClipEnd = (arr.clips || []).reduce((m, c) => {
      if (c.disabled) return m;
      return Math.max(m, Number(c.timeline_start_bar || 0) + Number(c.timeline_duration_bars || 0));
    }, 0);
    const totalBars = Math.max(Number(arr.master?.total_bars || 40), maxClipEnd);
    const sr = this.ctx?.sampleRate || 44100;
    const totalSamples = Math.max(sr, Math.ceil((totalBars * secPerBar + 0.5) * sr));
    const offline = new OfflineAudioContext(2, totalSamples, sr);

    // Exact replica of live ensureContext() master bus
    const compressor = offline.createDynamicsCompressor();
    compressor.threshold.value = -10;
    compressor.knee.value = 12;
    compressor.ratio.value = 4;
    compressor.attack.value = 0.004;
    compressor.release.value = 0.14;

    const masterGain = offline.createGain();
    masterGain.gain.value = 0.85;
    compressor.connect(masterGain);
    masterGain.connect(offline.destination);

    // Exact replica of live ensureLane() + syncMixerNodes()
    const lanes = state.mixer || {};
    const anySolo = Object.values(lanes).some((m) => m.solo);
    const offlineLanes = new Map();
    const getOfflineLane = (key) => {
      const k = norm(key);
      if (offlineLanes.has(k)) return offlineLanes.get(k);
      const cfg = lanes[key] || lanes[k] || { mute: false, solo: false, hpf: false, volume: 0.9 };
      const audible = anySolo ? cfg.solo && !cfg.mute : !cfg.mute;
      const laneHpf = offline.createBiquadFilter();
      laneHpf.type = "highpass";
      laneHpf.Q.value = 0.707;
      laneHpf.frequency.value = cfg.hpf ? 140 : 18;
      const laneGain = offline.createGain();
      laneGain.gain.value = audible ? (cfg.volume ?? 0.9) : 0;
      laneHpf.connect(laneGain);
      laneGain.connect(compressor);
      const node = { input: laneHpf };
      offlineLanes.set(k, node);
      return node;
    };

    // Exact replica of live scheduleClips() starting from bar 0
    for (const clip of arr.clips || []) {
      if (clip.disabled) continue;
      const key = laneKey(clip.track_id, clip.stem);
      const buffer = this.stemBuffers.get(key);
      if (!buffer) continue;

      const clipStart = Number(clip.timeline_start_bar || 0);
      const clipDur = Number(clip.timeline_duration_bars || 4);
      const when = Math.max(0, clipStart * secPerBar);
      const clipDurSec = Math.max(0.05, clipDur * secPerBar);

      const src = offline.createBufferSource();
      src.buffer = buffer;
      const srcStart = Math.max(0, Number(clip.source_start_sec || 0));
      const srcEnd = Math.min(buffer.duration, Number(clip.source_end_sec || buffer.duration));
      const rate = computeClipPlaybackRate(clip, arr, buffer.duration);
      src.playbackRate.value = rate;
      if (clip.loop && srcEnd > srcStart + 0.05) {
        src.loop = true;
        src.loopStart = srcStart;
        src.loopEnd = srcEnd;
      }

      const clipHpf = offline.createBiquadFilter();
      clipHpf.type = "highpass";
      clipHpf.frequency.value = Math.max(18, Number(clip.filter?.highpass_hz || 0));

      const clipGain = offline.createGain();
      const baseGain = dbToGain(Number(clip.gain_db || 0));
      const fadeInSec = Math.max(0.015, Number(clip.fade_in_beats || 0) * secPerBeat);
      const rawFoBeats = Number(clip.fade_out_beats || 0);
      const fadeOutSec = (rawFoBeats > 0 ? rawFoBeats : clip.hard_cut ? 0.04 : 0.4) * secPerBeat;

      const hasCurve = Array.isArray(clip.gain_curve) && clip.gain_curve.length > 0;
      if (hasCurve) {
        const stepBars = 0.125;
        clipGain.gain.setValueAtTime(Math.max(0.0001, evalClipEnvelopeLinear(clip, clipStart)), when);
        for (let b = stepBars; b <= clipDur + 0.001; b += stepBars) {
          const clampedB = Math.min(clipDur, b);
          const val = Math.max(0.0001, evalClipEnvelopeLinear(clip, clipStart + clampedB));
          clipGain.gain.linearRampToValueAtTime(val, when + clampedB * secPerBar);
        }
      } else {
        if (fadeInSec > 0.01) {
          clipGain.gain.setValueAtTime(0.0001, when);
          clipGain.gain.linearRampToValueAtTime(baseGain, when + fadeInSec);
        } else {
          clipGain.gain.setValueAtTime(baseGain, when);
        }
        if (fadeOutSec > 0.01 && clipDurSec > fadeOutSec) {
          clipGain.gain.setValueAtTime(baseGain, when + clipDurSec - fadeOutSec);
          clipGain.gain.linearRampToValueAtTime(0.0001, when + clipDurSec);
        }
      }

      src.connect(clipHpf);
      clipHpf.connect(clipGain);
      clipGain.connect(getOfflineLane(key).input);
      src.start(when, Math.min(srcStart, Math.max(0, buffer.duration - 0.05)), clipDurSec);
    }

    const rendered = await offline.startRendering();
    return encodeAudioBufferToWav(rendered);
  }

  _triggerSynthStep(step16, when, bpm, arr) {
    const barPos = step16 / 16;
    const stepInBar = step16 % 16;
    const barIndex = Math.floor(barPos);
    const stepDur = (60 / bpm) / 4;

    // Determine which clips are active right now
    for (const clip of arr.clips || []) {
      if (clip.disabled) continue;
      const start = Number(clip.timeline_start_bar || 0);
      const dur = Number(clip.timeline_duration_bars || 4);
      if (barPos < start || barPos >= start + dur) continue;

      const key = laneKey(clip.track_id, clip.stem);
      const lane = this.ensureLane(key);

      // Compute smooth clip gain envelope (gain_db + gain_curve + anti-cliff fades)
      let env = evalClipEnvelopeLinear(clip, barPos);

      const clipHpfHz = Number(clip.filter?.highpass_hz || 0);
      const trackIsA = norm(clip.track_id).includes("a") || norm(clip.track_id) === norm(arr.tracks?.[0]?.track_id);
      const stem = norm(clip.stem);

      // If clip has its own HPF, route through a lightweight per-note filter
      let dest = lane.input;
      if (clipHpfHz > 30) {
        const f = this.ctx.createBiquadFilter();
        f.type = "highpass";
        f.frequency.value = clipHpfHz;
        f.connect(lane.input);
        dest = f;
      }

      if (stem === "drums") {
        this._synthDrums(dest, when, stepInBar, trackIsA, env);
      } else if (stem === "bass") {
        this._synthBass(dest, when, barIndex, stepInBar, stepDur, trackIsA, env);
      } else if (stem === "vocals") {
        this._synthVocals(dest, when, barIndex, stepInBar, stepDur, trackIsA, env);
      } else {
        this._synthOther(dest, when, barIndex, stepInBar, stepDur, trackIsA, env);
      }
    }
  }

  _synthDrums(dest, when, step16, isTrackA, env) {
    // Kick
    const kickSteps = isTrackA ? [0, 6, 8, 10] : [0, 8, 14];
    if (kickSteps.includes(step16)) {
      const osc = this.ctx.createOscillator();
      const g = this.ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(isTrackA ? 145 : 122, when);
      osc.frequency.exponentialRampToValueAtTime(42, when + 0.09);
      g.gain.setValueAtTime(0.45 * env, when);
      g.gain.exponentialRampToValueAtTime(0.001, when + 0.14);
      osc.connect(g);
      g.connect(dest);
      osc.start(when);
      osc.stop(when + 0.15);
    }

    // Snare on 2 & 4
    if (step16 === 4 || step16 === 12) {
      const noise = this.ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const bp = this.ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = isTrackA ? 2100 : 1450;
      bp.Q.value = 0.8;
      const g = this.ctx.createGain();
      g.gain.setValueAtTime((isTrackA ? 0.24 : 0.30) * env, when);
      g.gain.exponentialRampToValueAtTime(0.001, when + (isTrackA ? 0.11 : 0.19));
      noise.connect(bp);
      bp.connect(g);
      g.connect(dest);
      noise.start(when);
      noise.stop(when + 0.2);
    }

    // Hi-Hat 8ths
    if (step16 % 2 === 0) {
      const noise = this.ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const hp = this.ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = isTrackA ? 7600 : 6200;
      const g = this.ctx.createGain();
      const accent = step16 % 4 === 0 ? 0.09 : 0.055;
      g.gain.setValueAtTime(accent * env, when);
      g.gain.exponentialRampToValueAtTime(0.001, when + 0.045);
      noise.connect(hp);
      hp.connect(g);
      g.connect(dest);
      noise.start(when);
      noise.stop(when + 0.05);
    }
  }

  _synthBass(dest, when, barIndex, step16, stepDur, isTrackA, env) {
    if (step16 % 2 !== 0) return;
    // B minor progression: Bm (35) - G (31) - D (38) - A (33)
    const progA = [35, 31, 38, 33];
    const progB = [35, 35, 33, 31];
    const root = (isTrackA ? progA : progB)[barIndex % 4];
    const midi = !isTrackA && step16 % 4 === 2 ? root + 12 : root;

    const osc = this.ctx.createOscillator();
    const lp = this.ctx.createBiquadFilter();
    const g = this.ctx.createGain();
    osc.type = isTrackA ? "sawtooth" : "triangle";
    osc.frequency.setValueAtTime(midiToFreq(midi), when);
    lp.type = "lowpass";
    lp.frequency.setValueAtTime(isTrackA ? 520 : 390, when);

    g.gain.setValueAtTime(0.24 * env, when);
    g.gain.exponentialRampToValueAtTime(0.001, when + stepDur * 1.85);
    osc.connect(lp);
    lp.connect(g);
    g.connect(dest);
    osc.start(when);
    osc.stop(when + stepDur * 1.9);
  }

  _synthVocals(dest, when, barIndex, step16, stepDur, isTrackA, env) {
    // Track A: upbeat Teen Titans anthemic melody (B minor pentatonic high)
    const melodyA = [
      { s: 0, m: 71, l: 2 }, { s: 2, m: 74, l: 2 }, { s: 4, m: 76, l: 2 }, { s: 6, m: 74, l: 2 },
      { s: 8, m: 71, l: 2 }, { s: 10, m: 69, l: 2 }, { s: 12, m: 71, l: 3 },
    ];
    // Track B: gritty Rebel Yell chorus shout contour
    const melodyB = [
      { s: 0, m: 66, l: 3 }, { s: 4, m: 69, l: 2 }, { s: 6, m: 71, l: 3 },
      { s: 10, m: 69, l: 2 }, { s: 12, m: 66, l: 3 },
    ];
    const list = isTrackA ? melodyA : melodyB;
    const hit = list.find((n) => n.s === step16);
    if (!hit) return;

    const phraseShift = barIndex % 4 === 3 ? (isTrackA ? 2 : -2) : 0;
    const osc = this.ctx.createOscillator();
    const bp = this.ctx.createBiquadFilter();
    const g = this.ctx.createGain();
    osc.type = isTrackA ? "triangle" : "sawtooth";
    osc.frequency.setValueAtTime(midiToFreq(hit.m + phraseShift), when);

    bp.type = "bandpass";
    bp.frequency.setValueAtTime(isTrackA ? 1650 : 1050, when);
    bp.Q.value = isTrackA ? 1.4 : 2.1;

    const dur = stepDur * hit.l * 0.92;
    g.gain.setValueAtTime(0.001, when);
    g.gain.linearRampToValueAtTime((isTrackA ? 0.25 : 0.22) * env, when + 0.015);
    g.gain.exponentialRampToValueAtTime(0.001, when + dur);

    osc.connect(bp);
    bp.connect(g);
    g.connect(dest);
    osc.start(when);
    osc.stop(when + dur + 0.02);
  }

  _synthOther(dest, when, barIndex, step16, stepDur, isTrackA, env) {
    if (isTrackA) {
      // Bright pop-punk power chord stabs on beats 1 and 3
      if (step16 !== 0 && step16 !== 8 && step16 !== 14) return;
      const roots = [59, 55, 62, 57]; // B3, G3, D4, A3
      const root = roots[barIndex % 4];
      for (const semi of [0, 7]) {
        const osc = this.ctx.createOscillator();
        const lp = this.ctx.createBiquadFilter();
        const g = this.ctx.createGain();
        osc.type = "sawtooth";
        osc.frequency.setValueAtTime(midiToFreq(root + semi), when);
        lp.type = "lowpass";
        lp.frequency.value = 2400;
        g.gain.setValueAtTime(0.095 * env, when);
        g.gain.exponentialRampToValueAtTime(0.001, when + stepDur * 2.5);
        osc.connect(lp);
        lp.connect(g);
        g.connect(dest);
        osc.start(when);
        osc.stop(when + stepDur * 2.6);
      }
    } else {
      // Iconic 16th-note chugging Rebel Yell guitar riff!
      const riff = [59, 59, 59, 62, 64, 59, 59, 62, 59, 59, 57, 59, 62, 59, 57, 54];
      const midi = riff[step16 % riff.length];
      const accent = step16 % 4 === 0 || step16 === 3 || step16 === 4;
      const osc = this.ctx.createOscillator();
      const bp = this.ctx.createBiquadFilter();
      const g = this.ctx.createGain();
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(midiToFreq(midi), when);
      bp.type = "bandpass";
      bp.frequency.value = accent ? 1950 : 1200;
      bp.Q.value = 1.1;

      g.gain.setValueAtTime((accent ? 0.14 : 0.085) * env, when);
      g.gain.exponentialRampToValueAtTime(0.001, when + stepDur * 0.88);
      osc.connect(bp);
      bp.connect(g);
      g.connect(dest);
      osc.start(when);
      osc.stop(when + stepDur * 0.92);
    }
  }

  getMeterLevel() {
    if (!this.analyser || !this.meterData || !this.isPlaying) return 0;
    this.analyser.getByteTimeDomainData(this.meterData);
    let sum = 0;
    for (let i = 0; i < this.meterData.length; i++) {
      const v = (this.meterData[i] - 128) / 128;
      sum += v * v;
    }
    return Math.min(1, Math.sqrt(sum / this.meterData.length) * 3.1);
  }
}

// ===========================================================================
// Main Application State
// ===========================================================================

const state = {
  projects: [],
  currentSlug: DEMO_SLUG,
  projectData: null,
  activeSlot: "mix_a", // "mix_a" | "mix_b"
  blindMode: true,
  revealed: false,
  arrangement: null,
  arrangementsCache: {}, // slot -> arrangement object
  selectedClipId: null,
  stretchEditClipId: null,
  mixer: {}, // laneKey -> { mute, solo, hpf, volume }
  barWidthPx: 40,
  snapBars: 1,
  loopEnabled: false,
  loopStartBar: 0, // 0-indexed (displays as Bar 1)
  loopEndBar: 8, // 0-indexed (displays as Bar 9)
  pins: [],
  historyBySlot: {}, // slot -> { undo: [], redo: [] }
  stemPeaks: {}, // laneKey -> number[] (256-bin peak array)
  stemDurations: {}, // laneKey -> duration in seconds
  parkedBinsOpen: {}, // norm(trackId) -> boolean
  extraSubLanes: {}, // norm(laneKey) -> min sub-lane count (default 1)
  dirty: false,
  trainingMode: false,
  trainingBrush: "good",
  trainingData: createEmptyTrainingData(),
  selectedTrainingRegionId: null,
  activeRecookJob: null,
  recookPollTimer: null,
  scorecard: null,
  activeRaveJob: null,
  ravePollTimer: null,
  leaderboardItems: [],
  leaderboardLoading: false,
  leaderboardError: null,
};

let projectLoadSeq = 0;
let trainingLoadSeq = 0;
let scoreLoadSeq = 0;
let leaderboardLoadSeq = 0;
let trainingSaveTimer = null;
let lastMixRibbonLegendHtml = "";
let lastBarBeatText = "";
let lastTimeText = "";

const engine = new FyujonAudioEngine(() => state);

// ===========================================================================
// DOM References
// ===========================================================================

const dom = {
  projectSelect: document.getElementById("projectSelect"),
  btnImportRave: document.getElementById("btnImportRave"),
  audioStatusLed: document.getElementById("audioStatusLed"),
  masterBpmInput: document.getElementById("masterBpmInput"),
  masterKeyReadout: document.getElementById("masterKeyReadout"),
  masterCamelotBadge: document.getElementById("masterCamelotBadge"),
  btnRewindStart: document.getElementById("btnRewindStart"),
  btnStop: document.getElementById("btnStop"),
  btnPlay: document.getElementById("btnPlay"),
  iconPlay: document.getElementById("iconPlay"),
  iconPause: document.getElementById("iconPause"),
  btnLoop: document.getElementById("btnLoop"),
  loopRangeLabel: document.getElementById("loopRangeLabel"),
  readoutBarBeat: document.getElementById("readoutBarBeat"),
  readoutTime: document.getElementById("readoutTime"),
  masterMeterCanvas: document.getElementById("masterMeterCanvas"),
  abSwitcher: document.getElementById("abSwitcher"),
  btnMixA: document.getElementById("btnMixA"),
  btnMixB: document.getElementById("btnMixB"),
  labelMixA: document.getElementById("labelMixA"),
  labelMixB: document.getElementById("labelMixB"),
  btnTrainingMode: document.getElementById("btnTrainingMode"),
  btnRevealModels: document.getElementById("btnRevealModels"),
  revealLabel: document.getElementById("revealLabel"),
  btnOpenLeaderboard: document.getElementById("btnOpenLeaderboard"),
  btnOpenRate: document.getElementById("btnOpenRate"),
  audioModeBadge: document.getElementById("audioModeBadge"),
  activeMixSubtitle: document.getElementById("activeMixSubtitle"),
  btnUndo: document.getElementById("btnUndo"),
  btnRedo: document.getElementById("btnRedo"),
  btnQuickPin: document.getElementById("btnQuickPin"),
  btnQuickAudition: document.getElementById("btnQuickAudition"),
  snapSelect: document.getElementById("snapSelect"),
  zoomRange: document.getElementById("zoomRange"),
  btnMasterReset: document.getElementById("btnMasterReset"),
  trainingToolbar: document.getElementById("trainingToolbar"),
  btnTrainMarkLoop: document.getElementById("btnTrainMarkLoop"),
  btnTrainKeepGoodRemakeBadToolbar: document.getElementById("btnTrainKeepGoodRemakeBadToolbar"),
  btnTrainOpenPanel: document.getElementById("btnTrainOpenPanel"),
  mixerTrainingHeader: document.getElementById("mixerTrainingHeader"),
  mixRibbonLegend: document.getElementById("mixRibbonLegend"),
  mixRibbonScroll: document.getElementById("mixRibbonScroll"),
  mixRibbonCanvas: document.getElementById("mixRibbonCanvas"),
  mixRibbonPlayhead: document.getElementById("mixRibbonPlayhead"),
  mixerLanesList: document.getElementById("mixerLanesList"),
  timelineScroll: document.getElementById("timelineScroll"),
  timelineContent: document.getElementById("timelineContent"),
  rulerRow: document.getElementById("rulerRow"),
  rulerCanvas: document.getElementById("rulerCanvas"),
  loopBracket: document.getElementById("loopBracket"),
  loopBracketText: document.getElementById("loopBracketText"),
  sectionLane: document.getElementById("sectionLane"),
  trainingLane: document.getElementById("trainingLane"),
  timelineLanes: document.getElementById("timelineLanes"),
  playhead: document.getElementById("playhead"),
  raveRefBar: document.getElementById("raveRefBar"),
  raveRefAudio: document.getElementById("raveRefAudio"),
  raveRefSync: document.getElementById("raveRefSync"),
  renderPlayerWrap: document.getElementById("renderPlayerWrap"),
  renderAudioPlayer: document.getElementById("renderAudioPlayer"),

  // Right Panel Tabs & Inspector
  panelTabs: document.querySelectorAll(".panel-tab"),
  tabClip: document.getElementById("tabClip"),
  tabPins: document.getElementById("tabPins"),
  tabAi: document.getElementById("tabAi"),
  tabTraining: document.getElementById("tabTraining"),
  pinCountBadge: document.getElementById("pinCountBadge"),
  trainingCountBadge: document.getElementById("trainingCountBadge"),
  clipEmptyState: document.getElementById("clipEmptyState"),
  clipEditor: document.getElementById("clipEditor"),
  inspClipTitle: document.getElementById("inspClipTitle"),
  inspClipMeta: document.getElementById("inspClipMeta"),
  btnDuplicateClip: document.getElementById("btnDuplicateClip"),
  btnDeleteClip: document.getElementById("btnDeleteClip"),
  btnToggleDisableClip: document.getElementById("btnToggleDisableClip"),
  btnParkClip: document.getElementById("btnParkClip"),
  inspStartBar: document.getElementById("inspStartBar"),
  inspDurationBars: document.getElementById("inspDurationBars"),
  inspGainDb: document.getElementById("inspGainDb"),
  inspGainVal: document.getElementById("inspGainVal"),
  inspLoop: document.getElementById("inspLoop"),
  inspFadeIn: document.getElementById("inspFadeIn"),
  inspFadeOut: document.getElementById("inspFadeOut"),
  inspSubLane: document.getElementById("inspSubLane"),
  inspKfCount: document.getElementById("inspKfCount"),
  btnAddKfAtPlayhead: document.getElementById("btnAddKfAtPlayhead"),
  btnResetGainCurve: document.getElementById("btnResetGainCurve"),
  inspHighpass: document.getElementById("inspHighpass"),
  inspHpfVal: document.getElementById("inspHpfVal"),
  inspVisualPriority: document.getElementById("inspVisualPriority"),
  inspVisPriVal: document.getElementById("inspVisPriVal"),
  inspVisualMode: document.getElementById("inspVisualMode"),
  inspRationale: document.getElementById("inspRationale"),

  // Pins Tab
  pinLoopBarsBadge: document.getElementById("pinLoopBarsBadge"),
  pinLabelInput: document.getElementById("pinLabelInput"),
  pinStemCheckboxes: document.getElementById("pinStemCheckboxes"),
  pinNotesInput: document.getElementById("pinNotesInput"),
  btnSavePin: document.getElementById("btnSavePin"),
  pinsList: document.getElementById("pinsList"),

  // AI Tab
  auditionLoopBadge: document.getElementById("auditionLoopBadge"),
  auditionTargetModel: document.getElementById("auditionTargetModel"),
  auditionNoteInput: document.getElementById("auditionNoteInput"),
  btnSendAudition: document.getElementById("btnSendAudition"),
  auditionResultBox: document.getElementById("auditionResultBox"),
  aiProviderBadge: document.getElementById("aiProviderBadge"),
  aiModelName: document.getElementById("aiModelName"),
  aiGeneratorNotes: document.getElementById("aiGeneratorNotes"),
  trackAlignmentList: document.getElementById("trackAlignmentList"),
  sectionNotesList: document.getElementById("sectionNotesList"),

  // Training Tab
  trainScorecard: document.getElementById("trainScorecard"),
  scoreSampleCount: document.getElementById("scoreSampleCount"),
  scoreMathVal: document.getElementById("scoreMathVal"),
  scoreCalVal: document.getElementById("scoreCalVal"),
  scoreHumanVal: document.getElementById("scoreHumanVal"),
  scoreSubList: document.getElementById("scoreSubList"),
  scoreHumanSlider: document.getElementById("scoreHumanSlider"),
  scoreHumanSliderVal: document.getElementById("scoreHumanSliderVal"),
  scoreHumanNote: document.getElementById("scoreHumanNote"),
  btnSaveHumanGrade: document.getElementById("btnSaveHumanGrade"),
  trainSaveHint: document.getElementById("trainSaveHint"),
  trainVerdictGroup: document.getElementById("trainVerdictGroup"),
  trainGlobalReasons: document.getElementById("trainGlobalReasons"),
  trainOverallNote: document.getElementById("trainOverallNote"),
  trainRegionEditor: document.getElementById("trainRegionEditor"),
  trainRegionRangeLabel: document.getElementById("trainRegionRangeLabel"),
  trainRegionSentiment: document.getElementById("trainRegionSentiment"),
  trainRegionReasons: document.getElementById("trainRegionReasons"),
  trainRegionNote: document.getElementById("trainRegionNote"),
  btnTrainRegionCue: document.getElementById("btnTrainRegionCue"),
  btnTrainRegionDelete: document.getElementById("btnTrainRegionDelete"),
  trainRegionRecookStrategy: document.getElementById("trainRegionRecookStrategy"),
  btnTrainRecookRegion: document.getElementById("btnTrainRecookRegion"),
  trainRegionsList: document.getElementById("trainRegionsList"),
  trainReasoningEffort: document.getElementById("trainReasoningEffort"),
  btnTrainSave: document.getElementById("btnTrainSave"),
  btnTrainKeepGoodRemakeBad: document.getElementById("btnTrainKeepGoodRemakeBad"),
  btnTrainRecook: document.getElementById("btnTrainRecook"),
  trainRecookStatus: document.getElementById("trainRecookStatus"),
  btnOmgICooked: document.getElementById("btnOmgICooked"),
  btnTrainRegionCooked: document.getElementById("btnTrainRegionCooked"),
  cookedModalBackdrop: document.getElementById("cookedModalBackdrop"),
  cookedModalRange: document.getElementById("cookedModalRange"),
  cookedModalNote: document.getElementById("cookedModalNote"),
  btnCookedSaveOnly: document.getElementById("btnCookedSaveOnly"),
  btnCookedNewVersion: document.getElementById("btnCookedNewVersion"),
  btnCookedReworkAround: document.getElementById("btnCookedReworkAround"),
  btnCookedModalClose: document.getElementById("btnCookedModalClose"),

  // Footer
  btnSaveArrangement: document.getElementById("btnSaveArrangement"),
  btnRenderMix: document.getElementById("btnRenderMix"),

  // Rate Modal
  rateModalBackdrop: document.getElementById("rateModalBackdrop"),
  btnCloseRateModal: document.getElementById("btnCloseRateModal"),
  btnCancelRate: document.getElementById("btnCancelRate"),
  btnSubmitRating: document.getElementById("btnSubmitRating"),
  rateMixAIdentity: document.getElementById("rateMixAIdentity"),
  rateMixBIdentity: document.getElementById("rateMixBIdentity"),
  rateNotesInput: document.getElementById("rateNotesInput"),
  calibrationSummary: document.getElementById("calibrationSummary"),
  // Rave.dj Import Modal
  raveModalBackdrop: document.getElementById("raveModalBackdrop"),
  btnRaveModalClose: document.getElementById("btnRaveModalClose"),
  raveUrlInput: document.getElementById("raveUrlInput"),
  raveSlugInput: document.getElementById("raveSlugInput"),
  raveGradeInput: document.getElementById("raveGradeInput"),
  raveGradeVal: document.getElementById("raveGradeVal"),
  raveNoteInput: document.getElementById("raveNoteInput"),
  raveImportStatus: document.getElementById("raveImportStatus"),
  btnRaveImportSubmit: document.getElementById("btnRaveImportSubmit"),

  // Leaderboard Modal
  leaderboardModalBackdrop: document.getElementById("leaderboardModalBackdrop"),
  lbSubtitle: document.getElementById("lbSubtitle"),
  btnRefreshLeaderboard: document.getElementById("btnRefreshLeaderboard"),
  btnCloseLeaderboard: document.getElementById("btnCloseLeaderboard"),
  lbSortSelect: document.getElementById("lbSortSelect"),
  lbGradedOnly: document.getElementById("lbGradedOnly"),
  lbTableBody: document.getElementById("lbTableBody"),

  toastContainer: document.getElementById("toastContainer"),
  arrSaveStatus: document.getElementById("arrSaveStatus"),
};

// ===========================================================================
// Toasts & UI Utilities
// ===========================================================================

function showToast(message, kind = "info") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  dom.toastContainer.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s ease";
    setTimeout(() => el.remove(), 260);
  }, 3200);
}

function switchTab(tabName) {
  const lower = norm(tabName);
  dom.panelTabs.forEach((btn) => btn.classList.toggle("active", norm(btn.dataset.tab) === lower));
  dom.tabClip.classList.toggle("active", lower === "clip");
  dom.tabPins.classList.toggle("active", lower === "pins");
  dom.tabAi.classList.toggle("active", lower === "ai");
  if (dom.tabTraining) dom.tabTraining.classList.toggle("active", lower === "training");
}

// ===========================================================================
// Project & Arrangement Loading
// ===========================================================================

async function initProjects(preferredSlug = null) {
  let apiProjects = [];
  try {
    const res = await fetch("/api/projects");
    if (res.ok) {
      const json = await res.json();
      apiProjects = Array.isArray(json.projects) ? json.projects : [];
    }
  } catch {
    // Offline/static fallback still runs Demo cleanly
  }

  state.projects = apiProjects;
  dom.projectSelect.innerHTML = "";

  const demoOpt = document.createElement("option");
  demoOpt.value = DEMO_SLUG;
  demoOpt.textContent = "Interactive Demo: Teen Titans × Rebel Yell (Synth Preview)";
  dom.projectSelect.appendChild(demoOpt);

  for (const proj of apiProjects) {
    const opt = document.createElement("option");
    opt.value = proj.slug;
    const arrCount = proj.arrangements?.length || 0;
    const stemCount = proj.stem_count || 0;
    opt.textContent = `${proj.name} (${arrCount} mix${arrCount === 1 ? "" : "es"}, ${stemCount} stems)`;
    dom.projectSelect.appendChild(opt);
  }

  // Select explicitly requested project, otherwise restore last opened project from localStorage, else first ready project or Demo
  let initialSlug = null;
  if (preferredSlug) {
    const targetNorm = norm(preferredSlug);
    const match = apiProjects.find((p) => norm(p.slug) === targetNorm);
    initialSlug = match ? match.slug : preferredSlug;
  } else {
    let savedSlug = null;
    try {
      savedSlug = localStorage.getItem("fyujon:last_project");
    } catch {
      savedSlug = null;
    }
    if (savedSlug && norm(savedSlug) === norm(DEMO_SLUG)) {
      initialSlug = DEMO_SLUG;
    } else if (savedSlug) {
      const match = apiProjects.find((p) => norm(p.slug) === norm(savedSlug));
      if (match) initialSlug = match.slug;
    }
    if (!initialSlug) {
      const firstReady = apiProjects.find((p) => (p.arrangements?.length || 0) > 0);
      initialSlug = firstReady ? firstReady.slug : DEMO_SLUG;
    }
  }
  dom.projectSelect.value = initialSlug;
  await loadProject(initialSlug);
}

function normalizePeaksKey(rawKey) {
  const parts = String(rawKey ?? "").split("::");
  if (parts.length >= 2) {
    return laneKey(parts[0], parts.slice(1).join("::"));
  }
  return norm(rawKey);
}

function ingestStemPeaks(peaksData) {
  if (!peaksData || typeof peaksData !== "object") return;
  const rawPeaks = peaksData.peaks;
  if (rawPeaks && typeof rawPeaks === "object") {
    for (const [k, v] of Object.entries(rawPeaks)) {
      if (Array.isArray(v)) {
        state.stemPeaks[normalizePeaksKey(k)] = v;
      } else if (v && typeof v === "object") {
        if (Array.isArray(v.peaks)) {
          const pk = normalizePeaksKey(k);
          state.stemPeaks[pk] = v.peaks;
          const dur = Number(v.duration_sec ?? v.duration ?? 0);
          if (dur > 0) state.stemDurations[pk] = dur;
        } else {
          for (const [stemName, inner] of Object.entries(v)) {
            const pk = laneKey(k, stemName);
            if (Array.isArray(inner)) {
              state.stemPeaks[pk] = inner;
            } else if (inner && typeof inner === "object" && Array.isArray(inner.peaks)) {
              state.stemPeaks[pk] = inner.peaks;
              const dur = Number(inner.duration_sec ?? inner.duration ?? 0);
              if (dur > 0) state.stemDurations[pk] = dur;
            }
          }
        }
      }
    }
  }
  if (peaksData.durations && typeof peaksData.durations === "object") {
    for (const [k, d] of Object.entries(peaksData.durations)) {
      const dur = Number(d || 0);
      if (dur > 0) state.stemDurations[normalizePeaksKey(k)] = dur;
    }
  }
}

function getStemDurationSec(trackId, stem, clip = null) {
  const key = laneKey(trackId, stem);
  const buf = engine.stemBuffers.get(key);
  if (buf && buf.duration > 0) return buf.duration;
  if (state.stemDurations[key] > 0) return state.stemDurations[key];

  const tidNorm = norm(trackId);
  const stemNorm = norm(stem);
  const stemsObj = state.projectData?.stems;
  if (stemsObj && typeof stemsObj === "object") {
    for (const [tKey, stemMap] of Object.entries(stemsObj)) {
      if (norm(tKey) !== tidNorm || !stemMap) continue;
      for (const [sKey, info] of Object.entries(stemMap)) {
        if (norm(sKey) === stemNorm && info) {
          const d = Number(info.duration_sec ?? info.duration ?? 0);
          if (d > 0) return d;
        }
      }
    }
  }

  const analysisTrack = (state.projectData?.analysis?.tracks || []).find((t) => norm(t.track_id) === tidNorm);
  if (analysisTrack) {
    const d = Number(analysisTrack.duration_sec ?? analysisTrack.duration ?? 0);
    if (d > 0) return d;
  }

  const arrTrack = (state.arrangement?.tracks || []).find((t) => norm(t.track_id) === tidNorm);
  if (arrTrack) {
    const d = Number(arrTrack.duration_sec ?? arrTrack.duration ?? 0);
    if (d > 0) return d;
  }

  return Math.max(Number(clip?.source_end_sec || 0), 180);
}

function getStemPeaks(trackId, stem) {
  const key = laneKey(trackId, stem);
  const existing = state.stemPeaks[key];
  if (Array.isArray(existing) && existing.length > 0) {
    return existing;
  }
  const buf = engine.stemBuffers.get(key);
  if (!buf) return null;

  const bins = 256;
  const ch = buf.getChannelData(0);
  const len = ch.length;
  if (len === 0) return null;

  const peaks = new Array(bins);
  const binSize = Math.max(1, Math.floor(len / bins));
  const stride = Math.max(1, Math.floor(binSize / 64));

  for (let i = 0; i < bins; i++) {
    const start = Math.floor((i * len) / bins);
    const end = Math.min(len, Math.floor(((i + 1) * len) / bins));
    let peak = 0;
    for (let j = start; j < end; j += stride) {
      const v = Math.abs(ch[j]);
      if (v > peak) peak = v;
    }
    peaks[i] = peak;
  }
  state.stemPeaks[key] = peaks;
  if (buf.duration > 0) state.stemDurations[key] = buf.duration;
  return peaks;
}

function refreshClipWaveformsForLane(targetLaneKey) {
  const clips = state.arrangement?.clips || [];
  if (clips.length === 0 || !dom.timelineLanes) return;
  const clipById = new Map();
  for (const c of clips) {
    if (laneKey(c.track_id, c.stem) === targetLaneKey) {
      clipById.set(norm(c.clip_id), c);
    }
  }
  if (clipById.size === 0) return;
  dom.timelineLanes.querySelectorAll(".clip-block").forEach((el) => {
    const clip = clipById.get(norm(el.dataset.clipId));
    if (!clip) return;
    const canvas = el.querySelector(".clip-wave-canvas");
    if (!canvas) return;
    const style = getStemStyle(clip.stem);
    drawClipWaveform(canvas, clip, style.color);
  });
}

async function loadProject(slug) {
  if (state.dirty && state.arrangement && state.currentSlug && norm(state.currentSlug) !== norm(DEMO_SLUG)) {
    await saveCurrentArrangement({ silent: true });
  }
  const loadToken = ++projectLoadSeq;
  const isProjectSwitch = norm(slug) !== norm(state.currentSlug);
  if (isProjectSwitch) {
    stopRecookPolling();
    state.activeRecookJob = null;
    if (trainingSaveTimer) {
      clearTimeout(trainingSaveTimer);
      trainingSaveTimer = null;
    }
    state.trainingData = createEmptyTrainingData();
    state.selectedTrainingRegionId = null;
  }
  engine.stop(true);
  state.currentSlug = slug;
  try {
    localStorage.setItem("fyujon:last_project", slug);
  } catch {}
  logStudioEvent("project_loaded", { is_switch: isProjectSwitch });
  state.selectedClipId = null;
  state.revealed = false;
  state.blindMode = true;
  state.arrangementsCache = {};
  state.historyBySlot = {};
  state.extraSubLanes = {};
  state.stemPeaks = {};
  state.stemDurations = {};
  state.activeSlot = "mix_a";
  lastMixRibbonLegendHtml = "";
  if (dom.renderAudioPlayer) {
    dom.renderAudioPlayer.pause();
    dom.renderAudioPlayer.removeAttribute("src");
  }
  dom.renderPlayerWrap.classList.add("hidden");
  if (dom.raveRefAudio) {
    dom.raveRefAudio.pause();
    dom.raveRefAudio.removeAttribute("src");
    dom.raveRefAudio.load?.();
  }
  dom.raveRefBar?.classList.add("hidden");
  if (isProjectSwitch) {
    state.scorecard = null;
    renderScorecard(null);
  }

  const hydrateBanner = document.getElementById("hydrateStemsBanner");
  const hydrateStatus = document.getElementById("hydrateStemsStatus");
  if (hydrateBanner) hydrateBanner.classList.add("hidden");
  if (hydrateStatus) {
    hydrateStatus.textContent = "Stems aren't downloaded on this computer yet. Pull & separate them locally to play and render this mix.";
  }

  if (norm(slug) === norm(DEMO_SLUG)) {
    const demo = createDemoProject();
    state.projectData = demo;
    state.arrangementsCache = {
      mix_a: deepClone(demo.arrangementsMap.mix_a),
      mix_b: deepClone(demo.arrangementsMap.mix_b),
    };
    state.pins = deepClone(demo.pinned_moments);
    engine.resetActiveStems();
    updateAudioModeBadge();
    await selectSlot("mix_a", { silent: true });
    showToast("Loaded Interactive Demo: Teen Titans × Rebel Yell — press Space to play!", "info");
    return;
  }

  try {
    const encodedSlug = encodeURIComponent(slug);
    const [projRes, peaksRes] = await Promise.all([
      fetch(`/api/projects/${encodedSlug}`),
      fetch(`/api/projects/${encodedSlug}/peaks`).catch(() => null),
    ]);
    if (loadToken !== projectLoadSeq) return;
    if (!projRes.ok) throw new Error(`HTTP ${projRes.status}`);

    const data = await projRes.json();
    if (loadToken !== projectLoadSeq) return;

    state.projectData = data;
    state.pins = Array.isArray(data.pinned_moments) ? data.pinned_moments : [];

    if (peaksRes && peaksRes.ok) {
      try {
        const peaksData = await peaksRes.json();
        if (loadToken !== projectLoadSeq) return;
        ingestStemPeaks(peaksData);
      } catch {
        // Graceful fallback if peaks endpoint returns malformed JSON
      }
    }

    // Fetch Mix A and Mix B arrangements in parallel FIRST, then render UI immediately
    const slots = data.blind_ab || [];
    if (slots.length > 0) {
      const slotList = slots;
      await Promise.all(
        slotList.map(async (slot) => {
          const arrRes = await fetch(`/api/projects/${encodedSlug}/arrangements/${encodeURIComponent(slot.arrangement_id)}`);
          if (arrRes.ok) {
            const arrJson = await arrRes.json();
            if (loadToken === projectLoadSeq && arrJson?.arrangement) {
              const draft = readLocalDraft(slug, slot.arrangement_id);
              if (draft) {
                state.arrangementsCache[norm(slot.blind_id)] = draft;
                state.dirty = true;
                showToast(`Restored unsaved local draft for ${slot.arrangement_id}!`, "warn");
                setTimeout(() => {
                  if (loadToken === projectLoadSeq) scheduleArrangementAutoSave();
                }, 50);
              } else {
                state.arrangementsCache[norm(slot.blind_id)] = arrJson.arrangement;
              }
            }
          }
        })
      );
      if (loadToken !== projectLoadSeq) return;
      let savedSlot = null;
      try {
        savedSlot = localStorage.getItem(`fyujon:last_slot:${norm(slug)}`);
      } catch {
        savedSlot = null;
      }
      const preferredSlot = savedSlot && state.arrangementsCache[norm(savedSlot)] ? norm(savedSlot) : null;
      const firstSlot = preferredSlot || norm(slotList[0].blind_id);
      if (state.arrangementsCache[firstSlot]) {
        await selectSlot(firstSlot, { silent: true });
      } else {
        const fallbackKey = Object.keys(state.arrangementsCache)[0];
        if (fallbackKey) {
          await selectSlot(fallbackKey, { silent: true });
        } else {
          state.arrangementsCache.mix_a = buildEmptyArrangementFromProject(data);
          await selectSlot("mix_a", { silent: true });
        }
      }
    } else {
      // Create an empty editable template from analysis.json if no arrangements exist yet
      state.arrangementsCache.mix_a = buildEmptyArrangementFromProject(data);
      await selectSlot("mix_a", { silent: true });
      showToast("No arrangements found yet — opened blank editable timeline.", "warn");
    }

    if (loadToken !== projectLoadSeq) return;

    if (data.renders && data.renders.length > 0 && !dom.renderAudioPlayer.getAttribute("src")) {
      dom.renderAudioPlayer.src = data.renders[data.renders.length - 1].url;
      dom.renderPlayerWrap.classList.remove("hidden");
    }

    if (dom.raveRefBar && dom.raveRefAudio) {
      if (data.has_rave_ref && data.rave_ref_audio_url) {
        dom.raveRefAudio.src = data.rave_ref_audio_url;
        dom.raveRefBar.classList.remove("hidden");
      } else {
        dom.raveRefAudio.pause();
        dom.raveRefAudio.removeAttribute("src");
        dom.raveRefBar.classList.add("hidden");
      }
    }

    const hasLocalStems = Boolean(data.stems && Object.keys(data.stems).length > 0);
    const hydrateBanner = document.getElementById("hydrateStemsBanner");
    if (hydrateBanner) {
      hydrateBanner.classList.toggle("hidden", hasLocalStems);
    }

    // Kick off real stem fetch/decode in the background WITHOUT blocking UI render
    const activeArrangements = Object.values(state.arrangementsCache).filter(Boolean);
    engine.loadRealStems(slug, data.stems, activeArrangements, {
      onProgress: (loaded, total) => {
        if (loadToken !== projectLoadSeq) return;
        updateAudioModeBadge(loaded, { loading: true, loaded, total });
      },
      onStemReady: (lKey, trackId, stem) => {
        if (loadToken !== projectLoadSeq) return;
        const hadPrecomputed = Array.isArray(state.stemPeaks[lKey]) && state.stemPeaks[lKey].length > 0;
        if (!hadPrecomputed) {
          getStemPeaks(trackId, stem);
          refreshClipWaveformsForLane(lKey);
        }
      },
      onComplete: (loadedCount) => {
        if (loadToken !== projectLoadSeq) return;
        updateAudioModeBadge(loadedCount);
      },
    });
  } catch (err) {
    if (loadToken === projectLoadSeq) {
      showToast(`Failed to load project: ${err.message}`, "error");
    }
  }
}

function buildEmptyArrangementFromProject(projectData) {
  const analysisTracks = projectData.analysis?.tracks || [];
  const tracks = analysisTracks.length
    ? analysisTracks.map((t, idx) => ({
        track_id: t.track_id || `track_${idx === 0 ? "a" : "b"}`,
        title: t.title || `Track ${idx + 1}`,
        artist: t.artist || "Unknown",
        source_bpm: t.bpm || t.source_bpm || 128,
        source_key: t.key || t.source_key || "C minor",
        source_camelot: t.camelot || t.source_camelot || "5A",
        pitch_shift_semitones: 0,
      }))
    : [
        { track_id: "track_a", title: "Track A", artist: "Artist A", source_bpm: 128, source_key: "A minor", source_camelot: "8A", pitch_shift_semitones: 0 },
        { track_id: "track_b", title: "Track B", artist: "Artist B", source_bpm: 128, source_key: "A minor", source_camelot: "8A", pitch_shift_semitones: 0 },
      ];
  return {
    schema_version: "0.1.0",
    project_name: projectData.name || projectData.slug,
    iteration: 1,
    generator: { provider: "human", model: "studio-editor", notes: "New workspace arrangement." },
    master: { bpm: tracks[0].source_bpm || 128, key: tracks[0].source_key || "A minor", camelot: tracks[0].source_camelot || "8A", time_signature: "4/4", total_bars: 32 },
    tracks,
    sections: [
      { name: "Intro", start_bar: 0, end_bar: 8, energy: 0.4, blend_note: "" },
      { name: "Main Blend", start_bar: 8, end_bar: 24, energy: 0.85, blend_note: "" },
      { name: "Outro", start_bar: 24, end_bar: 32, energy: 0.4, blend_note: "" },
    ],
    clips: [],
  };
}

function updateAudioModeBadge(loadedCount = 0, status = null) {
  if (status && status.loading) {
    dom.audioModeBadge.textContent = `LOADING STEMS ${status.loaded}/${status.total}…`;
    dom.audioModeBadge.className = "engine-badge stems";
    return;
  }
  if (engine.hasRealStems()) {
    dom.audioModeBadge.textContent = `LIVE STEM DECK (${loadedCount || engine.stemBuffers.size} STEMS)`;
    dom.audioModeBadge.className = "engine-badge stems";
  } else {
    dom.audioModeBadge.textContent = "WEB AUDIO SYNTH PREVIEW";
    dom.audioModeBadge.className = "engine-badge synth";
  }
}

async function selectSlot(slotId, { silent = false } = {}) {
  const slot = norm(slotId);
  const candidate = state.arrangementsCache[slot];
  if (!candidate) {
    if (!silent) showToast(`No arrangement loaded in ${slot.toUpperCase()}`, "warn");
    return;
  }
  if (
    state.dirty &&
    state.arrangement &&
    state.currentSlug &&
    norm(state.activeSlot) !== slot &&
    !state.projectData?.isDemo
  ) {
    await saveCurrentArrangement({ silent: true });
  }

  state.activeSlot = slot;
  try {
    if (state.currentSlug) localStorage.setItem(`fyujon:last_slot:${norm(state.currentSlug)}`, slot);
  } catch {}
  state.arrangement = candidate;
  state.selectedClipId = null;
  state.extraSubLanes = {};

  ensureMixerLanesForArrangement(candidate);
  engine.syncMixerNodes();
  engine.onArrangementSwapped();
  syncRenderPlayerToSlot(slot);

  // Clamp loop region inside total_bars
  const totalBars = Number(candidate.master?.total_bars || 40);
  if (state.loopEndBar > totalBars) {
    state.loopStartBar = Math.min(8, Math.max(0, totalBars - 8));
    state.loopEndBar = Math.min(totalBars, state.loopStartBar + 8);
  }

  renderAll();
  updateHistoryButtons();
  loadTrainingForActiveSlot();
  loadScorecardForActiveSlot();
  if (!silent) {
    const label = getSlotDisplayLabel(slot);
    logStudioEvent("slot_switched", { label });
    showToast(`Switched live to ${label}`);
  }
}

function getSlotMeta(slotId) {
  const slots = state.projectData?.blind_ab || [];
  return slots.find((s) => norm(s.blind_id) === norm(slotId)) || null;
}

function updateRenderDownloadLinks(audioUrl, baseName = "mix") {
  const mp3El = document.getElementById("renderDownloadMp3");
  const wavEl = document.getElementById("renderDownloadWav");
  if (!audioUrl) return;
  const cleanUrl = String(audioUrl).split("?")[0];
  const baseUrl = cleanUrl.replace(/\.(mp3|wav)$/i, "");
  const cleanName = String(baseName || "mix").replace(/\.(mp3|wav)$/i, "");
  const bust = `?t=${Date.now()}`;
  if (mp3El) {
    mp3El.href = `${baseUrl}.mp3${bust}`;
    mp3El.setAttribute("download", `${cleanName}.mp3`);
  }
  if (wavEl) {
    wavEl.href = `${baseUrl}.wav${bust}`;
    wavEl.setAttribute("download", `${cleanName}.wav`);
  }
}

function syncRenderPlayerToSlot(slotId) {
  if (!dom.renderAudioPlayer || !dom.renderPlayerWrap) return;
  dom.renderAudioPlayer.pause();
  const renders = state.projectData?.renders || [];
  if (renders.length === 0) {
    dom.renderPlayerWrap.classList.add("hidden");
    return;
  }
  const meta = getSlotMeta(slotId);
  const arrStem = norm(meta?.arrangement_id || "");
  let match = null;
  if (arrStem) {
    match =
      renders.find((r) => norm(r.filename) === `${arrStem}.mp3`) ||
      renders.find((r) => norm(r.filename) === `${arrStem}.wav`) ||
      renders.find((r) => norm(r.filename).startsWith(`${arrStem}.`));
  }
  if (!match) match = renders[renders.length - 1];
  if (match && match.url) {
    if (!dom.renderAudioPlayer.getAttribute("src") || !dom.renderAudioPlayer.src.endsWith(match.url)) {
      dom.renderAudioPlayer.src = match.url;
    }
    updateRenderDownloadLinks(match.url, match.filename || arrStem || "mix");
    dom.renderPlayerWrap.classList.remove("hidden");
  }
}

// ===========================================================================
// Undo / Redo History Stack (per Mix Slot, up to 50 steps)
// ===========================================================================

function getActiveHistory() {
  const key = norm(state.activeSlot || "mix_a");
  if (!state.historyBySlot[key]) {
    state.historyBySlot[key] = { undo: [], redo: [] };
  }
  return state.historyBySlot[key];
}

function updateHistoryButtons() {
  const hist = getActiveHistory();
  if (dom.btnUndo) {
    dom.btnUndo.disabled = hist.undo.length === 0;
    const top = hist.undo[hist.undo.length - 1];
    dom.btnUndo.title = top ? `Undo: ${top.label} (Ctrl+Z)` : "Nothing to undo (Ctrl+Z)";
  }
  if (dom.btnRedo) {
    dom.btnRedo.disabled = hist.redo.length === 0;
    const top = hist.redo[hist.redo.length - 1];
    dom.btnRedo.title = top ? `Redo: ${top.label} (Ctrl+Shift+Z / Ctrl+Y)` : "Nothing to redo (Ctrl+Shift+Z / Ctrl+Y)";
  }
}

function logStudioEvent(eventName, details = {}, { beacon = false } = {}) {
  const slug = state.currentSlug;
  if (!slug || norm(slug) === norm(DEMO_SLUG) || state.projectData?.isDemo) return;
  const meta = getSlotMeta(state.activeSlot);
  const payload = JSON.stringify({
    event: String(eventName || "ui_event"),
    slot: state.activeSlot,
    arrangement: meta?.arrangement_id || null,
    details: details && typeof details === "object" ? details : {},
  });
  const url = `/api/projects/${encodeURIComponent(slug)}/events`;
  try {
    if (beacon && typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
      navigator.sendBeacon(url, new Blob([payload], { type: "application/json" }));
      return;
    }
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      keepalive: Boolean(beacon),
    }).catch(() => {});
  } catch {
    // Logging must never interrupt editing
  }
}

function pushUndoSnapshot(label, preSnapshot = null) {
  const arr = preSnapshot || state.arrangement;
  if (!arr) return;
  const hist = getActiveHistory();
  hist.undo.push({
    label: label || "Edit",
    arrangement: deepClone(arr),
    selectedClipId: state.selectedClipId,
  });
  if (hist.undo.length > 50) hist.undo.shift();
  hist.redo = [];
  updateHistoryButtons();
  scheduleArrangementAutoSave();
  logStudioEvent("timeline_edit", { action: label || "Edit", clip_id: state.selectedClipId });
}

function applyHistorySnapshot(snap) {
  if (!snap) return;
  const restored = deepClone(snap.arrangement);
  state.arrangement = restored;
  state.arrangementsCache[norm(state.activeSlot)] = restored;
  state.selectedClipId = snap.selectedClipId || null;
  state.dirty = true;
  ensureMixerLanesForArrangement(restored);
  engine.syncMixerNodes();
  engine.onArrangementSwapped();
  renderAll();
  updateHistoryButtons();
  scheduleArrangementAutoSave();
}

function performUndo() {
  const hist = getActiveHistory();
  if (hist.undo.length === 0 || !state.arrangement) return;
  const prev = hist.undo.pop();
  hist.redo.push({
    label: prev.label,
    arrangement: deepClone(state.arrangement),
    selectedClipId: state.selectedClipId,
  });
  applyHistorySnapshot(prev);
  logStudioEvent("undo", { action: prev.label });
  showToast(`Undid: ${prev.label}`);
}

function performRedo() {
  const hist = getActiveHistory();
  if (hist.redo.length === 0 || !state.arrangement) return;
  const next = hist.redo.pop();
  hist.undo.push({
    label: next.label,
    arrangement: deepClone(state.arrangement),
    selectedClipId: state.selectedClipId,
  });
  applyHistorySnapshot(next);
  logStudioEvent("redo", { action: next.label });
  showToast(`Redid: ${next.label}`);
}

function getSlotDisplayLabel(slotId) {
  const meta = getSlotMeta(slotId);
  const base = meta?.label || `Mix ${String(slotId || "a").replace(/^mix_/i, "").toUpperCase()}`;
  const iter = meta?.iteration ? `v${meta.iteration}` : "";
  const totalSlots = state.projectData?.blind_ab?.length || 0;
  if (!state.revealed || !meta) {
    return totalSlots > 2 && iter ? `${base} ${iter}` : base;
  }
  const shortLetter = String(meta.label || slotId || "A").replace(/^mix[\s_]*/i, "").trim().toUpperCase();
  const provKey = norm(meta.provider);
  const shortProv =
    provKey === "chatgpt" ? "Astra" :
    provKey === "gemini" ? "Gemini" :
    provKey === "human" ? "Human" :
    String(meta.provider || "");
  return totalSlots > 2 && iter ? `${shortLetter}${iter}·${shortProv}` : `${shortLetter}·${shortProv}`;
}

function ensureMixerLanesForArrangement(arr) {
  const tracks = arr.tracks || [];
  for (const track of tracks) {
    const stems = getStemsForTrack(arr, track.track_id);
    for (const stem of stems) {
      const key = laneKey(track.track_id, stem);
      if (!state.mixer[key]) {
        state.mixer[key] = { mute: false, solo: false, hpf: false, volume: 0.9 };
      }
    }
  }
}

function getStemsForTrack(arr, trackId) {
  const tid = norm(trackId);
  const seen = new Set(DEFAULT_STEMS);
  for (const clip of arr.clips || []) {
    if (norm(clip.track_id) === tid && clip.stem) {
      seen.add(norm(clip.stem));
    }
  }
  const ordered = [...DEFAULT_STEMS];
  for (const s of seen) {
    if (!ordered.includes(s)) ordered.push(s);
  }
  return ordered;
}

// ===========================================================================
// Rendering: Topbar, Mixer, Ruler, Loop Bracket, Sections, Stem Lanes, Inspector
// ===========================================================================

function renderAll() {
  renderTopbar();
  renderMixerAndTimeline();
  renderMixRibbon();
  renderRuler();
  renderLoopBracket();
  renderSections();
  renderTrainingLane();
  renderTrainingInspector();
  renderClipInspector();
  renderPinsList();
  renderAiCoProducer();
  updatePlayheadVisual();
}

function renderTopbar() {
  const arr = state.arrangement;
  if (!arr) return;
  dom.masterBpmInput.value = arr.master?.bpm ?? 128;
  dom.masterKeyReadout.textContent = arr.master?.key || "—";
  dom.masterCamelotBadge.textContent = arr.master?.camelot || "—";

  const allSlots = (state.projectData?.blind_ab && state.projectData.blind_ab.length > 0)
    ? state.projectData.blind_ab
    : [
        { blind_id: "mix_a", label: "Mix A" },
        { blind_id: "mix_b", label: "Mix B" },
      ];
  if (dom.abSwitcher) {
    dom.abSwitcher.innerHTML = "";
    allSlots.forEach((slotMeta, idx) => {
      const sid = norm(slotMeta.blind_id);
      const hasArr = Boolean(state.arrangementsCache[sid]);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ab-btn" + (state.activeSlot === sid ? " active" : "");
      btn.dataset.slot = sid;
      btn.disabled = !hasArr;
      btn.style.opacity = hasArr ? "1" : "0.45";
      btn.title = `Switch instantly to ${slotMeta.label || sid.toUpperCase()}${slotMeta.iteration ? ` (v${slotMeta.iteration})` : ""}${idx < 9 ? ` (${idx + 1})` : ""}`;
      btn.innerHTML = `<span class="ab-dot"></span><span></span>`;
      btn.querySelector("span:last-child").textContent = getSlotDisplayLabel(sid);
      btn.addEventListener("click", () => selectSlot(sid));
      dom.abSwitcher.appendChild(btn);
    });
  }

  dom.btnRevealModels.classList.toggle("revealed", state.revealed);
  dom.revealLabel.textContent = state.revealed ? "Hide" : "Reveal";

  const meta = getSlotMeta(state.activeSlot);
  if (state.revealed && meta) {
    dom.activeMixSubtitle.textContent = `Revealed: ${meta.label} = ${meta.provider} (${meta.model})`;
  } else {
    const activeLabel = getSlotDisplayLabel(state.activeSlot);
    const keyHint = allSlots.length > 1 ? `1–${Math.min(allSlots.length, 9)}` : "1";
    dom.activeMixSubtitle.textContent = `Blind Mode Active · Auditioning ${activeLabel} (press ${keyHint} to hot-swap)`;
  }

  dom.btnLoop.classList.toggle("active", state.loopEnabled);
  dom.loopRangeLabel.textContent = `${state.loopStartBar + 1}–${state.loopEndBar + 1}`;
  dom.pinLoopBarsBadge.textContent = `Bars ${state.loopStartBar + 1} – ${state.loopEndBar + 1}`;
  if (dom.auditionLoopBadge) {
    dom.auditionLoopBadge.textContent = `Bars ${state.loopStartBar + 1} – ${state.loopEndBar + 1}`;
  }
}

function syncMixerLaneUiStates() {
  const anySolo = Object.values(state.mixer).some((m) => m.solo);

  dom.mixerLanesList.querySelectorAll(".mixer-lane-row").forEach((mRow) => {
    const key = norm(mRow.dataset.laneKey);
    const mCfg = state.mixer[key] || { mute: false, solo: false, hpf: false, volume: 0.9 };
    const isEffectivelyMuted = Boolean(mCfg.mute || (anySolo && !mCfg.solo));

    mRow.classList.toggle("is-muted", isEffectivelyMuted);
    mRow.querySelector('[data-action="mute"]')?.classList.toggle("active", Boolean(mCfg.mute));
    mRow.querySelector('[data-action="solo"]')?.classList.toggle("active", Boolean(mCfg.solo));
    mRow.querySelector('[data-action="hpf"]')?.classList.toggle("active", Boolean(mCfg.hpf));
    const activityEl = mRow.querySelector(".lane-activity");
    if (activityEl && !mRow.classList.contains("is-sublane")) {
      activityEl.textContent = mCfg.hpf ? "HPF 140Hz" : "Full Band";
    }
  });

  dom.timelineLanes.querySelectorAll(".timeline-lane-row").forEach((tRow) => {
    const key = norm(tRow.dataset.laneKey || laneKey(tRow.dataset.trackId, tRow.dataset.stem));
    const mCfg = state.mixer[key] || { mute: false, solo: false };
    const isEffectivelyMuted = Boolean(mCfg.mute || (anySolo && !mCfg.solo));
    tRow.classList.toggle("is-muted", isEffectivelyMuted);
  });
}

function packClipsIntoSubLanes(laneClips, minSubLanes = 1) {
  const sorted = [...(laneClips || [])].sort((a, b) => {
    const d = Number(a.timeline_start_bar || 0) - Number(b.timeline_start_bar || 0);
    if (Math.abs(d) > 0.001) return d;
    return String(a.clip_id || "").localeCompare(String(b.clip_id || ""));
  });
  const subLanes = [];
  const ensureLane = (idx) => {
    while (subLanes.length <= idx) subLanes.push([]);
  };
  const fitsInLane = (lane, start, end) =>
    !lane.some((other) => {
      const oStart = Number(other.timeline_start_bar || 0);
      const oEnd = oStart + Math.max(0.05, Number(other.timeline_duration_bars || 0.25));
      return Math.min(end, oEnd) > Math.max(start, oStart) + 0.01;
    });

  for (const clip of sorted) {
    const start = Number(clip.timeline_start_bar || 0);
    const end = start + Math.max(0.05, Number(clip.timeline_duration_bars || 0.25));
    const pref = Number.isInteger(clip.sub_lane) && clip.sub_lane >= 0 ? clip.sub_lane : null;
    if (pref !== null) {
      ensureLane(pref);
      if (fitsInLane(subLanes[pref], start, end)) {
        subLanes[pref].push(clip);
        continue;
      }
    }
    let placed = false;
    for (let i = 0; i < subLanes.length; i++) {
      if (fitsInLane(subLanes[i], start, end)) {
        subLanes[i].push(clip);
        placed = true;
        break;
      }
    }
    if (!placed) {
      subLanes.push([clip]);
    }
  }
  const targetCount = Math.max(1, Number(minSubLanes) || 1);
  ensureLane(targetCount - 1);
  return subLanes;
}

function renderMixerAndTimeline() {
  const arr = state.arrangement;
  if (!arr) return;

  const totalBars = Number(arr.master?.total_bars || 40);
  const timelineWidth = Math.max(800, totalBars * state.barWidthPx);
  dom.timelineContent.style.width = `${timelineWidth}px`;
  dom.timelineContent.style.setProperty("--bar-px", `${state.barWidthPx}px`);

  dom.mixerLanesList.innerHTML = "";
  dom.timelineLanes.innerHTML = "";

  const anySolo = Object.values(state.mixer).some((m) => m.solo);

  for (const track of arr.tracks || []) {
    const tid = track.track_id;
    const stems = getStemsForTrack(arr, tid);

    // Mixer Track Group Header
    const groupHead = document.createElement("div");
    groupHead.className = "mixer-track-group-header";
    groupHead.innerHTML = `
      <span title="${track.artist} — ${track.title}">${track.title}</span>
      <span class="track-badge">${track.source_bpm} BPM · ${track.source_camelot || track.source_key || ""}</span>
    `;
    dom.mixerLanesList.appendChild(groupHead);

    // Timeline Track Group Spacer
    const groupSpacer = document.createElement("div");
    groupSpacer.className = "timeline-track-group-spacer";
    groupSpacer.textContent = `${track.artist} — ${track.title} (${track.pitch_shift_semitones >= 0 ? "+" : ""}${track.pitch_shift_semitones || 0} st)`;
    dom.timelineLanes.appendChild(groupSpacer);

    for (const stem of stems) {
      const key = laneKey(tid, stem);
      const style = getStemStyle(stem);
      const mCfg = state.mixer[key] || { mute: false, solo: false, hpf: false, volume: 0.9 };
      const isEffectivelyMuted = mCfg.mute || (anySolo && !mCfg.solo);

      const laneClips = (arr.clips || []).filter((c) => norm(c.track_id) === norm(tid) && norm(c.stem) === norm(stem));
      const minSubLanes = Math.max(1, Number(state.extraSubLanes[norm(key)] || 1));
      const subLanes = packClipsIntoSubLanes(laneClips, minSubLanes);

      // Left Mixer Channel Strip (Primary row, sub_lane 0)
      const mRow = document.createElement("div");
      mRow.className = `mixer-lane-row${isEffectivelyMuted ? " is-muted" : ""}`;
      mRow.dataset.laneKey = key;
      mRow.dataset.subLane = "0";
      const initDb = gainToSliderDb(mCfg.volume);
      mRow.innerHTML = `
        <div class="lane-accent-bar" style="background:${style.color}"></div>
        <div class="lane-info">
          <span class="lane-stem-name" style="color:${style.color}">${style.label}</span>
          <span class="lane-activity">${mCfg.hpf ? "HPF 140Hz" : "Full Band"}${subLanes.length > 1 ? ` · ${subLanes.length} lanes` : ""}</span>
        </div>
        <div class="lane-buttons">
          <button class="ms-btn mute${mCfg.mute ? " active" : ""}" data-action="mute" title="Mute ${style.label}">M</button>
          <button class="ms-btn solo${mCfg.solo ? " active" : ""}" data-action="solo" title="Solo ${style.label}">S</button>
          <button class="ms-btn hpf${mCfg.hpf ? " active" : ""}" data-action="hpf" title="Toggle 140Hz Bass-Cut HPF">HPF</button>
          <button class="ms-btn sublane-add" data-action="add-sublane" title="Spawn overlay sub-lane for overlapping ${style.label} clips">+</button>
        </div>
        <div class="lane-vol-wrap">
          <input class="lane-vol-slider" type="range" min="-48" max="10" step="0.5" value="${initDb.toFixed(1)}" title="Channel Gain (-∞ to +10 dB)" />
          <span class="lane-vol-db${initDb > 0.05 ? " is-boosted" : ""}" title="Double-click to type exact dB">${gainToDb(mCfg.volume)}</span>
        </div>
      `;

      mRow.querySelector('[data-action="mute"]').addEventListener("click", () => {
        state.mixer[key].mute = !state.mixer[key].mute;
        engine.syncMixerNodes();
        syncMixerLaneUiStates();
        renderMixRibbon();
      });
      mRow.querySelector('[data-action="solo"]').addEventListener("click", () => {
        state.mixer[key].solo = !state.mixer[key].solo;
        engine.syncMixerNodes();
        syncMixerLaneUiStates();
        renderMixRibbon();
      });
      mRow.querySelector('[data-action="hpf"]').addEventListener("click", () => {
        state.mixer[key].hpf = !state.mixer[key].hpf;
        engine.syncMixerNodes();
        syncMixerLaneUiStates();
        renderMixRibbon();
      });
      mRow.querySelector('[data-action="add-sublane"]').addEventListener("click", () => {
        const nk = norm(key);
        const cur = Math.max(subLanes.length, Number(state.extraSubLanes[nk] || 1));
        state.extraSubLanes[nk] = cur + 1;
        renderMixerAndTimeline();
        showToast(`Spawned ${style.label} Overlay ${cur + 1}`);
      });
      const volSlider = mRow.querySelector(".lane-vol-slider");
      const volDb = mRow.querySelector(".lane-vol-db");
      const applyChannelDb = (rawDb) => {
        const clamped = clamp(rawDb, -48, 10);
        const lin = clamped <= -48 ? 0 : dbToGain(clamped);
        state.mixer[key].volume = lin;
        volSlider.value = clamped.toFixed(1);
        volDb.textContent = gainToDb(lin);
        volDb.classList.toggle("is-boosted", clamped > 0.05);
        engine.syncMixerNodes();
        renderMixRibbon();
      };
      volSlider.addEventListener("input", () => applyChannelDb(parseFloat(volSlider.value)));
      volDb.addEventListener("dblclick", (ev) => {
        ev.stopPropagation();
        const cur = state.mixer[key].volume <= 0.0001 ? -48 : clamp(20 * Math.log10(state.mixer[key].volume), -48, 10);
        openInlineDbEditor(volDb, cur, { min: -48, max: 10, onCommit: applyChannelDb });
      });

      dom.mixerLanesList.appendChild(mRow);

      // Right Timeline Stem Lane Rows (Primary + spawned Overlay sub-lanes)
      for (let subIdx = 0; subIdx < subLanes.length; subIdx++) {
        if (subIdx > 0) {
          const mSub = document.createElement("div");
          mSub.className = `mixer-lane-row is-sublane${isEffectivelyMuted ? " is-muted" : ""}`;
          mSub.dataset.laneKey = key;
          mSub.dataset.subLane = String(subIdx);
          const isEmpty = subLanes[subIdx].length === 0;
          mSub.innerHTML = `
            <div class="lane-accent-bar sublane-bar" style="background:${style.color}"></div>
            <div class="lane-info sublane-info">
              <span class="sublane-label">↳ Overlay ${subIdx + 1}</span>
              <span class="lane-activity">${isEmpty ? "Empty — drag clip here" : `${subLanes[subIdx].length} clip${subLanes[subIdx].length === 1 ? "" : "s"}`}</span>
            </div>
            ${isEmpty ? `<button class="ms-btn sublane-close" data-action="close-sublane" title="Collapse empty overlay lane">×</button>` : ""}
          `;
          if (isEmpty) {
            mSub.querySelector('[data-action="close-sublane"]').addEventListener("click", () => {
              const nk = norm(key);
              state.extraSubLanes[nk] = Math.max(1, Number(state.extraSubLanes[nk] || subLanes.length) - 1);
              renderMixerAndTimeline();
            });
          }
          dom.mixerLanesList.appendChild(mSub);
        }

        const tRow = document.createElement("div");
        tRow.className = `timeline-lane-row${subIdx > 0 ? " is-sublane" : ""}${isEffectivelyMuted ? " is-muted" : ""}`;
        tRow.dataset.trackId = tid;
        tRow.dataset.stem = stem;
        tRow.dataset.laneKey = key;
        tRow.dataset.subLane = String(subIdx);

        for (const clip of subLanes[subIdx]) {
          tRow.appendChild(createClipElement(clip, style));
        }

        dom.timelineLanes.appendChild(tRow);
      }
    }

    // Per-song Parked Clips Bin directly under each song's stem lanes
    const trackParked = (arr.parked_clips || []).filter((c) => norm(c.track_id) === norm(tid));
    const tKey = norm(tid);
    const isOpen =
      state.parkedBinsOpen[tKey] !== undefined
        ? Boolean(state.parkedBinsOpen[tKey])
        : trackParked.length > 0;

    const mBinSpacer = document.createElement("div");
    mBinSpacer.className = "mixer-parked-bin-spacer";
    mBinSpacer.dataset.parkedTrack = tKey;
    mBinSpacer.innerHTML = `<span>📦 Parked</span><span>${trackParked.length}</span>`;
    dom.mixerLanesList.appendChild(mBinSpacer);

    const binRow = document.createElement("div");
    binRow.className = "parked-bin-row";
    binRow.dataset.parkedTrack = tKey;

    const binHeader = document.createElement("div");
    binHeader.className = "parked-bin-header";
    binHeader.innerHTML = `
      <span class="parked-bin-toggle">${isOpen ? "▾" : "▸"} 📦 Parked Clips (${trackParked.length})</span>
      <span class="parked-bin-hint">${trackParked.length > 0 ? "↑ Restore (Shift+↑ at playhead) · × Delete" : "Select a clip & press P to park"}</span>
    `;
    binHeader.addEventListener("click", () => {
      state.parkedBinsOpen[tKey] = !isOpen;
      renderMixerAndTimeline();
    });
    binRow.appendChild(binHeader);

    if (isOpen) {
      const tray = document.createElement("div");
      tray.className = "parked-bin-tray";
      if (trackParked.length === 0) {
        const emptyEl = document.createElement("span");
        emptyEl.className = "parked-bin-empty";
        emptyEl.textContent = "No parked clips for this song.";
        tray.appendChild(emptyEl);
      } else {
        for (const pClip of trackParked) {
          const pStyle = getStemStyle(pClip.stem);
          const startBar1 = Number(pClip.timeline_start_bar ?? pClip.start_bar ?? 0) + 1;
          const durB = Number(pClip.timeline_duration_bars || 1);
          const srcS = Number(pClip.source_start_sec || 0).toFixed(1);
          const srcE = Number(pClip.source_end_sec || 0).toFixed(1);
          const chip = document.createElement("div");
          chip.className = "parked-chip";
          chip.style.borderColor = `${pStyle.color}66`;

          const stemBadge = document.createElement("span");
          stemBadge.className = "parked-stem-badge";
          stemBadge.style.color = pStyle.color;
          stemBadge.textContent = pStyle.label;

          const labelEl = document.createElement("span");
          labelEl.className = "parked-chip-label";
          labelEl.title = pClip.rationale || pClip.clip_id;
          labelEl.textContent = pClip.rationale || pClip.clip_id;

          const metaEl = document.createElement("span");
          metaEl.className = "parked-chip-meta";
          metaEl.textContent = `B${startBar1} · ${durB}b · ${srcS}–${srcE}s`;

          const restoreBtn = document.createElement("button");
          restoreBtn.type = "button";
          restoreBtn.className = "parked-btn restore";
          restoreBtn.title = `Restore to Bar ${startBar1} (Shift+Click: restore at Playhead)`;
          restoreBtn.textContent = "↑";
          restoreBtn.addEventListener("click", (ev) => {
            ev.stopPropagation();
            restoreParkedClip(pClip.clip_id, ev);
          });

          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "parked-btn delete";
          delBtn.title = "Permanently delete parked clip";
          delBtn.textContent = "×";
          delBtn.addEventListener("click", (ev) => {
            ev.stopPropagation();
            deleteParkedClip(pClip.clip_id);
          });

          chip.append(stemBadge, labelEl, metaEl, restoreBtn, delBtn);
          tray.appendChild(chip);
        }
      }
      binRow.appendChild(tray);
    }

    dom.timelineLanes.appendChild(binRow);
  }

  // Loop zone overlay shade across timeline lanes
  const shade = document.createElement("div");
  shade.id = "loopRegionShade";
  shade.className = "loop-region-shade";
  shade.style.display = state.loopEnabled ? "block" : "none";
  shade.style.left = `${state.loopStartBar * state.barWidthPx}px`;
  shade.style.width = `${Math.max(4, (state.loopEndBar - state.loopStartBar) * state.barWidthPx)}px`;
  dom.timelineLanes.appendChild(shade);

  syncParkedBinHeights();
}

function syncParkedBinHeights() {
  if (!dom.timelineLanes || !dom.mixerLanesList) return;
  dom.timelineLanes.querySelectorAll(".parked-bin-row").forEach((binRow) => {
    const key = binRow.dataset.parkedTrack;
    const spacer = dom.mixerLanesList.querySelector(`.mixer-parked-bin-spacer[data-parked-track="${key}"]`);
    if (spacer) {
      spacer.style.height = `${binRow.offsetHeight}px`;
    }
  });
}

function buildClipBadgesHtml(clip) {
  const hpfHz = Number(clip.filter?.highpass_hz || 0);
  const gainDb = Number(clip.gain_db || 0);
  const rate = computeClipPlaybackRate(clip, state.arrangement);
  const badges = [];
  if (clip.disabled) badges.push(`<span class="clip-pill disabled-tag" title="Click or press M to enable">DISABLED</span>`);
  if (clip.loop) badges.push(`<span class="clip-pill loop-tag">↻ LOOP</span>`);
  if (Math.abs(rate - 1) >= 0.005 && rate.toFixed(2) !== "1.00") {
    badges.push(`<span class="clip-pill stretch-tag" title="Playback stretch rate">${rate.toFixed(2)}×</span>`);
  }
  if (hpfHz > 0) badges.push(`<span class="clip-pill">HPF ${hpfHz}</span>`);
  if (Math.abs(gainDb) >= 0.5) badges.push(`<span class="clip-pill">${gainDb > 0 ? "+" : ""}${gainDb}dB</span>`);
  return badges.join("");
}

function updateClipSvgAndFadeHandles(el, clip) {
  const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
  const durBeats = dur * 4;
  const fiBeats = Math.max(0, Number(clip.fade_in_beats || 0));
  const foBeats = Math.max(0, Number(clip.fade_out_beats || 0));
  const fiPct = clamp((fiBeats / durBeats) * 100, 0, 100);
  const foPct = clamp((foBeats / durBeats) * 100, 0, 100);

  const fadeShade = el.querySelector(".clip-fade-shade");
  const fadeLine = el.querySelector(".clip-fade-line");
  const rubberPath = el.querySelector(".clip-rubberband-path");

  if (fadeShade && fadeLine) {
    const shadeParts = [];
    const lineParts = [];
    if (fiPct > 0.2) {
      const steps = 10;
      const curvePts = [];
      for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const x = t * fiPct;
        const amp = 0.5 * (1 - Math.cos(Math.PI * t));
        const y = 100 - amp * 100;
        curvePts.push(`${x.toFixed(2)},${y.toFixed(2)}`);
      }
      shadeParts.push(`M 0,0 L ${fiPct.toFixed(2)},0 L ${curvePts.slice().reverse().join(" L ")} Z`);
      lineParts.push(`M ${curvePts.join(" L ")}`);
    }
    if (foPct > 0.2) {
      const steps = 10;
      const startX = 100 - foPct;
      const curvePts = [];
      for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const x = startX + t * foPct;
        const amp = 0.5 * (1 + Math.cos(Math.PI * t));
        const y = 100 - amp * 100;
        curvePts.push(`${x.toFixed(2)},${y.toFixed(2)}`);
      }
      shadeParts.push(`M ${startX.toFixed(2)},0 L 100,0 L 100,100 L ${curvePts.slice().reverse().join(" L ")} Z`);
      lineParts.push(`M ${curvePts.join(" L ")}`);
    }
    fadeShade.setAttribute("d", shadeParts.join(" "));
    fadeLine.setAttribute("d", lineParts.join(" "));
  }

  if (rubberPath) {
    const samples = 48;
    const pts = [];
    for (let i = 0; i <= samples; i++) {
      const frac = i / samples;
      const db = evalGainCurveDb(clip, frac * dur);
      const x = frac * 100;
      const y = kfDbToPctY(db);
      pts.push(`${i === 0 ? "M" : "L"} ${x.toFixed(2)},${y.toFixed(2)}`);
    }
    rubberPath.setAttribute("d", pts.join(" "));
  }

  const inHandle = el.querySelector(".clip-fade-handle.in");
  const outHandle = el.querySelector(".clip-fade-handle.out");
  if (inHandle) {
    inHandle.style.left = `clamp(7px, ${fiPct.toFixed(2)}%, calc(100% - 14px))`;
    inHandle.classList.toggle("has-fade", fiBeats > 0);
    inHandle.title = `Fade In: ${fiBeats.toFixed(2)} beats (drag horizontally)`;
  }
  if (outHandle) {
    outHandle.style.right = `clamp(7px, ${foPct.toFixed(2)}%, calc(100% - 14px))`;
    outHandle.classList.toggle("has-fade", foBeats > 0);
    outHandle.title = `Fade Out: ${foBeats.toFixed(2)} beats (drag horizontally)`;
  }
}

function syncClipKeyframesDom(el, clip) {
  el.querySelectorAll(".clip-kf-dot").forEach((d) => d.remove());
  const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
  const curve = Array.isArray(clip.gain_curve) ? clip.gain_curve : [];

  curve.forEach((pt, idx) => {
    const dot = document.createElement("div");
    dot.className = "clip-kf-dot";
    const xPct = clamp((Number(pt.bar_offset ?? 0) / dur) * 100, 0, 100);
    const yPct = kfDbToPctY(pt.gain_db ?? 0);
    dot.style.left = `${xPct.toFixed(2)}%`;
    dot.style.top = `${yPct.toFixed(2)}%`;
    dot.title = `${Number(pt.gain_db || 0) >= 0 ? "+" : ""}${Number(pt.gain_db || 0).toFixed(1)} dB @ ${Number(pt.bar_offset || 0).toFixed(2)}b (Drag: move · Right/Alt-Click: delete)`;

    dot.addEventListener("contextmenu", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      pushUndoSnapshot("Delete volume keyframe");
      clip.gain_curve.splice(idx, 1);
      normalizeGainCurve(clip);
      state.dirty = true;
      updateClipSvgAndFadeHandles(el, clip);
      syncClipKeyframesDom(el, clip);
      engine.onArrangementSwapped();
      renderMixRibbon();
      renderClipInspector();
    });

    dot.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
      if (ev.button === 2) return;
      selectClip(clip.clip_id);

      if (ev.altKey) {
        pushUndoSnapshot("Delete volume keyframe");
        clip.gain_curve.splice(idx, 1);
        normalizeGainCurve(clip);
        state.dirty = true;
        updateClipSvgAndFadeHandles(el, clip);
        syncClipKeyframesDom(el, clip);
        engine.onArrangementSwapped();
        renderMixRibbon();
        renderClipInspector();
        return;
      }

      const preDrag = state.arrangement ? deepClone(state.arrangement) : null;
      const origOff = Number(pt.bar_offset ?? 0);
      const origDb = Number(pt.gain_db ?? 0);
      dot.classList.add("dragging");
      showFloatingReadout(ev.clientX, ev.clientY, `${origDb >= 0 ? "+" : ""}${origDb.toFixed(1)} dB @ ${origOff.toFixed(2)}b`);

      const onMove = (moveEv) => {
        const rect = el.getBoundingClientRect();
        const relX = clamp((moveEv.clientX - rect.left) / Math.max(10, rect.width), 0, 1);
        const relYPct = clamp(((moveEv.clientY - rect.top) / Math.max(10, rect.height)) * 100, KF_Y_TOP, KF_Y_BOT);
        const curDur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));

        pt.bar_offset = Math.round(relX * curDur * 100) / 100;
        pt.gain_db = kfPctYToDb(relYPct);

        dot.style.left = `${(relX * 100).toFixed(2)}%`;
        dot.style.top = `${kfDbToPctY(pt.gain_db).toFixed(2)}%`;
        showFloatingReadout(
          moveEv.clientX,
          moveEv.clientY,
          `${pt.gain_db >= 0 ? "+" : ""}${pt.gain_db.toFixed(1)} dB @ ${pt.bar_offset.toFixed(2)}b`
        );
        updateClipSvgAndFadeHandles(el, clip);
        renderMixRibbon();
        state.dirty = true;
      };

      const onUp = () => {
        dot.classList.remove("dragging");
        hideFloatingReadout();
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        const movedKf = Math.abs(pt.bar_offset - origOff) > 0.005 || Math.abs(pt.gain_db - origDb) > 0.05;
        normalizeGainCurve(clip);
        if (movedKf && preDrag) {
          pushUndoSnapshot("Move volume keyframe", preDrag);
        }
        engine.onArrangementSwapped();
        updateClipSvgAndFadeHandles(el, clip);
        syncClipKeyframesDom(el, clip);
        renderMixRibbon();
        renderClipInspector();
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });

    el.appendChild(dot);
  });
}

function addKeyframeToClip(clip, barOffset, gainDb, el = null) {
  const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
  const clampedOff = Math.round(clamp(barOffset, 0, dur) * 100) / 100;
  const clampedDb = Math.round(clamp(gainDb, KF_DB_MIN, KF_DB_MAX) * 2) / 2;

  pushUndoSnapshot("Add volume keyframe");
  clip.gain_curve = Array.isArray(clip.gain_curve) ? clip.gain_curve : [];
  const existing = clip.gain_curve.find((p) => Math.abs(Number(p.bar_offset ?? 0) - clampedOff) < 0.06);
  if (existing) {
    existing.bar_offset = clampedOff;
    existing.gain_db = clampedDb;
  } else {
    clip.gain_curve.push({ bar_offset: clampedOff, gain_db: clampedDb });
  }
  normalizeGainCurve(clip);
  state.dirty = true;
  engine.onArrangementSwapped();
  if (el) {
    updateClipSvgAndFadeHandles(el, clip);
    syncClipKeyframesDom(el, clip);
  } else {
    renderMixerAndTimeline();
  }
  renderMixRibbon();
  renderClipInspector();
}

function createClipElement(clip, style) {
  const el = document.createElement("div");
  const isSelected = norm(clip.clip_id) === norm(state.selectedClipId);
  el.className = `clip-block${isSelected ? " selected" : ""}${clip.disabled ? " is-disabled" : ""}`;
  el.dataset.clipId = clip.clip_id;

  const leftPx = Number(clip.timeline_start_bar || 0) * state.barWidthPx;
  const widthPx = Math.max(20, Number(clip.timeline_duration_bars || 1) * state.barWidthPx);

  el.style.left = `${leftPx}px`;
  el.style.width = `${widthPx}px`;
  el.style.background = `linear-gradient(180deg, ${style.bg} 0%, rgba(10, 14, 22, 0.78) 100%)`;
  el.style.borderColor = isSelected ? "#ffffff" : `${style.color}99`;

  // Mini Waveform Canvas
  const canvas = document.createElement("canvas");
  canvas.className = "clip-wave-canvas";
  canvas.width = Math.max(40, Math.round(widthPx));
  canvas.height = 44;
  drawClipWaveform(canvas, clip, style.color);
  el.appendChild(canvas);

  // SVG Envelope + Gain Curve Rubberband Overlay
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("class", "clip-envelope-svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.innerHTML = `
    <path class="clip-fade-shade" d="" />
    <path class="clip-fade-line" d="" />
    <line class="clip-rubberband-ref" x1="0" y1="${kfDbToPctY(0).toFixed(2)}" x2="100" y2="${kfDbToPctY(0).toFixed(2)}" />
    <path class="clip-rubberband-path" d="" />
  `;
  el.appendChild(svg);

  // Header & Badges
  const head = document.createElement("div");
  head.className = "clip-header";
  head.innerHTML = `<span>${style.label} · ${clip.timeline_duration_bars}b</span><div class="clip-badges">${buildClipBadgesHtml(clip)}</div>`;
  const badgesWrap = head.querySelector(".clip-badges");
  badgesWrap.addEventListener("pointerdown", (ev) => {
    if (ev.target.classList.contains("disabled-tag")) {
      ev.stopPropagation();
      selectClip(clip.clip_id);
      toggleDisableSelectedClip();
    }
  });
  el.appendChild(head);

  const foot = document.createElement("div");
  foot.className = "clip-footer";
  foot.textContent = clip.rationale || `${clip.clip_id} · Bar ${Number(clip.timeline_start_bar) + 1}`;
  el.appendChild(foot);

  // Left & Right Edge Trim/Expand (default) + Rate-Stretch (double-click edge) Handles
  const isThisStretchMode = !clip.loop && norm(state.stretchEditClipId) === norm(clip.clip_id);
  if (isThisStretchMode) {
    el.classList.add("stretch-edit-mode");
  }
  const edgeTip = clip.loop
    ? "Drag edge to resize loop duration"
    : isThisStretchMode
      ? "RATE-STRETCH: Drag to speed up/slow down · Double-click edge to return to Trim"
      : "Drag edge to trim/expand source · Double-click edge for Rate-Stretch";

  const leftResizeHandle = document.createElement("div");
  leftResizeHandle.className = "clip-resize-handle left";
  leftResizeHandle.title = edgeTip;
  el.appendChild(leftResizeHandle);

  const rightResizeHandle = document.createElement("div");
  rightResizeHandle.className = "clip-resize-handle right";
  rightResizeHandle.title = edgeTip;
  el.appendChild(rightResizeHandle);

  const toggleStretchMode = (ev) => {
    ev.stopPropagation();
    ev.preventDefault();
    if (clip.loop) {
      showToast("Disable Loop on this clip to use Rate-Stretch.", "info");
      return;
    }
    const entering = norm(state.stretchEditClipId) !== norm(clip.clip_id);
    document.querySelectorAll(".clip-block.stretch-edit-mode").forEach((n) => n.classList.remove("stretch-edit-mode"));
    state.stretchEditClipId = entering ? clip.clip_id : null;
    el.classList.toggle("stretch-edit-mode", entering);
    const tip = entering
      ? "RATE-STRETCH: Drag to speed up/slow down · Double-click edge to return to Trim"
      : "Drag edge to trim/expand source · Double-click edge for Rate-Stretch";
    leftResizeHandle.title = tip;
    rightResizeHandle.title = tip;
    showToast(
      entering
        ? "Rate-Stretch ON (amber edges) — drag edge to change speed. Double-click edge or pick another clip to return to Trim."
        : "Trim / Expand mode restored.",
      entering ? "warn" : "info"
    );
  };
  leftResizeHandle.addEventListener("dblclick", toggleStretchMode);
  rightResizeHandle.addEventListener("dblclick", toggleStretchMode);

  // Fade-In & Fade-Out Corner Handles
  const bindFadeDrag = (handleEl, isFadeIn) => {
    handleEl.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
      selectClip(clip.clip_id);
      const preDrag = state.arrangement ? deepClone(state.arrangement) : null;
      const origBeats = Math.max(0, Number(isFadeIn ? clip.fade_in_beats : clip.fade_out_beats) || 0);
      const startX = ev.clientX;
      const beatPx = Math.max(4, state.barWidthPx / 4);
      const durBeats = Math.max(0.25, Number(clip.timeline_duration_bars || 1) * 4);
      const maxFadeBeats = Math.min(32, durBeats);

      handleEl.classList.add("dragging");
      showFloatingReadout(ev.clientX, ev.clientY, `${isFadeIn ? "Fade In" : "Fade Out"}: ${origBeats.toFixed(2)}b`);

      const onMove = (moveEv) => {
        const dx = moveEv.clientX - startX;
        const deltaBeats = (isFadeIn ? dx : -dx) / beatPx;
        const snapped = Math.round(clamp(origBeats + deltaBeats, 0, maxFadeBeats) * 4) / 4;
        if (isFadeIn) clip.fade_in_beats = snapped;
        else clip.fade_out_beats = snapped;
        state.dirty = true;
        updateClipSvgAndFadeHandles(el, clip);
        renderMixRibbon();
        renderClipInspector();
        showFloatingReadout(moveEv.clientX, moveEv.clientY, `${isFadeIn ? "Fade In" : "Fade Out"}: ${snapped.toFixed(2)}b`);
      };

      const onUp = () => {
        handleEl.classList.remove("dragging");
        hideFloatingReadout();
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        const curBeats = Number(isFadeIn ? clip.fade_in_beats : clip.fade_out_beats) || 0;
        if (preDrag && Math.abs(curBeats - origBeats) > 0.001) {
          pushUndoSnapshot(isFadeIn ? "Adjust fade-in" : "Adjust fade-out", preDrag);
          engine.onArrangementSwapped();
        }
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  };

  const fadeInHandle = document.createElement("div");
  fadeInHandle.className = "clip-fade-handle in";
  bindFadeDrag(fadeInHandle, true);
  el.appendChild(fadeInHandle);

  const fadeOutHandle = document.createElement("div");
  fadeOutHandle.className = "clip-fade-handle out";
  bindFadeDrag(fadeOutHandle, false);
  el.appendChild(fadeOutHandle);

  // Sync SVG curves, fade handles, and keyframe dots
  updateClipSvgAndFadeHandles(el, clip);
  syncClipKeyframesDom(el, clip);

  // Double-click clip body/rubberband to add a volume keyframe
  el.addEventListener("dblclick", (ev) => {
    if (
      ev.target.classList.contains("clip-resize-handle") ||
      ev.target.classList.contains("clip-fade-handle") ||
      ev.target.classList.contains("clip-kf-dot") ||
      ev.target.classList.contains("disabled-tag")
    ) {
      return;
    }
    ev.stopPropagation();
    const rect = el.getBoundingClientRect();
    const relX = clamp((ev.clientX - rect.left) / Math.max(10, rect.width), 0, 1);
    const relYPct = clamp(((ev.clientY - rect.top) / Math.max(10, rect.height)) * 100, KF_Y_TOP, KF_Y_BOT);
    const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
    addKeyframeToClip(clip, relX * dur, kfPctYToDb(relYPct), el);
  });

  // Pointer interactions: Select, Shift+Click Keyframe, Move Horizontal, Resize Left/Right Edge
  el.addEventListener("pointerdown", (ev) => {
    ev.stopPropagation();
    selectClip(clip.clip_id);

    const isResizeLeft = ev.target.classList.contains("clip-resize-handle") && ev.target.classList.contains("left");
    const isResizeRight = ev.target.classList.contains("clip-resize-handle") && ev.target.classList.contains("right");
    const isResize = isResizeLeft || isResizeRight;

    if (ev.shiftKey && !isResize) {
      const rect = el.getBoundingClientRect();
      const relX = clamp((ev.clientX - rect.left) / Math.max(10, rect.width), 0, 1);
      const relYPct = clamp(((ev.clientY - rect.top) / Math.max(10, rect.height)) * 100, KF_Y_TOP, KF_Y_BOT);
      const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
      addKeyframeToClip(clip, relX * dur, kfPctYToDb(relYPct), el);
      return;
    }

    const startX = ev.clientX;
    const origStart = Number(clip.timeline_start_bar || 0);
    const origDur = Number(clip.timeline_duration_bars || 1);
    const origEnd = origStart + origDur;
    const origSubLane = Number.isInteger(clip.sub_lane) && clip.sub_lane >= 0 ? clip.sub_lane : 0;
    const thisLaneKey = norm(laneKey(clip.track_id, clip.stem));
    let pendingSubLane = origSubLane;
    const origCurve = Array.isArray(clip.gain_curve) ? deepClone(clip.gain_curve) : null;
    const totalBars = Number(state.arrangement?.master?.total_bars || 40);
    const preDragArrangement = state.arrangement ? deepClone(state.arrangement) : null;

    const round3 = (n) => Math.round(n * 1000) / 1000;
    const masterBpm = Number(state.arrangement?.master?.bpm || 128);
    const secPerBar = (60 / masterBpm) * 4;
    const origSrcStart = Number(clip.source_start_sec || 0);
    const origSrcEnd = Number(clip.source_end_sec ?? (origSrcStart + origDur * secPerBar));
    const origSrcSpan = Math.max(0.05, origSrcEnd - origSrcStart);
    const srcSecPerTimelineBar = origSrcSpan / Math.max(0.25, origDur);
    const rawMaxSrc = getStemDurationSec(clip.track_id, clip.stem);
    const maxSrcSec = rawMaxSrc > 0 ? Math.max(rawMaxSrc, origSrcEnd) : Infinity;
    const isStretchEdit = isResize && !clip.loop && norm(state.stretchEditClipId) === norm(clip.clip_id);

    el.classList.add("dragging");
    const onMove = (moveEv) => {
      const dx = moveEv.clientX - startX;
      const deltaBars = dx / state.barWidthPx;
      const snap = state.snapBars || 1;

      if (isResizeLeft) {
        const rawStart = origStart + deltaBars;
        const snappedStart = Math.round(rawStart / snap) * snap;
        const newStart = clamp(snappedStart, 0, Math.max(0, origEnd - 0.25));
        if (isStretchEdit) {
          const newDur = Math.max(0.25, origEnd - newStart);
          clip.timeline_start_bar = round3(newStart);
          clip.timeline_duration_bars = round3(newDur);
          clip.stretch_mode = "fit_to_clip";
          const rate = computeClipPlaybackRate(clip, state.arrangement);
          showFloatingReadout(moveEv.clientX, moveEv.clientY, `Stretch: ${rate.toFixed(2)}× (${clip.timeline_duration_bars}b)`);
        } else if (!clip.loop) {
          const desiredDelta = newStart - origStart;
          const rawSrcStart = origSrcStart + desiredDelta * srcSecPerTimelineBar;
          const clampedSrcStart = clamp(rawSrcStart, 0, origSrcEnd - 0.05);
          const appliedDelta = (clampedSrcStart - origSrcStart) / srcSecPerTimelineBar;
          const appliedStart = clamp(origStart + appliedDelta, 0, Math.max(0, origEnd - 0.25));
          const appliedDur = Math.max(0.25, origEnd - appliedStart);
          clip.timeline_start_bar = round3(appliedStart);
          clip.timeline_duration_bars = round3(appliedDur);
          clip.source_start_sec = round3(clampedSrcStart);
          showFloatingReadout(moveEv.clientX, moveEv.clientY, `Trim In: ${clip.source_start_sec.toFixed(2)}s (${clip.timeline_duration_bars}b)`);
        } else {
          const newDur = Math.max(0.25, origEnd - newStart);
          clip.timeline_start_bar = round3(newStart);
          clip.timeline_duration_bars = round3(newDur);
        }
        if (origCurve) {
          const shift = clip.timeline_start_bar - origStart;
          clip.gain_curve = origCurve.map((p) => ({
            bar_offset: clamp(Number(p.bar_offset ?? 0) - shift, 0, clip.timeline_duration_bars),
            gain_db: Number(p.gain_db ?? 0),
          }));
        }
        el.style.left = `${clip.timeline_start_bar * state.barWidthPx}px`;
        el.style.width = `${Math.max(20, clip.timeline_duration_bars * state.barWidthPx)}px`;
        head.querySelector("span").textContent = `${style.label} · ${clip.timeline_duration_bars}b`;
        badgesWrap.innerHTML = buildClipBadgesHtml(clip);
        updateClipSvgAndFadeHandles(el, clip);
        syncClipKeyframesDom(el, clip);
        state.dirty = true;
      } else if (isResizeRight) {
        const rawDur = origDur + deltaBars;
        const snappedDur = Math.round(rawDur / snap) * snap;
        const maxDur = Math.max(0.25, totalBars - origStart);
        const newDur = clamp(snappedDur, 0.25, maxDur);
        if (isStretchEdit) {
          clip.timeline_duration_bars = round3(newDur);
          clip.stretch_mode = "fit_to_clip";
          const rate = computeClipPlaybackRate(clip, state.arrangement);
          showFloatingReadout(moveEv.clientX, moveEv.clientY, `Stretch: ${rate.toFixed(2)}× (${clip.timeline_duration_bars}b)`);
        } else if (!clip.loop) {
          const desiredDelta = newDur - origDur;
          const rawSrcEnd = origSrcEnd + desiredDelta * srcSecPerTimelineBar;
          const clampedSrcEnd = clamp(rawSrcEnd, origSrcStart + 0.05, maxSrcSec);
          const appliedDelta = (clampedSrcEnd - origSrcEnd) / srcSecPerTimelineBar;
          const appliedDur = clamp(origDur + appliedDelta, 0.25, maxDur);
          clip.timeline_duration_bars = round3(appliedDur);
          clip.source_end_sec = round3(clampedSrcEnd);
          showFloatingReadout(moveEv.clientX, moveEv.clientY, `Trim Out: ${clip.source_end_sec.toFixed(2)}s (${clip.timeline_duration_bars}b)`);
        } else {
          clip.timeline_duration_bars = round3(newDur);
        }
        if (origCurve) {
          clip.gain_curve = origCurve.map((p) => ({
            bar_offset: clamp(Number(p.bar_offset ?? 0), 0, clip.timeline_duration_bars),
            gain_db: Number(p.gain_db ?? 0),
          }));
        }
        el.style.width = `${Math.max(20, clip.timeline_duration_bars * state.barWidthPx)}px`;
        head.querySelector("span").textContent = `${style.label} · ${clip.timeline_duration_bars}b`;
        badgesWrap.innerHTML = buildClipBadgesHtml(clip);
        updateClipSvgAndFadeHandles(el, clip);
        syncClipKeyframesDom(el, clip);
        state.dirty = true;
      } else {
        const rawStart = origStart + deltaBars;
        const snappedStart = Math.max(0, Math.round(rawStart / snap) * snap);
        clip.timeline_start_bar = clamp(snappedStart, 0, Math.max(0, totalBars - origDur));
        el.style.left = `${clip.timeline_start_bar * state.barWidthPx}px`;
        if (Math.abs(clip.timeline_start_bar - origStart) > 0.001) {
          state.dirty = true;
        }
        // Check vertical hover over another sub-lane of the same (track_id, stem)
        const hitRows = dom.timelineLanes.querySelectorAll(".timeline-lane-row");
        hitRows.forEach((row) => {
          row.classList.remove("sublane-drop-target");
          if (norm(row.dataset.laneKey) !== thisLaneKey) return;
          const r = row.getBoundingClientRect();
          if (moveEv.clientY >= r.top && moveEv.clientY <= r.bottom) {
            const sl = parseInt(row.dataset.subLane || "0", 10) || 0;
            pendingSubLane = sl;
            if (sl !== origSubLane) row.classList.add("sublane-drop-target");
          }
        });
      }
      renderClipInspector();
    };

    const onUp = () => {
      el.classList.remove("dragging");
      dom.timelineLanes.querySelectorAll(".sublane-drop-target").forEach((r) => r.classList.remove("sublane-drop-target"));
      hideFloatingReadout();
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      const subLaneChanged = !isResize && pendingSubLane !== origSubLane;
      if (subLaneChanged) {
        if (pendingSubLane === 0) delete clip.sub_lane;
        else clip.sub_lane = pendingSubLane;
        state.dirty = true;
      }
      const hasChanged =
        subLaneChanged ||
        Math.abs(clip.timeline_start_bar - origStart) > 0.001 ||
        Math.abs(clip.timeline_duration_bars - origDur) > 0.001 ||
        Math.abs(Number(clip.source_start_sec || 0) - origSrcStart) > 0.001 ||
        Math.abs(Number(clip.source_end_sec ?? origSrcEnd) - origSrcEnd) > 0.001;
      if (hasChanged) {
        if (isResize) normalizeGainCurve(clip);
        if (preDragArrangement) {
          pushUndoSnapshot(isStretchEdit ? "Stretch clip" : (isResize ? "Trim clip" : "Move clip"), preDragArrangement);
        }
        engine.onArrangementSwapped();
        renderMixerAndTimeline();
        renderMixRibbon();
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });

  return el;
}

function drawClipWaveform(canvas, clip, color) {
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  ctx.fillStyle = `${color}55`;

  const barsCount = Math.max(12, Math.floor(w / 3));
  const midY = h * 0.56;

  // Instant O(barsCount) lookup from precomputed or cached 256-bin peak array
  const peaks = getStemPeaks(clip.track_id, clip.stem);
  if (peaks && peaks.length > 0) {
    const totalBins = peaks.length;
    const durSec = getStemDurationSec(clip.track_id, clip.stem, clip);
    const srcStart = clamp(Number(clip.source_start_sec || 0), 0, durSec);
    const rawEnd = Number(clip.source_end_sec || durSec);
    const srcEnd = clamp(rawEnd > srcStart ? rawEnd : durSec, srcStart + 0.05, durSec);
    const startFrac = srcStart / durSec;
    const endFrac = srcEnd / durSec;
    const spanFrac = Math.max(0.001, endFrac - startFrac);

    for (let i = 0; i < barsCount; i++) {
      const frac = startFrac + (i / barsCount) * spanFrac;
      const binIdx = Math.min(totalBins - 1, Math.max(0, Math.floor(frac * totalBins)));
      const peak = Number(peaks[binIdx] || 0);
      const barH = Math.max(2, peak * h * 0.72);
      ctx.fillRect(i * 3, midY - barH / 2, 2, barH);
    }
    return;
  }

  // Deterministic procedural stem-textured waveform for Synth Preview
  let seed = 0;
  const idStr = String(clip.clip_id || "clip");
  for (let i = 0; i < idStr.length; i++) seed = (seed * 31 + idStr.charCodeAt(i)) % 9973;

  const stemLower = norm(clip.stem);
  for (let i = 0; i < barsCount; i++) {
    const t = i / barsCount;
    const beatPhase = (i * 3) / Math.max(8, state.barWidthPx / 4);
    const pseudo = Math.abs(Math.sin(seed + i * 0.65) * Math.cos(i * 0.23 + seed));
    let amp = 0.28 + pseudo * 0.55;
    if (stemLower === "drums") amp = (i % 4 === 0 ? 0.88 : 0.22) + pseudo * 0.2;
    if (stemLower === "bass") amp = 0.45 + Math.abs(Math.sin(beatPhase * Math.PI)) * 0.4;
    if (stemLower === "vocals") amp = 0.15 + Math.abs(Math.sin(t * Math.PI * 5 + seed)) * 0.72;
    const barH = Math.max(2, amp * h * 0.68);
    ctx.fillRect(i * 3, midY - barH / 2, 2, barH);
  }
}

function renderRuler() {
  const arr = state.arrangement;
  if (!arr) return;
  const totalBars = Number(arr.master?.total_bars || 40);
  const width = Math.max(800, totalBars * state.barWidthPx);
  const height = 38;
  const dpr = window.devicePixelRatio || 1;

  dom.rulerCanvas.width = Math.round(width * dpr);
  dom.rulerCanvas.height = Math.round(height * dpr);
  dom.rulerCanvas.style.width = `${width}px`;
  dom.rulerCanvas.style.height = `${height}px`;

  const ctx = dom.rulerCanvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);

  ctx.font = "600 10px 'JetBrains Mono', Consolas, monospace";
  ctx.textBaseline = "bottom";

  for (let bar = 0; bar <= totalBars; bar++) {
    const x = Math.round(bar * state.barWidthPx) + 0.5;
    const isPhrase = bar % 4 === 0;

    // Bar tick
    ctx.strokeStyle = isPhrase ? "rgba(148, 163, 184, 0.48)" : "rgba(148, 163, 184, 0.22)";
    ctx.beginPath();
    ctx.moveTo(x, isPhrase ? 16 : 24);
    ctx.lineTo(x, height);
    ctx.stroke();

    // Beat sub-ticks
    if (state.barWidthPx >= 32 && bar < totalBars) {
      ctx.strokeStyle = "rgba(148, 163, 184, 0.11)";
      for (let b = 1; b < 4; b++) {
        const bx = Math.round(bar * state.barWidthPx + (b * state.barWidthPx) / 4) + 0.5;
        ctx.beginPath();
        ctx.moveTo(bx, 31);
        ctx.lineTo(bx, height);
        ctx.stroke();
      }
    }

    // Bar number label (1-indexed musical bar)
    if (bar < totalBars && (state.barWidthPx >= 28 || bar % 2 === 0)) {
      ctx.fillStyle = isPhrase ? "#e2e8f0" : "#64748b";
      ctx.fillText(String(bar + 1), x + 4, height - 4);
    }
  }
}

function renderLoopBracket() {
  const left = state.loopStartBar * state.barWidthPx;
  const width = Math.max(24, (state.loopEndBar - state.loopStartBar) * state.barWidthPx);
  dom.loopBracket.style.left = `${left}px`;
  dom.loopBracket.style.width = `${width}px`;
  dom.loopBracket.classList.toggle("inactive", !state.loopEnabled);
  dom.loopBracketText.textContent = `LOOP ${state.loopStartBar + 1}–${state.loopEndBar + 1}`;
  dom.loopRangeLabel.textContent = `${state.loopStartBar + 1}–${state.loopEndBar + 1}`;
  dom.pinLoopBarsBadge.textContent = `Bars ${state.loopStartBar + 1} – ${state.loopEndBar + 1}`;
  if (dom.auditionLoopBadge) {
    dom.auditionLoopBadge.textContent = `Bars ${state.loopStartBar + 1} – ${state.loopEndBar + 1}`;
  }

  const shade = document.getElementById("loopRegionShade");
  if (shade) {
    shade.style.display = state.loopEnabled ? "block" : "none";
    shade.style.left = `${left}px`;
    shade.style.width = `${width}px`;
  }
}

function renderSections() {
  const arr = state.arrangement;
  dom.sectionLane.innerHTML = "";
  if (!arr || !Array.isArray(arr.sections)) return;

  for (const sec of arr.sections) {
    const style = getSectionStyle(sec.name);
    const el = document.createElement("div");
    el.className = "section-block";
    el.style.left = `${sec.start_bar * state.barWidthPx + 1}px`;
    el.style.width = `${Math.max(24, (sec.end_bar - sec.start_bar) * state.barWidthPx - 2)}px`;
    el.style.background = style.bg;
    el.style.borderColor = style.border;
    el.style.color = style.text;
    el.title = `${sec.name} (Bars ${sec.start_bar + 1}–${sec.end_bar + 1})\n${sec.blend_note || ""}\nClick: cue playhead · Double-click: loop section`;

    const energyPct = sec.energy != null ? `${Math.round(sec.energy * 100)}%` : "";
    el.innerHTML = `<span>${sec.name}</span><span class="section-energy">${energyPct}</span>`;

    el.addEventListener("click", () => {
      engine.seek(sec.start_bar);
      updatePlayheadVisual();
    });

    el.addEventListener("dblclick", () => {
      state.loopStartBar = sec.start_bar;
      state.loopEndBar = sec.end_bar;
      state.loopEnabled = true;
      engine.seek(sec.start_bar);
      renderTopbar();
      renderLoopBracket();
      updatePlayheadVisual();
      showToast(`Looping section "${sec.name}" (Bars ${sec.start_bar + 1}–${sec.end_bar + 1})`);
    });

    dom.sectionLane.appendChild(el);
  }
}

// ===========================================================================
// Clip Inspector (Two-Way Live Binding)
// ===========================================================================

function getSelectedClip() {
  if (!state.arrangement || !state.selectedClipId) return null;
  return (state.arrangement.clips || []).find((c) => norm(c.clip_id) === norm(state.selectedClipId)) || null;
}

function selectClip(clipId) {
  if (state.stretchEditClipId && norm(state.stretchEditClipId) !== norm(clipId)) {
    state.stretchEditClipId = null;
    document.querySelectorAll(".clip-block.stretch-edit-mode").forEach((el) => el.classList.remove("stretch-edit-mode"));
  }
  state.selectedClipId = clipId;
  switchTab("clip");
  renderClipInspector();
  document.querySelectorAll(".clip-block").forEach((el) => {
    el.classList.toggle("selected", norm(el.dataset.clipId) === norm(clipId));
  });
}

function renderClipInspector() {
  const clip = getSelectedClip();
  if (!clip) {
    dom.clipEmptyState.classList.remove("hidden");
    dom.clipEditor.classList.add("hidden");
    return;
  }

  dom.clipEmptyState.classList.add("hidden");
  dom.clipEditor.classList.remove("hidden");

  const track = (state.arrangement.tracks || []).find((t) => norm(t.track_id) === norm(clip.track_id));
  const style = getStemStyle(clip.stem);

  dom.inspClipTitle.textContent = `${style.label} Clip`;
  dom.inspClipTitle.style.color = style.color;
  dom.inspClipMeta.textContent = `${track ? track.title : clip.track_id} · ${clip.clip_id}`;

  dom.inspStartBar.value = Number(clip.timeline_start_bar || 0) + 1;
  dom.inspDurationBars.value = Number(clip.timeline_duration_bars || 4);

  const gainDb = Number(clip.gain_db || 0);
  dom.inspGainDb.value = gainDb;
  dom.inspGainVal.textContent = `${gainDb >= 0 ? "+" : ""}${gainDb.toFixed(1)} dB`;

  dom.inspLoop.checked = Boolean(clip.loop);
  dom.inspFadeIn.value = Number(clip.fade_in_beats || 0);
  dom.inspFadeOut.value = Number(clip.fade_out_beats || 0);
  if (dom.inspSubLane) {
    const sl = Number.isInteger(clip.sub_lane) && clip.sub_lane >= 0 ? clip.sub_lane : 0;
    const maxOpt = Math.max(3, sl);
    if (dom.inspSubLane.options.length <= maxOpt) {
      for (let i = dom.inspSubLane.options.length; i <= maxOpt; i++) {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = i === 0 ? "Lane 1 (Primary)" : `Overlay ${i + 1}`;
        dom.inspSubLane.appendChild(opt);
      }
    }
    dom.inspSubLane.value = String(sl);
  }

  if (dom.btnToggleDisableClip) {
    const isDisabled = Boolean(clip.disabled);
    dom.btnToggleDisableClip.textContent = isDisabled ? "✓ Enable" : "⊘ Disable";
    dom.btnToggleDisableClip.classList.toggle("active", isDisabled);
  }
  const kfCount = Array.isArray(clip.gain_curve) ? clip.gain_curve.length : 0;
  if (dom.inspKfCount) {
    dom.inspKfCount.textContent = `${kfCount} pt${kfCount === 1 ? "" : "s"}`;
  }
  if (dom.btnResetGainCurve) {
    dom.btnResetGainCurve.disabled = kfCount === 0;
  }

  const hpf = Number(clip.filter?.highpass_hz || 0);
  dom.inspHighpass.value = hpf;
  dom.inspHpfVal.textContent = hpf > 0 ? `${hpf} Hz` : "Off";

  const visPri = Number(clip.visual_priority ?? 5);
  dom.inspVisualPriority.value = visPri;
  dom.inspVisPriVal.textContent = String(visPri);
  dom.inspVisualMode.value = clip.visual_mode || "auto";
  dom.inspRationale.value = clip.rationale || "";
}

function deleteSelectedClip() {
  const clip = getSelectedClip();
  if (!clip || !state.arrangement) return;
  pushUndoSnapshot("Delete clip");
  state.arrangement.clips = (state.arrangement.clips || []).filter((c) => norm(c.clip_id) !== norm(clip.clip_id));
  state.selectedClipId = null;
  state.dirty = true;
  engine.onArrangementSwapped();
  renderMixerAndTimeline();
  renderMixRibbon();
  renderClipInspector();
  showToast("Removed clip from timeline");
}

function toggleDisableSelectedClip() {
  const clip = getSelectedClip();
  if (!clip || !state.arrangement) return;
  const nextDisabled = !Boolean(clip.disabled);
  pushUndoSnapshot(nextDisabled ? "Disable clip" : "Enable clip");
  clip.disabled = nextDisabled;
  state.dirty = true;
  engine.onArrangementSwapped();
  renderMixerAndTimeline();
  renderMixRibbon();
  renderClipInspector();
  showToast(nextDisabled ? "Clip disabled (muted)" : "Clip enabled");
}

function parkSelectedClip() {
  const clip = getSelectedClip();
  if (!clip || !state.arrangement) return;
  pushUndoSnapshot("Park clip");
  state.arrangement.parked_clips = Array.isArray(state.arrangement.parked_clips)
    ? state.arrangement.parked_clips
    : [];
  const parkedCopy = deepClone(clip);
  state.arrangement.clips = (state.arrangement.clips || []).filter((c) => norm(c.clip_id) !== norm(clip.clip_id));
  state.arrangement.parked_clips.push(parkedCopy);
  state.parkedBinsOpen[norm(clip.track_id)] = true;
  state.selectedClipId = null;
  state.dirty = true;
  engine.onArrangementSwapped();
  renderMixerAndTimeline();
  renderMixRibbon();
  renderClipInspector();
  showToast(`Parked ${getStemStyle(clip.stem).label} clip in bin`);
}

function restoreParkedClip(clipId, ev = null) {
  const arr = state.arrangement;
  if (!arr || !Array.isArray(arr.parked_clips)) return;
  const idx = arr.parked_clips.findIndex((c) => norm(c.clip_id) === norm(clipId));
  if (idx < 0) return;

  pushUndoSnapshot("Restore parked clip");
  const [restored] = arr.parked_clips.splice(idx, 1);
  const clipCopy = deepClone(restored);
  const totalBars = Number(arr.master?.total_bars || 40);
  const dur = Math.max(0.25, Number(clipCopy.timeline_duration_bars || 1));

  if (ev?.shiftKey) {
    const snap = state.snapBars || 0.25;
    const snappedPlayhead = Math.round(engine.playheadBar / snap) * snap;
    clipCopy.timeline_start_bar = clamp(snappedPlayhead, 0, Math.max(0, totalBars - dur));
  } else {
    const savedStart = Number(clipCopy.timeline_start_bar ?? clipCopy.start_bar ?? 0);
    clipCopy.timeline_start_bar = clamp(savedStart, 0, Math.max(0, totalBars - dur));
  }

  arr.clips = Array.isArray(arr.clips) ? arr.clips : [];
  arr.clips.push(clipCopy);
  state.selectedClipId = clipCopy.clip_id;
  state.dirty = true;
  engine.onArrangementSwapped();
  renderMixerAndTimeline();
  renderMixRibbon();
  renderClipInspector();
  showToast(`Restored clip to Bar ${Number(clipCopy.timeline_start_bar) + 1}`);
}

function deleteParkedClip(clipId) {
  const arr = state.arrangement;
  if (!arr || !Array.isArray(arr.parked_clips)) return;
  const exists = arr.parked_clips.some((c) => norm(c.clip_id) === norm(clipId));
  if (!exists) return;
  pushUndoSnapshot("Delete parked clip");
  arr.parked_clips = arr.parked_clips.filter((c) => norm(c.clip_id) !== norm(clipId));
  state.dirty = true;
  renderMixerAndTimeline();
  showToast("Deleted parked clip");
}

function bindInspectorControls() {
  let sliderPreSnap = null;
  const captureSliderPreSnap = () => {
    if (!sliderPreSnap && state.arrangement) {
      sliderPreSnap = deepClone(state.arrangement);
    }
  };
  const commitSliderSnap = (label) => {
    if (sliderPreSnap) {
      pushUndoSnapshot(label, sliderPreSnap);
      sliderPreSnap = null;
    }
  };

  const updateSelected = (mutator, rerenderTimeline = true, undoLabel = null) => {
    const clip = getSelectedClip();
    if (!clip) return;
    if (undoLabel) pushUndoSnapshot(undoLabel);
    mutator(clip);
    state.dirty = true;
    engine.onArrangementSwapped();
    if (rerenderTimeline) {
      renderMixerAndTimeline();
      renderMixRibbon();
    }
  };

  dom.inspStartBar.addEventListener("change", () => {
    const bar1 = parseFloat(dom.inspStartBar.value);
    if (!Number.isNaN(bar1)) {
      updateSelected((c) => {
        c.timeline_start_bar = Math.max(0, bar1 - 1);
      }, true, "Move clip start bar");
    }
  });

  dom.inspDurationBars.addEventListener("change", () => {
    const dur = parseFloat(dom.inspDurationBars.value);
    if (!Number.isNaN(dur) && dur >= 0.25) {
      updateSelected((c) => {
        c.timeline_duration_bars = dur;
        normalizeGainCurve(c);
      }, true, "Change clip duration");
    }
  });

  dom.inspGainDb.addEventListener("pointerdown", captureSliderPreSnap);
  dom.inspGainDb.addEventListener("input", () => {
    const db = parseFloat(dom.inspGainDb.value);
    dom.inspGainVal.textContent = `${db >= 0 ? "+" : ""}${db.toFixed(1)} dB`;
    updateSelected((c) => {
      c.gain_db = db;
    });
  });
  dom.inspGainDb.addEventListener("change", () => commitSliderSnap("Adjust clip gain"));
  if (dom.inspGainVal) {
    dom.inspGainVal.style.cursor = "text";
    dom.inspGainVal.title = "Double-click to type exact dB";
    dom.inspGainVal.addEventListener("dblclick", (ev) => {
      ev.stopPropagation();
      const clip = getSelectedClip();
      if (!clip) return;
      const cur = Number(clip.gain_db ?? 0);
      openInlineDbEditor(dom.inspGainVal, cur, {
        min: -24,
        max: 12,
        onCommit: (val) => {
          dom.inspGainDb.value = val;
          dom.inspGainVal.textContent = `${val >= 0 ? "+" : ""}${val.toFixed(1)} dB`;
          updateSelected((c) => {
            c.gain_db = val;
          }, true, "Adjust clip gain");
        },
      });
    });
  }

  dom.inspLoop.addEventListener("change", () => {
    updateSelected((c) => {
      c.loop = dom.inspLoop.checked;
    }, true, "Toggle clip loop");
  });

  dom.inspFadeIn.addEventListener("change", () => {
    updateSelected((c) => {
      c.fade_in_beats = Math.max(0, parseFloat(dom.inspFadeIn.value) || 0);
    }, true, "Adjust fade-in");
  });

  dom.inspFadeOut.addEventListener("change", () => {
    updateSelected((c) => {
      c.fade_out_beats = Math.max(0, parseFloat(dom.inspFadeOut.value) || 0);
    }, true, "Adjust fade-out");
  });

  if (dom.btnAddKfAtPlayhead) {
    dom.btnAddKfAtPlayhead.addEventListener("click", () => {
      const clip = getSelectedClip();
      if (!clip) return;
      const start = Number(clip.timeline_start_bar || 0);
      const dur = Math.max(0.25, Number(clip.timeline_duration_bars || 1));
      const rawOffset = engine.playheadBar - start;
      const clampedOffset = clamp(rawOffset, 0, dur);
      const curDb = evalGainCurveDb(clip, clampedOffset);
      addKeyframeToClip(clip, clampedOffset, curDb);
      const outside = rawOffset < 0 || rawOffset > dur;
      showToast(
        outside
          ? `Added keyframe at clip edge (${(start + clampedOffset + 1).toFixed(2)}b)`
          : `Added keyframe at Bar ${(start + clampedOffset + 1).toFixed(2)}`
      );
    });
  }

  if (dom.btnResetGainCurve) {
    dom.btnResetGainCurve.addEventListener("click", () => {
      const clip = getSelectedClip();
      if (!clip || !Array.isArray(clip.gain_curve) || clip.gain_curve.length === 0) return;
      updateSelected((c) => {
        delete c.gain_curve;
      }, true, "Reset volume curve");
      renderClipInspector();
      showToast("Reset clip volume curve");
    });
  }

  if (dom.inspSubLane) {
    dom.inspSubLane.addEventListener("change", () => {
      const clip = getSelectedClip();
      if (!clip) return;
      const sl = Math.max(0, parseInt(dom.inspSubLane.value, 10) || 0);
      const nk = norm(laneKey(clip.track_id, clip.stem));
      if (sl + 1 > Number(state.extraSubLanes[nk] || 1)) {
        state.extraSubLanes[nk] = sl + 1;
      }
      updateSelected((c) => {
        if (sl === 0) delete c.sub_lane;
        else c.sub_lane = sl;
      }, true, sl === 0 ? "Move clip to Lane 1" : `Move clip to Overlay ${sl + 1}`);
      renderMixerAndTimeline();
    });
  }

  dom.inspHighpass.addEventListener("pointerdown", captureSliderPreSnap);
  dom.inspHighpass.addEventListener("input", () => {
    const hz = parseInt(dom.inspHighpass.value, 10) || 0;
    dom.inspHpfVal.textContent = hz > 0 ? `${hz} Hz` : "Off";
    updateSelected((c) => {
      c.filter = c.filter || {};
      if (hz > 0) c.filter.highpass_hz = hz;
      else delete c.filter.highpass_hz;
    });
  });
  dom.inspHighpass.addEventListener("change", () => commitSliderSnap("Adjust clip HPF"));

  document.querySelectorAll("[data-hpf]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const hz = parseInt(btn.dataset.hpf, 10) || 0;
      dom.inspHighpass.value = hz;
      dom.inspHpfVal.textContent = hz > 0 ? `${hz} Hz` : "Off";
      updateSelected((c) => {
        c.filter = c.filter || {};
        if (hz > 0) c.filter.highpass_hz = hz;
        else delete c.filter.highpass_hz;
      }, true, `Set HPF ${hz > 0 ? hz + " Hz" : "Off"}`);
    });
  });

  dom.inspVisualPriority.addEventListener("pointerdown", captureSliderPreSnap);
  dom.inspVisualPriority.addEventListener("input", () => {
    const v = parseInt(dom.inspVisualPriority.value, 10);
    dom.inspVisPriVal.textContent = String(v);
    updateSelected((c) => {
      c.visual_priority = v;
    }, false);
  });
  dom.inspVisualPriority.addEventListener("change", () => commitSliderSnap("Adjust visual priority"));

  dom.inspVisualMode.addEventListener("change", () => {
    updateSelected((c) => {
      c.visual_mode = dom.inspVisualMode.value;
    }, false, "Change visual mode");
  });

  dom.inspRationale.addEventListener("focus", captureSliderPreSnap);
  dom.inspRationale.addEventListener("input", () => {
    updateSelected((c) => {
      c.rationale = dom.inspRationale.value;
    }, false);
  });
  dom.inspRationale.addEventListener("change", () => commitSliderSnap("Edit clip notes"));

  dom.btnDuplicateClip.addEventListener("click", () => {
    const clip = getSelectedClip();
    if (!clip || !state.arrangement) return;
    pushUndoSnapshot("Duplicate clip");
    const copy = deepClone(clip);
    copy.clip_id = `${clip.clip_id}_copy_${Math.floor(Math.random() * 900 + 100)}`;
    const totalBars = Number(state.arrangement.master?.total_bars || 40);
    copy.timeline_start_bar = Math.min(totalBars - copy.timeline_duration_bars, clip.timeline_start_bar + clip.timeline_duration_bars);
    state.arrangement.clips.push(copy);
    state.selectedClipId = copy.clip_id;
    state.dirty = true;
    engine.onArrangementSwapped();
    renderMixerAndTimeline();
    renderMixRibbon();
    renderClipInspector();
    showToast(`Duplicated clip to Bar ${copy.timeline_start_bar + 1}`);
  });

  dom.btnDeleteClip.addEventListener("click", deleteSelectedClip);
  if (dom.btnToggleDisableClip) dom.btnToggleDisableClip.addEventListener("click", toggleDisableSelectedClip);
  if (dom.btnParkClip) dom.btnParkClip.addEventListener("click", parkSelectedClip);
}

// ===========================================================================
// Pinned Moments & AI Co-Producer Panel
// ===========================================================================

function renderPinsList() {
  dom.pinCountBadge.textContent = String(state.pins.length);
  dom.pinsList.innerHTML = "";

  if (state.pins.length === 0) {
    dom.pinsList.innerHTML = `<div class="empty-state"><p>No pinned moments yet. Set the amber Loop Bracket and click <strong>Pin Current Loop</strong> to guide the next AI pass.</p></div>`;
    return;
  }

  for (const pin of state.pins) {
    const el = document.createElement("div");
    el.className = "pin-item";
    const startB = pin.start_bar != null ? pin.start_bar + 1 : 1;
    const endB = pin.end_bar != null ? pin.end_bar + 1 : startB + 4;
    const stemsHtml = (pin.stems || []).map((s) => `<span class="pin-stem-tag">${s}</span>`).join("");

    el.innerHTML = `
      <div class="pin-item-top">
        <span class="pin-item-label">${pin.label}</span>
        <span class="pin-item-bars">Bars ${startB}–${endB}</span>
      </div>
      <div class="pin-item-meta">${stemsHtml}</div>
      ${pin.notes ? `<p class="pin-item-notes">${pin.notes}</p>` : ""}
    `;

    el.addEventListener("click", () => {
      if (pin.start_bar != null && pin.end_bar != null && pin.end_bar > pin.start_bar) {
        state.loopStartBar = pin.start_bar;
        state.loopEndBar = pin.end_bar;
        state.loopEnabled = true;
        engine.seek(pin.start_bar);
        renderTopbar();
        renderLoopBracket();
        updatePlayheadVisual();
        showToast(`Cued pinned loop: "${pin.label}"`);
      }
    });

    dom.pinsList.appendChild(el);
  }
}

async function saveCurrentLoopPin() {
  const label = dom.pinLabelInput.value.trim() || `Loop Bars ${state.loopStartBar + 1}–${state.loopEndBar + 1}`;
  const notes = dom.pinNotesInput.value.trim();
  const checkedStems = Array.from(dom.pinStemCheckboxes.querySelectorAll("input:checked")).map((cb) => norm(cb.value));

  const bpm = Number(state.arrangement?.master?.bpm || 128);
  const secPerBar = (60 / bpm) * 4;
  const payload = {
    track_id: getSelectedClip()?.track_id || "mix",
    label,
    stems: checkedStems.length ? checkedStems : ["vocals", "other"],
    start_bar: state.loopStartBar,
    end_bar: state.loopEndBar,
    source_start_sec: Number((state.loopStartBar * secPerBar).toFixed(2)),
    source_end_sec: Number((state.loopEndBar * secPerBar).toFixed(2)),
    pinned_by: "user",
    notes,
    arrangement_name: getSlotMeta(state.activeSlot)?.arrangement_id || state.activeSlot,
  };

  if (state.projectData?.isDemo) {
    payload.moment_id = `pin_${Date.now().toString(36)}`;
    state.pins.unshift(payload);
    dom.pinLabelInput.value = "";
    dom.pinNotesInput.value = "";
    renderPinsList();
    showToast(`Pinned "${label}" for next AI pass (Demo session)`);
    return;
  }

  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(state.currentSlug)}/pins`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.pins.unshift(data.pin);
    dom.pinLabelInput.value = "";
    dom.pinNotesInput.value = "";
    renderPinsList();
    showToast(`Pinned "${label}" to project for Gemini/ChatGPT refinement!`);
  } catch (err) {
    showToast(`Could not save pin: ${err.message}`, "error");
  }
}

function renderAiCoProducer() {
  const arr = state.arrangement;
  if (!arr) return;
  const gen = arr.generator || {};
  const slotLabel = state.activeSlot === "mix_b" ? "Mix B" : "Mix A";

  if (!state.revealed) {
    dom.aiProviderBadge.textContent = "BLIND MODE";
    dom.aiProviderBadge.className = "provider-badge blind";
    dom.aiModelName.textContent = `${slotLabel} · Identity Masked`;
    dom.aiGeneratorNotes.textContent = scrubModelMentions(gen.notes || "No arrangement notes provided.");
  } else {
    const prov = norm(gen.provider || "unknown");
    dom.aiProviderBadge.textContent = prov.toUpperCase();
    dom.aiProviderBadge.className = `provider-badge ${prov === "gemini" || prov === "chatgpt" ? prov : "blind"}`;
    dom.aiModelName.textContent = `${slotLabel} · ${gen.model || "Unknown Model"} (v${arr.iteration || 1})`;
    dom.aiGeneratorNotes.textContent = gen.notes || "No arrangement notes provided.";
  }

  // Source Track Alignment
  dom.trackAlignmentList.innerHTML = "";
  for (const t of arr.tracks || []) {
    const el = document.createElement("div");
    el.className = "track-align-item";
    const shift = Number(t.pitch_shift_semitones || 0);
    el.innerHTML = `
      <div class="track-align-title">${t.artist} — ${t.title}</div>
      <div class="track-align-meta">Source: ${t.source_bpm} BPM · ${t.source_key} (${t.source_camelot || "—"}) · Pitch: ${shift >= 0 ? "+" : ""}${shift} st</div>
    `;
    dom.trackAlignmentList.appendChild(el);
  }

  // Section Blend Notes
  dom.sectionNotesList.innerHTML = "";
  for (const sec of arr.sections || []) {
    const el = document.createElement("div");
    el.className = "section-note-item";
    el.innerHTML = `
      <div class="section-note-head">
        <span>${sec.name}</span>
        <span class="mono-val">Bars ${sec.start_bar + 1}–${sec.end_bar + 1}</span>
      </div>
      <div class="section-note-text">${state.revealed ? sec.blend_note || "—" : scrubModelMentions(sec.blend_note || "—")}</div>
    `;
    el.addEventListener("click", () => {
      engine.seek(sec.start_bar);
      updatePlayheadVisual();
    });
    dom.sectionNotesList.appendChild(el);
  }
}

// ===========================================================================
// Save Arrangement & Trigger Offline Render
// ===========================================================================

let arrangementAutoSaveTimer = null;
let localDraftWriteTimer = null;

function getDraftStorageKey(slug, arrName) {
  return `fyujon_draft::${norm(slug || "")}::${norm(arrName || "")}`;
}

function setArrSaveStatus(text, tone = "") {
  if (!dom.arrSaveStatus) return;
  dom.arrSaveStatus.textContent = text || "";
  dom.arrSaveStatus.className = "arr-save-status" + (tone ? ` ${tone}` : "");
}

function writeLocalDraft(slug, arrName, arrangement) {
  if (!slug || !arrName || !arrangement) return;
  try {
    localStorage.setItem(
      getDraftStorageKey(slug, arrName),
      JSON.stringify({ savedAt: Date.now(), arrangement })
    );
  } catch {
    // Ignore storage quota errors cleanly
  }
}

function clearLocalDraft(slug, arrName) {
  if (!slug || !arrName) return;
  try {
    localStorage.removeItem(getDraftStorageKey(slug, arrName));
  } catch {
    // Ignore storage errors
  }
}

function readLocalDraft(slug, arrName) {
  if (!slug || !arrName) return null;
  try {
    const raw = localStorage.getItem(getDraftStorageKey(slug, arrName));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed?.arrangement && typeof parsed.arrangement === "object" ? parsed.arrangement : null;
  } catch {
    return null;
  }
}

function scheduleArrangementAutoSave() {
  state.dirty = true;
  setArrSaveStatus("Saving...", "pending");
  const slug = state.currentSlug;
  const meta = getSlotMeta(state.activeSlot);
  const arrName = meta?.arrangement_id || state.activeSlot;

  if (localDraftWriteTimer) clearTimeout(localDraftWriteTimer);
  localDraftWriteTimer = setTimeout(() => {
    localDraftWriteTimer = null;
    if (state.arrangement && slug === state.currentSlug) {
      writeLocalDraft(slug, arrName, state.arrangement);
    }
  }, 0);

  if (arrangementAutoSaveTimer) clearTimeout(arrangementAutoSaveTimer);
  arrangementAutoSaveTimer = setTimeout(() => {
    arrangementAutoSaveTimer = null;
    saveCurrentArrangement({ silent: true });
  }, 1000);
}

async function saveCurrentArrangement({ silent = false } = {}) {
  if (arrangementAutoSaveTimer) {
    clearTimeout(arrangementAutoSaveTimer);
    arrangementAutoSaveTimer = null;
  }
  if (!state.arrangement) return;
  const slug = state.currentSlug;
  const meta = getSlotMeta(state.activeSlot);
  const arrName = meta?.arrangement_id || state.activeSlot;

  if (state.projectData?.isDemo) {
    writeLocalDraft(slug, arrName, state.arrangement);
    if (silent) {
      setArrSaveStatus("Draft cached", "ok");
      return;
    }
    const blob = new Blob([JSON.stringify(state.arrangement, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `teen_titans_rebel_yell_${state.activeSlot}.json`;
    a.click();
    URL.revokeObjectURL(url);
    state.dirty = false;
    setArrSaveStatus("Exported JSON", "ok");
    showToast("Saved Demo arrangement edits & exported JSON snapshot!");
    return;
  }

  writeLocalDraft(slug, arrName, state.arrangement);
  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(slug)}/arrangements/${encodeURIComponent(arrName)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.arrangement),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    if (slug === state.currentSlug && norm(arrName) === norm((getSlotMeta(state.activeSlot)?.arrangement_id || state.activeSlot))) {
      state.dirty = false;
    }
    clearLocalDraft(slug, arrName);
    setArrSaveStatus("Auto-saved ✓", "ok");
    logStudioEvent("arrangement_save_client", {
      silent: Boolean(silent),
      clip_count: data.clip_count,
      snapshot: data.snapshot || null,
    });
    if (!silent) showToast(`Saved ${data.name} (${data.clip_count} clips) to disk!`);
  } catch (err) {
    setArrSaveStatus("Draft cached (offline)", "warn");
    if (!silent) showToast(`Save failed (draft kept locally): ${err.message}`, "error");
  }
}

async function sendLoopToAiDaw() {
  if (!state.arrangement) return;
  const meta = getSlotMeta(state.activeSlot);
  const arrName = meta?.arrangement_id || state.activeSlot;
  const note = dom.auditionNoteInput.value.trim() || `Refine blend pocket across Bars ${state.loopStartBar + 1}–${state.loopEndBar + 1}`;
  const targetModel = norm(dom.auditionTargetModel.value || "both");

  // Collect stems that are active inside the loop bracket
  const activeStems = new Set();
  for (const c of state.arrangement.clips || []) {
    const cStart = Number(c.timeline_start_bar || 0);
    const cEnd = cStart + Number(c.timeline_duration_bars || 0);
    if (cEnd > state.loopStartBar && cStart < state.loopEndBar && c.stem) {
      activeStems.add(norm(c.stem));
    }
  }

  dom.btnSendAudition.disabled = true;
  dom.btnSendAudition.textContent = "Slicing & Queuing...";
  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(state.currentSlug)}/audition`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        start_bar: state.loopStartBar,
        end_bar: state.loopEndBar,
        arrangement_name: arrName,
        note,
        target_model: targetModel,
        stems: Array.from(activeStems),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    dom.auditionResultBox.classList.remove("hidden");
    const parts = [
      `<div><strong>${data.status === "rendered_and_queued" ? "✓ Rendered & Queued" : "✓ Feedback Queued"}</strong> · Bars ${state.loopStartBar + 1}–${state.loopEndBar + 1} → <code>${data.queue_path}</code></div>`,
      `<div>${data.message}</div>`,
    ];
    if (data.spectrogram_url) {
      parts.push(`<img src="${data.spectrogram_url}?t=${Date.now()}" alt="Audition waveform & spectrogram" />`);
    }
    if (data.audio_url) {
      parts.push(`<audio controls src="${data.audio_url}?t=${Date.now()}"></audio>`);
    }
    dom.auditionResultBox.innerHTML = parts.join("");
    dom.auditionNoteInput.value = "";
    showToast(data.status === "rendered_and_queued" ? "Audition slice rendered & queued for AI DAW!" : "Loop feedback queued for AI DAW pass!");
  } catch (err) {
    showToast(`Audition request failed: ${err.message}`, "error");
  } finally {
    dom.btnSendAudition.disabled = false;
    dom.btnSendAudition.textContent = "⚡ Render Audition Slice & Queue";
  }
}

function encodeAudioBufferToWav(audioBuffer) {
  const numChannels = Math.min(2, audioBuffer.numberOfChannels || 2);
  const sr = audioBuffer.sampleRate;
  const numFrames = audioBuffer.length;
  const bytesPerSample = 2;
  const blockAlign = numChannels * bytesPerSample;
  const dataSize = numFrames * blockAlign;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);

  const writeStr = (off, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sr, true);
  view.setUint32(28, sr * blockAlign, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataSize, true);

  const ch0 = audioBuffer.getChannelData(0);
  const ch1 = numChannels > 1 ? audioBuffer.getChannelData(1) : ch0;
  let offset = 44;
  for (let i = 0; i < numFrames; i++) {
    const s0 = Math.max(-1, Math.min(1, ch0[i]));
    view.setInt16(offset, s0 < 0 ? s0 * 0x8000 : s0 * 0x7fff, true);
    offset += 2;
    if (numChannels > 1) {
      const s1 = Math.max(-1, Math.min(1, ch1[i]));
      view.setInt16(offset, s1 < 0 ? s1 * 0x8000 : s1 * 0x7fff, true);
      offset += 2;
    }
  }
  return buffer;
}

async function triggerOfflineRender() {
  if (!state.arrangement) return;
  if (state.projectData?.isDemo) {
    showToast("Demo mode uses live Web Audio Synth Preview. Load a real project with separated stems to render an offline WAV/MP3.", "warn");
    return;
  }

  const meta = getSlotMeta(state.activeSlot);
  const arrName = meta?.arrangement_id || state.activeSlot;

  // Save edits first if dirty
  if (state.dirty) {
    await saveCurrentArrangement();
  }

  dom.btnRenderMix.disabled = true;
  const matchWebPlayer = Boolean(document.getElementById("chkMatchWebPlayer")?.checked);
  dom.btnRenderMix.textContent = matchWebPlayer ? "Rendering Live Mix..." : "Rendering...";
  try {
    let res;
    if (matchWebPlayer) {
      const wavBuf = await engine.renderOfflineWebMix();
      res = await fetch(`/api/projects/${encodeURIComponent(state.currentSlug)}/render-live/${encodeURIComponent(arrName)}`, {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wavBuf,
      });
    } else {
      res = await fetch(`/api/projects/${encodeURIComponent(state.currentSlug)}/render/${encodeURIComponent(arrName)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          match_web_player: false,
          mixer: null,
        }),
      });
    }
    const data = await res.json();
    if (res.ok && data.audio_url) {
      dom.renderAudioPlayer.src = `${data.audio_url}?t=${Date.now()}`;
      dom.renderPlayerWrap.classList.remove("hidden");
      updateRenderDownloadLinks(data.audio_url, data.filename || (matchWebPlayer ? `${arrName}_live` : arrName));
      dom.renderPlayerWrap.scrollIntoView({ behavior: "smooth", block: "nearest" });
      showToast(
        matchWebPlayer
          ? `Exact Live Mix rendered → projects/${state.currentSlug}/renders/${data.filename} (1:1 Web Player match)`
          : `Render done → projects/${state.currentSlug}/renders/${data.filename || arrName} (MP3 + WAV ready below)`
      );
    } else {
      showToast(data.message || data.detail || `Render returned status ${res.status}`, "warn");
    }
  } catch (err) {
    showToast(`Render error: ${err.message}`, "error");
  } finally {
    dom.btnRenderMix.disabled = false;
    dom.btnRenderMix.textContent = "Render Offline Mix";
  }
}

// ===========================================================================
// Blind A/B Rating & Calibration Modal
// ===========================================================================

function bindRateModal() {
  const sliderPairs = [
    ["scoreASmooth", "valASmooth"],
    ["scoreAHook", "valAHook"],
    ["scoreAEnergy", "valAEnergy"],
    ["scoreAOverall", "valAOverall"],
    ["scoreBSmooth", "valBSmooth"],
    ["scoreBHook", "valBHook"],
    ["scoreBEnergy", "valBEnergy"],
    ["scoreBOverall", "valBOverall"],
  ];

  for (const [inputId, labelId] of sliderPairs) {
    const inp = document.getElementById(inputId);
    const lbl = document.getElementById(labelId);
    inp.addEventListener("input", () => {
      lbl.textContent = inp.value;
    });
  }

  const openModal = async () => {
    const metaA = getSlotMeta("mix_a");
    const metaB = getSlotMeta("mix_b");
    dom.rateMixAIdentity.textContent = state.revealed && metaA ? `${metaA.provider} · ${metaA.model}` : "Hidden (Blind)";
    dom.rateMixBIdentity.textContent = state.revealed && metaB ? `${metaB.provider} · ${metaB.model}` : "Hidden (Blind)";
    dom.rateModalBackdrop.classList.remove("hidden");
    await refreshCalibrationSummary();
  };

  const closeModal = () => dom.rateModalBackdrop.classList.add("hidden");

  dom.btnOpenRate.addEventListener("click", openModal);
  dom.btnCloseRateModal.addEventListener("click", closeModal);
  dom.btnCancelRate.addEventListener("click", closeModal);
  dom.rateModalBackdrop.addEventListener("click", (e) => {
    if (e.target === dom.rateModalBackdrop) closeModal();
  });

  dom.btnSubmitRating.addEventListener("click", async () => {
    const metaA = getSlotMeta("mix_a") || { arrangement_id: "mix_a", provider: "unknown", model: "unknown" };
    const metaB = getSlotMeta("mix_b") || { arrangement_id: "mix_b", provider: "unknown", model: "unknown" };
    const winner = document.querySelector('input[name="rateWinner"]:checked')?.value || "tie";

    const payload = {
      project_slug: state.currentSlug,
      mix_a_id: metaA.arrangement_id,
      mix_b_id: metaB.arrangement_id,
      mix_a_provider: metaA.provider,
      mix_b_provider: metaB.provider,
      mix_a_model: metaA.model,
      mix_b_model: metaB.model,
      revealed_before_rating: state.revealed,
      scores_a: {
        smoothness: parseFloat(document.getElementById("scoreASmooth").value),
        hook_creativity: parseFloat(document.getElementById("scoreAHook").value),
        energy_flow: parseFloat(document.getElementById("scoreAEnergy").value),
        overall: parseFloat(document.getElementById("scoreAOverall").value),
      },
      scores_b: {
        smoothness: parseFloat(document.getElementById("scoreBSmooth").value),
        hook_creativity: parseFloat(document.getElementById("scoreBHook").value),
        energy_flow: parseFloat(document.getElementById("scoreBEnergy").value),
        overall: parseFloat(document.getElementById("scoreBOverall").value),
      },
      winner,
      notes: dom.rateNotesInput.value.trim(),
    };

    try {
      const res = await fetch("/api/benchmarks/rate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      // Reveal models right after submitting blind rating!
      state.revealed = true;
      renderTopbar();
      renderAiCoProducer();
      dom.rateMixAIdentity.textContent = `${metaA.provider} · ${metaA.model}`;
      dom.rateMixBIdentity.textContent = `${metaB.provider} · ${metaB.model}`;
      dom.rateNotesInput.value = "";
      await refreshCalibrationSummary();

      const winModel = data.rating?.winner_model || winner;
      showToast(`Rating saved to benchmarks/ratings.jsonl! Winner: ${winModel}`);
    } catch (err) {
      showToast(`Failed to record rating: ${err.message}`, "error");
    }
  });
}

async function refreshCalibrationSummary() {
  try {
    const res = await fetch("/api/benchmarks/ratings");
    if (!res.ok) throw new Error();
    const data = await res.json();
    const wins = Object.entries(data.wins_by_provider || {})
      .map(([k, v]) => `${k.toUpperCase()}: ${v}`)
      .join("  |  ");
    dom.calibrationSummary.textContent = `Logged Blind Ratings: ${data.total}  ${wins ? `—  Scoreboard: ${wins}` : "(Submit your first rating!)"}`;
  } catch {
    dom.calibrationSummary.textContent = "Calibration log ready (benchmarks/ratings.jsonl).";
  }
}

// ===========================================================================
// Ruler Scrubbing & Draggable Loop Bracket Interactions
// ===========================================================================

function bindTimelineInteractions() {
  // Synchronize vertical scroll between timeline lanes and left mixer column,
  // and horizontal scroll with the Cocktailpeanut Mix Balance Ribbon
  dom.timelineScroll.addEventListener("scroll", () => {
    dom.mixerLanesList.scrollTop = dom.timelineScroll.scrollTop;
    if (dom.mixRibbonScroll) {
      dom.mixRibbonScroll.scrollLeft = dom.timelineScroll.scrollLeft;
    }
  });

  // Click / Drag on Mix Balance Ribbon to scrub playhead
  if (dom.mixRibbonScroll) {
    dom.mixRibbonScroll.addEventListener("pointerdown", (ev) => {
      const scrubRibbon = (clientX) => {
        const rect = dom.mixRibbonScroll.getBoundingClientRect();
        const x = Math.max(0, clientX - rect.left + dom.mixRibbonScroll.scrollLeft);
        engine.seek(x / state.barWidthPx);
        updatePlayheadVisual();
      };
      scrubRibbon(ev.clientX);
      const onMove = (m) => scrubRibbon(m.clientX);
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  }

  // Click / Drag on Ruler to scrub playhead
  dom.rulerRow.addEventListener("pointerdown", (ev) => {
    if (ev.target.closest("#loopBracket")) return;
    const scrubTo = (clientX) => {
      const rect = dom.rulerRow.getBoundingClientRect();
      const x = Math.max(0, clientX - rect.left);
      const bar = x / state.barWidthPx;
      engine.seek(bar);
      updatePlayheadVisual();
    };
    scrubTo(ev.clientX);
    const onMove = (m) => scrubTo(m.clientX);
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });

  // Draggable Loop Bracket (left handle, right handle, or body slide)
  dom.loopBracket.addEventListener("pointerdown", (ev) => {
    ev.stopPropagation();
    const handle = ev.target.dataset.handle || "move";
    const startX = ev.clientX;
    const origStart = state.loopStartBar;
    const origEnd = state.loopEndBar;
    const span = origEnd - origStart;
    const totalBars = Number(state.arrangement?.master?.total_bars || 40);

    const onMove = (moveEv) => {
      const deltaBars = Math.round((moveEv.clientX - startX) / state.barWidthPx);
      if (handle === "left") {
        state.loopStartBar = clamp(origStart + deltaBars, 0, origEnd - 1);
      } else if (handle === "right") {
        state.loopEndBar = clamp(origEnd + deltaBars, origStart + 1, totalBars);
      } else {
        const nextStart = clamp(origStart + deltaBars, 0, totalBars - span);
        state.loopStartBar = nextStart;
        state.loopEndBar = nextStart + span;
      }
      state.loopEnabled = true;
      dom.btnLoop.classList.add("active");
      renderLoopBracket();
    };

    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });
}

// ===========================================================================
// Cocktailpeanut-Style Stacked Mix-Percentage Ribbon
// ===========================================================================

function computeTrackEnergyAtBar(barPos) {
  const arr = state.arrangement;
  if (!arr || !Array.isArray(arr.tracks) || arr.tracks.length === 0) return [];
  const anySolo = Object.values(state.mixer).some((m) => m.solo);
  const stemWeight = { vocals: 1.45, drums: 1.0, bass: 0.95, other: 1.05, guitar: 1.05, piano: 1.05, instrumental: 1.25, full: 1.35 };

  const rawByTrack = new Map();
  for (const tr of arr.tracks) rawByTrack.set(norm(tr.track_id), 0);

  for (const clip of arr.clips || []) {
    if (clip.disabled) continue;
    const start = Number(clip.timeline_start_bar || 0);
    const dur = Math.max(0.1, Number(clip.timeline_duration_bars || 1));
    if (barPos < start || barPos > start + dur) continue;
    const key = laneKey(clip.track_id, clip.stem);
    const mCfg = state.mixer[key] || { mute: false, solo: false, volume: 1.0 };
    const muted = mCfg.mute || (anySolo && !mCfg.solo);
    if (muted) continue;

    const env = evalClipEnvelopeLinear(clip, barPos) * Number(mCfg.volume ?? 1.0);
    const w = stemWeight[norm(clip.stem)] || 1.0;
    const tid = norm(clip.track_id);
    rawByTrack.set(tid, (rawByTrack.get(tid) || 0) + env * w);
  }

  let total = 0;
  for (const v of rawByTrack.values()) total += v;

  return arr.tracks.map((tr, idx) => {
    const tid = norm(tr.track_id);
    const val = rawByTrack.get(tid) || 0;
    const pct = total > 0.0001 ? (val / total) * 100 : 0;
    return {
      track: tr,
      color: TRACK_RIBBON_COLORS[idx % TRACK_RIBBON_COLORS.length],
      pct,
    };
  });
}

function updateMixRibbonLegend(barPos) {
  if (!dom.mixRibbonLegend) return;
  const shares = computeTrackEnergyAtBar(barPos);
  const nextHtml = shares
    .map((s) => {
      const label = s.track.title || s.track.track_id;
      const shortName = label.length > 14 ? `${label.slice(0, 13)}…` : label;
      return `<span class="mix-ribbon-pill" title="${escapeHtml(label)}"><span class="mix-ribbon-dot" style="background:${s.color.stroke}"></span>${escapeHtml(shortName)} <strong>${Math.round(s.pct)}%</strong></span>`;
    })
    .join("");
  if (nextHtml === lastMixRibbonLegendHtml) return;
  lastMixRibbonLegendHtml = nextHtml;
  dom.mixRibbonLegend.innerHTML = nextHtml;
}

function renderMixRibbon() {
  const canvas = dom.mixRibbonCanvas;
  const arr = state.arrangement;
  if (!canvas || !arr) return;
  const totalBars = Math.max(8, Number(arr.master?.total_bars || 40));
  const width = Math.max(300, Math.round(totalBars * state.barWidthPx));
  const height = 52;
  canvas.width = width;
  canvas.height = height;
  canvas.style.width = `${width}px`;

  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, width, height);

  const tracks = arr.tracks || [];
  if (tracks.length === 0) return;

  const samples = Math.max(48, Math.min(260, Math.floor(width / 6)));
  const rawSeries = [];
  for (let i = 0; i <= samples; i++) {
    const b = (i / samples) * totalBars;
    rawSeries.push(computeTrackEnergyAtBar(b).map((s) => s.pct));
  }

  // Smooth slightly across neighboring samples for flowing Cocktailpeanut ribbon curves
  const smoothed = rawSeries.map((_, i) => {
    return tracks.map((__, tIdx) => {
      let acc = 0;
      let wt = 0;
      for (let k = -2; k <= 2; k++) {
        const j = clamp(i + k, 0, samples);
        const w = 3 - Math.abs(k);
        acc += rawSeries[j][tIdx] * w;
        wt += w;
      }
      return acc / wt;
    });
  });

  // Draw stacked percentage ribbons from bottom (0%) to top (100%)
  const accum = new Array(samples + 1).fill(0);
  for (let tIdx = 0; tIdx < tracks.length; tIdx++) {
    const col = TRACK_RIBBON_COLORS[tIdx % TRACK_RIBBON_COLORS.length];
    const nextAccum = accum.map((a, i) => {
      const rowSum = smoothed[i].reduce((s, v) => s + v, 0);
      const frac = rowSum > 0.01 ? (smoothed[i][tIdx] / rowSum) * 100 : 0;
      return Math.min(100, a + frac);
    });

    ctx.beginPath();
    for (let i = 0; i <= samples; i++) {
      const x = (i / samples) * width;
      const yTop = height - (nextAccum[i] / 100) * (height - 4) - 2;
      if (i === 0) ctx.moveTo(x, yTop);
      else ctx.lineTo(x, yTop);
    }
    for (let i = samples; i >= 0; i--) {
      const x = (i / samples) * width;
      const yBot = height - (accum[i] / 100) * (height - 4) - 2;
      ctx.lineTo(x, yBot);
    }
    ctx.closePath();
    ctx.fillStyle = col.fill;
    ctx.fill();

    // Crisp dividing curve along top edge
    ctx.beginPath();
    for (let i = 0; i <= samples; i++) {
      const x = (i / samples) * width;
      const yTop = height - (nextAccum[i] / 100) * (height - 4) - 2;
      if (i === 0) ctx.moveTo(x, yTop);
      else ctx.lineTo(x, yTop);
    }
    ctx.strokeStyle = col.stroke;
    ctx.lineWidth = 1.2;
    ctx.stroke();

    for (let i = 0; i <= samples; i++) accum[i] = nextAccum[i];
  }

  // Subtle bar grid ticks
  ctx.strokeStyle = "rgba(255,255,255,0.08)";
  ctx.lineWidth = 1;
  for (let b = 0; b <= totalBars; b += 4) {
    const x = Math.round(b * state.barWidthPx) + 0.5;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }

  updateMixRibbonLegend(engine.playheadBar);
}

// ===========================================================================
// Playhead & Master VU Meter 60fps Loop
// ===========================================================================

function updatePlayheadVisual() {
  const bar = engine.playheadBar;
  const bpm = Number(state.arrangement?.master?.bpm || 128);
  const sec = bar * ((60 / bpm) * 4);
  const xPx = bar * state.barWidthPx;

  dom.playhead.style.transform = `translateX(${xPx}px)`;
  if (dom.mixRibbonPlayhead) {
    dom.mixRibbonPlayhead.style.transform = `translateX(${xPx}px)`;
  }
  updateMixRibbonLegend(bar);
  const barBeatText = formatBarBeat(bar);
  if (barBeatText !== lastBarBeatText) {
    lastBarBeatText = barBeatText;
    dom.readoutBarBeat.textContent = barBeatText;
  }
  const timeText = formatTime(sec);
  if (timeText !== lastTimeText) {
    lastTimeText = timeText;
    dom.readoutTime.textContent = timeText;
  }
}

function drawMasterMeter() {
  const canvas = dom.masterMeterCanvas;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const level = engine.getMeterLevel();
  const segments = 12;
  const segW = Math.floor((w - 6) / segments) - 1;
  const activeCount = Math.round(level * segments);

  for (let i = 0; i < segments; i++) {
    const x = 3 + i * (segW + 1);
    const on = i < activeCount;
    let color = "#10b981";
    if (i >= 9) color = "#f43f8e";
    else if (i >= 7) color = "#f59e0b";
    ctx.fillStyle = on ? color : "#162030";
    ctx.fillRect(x, 4, segW, 7);
    ctx.fillRect(x, 13, segW, 7);
  }
}

function startAnimationLoop() {
  const frame = () => {
    try {
      if (engine.isPlaying) {
        updatePlayheadVisual();
      } else if (dom.renderAudioPlayer && !dom.renderAudioPlayer.paused && !dom.renderAudioPlayer.ended) {
        const bpm = Number(state.arrangement?.master?.bpm || 128);
        const secPerBar = (60 / bpm) * 4;
        engine.playheadBar = dom.renderAudioPlayer.currentTime / secPerBar;
        updatePlayheadVisual();
      } else if (
        dom.raveRefAudio &&
        dom.raveRefSync?.checked &&
        !dom.raveRefAudio.paused &&
        !dom.raveRefAudio.ended
      ) {
        const bpm = Number(state.arrangement?.master?.bpm || 128);
        const secPerBar = (60 / bpm) * 4;
        engine.playheadBar = dom.raveRefAudio.currentTime / secPerBar;
        updatePlayheadVisual();
      }
      drawMasterMeter();
    } catch (err) {
      console.error("Studio animation frame error:", err);
    } finally {
      requestAnimationFrame(frame);
    }
  };
  requestAnimationFrame(frame);
}

function updatePlayButtonState() {
  const playing = engine.isPlaying;
  dom.btnPlay.classList.toggle("playing", playing);
  dom.audioStatusLed.classList.toggle("playing", playing);
  dom.iconPlay.classList.toggle("hidden", playing);
  dom.iconPause.classList.toggle("hidden", !playing);
}

// ===========================================================================
// Global Event Wiring & Keyboard Shortcuts
// ===========================================================================

function bindGlobalControls() {
  dom.projectSelect.addEventListener("change", () => loadProject(dom.projectSelect.value));

  dom.btnPlay.addEventListener("click", () => {
    if (engine.isPlaying) {
      engine.pause();
    } else {
      if (dom.renderAudioPlayer && !dom.renderAudioPlayer.paused) dom.renderAudioPlayer.pause();
      if (dom.raveRefAudio && !dom.raveRefAudio.paused) dom.raveRefAudio.pause();
      engine.start();
    }
    updatePlayButtonState();
  });

  if (dom.renderAudioPlayer) {
    dom.renderAudioPlayer.addEventListener("play", () => {
      if (engine.isPlaying) {
        engine.pause();
        updatePlayButtonState();
      }
      if (dom.raveRefAudio && !dom.raveRefAudio.paused) dom.raveRefAudio.pause();
    });
    dom.renderAudioPlayer.addEventListener("seeked", () => {
      const bpm = Number(state.arrangement?.master?.bpm || 128);
      const secPerBar = (60 / bpm) * 4;
      engine.playheadBar = dom.renderAudioPlayer.currentTime / secPerBar;
      updatePlayheadVisual();
    });
  }

  if (dom.raveRefAudio) {
    const syncRavePlayhead = () => {
      if (!dom.raveRefSync?.checked) return;
      const bpm = Number(state.arrangement?.master?.bpm || 128);
      const secPerBar = (60 / bpm) * 4;
      engine.playheadBar = dom.raveRefAudio.currentTime / secPerBar;
      updatePlayheadVisual();
    };
    dom.raveRefAudio.addEventListener("play", () => {
      if (engine.isPlaying) {
        engine.pause();
        updatePlayButtonState();
      }
      if (dom.renderAudioPlayer && !dom.renderAudioPlayer.paused) dom.renderAudioPlayer.pause();
      syncRavePlayhead();
    });
    dom.raveRefAudio.addEventListener("timeupdate", syncRavePlayhead);
    dom.raveRefAudio.addEventListener("seeked", syncRavePlayhead);
  }

  const jumpPlayheadToStart = () => {
    if (dom.renderAudioPlayer) {
      dom.renderAudioPlayer.currentTime = 0;
    }
    if (dom.raveRefAudio && dom.raveRefSync?.checked && dom.raveRefAudio.getAttribute("src")) {
      dom.raveRefAudio.currentTime = 0;
    }
    engine.seek(0);
    const scroller = document.querySelector(".timeline-scroll");
    if (scroller) scroller.scrollLeft = 0;
    updatePlayheadVisual();
  };
  dom.btnRewindStart?.addEventListener("click", jumpPlayheadToStart);

  dom.btnStop.addEventListener("click", () => {
    engine.stop();
    if (dom.renderAudioPlayer) {
      dom.renderAudioPlayer.pause();
      dom.renderAudioPlayer.currentTime = 0;
    }
    if (dom.raveRefAudio) {
      dom.raveRefAudio.pause();
      if (dom.raveRefSync?.checked && dom.raveRefAudio.getAttribute("src")) {
        dom.raveRefAudio.currentTime = 0;
      }
    }
    updatePlayButtonState();
    updatePlayheadVisual();
  });

  dom.btnLoop.addEventListener("click", () => {
    state.loopEnabled = !state.loopEnabled;
    renderTopbar();
    renderLoopBracket();
  });

  dom.masterBpmInput.addEventListener("change", () => {
    const val = clamp(parseFloat(dom.masterBpmInput.value) || 128, 60, 220);
    dom.masterBpmInput.value = val;
    if (state.arrangement?.master && state.arrangement.master.bpm !== val) {
      pushUndoSnapshot("Change Master BPM");
      state.arrangement.master.bpm = val;
      state.dirty = true;
    }
  });

  if (dom.btnUndo) dom.btnUndo.addEventListener("click", performUndo);
  if (dom.btnRedo) dom.btnRedo.addEventListener("click", performRedo);

  dom.btnMixA?.addEventListener("click", () => selectSlot("mix_a"));
  dom.btnMixB?.addEventListener("click", () => selectSlot("mix_b"));

  dom.btnRevealModels.addEventListener("click", () => {
    state.revealed = !state.revealed;
    renderTopbar();
    renderAiCoProducer();
    renderTrainingStatus();
    showToast(state.revealed ? "Model identities revealed!" : "Returned to Blind Mode");
  });

  dom.snapSelect.addEventListener("change", () => {
    state.snapBars = parseFloat(dom.snapSelect.value) || 1;
  });

  dom.zoomRange.addEventListener("input", () => {
    state.barWidthPx = parseInt(dom.zoomRange.value, 10) || 40;
    renderMixerAndTimeline();
    renderMixRibbon();
    renderRuler();
    renderLoopBracket();
    renderSections();
    renderTrainingLane();
    updatePlayheadVisual();
  });

  dom.btnMasterReset.addEventListener("click", () => {
    for (const cfg of Object.values(state.mixer)) {
      cfg.mute = false;
      cfg.solo = false;
    }
    engine.syncMixerNodes();
    syncMixerLaneUiStates();
    renderMixRibbon();
    showToast("Cleared all Mute & Solo states");
  });

  dom.btnQuickPin.addEventListener("click", () => {
    switchTab("pins");
    dom.pinLabelInput.focus();
  });

  dom.btnQuickAudition.addEventListener("click", () => {
    switchTab("ai");
    dom.auditionNoteInput.focus();
  });

  dom.btnSendAudition.addEventListener("click", sendLoopToAiDaw);
  dom.btnSavePin.addEventListener("click", saveCurrentLoopPin);
  dom.btnSaveArrangement.addEventListener("click", saveCurrentArrangement);
  dom.btnRenderMix.addEventListener("click", triggerOfflineRender);

  dom.panelTabs.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Keyboard shortcuts (ignored when typing in inputs/textareas)
  window.addEventListener("keydown", (ev) => {
    const tag = norm(ev.target?.tagName);
    if (tag === "input" || tag === "textarea" || tag === "select" || ev.target?.isContentEditable) return;

    if ((ev.ctrlKey || ev.metaKey) && norm(ev.key) === "s") {
      ev.preventDefault();
      saveCurrentArrangement({ silent: false });
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && norm(ev.key) === "z") {
      ev.preventDefault();
      if (ev.shiftKey) performRedo();
      else performUndo();
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && norm(ev.key) === "y") {
      ev.preventDefault();
      performRedo();
      return;
    }

    if ((ev.key === "Delete" || ev.key === "Backspace") && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      if (getSelectedClip()) {
        ev.preventDefault();
        deleteSelectedClip();
        return;
      }
    }

    if (norm(ev.key) === "m" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      if (getSelectedClip()) {
        ev.preventDefault();
        toggleDisableSelectedClip();
        return;
      }
    }

    if (norm(ev.key) === "p" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      if (getSelectedClip()) {
        ev.preventDefault();
        parkSelectedClip();
        return;
      }
    }

    if (ev.code === "Space") {
      ev.preventDefault();
      if (engine.isPlaying) {
        engine.pause();
      } else {
        if (dom.renderAudioPlayer && !dom.renderAudioPlayer.paused) dom.renderAudioPlayer.pause();
        if (dom.raveRefAudio && !dom.raveRefAudio.paused) dom.raveRefAudio.pause();
        engine.start();
      }
      updatePlayButtonState();
    } else if (/^[1-9]$/.test(ev.key)) {
      const idx = Number(ev.key) - 1;
      const allSlots = state.projectData?.blind_ab || [];
      if (allSlots[idx]) {
        selectSlot(allSlots[idx].blind_id);
      } else if (ev.key === "1") {
        selectSlot("mix_a");
      } else if (ev.key === "2") {
        selectSlot("mix_b");
      }
    } else if (norm(ev.key) === "l") {
      state.loopEnabled = !state.loopEnabled;
      renderTopbar();
      renderLoopBracket();
    } else if (ev.key === "Home") {
      ev.preventDefault();
      jumpPlayheadToStart();
    } else if (ev.key === "Enter") {
      engine.stop();
      if (dom.renderAudioPlayer) {
        dom.renderAudioPlayer.pause();
        dom.renderAudioPlayer.currentTime = 0;
      }
      if (dom.raveRefAudio) {
        dom.raveRefAudio.pause();
        if (dom.raveRefSync?.checked && dom.raveRefAudio.getAttribute("src")) {
          dom.raveRefAudio.currentTime = 0;
        }
      }
      updatePlayButtonState();
      updatePlayheadVisual();
    }
  });
}

// ===========================================================================
// Training Mode (v0.4.0): 5-Level Highlight Lane, Structured Critique & Recook
// ===========================================================================

function getTrainingSentimentMeta(sentiment) {
  const key = norm(sentiment);
  return TRAINING_SENTIMENTS[key] || TRAINING_SENTIMENTS.interesting;
}

function formatBarRange1(startBar, endBar) {
  const fmt = (v) => {
    const n = Number(v || 0) + 1;
    return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, "");
  };
  return `${fmt(startBar)}–${fmt(endBar)}`;
}

function normalizeTrainingData(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const validVerdicts = new Set(["horrible", "bad", "meh", "good", "fire"]);
  const v = norm(src.verdict);
  const verdict = validVerdicts.has(v) ? v : null;
  const reasons = Array.isArray(src.reasons)
    ? Array.from(new Set(src.reasons.map((r) => norm(r)).filter((r) => TRAINING_REASON_MAP[r])))
    : [];
  const overall_note = typeof src.overall_note === "string" ? src.overall_note : "";
  const regions = Array.isArray(src.regions)
    ? src.regions
        .filter((r) => r && typeof r === "object")
        .map((r, idx) => {
          const s = Math.max(0, Number(r.start_bar ?? 0));
          const e = Math.max(s + 0.25, Number(r.end_bar ?? s + 1));
          const sent = norm(r.sentiment);
          return {
            id: String(r.id || `tr_${Date.now()}_${idx}`),
            start_bar: Math.round(s * 100) / 100,
            end_bar: Math.round(e * 100) / 100,
            sentiment: TRAINING_SENTIMENTS[sent] ? sent : "interesting",
            reasons: Array.isArray(r.reasons)
              ? Array.from(new Set(r.reasons.map((k) => norm(k)).filter((k) => TRAINING_REASON_MAP[k])))
              : [],
            note: typeof r.note === "string" ? r.note : "",
          };
        })
        .sort((a, b) => a.start_bar - b.start_bar || a.end_bar - b.end_bar)
    : [];
  return { verdict, reasons, overall_note, regions };
}

function getSelectedTrainingRegion() {
  if (!state.selectedTrainingRegionId) return null;
  return (state.trainingData?.regions || []).find((r) => r.id === state.selectedTrainingRegionId) || null;
}

function setTrainingMode(enabled) {
  state.trainingMode = Boolean(enabled);
  if (dom.btnTrainingMode) dom.btnTrainingMode.classList.toggle("active", state.trainingMode);
  if (dom.btnOpenRate) dom.btnOpenRate.classList.toggle("hidden", !state.trainingMode);
  if (dom.trainingToolbar) dom.trainingToolbar.classList.toggle("hidden", !state.trainingMode);
  if (dom.mixerTrainingHeader) dom.mixerTrainingHeader.classList.toggle("hidden", !state.trainingMode);
  if (dom.trainingLane) dom.trainingLane.classList.toggle("hidden", !state.trainingMode);
  renderTrainingLane();
  if (state.trainingMode) {
    renderTrainingInspector();
    showToast("Training Mode ON — drag across the Training lane to highlight bars");
  }
}

function setTrainingBrush(sentiment) {
  const key = norm(sentiment);
  if (!TRAINING_SENTIMENTS[key]) return;
  state.trainingBrush = key;
  document.querySelectorAll("#trainingToolbar .brush-btn").forEach((btn) => {
    btn.classList.toggle("active", norm(btn.dataset.sentiment) === key);
  });
}

function updateTrainingCountBadge() {
  if (!dom.trainingCountBadge) return;
  const count = (state.trainingData?.regions || []).length;
  dom.trainingCountBadge.textContent = String(count);
}

function setTrainSaveHint(text) {
  if (dom.trainSaveHint) dom.trainSaveHint.textContent = text;
}

function snapTrainingBar(barVal, totalBars) {
  const step = Math.max(0.25, Number(state.snapBars || 1));
  const snapped = Math.round(barVal / step) * step;
  return clamp(Math.round(snapped * 100) / 100, 0, Math.max(0.25, totalBars));
}

function createTrainingRegion(startBar, endBar, sentiment = state.trainingBrush) {
  const totalBars = Math.max(4, Number(state.arrangement?.master?.total_bars || 40));
  let s = clamp(Math.round(Number(startBar || 0) * 100) / 100, 0, totalBars - 0.25);
  let e = clamp(Math.round(Number(endBar || s + 1) * 100) / 100, s + 0.25, totalBars);
  if (e - s < 0.25) e = Math.min(totalBars, s + 0.25);
  const sent = TRAINING_SENTIMENTS[norm(sentiment)] ? norm(sentiment) : "interesting";
  const region = {
    id: `tr_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
    start_bar: s,
    end_bar: e,
    sentiment: sent,
    reasons: [],
    note: "",
  };
  if (!state.trainingData) state.trainingData = createEmptyTrainingData();
  state.trainingData.regions.push(region);
  state.trainingData.regions.sort((a, b) => a.start_bar - b.start_bar || a.end_bar - b.end_bar);
  state.selectedTrainingRegionId = region.id;
  switchTab("training");
  renderTrainingLane();
  renderTrainingInspector();
  scheduleTrainingSave();
  return region;
}

async function loadTrainingForActiveSlot() {
  const seq = ++trainingLoadSeq;
  const slug = state.currentSlug;
  const slot = state.activeSlot;
  state.selectedTrainingRegionId = null;

  if (!slug || norm(slug) === norm(DEMO_SLUG)) {
    state.trainingData = createEmptyTrainingData();
    setTrainSaveHint("Demo (local only)");
    renderTrainingLane();
    renderTrainingInspector();
    return;
  }

  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(slug)}/training/${encodeURIComponent(slot)}`);
    if (seq !== trainingLoadSeq || norm(slug) !== norm(state.currentSlug) || norm(slot) !== norm(state.activeSlot)) {
      return;
    }
    if (!res.ok) {
      state.trainingData = createEmptyTrainingData();
      setTrainSaveHint("Auto-saved");
    } else {
      const json = await res.json();
      if (seq !== trainingLoadSeq) return;
      state.trainingData = normalizeTrainingData(json?.data ?? json);
      setTrainSaveHint("Loaded");
    }
  } catch {
    if (seq !== trainingLoadSeq) return;
    state.trainingData = createEmptyTrainingData();
    setTrainSaveHint("Offline");
  }
  renderTrainingLane();
  renderTrainingInspector();
}

function scheduleTrainingSave() {
  if (trainingSaveTimer) clearTimeout(trainingSaveTimer);
  if (!state.currentSlug || norm(state.currentSlug) === norm(DEMO_SLUG)) {
    setTrainSaveHint("Demo (unsaved)");
    return;
  }
  setTrainSaveHint("Saving...");
  trainingSaveTimer = setTimeout(() => {
    trainingSaveTimer = null;
    saveTrainingAnnotations({ silent: true });
  }, 450);
}

async function saveTrainingAnnotations({ silent = false } = {}) {
  if (trainingSaveTimer) {
    clearTimeout(trainingSaveTimer);
    trainingSaveTimer = null;
  }
  if (!state.currentSlug || norm(state.currentSlug) === norm(DEMO_SLUG)) {
    if (!silent) showToast("Demo project training notes stay local in memory.", "warn");
    setTrainSaveHint("Demo (local only)");
    return false;
  }
  const payload = normalizeTrainingData(state.trainingData);
  try {
    const res = await fetch(
      `/api/projects/${encodeURIComponent(state.currentSlug)}/training/${encodeURIComponent(state.activeSlot)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.detail || `HTTP ${res.status}`);
    }
    setTrainSaveHint("Saved ✓");
    if (!silent) showToast("Training notes saved!");
    return true;
  } catch (err) {
    setTrainSaveHint("Save failed");
    if (!silent) showToast(`Failed to save training notes: ${err.message}`, "error");
    return false;
  }
}

function renderTrainingTints() {
  if (!dom.timelineLanes) return;
  dom.timelineLanes.querySelectorAll(".training-tint-band").forEach((el) => el.remove());
  if (!state.trainingMode) return;
  const regions = state.trainingData?.regions || [];
  for (const reg of regions) {
    const meta = getTrainingSentimentMeta(reg.sentiment);
    const band = document.createElement("div");
    band.className = "training-tint-band" + (reg.id === state.selectedTrainingRegionId ? " selected" : "");
    band.style.left = `${reg.start_bar * state.barWidthPx}px`;
    band.style.width = `${Math.max(6, (reg.end_bar - reg.start_bar) * state.barWidthPx)}px`;
    band.style.background = meta.tint;
    dom.timelineLanes.appendChild(band);
  }
}

function renderTrainingLane() {
  if (dom.btnTrainingMode) dom.btnTrainingMode.classList.toggle("active", state.trainingMode);
  if (dom.trainingToolbar) dom.trainingToolbar.classList.toggle("hidden", !state.trainingMode);
  if (dom.mixerTrainingHeader) dom.mixerTrainingHeader.classList.toggle("hidden", !state.trainingMode);
  if (dom.trainingLane) dom.trainingLane.classList.toggle("hidden", !state.trainingMode);
  document.querySelectorAll("#trainingToolbar .brush-btn").forEach((btn) => {
    btn.classList.toggle("active", norm(btn.dataset.sentiment) === norm(state.trainingBrush));
  });

  updateTrainingCountBadge();
  renderTrainingTints();

  if (!dom.trainingLane || !state.trainingMode) return;
  const totalBars = Number(state.arrangement?.master?.total_bars || 40);
  const timelineWidth = Math.max(800, totalBars * state.barWidthPx);
  dom.trainingLane.style.width = `${timelineWidth}px`;
  dom.trainingLane.innerHTML = "";

  const regions = state.trainingData?.regions || [];
  for (const reg of regions) {
    const meta = getTrainingSentimentMeta(reg.sentiment);
    const el = document.createElement("div");
    el.className = "training-region" + (reg.id === state.selectedTrainingRegionId ? " selected" : "");
    el.dataset.regionId = reg.id;
    el.style.left = `${reg.start_bar * state.barWidthPx + 1}px`;
    el.style.width = `${Math.max(16, (reg.end_bar - reg.start_bar) * state.barWidthPx - 2)}px`;
    el.style.background = meta.bg;
    el.style.borderColor = meta.border;
    el.style.color = meta.text;

    const rangeText = formatBarRange1(reg.start_bar, reg.end_bar);
    const reasonLabels = (reg.reasons || [])
      .map((k) => TRAINING_REASON_MAP[k]?.label || k)
      .filter(Boolean);
    const preview = reg.note.trim() || reasonLabels.join(", ");
    const tipParts = [
      `${meta.icon} ${meta.label} (Bars ${rangeText})`,
      reasonLabels.length ? `Reasons: ${reasonLabels.join(", ")}` : "",
      reg.note.trim() ? `Note: ${reg.note.trim()}` : "",
      "Click: select & edit · Double-click: cue playhead",
    ].filter(Boolean);
    el.title = tipParts.join("\n");

    const iconSpan = document.createElement("span");
    iconSpan.className = "training-region-icon";
    iconSpan.textContent = meta.icon;
    const barsSpan = document.createElement("span");
    barsSpan.className = "training-region-bars";
    barsSpan.textContent = rangeText;
    el.append(iconSpan, barsSpan);

    if (preview) {
      const prevSpan = document.createElement("span");
      prevSpan.className = "training-region-preview";
      prevSpan.textContent = preview;
      el.appendChild(prevSpan);
    }

    el.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
    });

    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      state.selectedTrainingRegionId = reg.id;
      switchTab("training");
      renderTrainingLane();
      renderTrainingInspector();
    });

    el.addEventListener("dblclick", (ev) => {
      ev.stopPropagation();
      engine.seek(reg.start_bar);
      updatePlayheadVisual();
      showToast(`Cued to Bars ${rangeText}`);
    });

    dom.trainingLane.appendChild(el);
  }
}

function renderReasonChips(container, selectedKeys, onToggle) {
  if (!container) return;
  const activeSet = new Set((selectedKeys || []).map((k) => norm(k)));
  container.innerHTML = "";
  for (const reason of TRAINING_REASONS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className =
      "reason-chip" +
      (reason.positive ? " positive" : "") +
      (activeSet.has(reason.key) ? " active" : "");
    btn.dataset.reason = reason.key;
    btn.textContent = reason.label;
    btn.addEventListener("click", () => onToggle(reason.key));
    container.appendChild(btn);
  }
}

function renderTrainingInspector() {
  updateTrainingCountBadge();
  const data = state.trainingData || createEmptyTrainingData();

  // Overall verdict pills
  if (dom.trainVerdictGroup) {
    dom.trainVerdictGroup.querySelectorAll(".verdict-pill").forEach((btn) => {
      btn.classList.toggle("active", norm(btn.dataset.verdict) === norm(data.verdict));
    });
  }

  // Mix-level reason chips
  renderReasonChips(dom.trainGlobalReasons, data.reasons, (key) => {
    const idx = data.reasons.indexOf(key);
    if (idx >= 0) data.reasons.splice(idx, 1);
    else data.reasons.push(key);
    renderTrainingInspector();
    scheduleTrainingSave();
  });

  // Overall note (preserve cursor while typing)
  if (dom.trainOverallNote && document.activeElement !== dom.trainOverallNote) {
    dom.trainOverallNote.value = data.overall_note || "";
  }

  // Selected highlight editor
  const selected = getSelectedTrainingRegion();
  if (dom.trainRegionEditor) {
    dom.trainRegionEditor.classList.toggle("hidden", !selected);
  }
  if (selected) {
    if (dom.trainRegionRangeLabel) {
      dom.trainRegionRangeLabel.textContent = `Bars ${formatBarRange1(selected.start_bar, selected.end_bar)}`;
    }
    if (dom.trainRegionSentiment) {
      dom.trainRegionSentiment.value = selected.sentiment;
    }
    renderReasonChips(dom.trainRegionReasons, selected.reasons, (key) => {
      const idx = selected.reasons.indexOf(key);
      if (idx >= 0) selected.reasons.splice(idx, 1);
      else selected.reasons.push(key);
      renderTrainingLane();
      renderTrainingInspector();
      scheduleTrainingSave();
    });
    if (dom.trainRegionNote && document.activeElement !== dom.trainRegionNote) {
      dom.trainRegionNote.value = selected.note || "";
    }
  }

  // Highlights list
  if (dom.trainRegionsList) {
    dom.trainRegionsList.innerHTML = "";
    const sorted = [...(data.regions || [])].sort(
      (a, b) => a.start_bar - b.start_bar || a.end_bar - b.end_bar
    );
    if (sorted.length === 0) {
      const empty = document.createElement("div");
      empty.className = "train-regions-empty";
      empty.textContent = "No highlights yet. Turn on Training Mode and drag across the Training lane.";
      dom.trainRegionsList.appendChild(empty);
    } else {
      for (const reg of sorted) {
        const meta = getTrainingSentimentMeta(reg.sentiment);
        const item = document.createElement("div");
        item.className =
          "train-region-item" + (reg.id === state.selectedTrainingRegionId ? " selected" : "");
        const dot = document.createElement("span");
        dot.className = "train-region-dot";
        dot.style.background = meta.color;

        const body = document.createElement("div");
        body.className = "train-region-item-body";
        const head = document.createElement("div");
        head.className = "train-region-item-head";
        const title = document.createElement("span");
        title.style.color = meta.text;
        title.textContent = `${meta.icon} ${meta.label}`;
        const bars = document.createElement("span");
        bars.className = "train-region-item-bars";
        bars.textContent = `Bars ${formatBarRange1(reg.start_bar, reg.end_bar)}`;
        head.append(title, bars);

        const note = document.createElement("div");
        note.className = "train-region-item-note";
        const reasonLabels = (reg.reasons || [])
          .map((k) => TRAINING_REASON_MAP[k]?.label || k)
          .join(", ");
        note.textContent = reg.note.trim() || reasonLabels || "No note yet";

        body.append(head, note);
        item.append(dot, body);

        item.addEventListener("click", () => {
          state.selectedTrainingRegionId = reg.id;
          if (!state.trainingMode) setTrainingMode(true);
          renderTrainingLane();
          renderTrainingInspector();
          engine.seek(reg.start_bar);
          updatePlayheadVisual();
        });

        dom.trainRegionsList.appendChild(item);
      }
    }
  }

  renderTrainingStatus();
}

function stopRecookPolling() {
  if (state.recookPollTimer) {
    clearInterval(state.recookPollTimer);
    state.recookPollTimer = null;
  }
}

function formatBlindSafeText(text) {
  if (!text) return "";
  return state.revealed ? String(text) : scrubModelMentions(String(text));
}

function renderTrainingStatus() {
  if (!dom.trainRecookStatus) return;
  const job = state.activeRecookJob;
  if (!job) {
    dom.trainRecookStatus.classList.add("hidden");
    dom.trainRecookStatus.innerHTML = "";
    return;
  }

  dom.trainRecookStatus.classList.remove("hidden");
  dom.trainRecookStatus.className = "train-recook-status";

  if (job.mode === "brief_queued") {
    dom.trainRecookStatus.classList.add("queued");
    const msg = document.createElement("div");
    msg.innerHTML = `<strong>📋 Brief Queued for Next Pass</strong>`;
    const pathLine = document.createElement("div");
    pathLine.innerHTML = `Path: <code>${escapeHtml(job.brief_path || "prompts/")}</code>`;
    dom.trainRecookStatus.innerHTML = "";
    dom.trainRecookStatus.append(msg, pathLine);

    if (job.compiled_feedback) {
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "mini-btn";
      copyBtn.textContent = "Copy Feedback";
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(job.compiled_feedback);
          showToast("Copied compiled feedback to clipboard!");
        } catch {
          showToast("Could not access clipboard — check browser permissions", "warn");
        }
      });
      dom.trainRecookStatus.appendChild(copyBtn);
    }
    return;
  }

  const st = norm(job.status || "arranging");
  if (st === "done") dom.trainRecookStatus.classList.add("done");
  else if (st === "error") dom.trainRecookStatus.classList.add("error");
  else dom.trainRecookStatus.classList.add("running");

  const statusLabels = {
    queued: "⏳ Queued in kitchen...",
    arranging: "🍳 Arranging updated mix...",
    rendering: "🎛 Rendering audio & peaks...",
    done: "✓ New mix ready & loaded!",
    error: "✕ Recook failed",
  };
  const label = statusLabels[st] || `Status: ${st}`;
  const who = state.revealed && job.provider ? ` · ${job.provider.toUpperCase()}` : "";
  const ver = job.next_version ? ` v${job.next_version}` : "";
  const scopeLabels = {
    region: " (surgical section)",
    keep_good_remake_bad: " (keep good, remake bad)",
    rework_around_cooked: " (rework around cooked)",
    new_from_cooked: " (new version from cooked)",
  };
  const scopeNote = scopeLabels[norm(job.scope)] || "";

  dom.trainRecookStatus.innerHTML = "";
  const head = document.createElement("div");
  head.innerHTML = `<strong>${escapeHtml(label)}</strong>${escapeHtml(who + ver + scopeNote)}`;
  dom.trainRecookStatus.appendChild(head);

  if (job.message) {
    const msgEl = document.createElement("div");
    msgEl.textContent = formatBlindSafeText(job.message);
    dom.trainRecookStatus.appendChild(msgEl);
  }
  if (job.error) {
    const errEl = document.createElement("div");
    errEl.textContent = formatBlindSafeText(job.error);
    dom.trainRecookStatus.appendChild(errEl);
  }
  if (job.log_tail && (st === "error" || st === "arranging" || st === "rendering")) {
    const pre = document.createElement("pre");
    pre.className = "train-recook-log";
    pre.textContent = formatBlindSafeText(job.log_tail);
    dom.trainRecookStatus.appendChild(pre);
  }
}

async function pollRecookJob(slug, jobId) {
  stopRecookPolling();
  const check = async () => {
    try {
      const res = await fetch(
        `/api/projects/${encodeURIComponent(slug)}/jobs/${encodeURIComponent(jobId)}`
      );
      if (!res.ok) {
        if (res.status === 404) {
          stopRecookPolling();
          state.activeRecookJob = {
            ...(state.activeRecookJob || {}),
            status: "error",
            error: `Job ${jobId} not found`,
          };
          renderTrainingStatus();
        }
        return;
      }
      const json = await res.json();
      const snap = json?.job || json;
      const st = norm(snap?.status);
      state.activeRecookJob = {
        ...(state.activeRecookJob || {}),
        mode: "background_job",
        job_id: jobId,
        status: st || "arranging",
        message: snap?.message || "",
        error: snap?.error || "",
        log_tail: snap?.log_tail || "",
        next_version: snap?.next_version || state.activeRecookJob?.next_version,
      };
      renderTrainingStatus();

      if (st === "done") {
        stopRecookPolling();
        showToast("Recook finished! Loading the new mix into the player...");
        await loadProject(state.currentSlug);
        renderTrainingStatus();
      } else if (st === "error") {
        stopRecookPolling();
        showToast("Recook job failed — check Training status banner", "error");
      }
    } catch {
      // Transient network hiccup — keep polling
    }
  };
  await check();
  if (state.activeRecookJob && !["done", "error"].includes(norm(state.activeRecookJob.status))) {
    state.recookPollTimer = setInterval(check, 3000);
  }
}

async function triggerRecook({ scope = "full", region = null } = {}) {
  if (!state.currentSlug || norm(state.currentSlug) === norm(DEMO_SLUG)) {
    showToast("Load a real project (not Demo) to Send Back to Kitchen.", "warn");
    return;
  }
  const isTargetScope = scope === "region" || scope === "new_from_cooked" || scope === "rework_around_cooked";
  if (isTargetScope && !region) {
    showToast("Select a highlight region first to recook that section.", "warn");
    return;
  }

  if (trainingSaveTimer) {
    clearTimeout(trainingSaveTimer);
    trainingSaveTimer = null;
  }

  const normalized = normalizeTrainingData(state.trainingData);
  const body = {
    ...normalized,
    reasoning_effort: norm(dom.trainReasoningEffort?.value || "medium"),
    scope,
  };
  if (isTargetScope && region) {
    body.target_start_bar = region.start_bar;
    body.target_end_bar = region.end_bar;
    if (scope === "region") {
      body.region_strategy = norm(dom.trainRegionRecookStrategy?.value || "improve_existing");
    }
  }

  const isKeepGoodRemakeBad = scope === "keep_good_remake_bad";
  const btn =
    scope === "region"
      ? dom.btnTrainRecookRegion
      : isKeepGoodRemakeBad
        ? dom.btnTrainKeepGoodRemakeBad
        : dom.btnTrainRecook;
  const toolbarBtn = isKeepGoodRemakeBad ? dom.btnTrainKeepGoodRemakeBadToolbar : null;
  const origText = btn ? btn.textContent : "";
  const origToolbarText = toolbarBtn ? toolbarBtn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Sending...";
  }
  if (toolbarBtn) {
    toolbarBtn.disabled = true;
    toolbarBtn.textContent = "Sending...";
  }
  try {
    const res = await fetch(
      `/api/projects/${encodeURIComponent(state.currentSlug)}/training/${encodeURIComponent(state.activeSlot)}/recook`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    setTrainSaveHint("Saved ✓");
    stopRecookPolling();
    if (data.mode === "background_job" && data.job_id) {
      const rangeStr = region ? formatBarRange1(region.start_bar, region.end_bar) : "";
      const startMsg =
        scope === "region"
          ? `Re-cooking Bars ${rangeStr} while keeping the rest of the mix locked...`
          : isKeepGoodRemakeBad
            ? "Locking your good / gold highlights and remaking only the bad sections..."
            : scope === "rework_around_cooked"
              ? `Locking cooked centerpiece Bars ${rangeStr} and reworking the rest of the song...`
              : scope === "new_from_cooked"
                ? `Cooking a fresh full-song version inspired by Bars ${rangeStr}...`
                : "Cooking updated arrangement with your critique...";
      state.activeRecookJob = {
        mode: "background_job",
        job_id: data.job_id,
        status: "arranging",
        provider: data.provider || "",
        next_version: data.next_version || null,
        scope,
        message: startMsg,
      };
      renderTrainingStatus();
      showToast(
        scope === "region"
          ? `Surgical recook started for Bars ${rangeStr}!`
          : isKeepGoodRemakeBad
            ? "Keep Good, Remake Bad started! Polling background job..."
            : scope === "rework_around_cooked"
              ? `Reworking the song around cooked Bars ${rangeStr}!`
              : scope === "new_from_cooked"
                ? `Cooking new version inspired by Bars ${rangeStr}!`
                : "Sent back to kitchen! Polling background job..."
      );
      await pollRecookJob(state.currentSlug, data.job_id);
    } else if (data.mode === "brief_queued") {
      state.activeRecookJob = {
        mode: "brief_queued",
        brief_path: data.brief_path || "",
        compiled_feedback: data.compiled_feedback || "",
        scope,
      };
      renderTrainingStatus();
      showToast("Recook brief queued — copy feedback or check prompts folder!");
    } else {
      state.activeRecookJob = {
        mode: "brief_queued",
        brief_path: data.brief_path || "",
        compiled_feedback: data.compiled_feedback || "",
        scope,
      };
      renderTrainingStatus();
      showToast("Recook request submitted!");
    }
  } catch (err) {
    state.activeRecookJob = {
      mode: "background_job",
      status: "error",
      error: err.message,
      scope,
    };
    renderTrainingStatus();
    showToast(`Recook failed: ${err.message}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
    if (toolbarBtn) {
      toolbarBtn.disabled = false;
      toolbarBtn.textContent = origToolbarText;
    }
  }
}

function bindTrainingControls() {
  dom.btnTrainingMode?.addEventListener("click", () => {
    setTrainingMode(!state.trainingMode);
  });

  document.querySelectorAll("#trainingToolbar .brush-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      setTrainingBrush(btn.dataset.sentiment);
    });
  });

  dom.btnTrainMarkLoop?.addEventListener("click", () => {
    if (!state.arrangement) return;
    const s = Math.min(state.loopStartBar, state.loopEndBar);
    const e = Math.max(s + 0.25, Math.max(state.loopStartBar, state.loopEndBar));
    createTrainingRegion(s, e, state.trainingBrush);
    showToast(`Marked Loop Bars ${formatBarRange1(s, e)} as ${getTrainingSentimentMeta(state.trainingBrush).label}`);
  });

  dom.btnTrainOpenPanel?.addEventListener("click", () => {
    switchTab("training");
  });

  // Drag horizontally across #trainingLane to create a snapped highlight region
  dom.trainingLane?.addEventListener("pointerdown", (ev) => {
    if (!state.trainingMode || ev.button !== 0) return;
    if (ev.target.closest(".training-region")) return;
    const totalBars = Number(state.arrangement?.master?.total_bars || 40);
    const rect = dom.trainingLane.getBoundingClientRect();
    const xToBar = (clientX) => {
      const relX = Math.max(0, clientX - rect.left);
      return snapTrainingBar(relX / state.barWidthPx, totalBars);
    };

    const anchorBar = xToBar(ev.clientX);
    let curBar = anchorBar;
    const meta = getTrainingSentimentMeta(state.trainingBrush);
    const preview = document.createElement("div");
    preview.className = "training-region-drag-preview";
    preview.style.background = meta.bg;
    preview.style.borderColor = "#ffffff";
    dom.trainingLane.appendChild(preview);

    const updatePreview = () => {
      let s = Math.min(anchorBar, curBar);
      let e = Math.max(anchorBar, curBar);
      if (e - s < 0.25) e = Math.min(totalBars, s + Math.max(0.25, Number(state.snapBars || 1)));
      preview.style.left = `${s * state.barWidthPx}px`;
      preview.style.width = `${Math.max(12, (e - s) * state.barWidthPx)}px`;
      preview.textContent = `${meta.icon} ${formatBarRange1(s, e)}`;
    };
    updatePreview();

    const onMove = (m) => {
      curBar = xToBar(m.clientX);
      updatePreview();
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      preview.remove();
      let s = Math.min(anchorBar, curBar);
      let e = Math.max(anchorBar, curBar);
      if (e - s < 0.25) {
        e = Math.min(totalBars, s + Math.max(0.25, Number(state.snapBars || 1)));
      }
      createTrainingRegion(s, e, state.trainingBrush);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });

  // Overall verdict pills
  dom.trainVerdictGroup?.querySelectorAll(".verdict-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const v = norm(btn.dataset.verdict);
      state.trainingData.verdict = state.trainingData.verdict === v ? null : v;
      renderTrainingInspector();
      scheduleTrainingSave();
    });
  });

  dom.trainOverallNote?.addEventListener("input", () => {
    state.trainingData.overall_note = dom.trainOverallNote.value;
    scheduleTrainingSave();
  });

  dom.trainRegionSentiment?.addEventListener("change", () => {
    const reg = getSelectedTrainingRegion();
    if (!reg) return;
    reg.sentiment = norm(dom.trainRegionSentiment.value);
    renderTrainingLane();
    renderTrainingInspector();
    scheduleTrainingSave();
  });

  dom.trainRegionNote?.addEventListener("input", () => {
    const reg = getSelectedTrainingRegion();
    if (!reg) return;
    reg.note = dom.trainRegionNote.value;
    renderTrainingLane();
    scheduleTrainingSave();
  });

  dom.btnTrainRegionCue?.addEventListener("click", () => {
    const reg = getSelectedTrainingRegion();
    if (!reg) return;
    engine.seek(reg.start_bar);
    updatePlayheadVisual();
    showToast(`Cued to Bars ${formatBarRange1(reg.start_bar, reg.end_bar)}`);
  });

  dom.btnTrainRegionDelete?.addEventListener("click", () => {
    const reg = getSelectedTrainingRegion();
    if (!reg) return;
    state.trainingData.regions = state.trainingData.regions.filter((r) => r.id !== reg.id);
    state.selectedTrainingRegionId = null;
    renderTrainingLane();
    renderTrainingInspector();
    scheduleTrainingSave();
    showToast("Highlight removed");
  });

  dom.btnTrainRecookRegion?.addEventListener("click", () => {
    const reg = getSelectedTrainingRegion();
    triggerRecook({ scope: "region", region: reg });
  });

  dom.btnTrainSave?.addEventListener("click", () => {
    saveTrainingAnnotations({ silent: false });
  });

  dom.btnTrainRecook?.addEventListener("click", () => {
    triggerRecook({ scope: "full" });
  });

  const handleKeepGoodRemakeBad = () => {
    triggerRecook({ scope: "keep_good_remake_bad" });
  };
  dom.btnTrainKeepGoodRemakeBad?.addEventListener("click", handleKeepGoodRemakeBad);
  dom.btnTrainKeepGoodRemakeBadToolbar?.addEventListener("click", handleKeepGoodRemakeBad);

  dom.scoreHumanSlider?.addEventListener("input", () => {
    const val = parseFloat(dom.scoreHumanSlider.value);
    if (dom.scoreHumanSliderVal) {
      dom.scoreHumanSliderVal.textContent = Number.isFinite(val) ? `${val.toFixed(1)} / 10` : "—";
    }
  });
  dom.btnSaveHumanGrade?.addEventListener("click", () => {
    saveHumanGrade();
  });

  const closeCookedModal = () => {
    dom.cookedModalBackdrop?.classList.add("hidden");
    state.pendingCooked = null;
  };

  const openOmgICookedModal = (explicitRegion = null) => {
    const totalBars = Number(state.arrangement?.master?.total_bars || 40);
    const target = explicitRegion || getSelectedTrainingRegion();
    let startBar = 0;
    let endBar = Math.min(totalBars, 8);
    let regionId = null;
    let existingNote = "";

    if (target) {
      startBar = Number(target.start_bar || 0);
      endBar = Math.max(startBar + 0.25, Number(target.end_bar || startBar + 8));
      regionId = target.id;
      existingNote = target.note || "";
    } else if (state.loopEnabled && state.loopEndBar > state.loopStartBar) {
      startBar = Number(state.loopStartBar);
      endBar = Number(state.loopEndBar);
    } else {
      startBar = Math.max(0, Math.floor((Number(engine.playheadBar || 0)) / 4) * 4);
      endBar = Math.min(totalBars, startBar + 8);
      if (endBar <= startBar) startBar = Math.max(0, endBar - 4);
    }

    state.pendingCooked = { startBar, endBar, regionId };
    if (dom.cookedModalRange) {
      dom.cookedModalRange.textContent = `Bars ${formatBarRange1(startBar, endBar)}`;
    }
    if (dom.cookedModalNote) {
      dom.cookedModalNote.value = existingNote;
    }
    dom.cookedModalBackdrop?.classList.remove("hidden");
    dom.cookedModalNote?.focus();
  };

  const commitOmgICooked = async (action) => {
    const pending = state.pendingCooked;
    if (!pending) return;
    const note = String(dom.cookedModalNote?.value || "").trim();
    const { startBar, endBar, regionId } = pending;

    if (!state.trainingData) state.trainingData = createEmptyTrainingData();
    if (!Array.isArray(state.trainingData.regions)) state.trainingData.regions = [];

    let reg = regionId ? state.trainingData.regions.find((r) => r.id === regionId) : null;
    if (reg) {
      reg.sentiment = "cooked_gold";
      if (note) reg.note = note;
      if (!Array.isArray(reg.reasons)) reg.reasons = [];
      if (!reg.reasons.includes("great_blend")) reg.reasons.push("great_blend");
    } else {
      reg = {
        id: `gold_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
        start_bar: startBar,
        end_bar: endBar,
        sentiment: "cooked_gold",
        reasons: ["great_blend"],
        note,
      };
      state.trainingData.regions.push(reg);
    }
    state.selectedTrainingRegionId = reg.id;

    renderTrainingLane();
    renderTrainingInspector();
    scheduleTrainingSave();

    // Snapshot overlapping active clips + live mixer gains as a 3x-weighted Gold Exemplar
    if (state.currentSlug && norm(state.currentSlug) !== norm(DEMO_SLUG)) {
      const activeClips = (state.arrangement?.clips || []).filter((c) => {
        if (c.disabled) return false;
        const cs = Number(c.timeline_start_bar || 0);
        const ce = cs + Number(c.timeline_duration_bars || 0);
        return cs < endBar && ce > startBar;
      });
      try {
        await fetch(
          `/api/projects/${encodeURIComponent(state.currentSlug)}/training/${encodeURIComponent(state.activeSlot)}/gold-exemplar`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              start_bar: startBar,
              end_bar: endBar,
              note,
              region_id: reg.id,
              active_clips: deepClone(activeClips),
              mixer_snapshot: deepClone(state.mixer || {}),
            }),
          }
        );
      } catch {
        // Non-fatal: annotation still saved locally via debounced PUT
      }
    }

    closeCookedModal();
    if (action === "save_only") {
      showToast("🔥 Saved as Gold Exemplar (3× training weight)!");
    } else {
      switchTab("training");
      await triggerRecook({ scope: action, region: reg });
    }
  };

  dom.btnOmgICooked?.addEventListener("click", () => openOmgICookedModal(null));
  dom.btnTrainRegionCooked?.addEventListener("click", () => openOmgICookedModal(getSelectedTrainingRegion()));
  dom.btnCookedModalClose?.addEventListener("click", closeCookedModal);
  dom.cookedModalBackdrop?.addEventListener("click", (ev) => {
    if (ev.target === dom.cookedModalBackdrop) closeCookedModal();
  });
  dom.btnCookedSaveOnly?.addEventListener("click", () => commitOmgICooked("save_only"));
  dom.btnCookedNewVersion?.addEventListener("click", () => commitOmgICooked("new_from_cooked"));
  dom.btnCookedReworkAround?.addEventListener("click", () => commitOmgICooked("rework_around_cooked"));

  renderTrainingInspector();
  renderScorecard(state.scorecard);
}

// ===========================================================================
// v0.5.0: Math + Human-Reinforced Scorecard
// ===========================================================================

function formatScore10(val) {
  const num = Number(val);
  if (val === null || val === undefined || val === "" || !Number.isFinite(num)) return "—";
  return `${num.toFixed(1)} / 10`;
}

function normalizeSubScorePct(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return null;
  if (num <= 1.0 && num >= 0) return clamp(Math.round(num * 100), 0, 100);
  if (num <= 10.0 && num >= 0) return clamp(Math.round(num * 10), 0, 100);
  return clamp(Math.round(num), 0, 100);
}

function formatSubScoreLabel(key) {
  return String(key || "")
    .replace(/[_-]+/g, " ")
    .trim()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function renderScorecard(raw) {
  const card = raw?.scorecard || raw || null;
  if (dom.scoreMathVal) {
    dom.scoreMathVal.textContent = formatScore10(card?.math_score);
  }
  if (dom.scoreCalVal) {
    dom.scoreCalVal.textContent = formatScore10(card?.calibrated_score);
  }
  if (dom.scoreHumanVal) {
    dom.scoreHumanVal.textContent = formatScore10(card?.human_grade);
  }

  if (dom.scoreSampleCount) {
    const sampleCount = Number(
      card?.sample_count ?? card?.calibration_sample_count ?? card?.n_samples ?? 0
    );
    if (sampleCount > 0) {
      dom.scoreSampleCount.textContent = `Calibrated on ${sampleCount} grade${sampleCount === 1 ? "" : "s"}`;
    } else if (card) {
      dom.scoreSampleCount.textContent = "Uncalibrated";
    } else {
      dom.scoreSampleCount.textContent = "—";
    }
  }

  if (card?.human_grade !== null && card?.human_grade !== undefined && Number.isFinite(Number(card.human_grade))) {
    const hg = clamp(Number(card.human_grade), 1, 10);
    if (dom.scoreHumanSlider) dom.scoreHumanSlider.value = String(hg);
    if (dom.scoreHumanSliderVal) dom.scoreHumanSliderVal.textContent = `${hg.toFixed(1)} / 10`;
  } else if (!card) {
    if (dom.scoreHumanSlider) dom.scoreHumanSlider.value = "8";
    if (dom.scoreHumanSliderVal) dom.scoreHumanSliderVal.textContent = "8.0 / 10";
  }
  if (dom.scoreHumanNote) {
    dom.scoreHumanNote.value = typeof card?.notes === "string" ? card.notes : "";
  }

  if (!dom.scoreSubList) return;
  dom.scoreSubList.innerHTML = "";
  const subRaw = card?.sub_scores;
  const entries = [];
  if (Array.isArray(subRaw)) {
    for (const item of subRaw) {
      if (!item || typeof item !== "object") continue;
      const label = item.label || item.name || item.key || "";
      const val = item.score ?? item.value ?? item.pct;
      const pct = normalizeSubScorePct(val);
      if (label && pct !== null) entries.push([label, pct]);
    }
  } else if (subRaw && typeof subRaw === "object") {
    for (const [k, v] of Object.entries(subRaw)) {
      const pct = normalizeSubScorePct(v);
      if (pct !== null) entries.push([formatSubScoreLabel(k), pct]);
    }
  }

  if (entries.length === 0) {
    const empty = document.createElement("div");
    empty.className = "score-sub-empty";
    empty.textContent =
      norm(state.currentSlug) === norm(DEMO_SLUG)
        ? "Load a real project to view math & calibrated sub-scores."
        : "No sub-scores available yet.";
    dom.scoreSubList.appendChild(empty);
    return;
  }

  for (const [label, pct] of entries) {
    const row = document.createElement("div");
    row.className = "score-sub-row";

    const lbl = document.createElement("span");
    lbl.className = "score-sub-label";
    lbl.textContent = label;
    lbl.title = label;

    const track = document.createElement("div");
    track.className = "score-sub-track";
    const fill = document.createElement("div");
    fill.className = "score-sub-fill";
    fill.style.width = `${pct}%`;
    track.appendChild(fill);

    const pctEl = document.createElement("span");
    pctEl.className = "score-sub-pct";
    pctEl.textContent = `${pct}%`;

    row.append(lbl, track, pctEl);
    dom.scoreSubList.appendChild(row);
  }
}

async function loadScorecardForActiveSlot() {
  const token = ++scoreLoadSeq;
  const slug = state.currentSlug;
  const slot = state.activeSlot;
  if (!slug || norm(slug) === norm(DEMO_SLUG) || !slot) {
    state.scorecard = null;
    renderScorecard(null);
    return;
  }
  try {
    const res = await fetch(
      `/api/projects/${encodeURIComponent(slug)}/score/${encodeURIComponent(slot)}`
    );
    if (token !== scoreLoadSeq) return;
    if (!res.ok) {
      // Gracefully ignore 404 or missing scorecard endpoint
      state.scorecard = null;
      renderScorecard(null);
      return;
    }
    const data = await res.json();
    if (token !== scoreLoadSeq) return;
    state.scorecard = data?.scorecard || data;
    renderScorecard(state.scorecard);
  } catch {
    if (token !== scoreLoadSeq) return;
    state.scorecard = null;
    renderScorecard(null);
  }
}

async function saveHumanGrade() {
  if (!state.currentSlug || norm(state.currentSlug) === norm(DEMO_SLUG)) {
    showToast("Load a real project (not Demo) to save a human grade.", "warn");
    return;
  }
  const humanGrade = parseFloat(dom.scoreHumanSlider?.value || "8");
  const notes = String(dom.scoreHumanNote?.value || "").trim();
  const btn = dom.btnSaveHumanGrade;
  const origText = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Saving...";
  }
  try {
    const res = await fetch(
      `/api/projects/${encodeURIComponent(state.currentSlug)}/score/${encodeURIComponent(state.activeSlot)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ human_grade: humanGrade, notes }),
      }
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    state.scorecard = data?.scorecard || data;
    renderScorecard(state.scorecard);
    showToast(`Saved grade: ${humanGrade.toFixed(1)} / 10`);
  } catch (err) {
    showToast(`Failed to save grade: ${err.message}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText || "Save Grade";
    }
  }
}

// ===========================================================================
// v0.5.0: Rave.dj URL Import Modal & Background Job Polling
// ===========================================================================

function stopRavePolling() {
  if (state.ravePollTimer) {
    clearInterval(state.ravePollTimer);
    state.ravePollTimer = null;
  }
}

function renderRaveImportStatus() {
  const box = dom.raveImportStatus;
  if (!box) return;
  const job = state.activeRaveJob;
  if (!job) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }

  box.classList.remove("hidden");
  box.className = "train-recook-status";
  const st = norm(job.status || "importing");
  if (st === "done") box.classList.add("done");
  else if (st === "error") box.classList.add("error");
  else box.classList.add("running");

  const statusLabels = {
    importing: "🎬 Importing & reconstructing mashup...",
    queued: "⏳ Queued for import...",
    downloading: "⬇ Downloading Rave.dj audio/video...",
    separating: "🎚 Separating stems...",
    reconstructing: "🧩 Reconstructing arrangement...",
    done: "✓ Import complete! Opening project...",
    error: "✕ Import failed",
  };
  const label = statusLabels[st] || `Status: ${job.status || "importing"}`;

  box.innerHTML = "";
  const head = document.createElement("div");
  const strong = document.createElement("strong");
  strong.textContent = label;
  head.appendChild(strong);
  box.appendChild(head);

  if (job.message) {
    const msg = document.createElement("div");
    msg.textContent = String(job.message);
    box.appendChild(msg);
  }
  if (job.error) {
    const err = document.createElement("div");
    err.textContent = String(job.error);
    box.appendChild(err);
  }
  if (job.log_tail) {
    const pre = document.createElement("pre");
    pre.className = "train-recook-log";
    pre.textContent = String(job.log_tail);
    box.appendChild(pre);
  }
}

async function pollRaveJob(jobId, fallbackSlug = "") {
  stopRavePolling();
  const check = async () => {
    try {
      const res = await fetch(`/api/rave/jobs/${encodeURIComponent(jobId)}`);
      if (!res.ok) {
        if (res.status === 404) {
          stopRavePolling();
          state.activeRaveJob = {
            ...(state.activeRaveJob || {}),
            status: "error",
            error: `Import job ${jobId} not found`,
          };
          renderRaveImportStatus();
          if (dom.btnRaveImportSubmit) dom.btnRaveImportSubmit.disabled = false;
        }
        return;
      }
      const json = await res.json();
      const snap = json?.job || json;
      const st = norm(snap?.status || "importing");
      const resolvedSlug = snap?.slug || fallbackSlug || state.activeRaveJob?.slug || "";
      state.activeRaveJob = {
        ...(state.activeRaveJob || {}),
        job_id: jobId,
        slug: resolvedSlug,
        status: st,
        message: snap?.message || "",
        error: snap?.error || "",
        log_tail: snap?.log_tail || "",
      };
      renderRaveImportStatus();

      if (st === "done") {
        stopRavePolling();
        if (dom.btnRaveImportSubmit) dom.btnRaveImportSubmit.disabled = false;
        showToast(`Imported Rave.dj mashup${resolvedSlug ? `: ${resolvedSlug}` : ""}!`);
        dom.raveModalBackdrop?.classList.add("hidden");
        await initProjects(resolvedSlug || null);
      } else if (st === "error") {
        stopRavePolling();
        if (dom.btnRaveImportSubmit) dom.btnRaveImportSubmit.disabled = false;
        showToast(`Rave.dj import failed${snap?.error ? `: ${snap.error}` : ""}`, "error");
      }
    } catch {
      // Transient network hiccup — continue polling
    }
  };
  await check();
  if (state.activeRaveJob && !["done", "error"].includes(norm(state.activeRaveJob.status))) {
    state.ravePollTimer = setInterval(check, 3000);
  }
}

function bindRaveImportModal() {
  const openModal = () => {
    dom.raveModalBackdrop?.classList.remove("hidden");
    dom.raveUrlInput?.focus();
  };
  const closeModal = () => {
    dom.raveModalBackdrop?.classList.add("hidden");
  };

  dom.btnImportRave?.addEventListener("click", openModal);
  dom.btnRaveModalClose?.addEventListener("click", closeModal);
  dom.raveModalBackdrop?.addEventListener("click", (ev) => {
    if (ev.target === dom.raveModalBackdrop) closeModal();
  });

  dom.raveGradeInput?.addEventListener("input", () => {
    const val = parseFloat(dom.raveGradeInput.value);
    if (dom.raveGradeVal) {
      dom.raveGradeVal.textContent = Number.isFinite(val) ? `${val.toFixed(1)} / 10` : "—";
    }
  });

  dom.btnRaveImportSubmit?.addEventListener("click", async () => {
    const url = String(dom.raveUrlInput?.value || "").trim();
    const slug = String(dom.raveSlugInput?.value || "").trim();
    const humanGrade = parseFloat(dom.raveGradeInput?.value || "8.5");
    const notes = String(dom.raveNoteInput?.value || "").trim();

    if (!url) {
      showToast("Paste a Rave.dj URL or direct .mp4 link first.", "warn");
      dom.raveUrlInput?.focus();
      return;
    }

    stopRavePolling();
    const btn = dom.btnRaveImportSubmit;
    if (btn) btn.disabled = true;
    state.activeRaveJob = {
      status: "importing",
      slug,
      message: "Submitting import request...",
    };
    renderRaveImportStatus();

    try {
      const res = await fetch("/api/rave/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          slug: slug || null,
          human_grade: Number.isFinite(humanGrade) ? humanGrade : 8.5,
          notes,
          reconstruct: true,
          download_video: true,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

      const jobId = data.job_id;
      const targetSlug = data.slug || slug || "";
      if (jobId) {
        state.activeRaveJob = {
          job_id: jobId,
          slug: targetSlug,
          status: norm(data.status || "importing"),
          message: data.message || "Job started — polling every 3s...",
        };
        renderRaveImportStatus();
        showToast("Rave.dj import started!");
        await pollRaveJob(jobId, targetSlug);
      } else if (norm(data.status) === "done" || targetSlug) {
        state.activeRaveJob = {
          status: "done",
          slug: targetSlug,
          message: data.message || "Import complete!",
        };
        renderRaveImportStatus();
        if (btn) btn.disabled = false;
        dom.raveModalBackdrop?.classList.add("hidden");
        await initProjects(targetSlug || null);
      } else {
        throw new Error("Server did not return a job_id.");
      }
    } catch (err) {
      state.activeRaveJob = {
        status: "error",
        error: err.message,
      };
      renderRaveImportStatus();
      if (btn) btn.disabled = false;
      showToast(`Import failed: ${err.message}`, "error");
    }
  });
}

// ===========================================================================
// v0.5.1: Mashup Leaderboard Modal
// ===========================================================================

function isFiniteScore(val) {
  return val !== null && val !== undefined && val !== "" && Number.isFinite(Number(val));
}

function formatLbNumber(val, decimals = 2) {
  if (!isFiniteScore(val)) return "—";
  return Number(val).toFixed(decimals);
}

function stripJsonExtNorm(val) {
  return norm(val).replace(/\.json$/i, "");
}

function getSortedFilteredLeaderboardItems() {
  const rawItems = Array.isArray(state.leaderboardItems) ? state.leaderboardItems : [];
  const gradedOnly = Boolean(dom.lbGradedOnly?.checked);
  const sortKey = norm(dom.lbSortSelect?.value || "calibrated_score");

  const filtered = gradedOnly
    ? rawItems.filter((item) => isFiniteScore(item?.human_grade))
    : rawItems.slice();

  filtered.sort((a, b) => {
    const aCal = isFiniteScore(a?.calibrated_score) ? Number(a.calibrated_score) : -Infinity;
    const bCal = isFiniteScore(b?.calibrated_score) ? Number(b.calibrated_score) : -Infinity;
    const aMath = isFiniteScore(a?.math_score) ? Number(a.math_score) : -Infinity;
    const bMath = isFiniteScore(b?.math_score) ? Number(b.math_score) : -Infinity;
    const aHasHum = isFiniteScore(a?.human_grade);
    const bHasHum = isFiniteScore(b?.human_grade);
    const aHum = aHasHum ? Number(a.human_grade) : -Infinity;
    const bHum = bHasHum ? Number(b.human_grade) : -Infinity;

    if (sortKey === "math_score") {
      if (bMath !== aMath) return bMath - aMath;
      if (bCal !== aCal) return bCal - aCal;
    } else if (sortKey === "human_grade") {
      if (aHasHum !== bHasHum) return aHasHum ? -1 : 1;
      if (bHum !== aHum) return bHum - aHum;
      if (bCal !== aCal) return bCal - aCal;
    } else {
      if (bCal !== aCal) return bCal - aCal;
      if (bMath !== aMath) return bMath - aMath;
    }

    const slugCmp = norm(a?.project_slug).localeCompare(norm(b?.project_slug));
    if (slugCmp !== 0) return slugCmp;
    return norm(a?.arrangement_id).localeCompare(norm(b?.arrangement_id));
  });

  return filtered;
}

function renderLeaderboard() {
  if (!dom.lbTableBody) return;
  const tbody = dom.lbTableBody;
  tbody.innerHTML = "";

  const sortLabels = {
    calibrated_score: "Calibrated Score (Math + Your Grades)",
    math_score: "Math Score",
    human_grade: "Your Grade",
  };
  const sortKey = norm(dom.lbSortSelect?.value || "calibrated_score");
  const baseSubtitle = `Ranked by ${sortLabels[sortKey] || sortLabels.calibrated_score}`;

  if (state.leaderboardLoading) {
    if (dom.lbSubtitle) dom.lbSubtitle.textContent = `${baseSubtitle} · Loading...`;
    const tr = document.createElement("tr");
    tr.innerHTML = `<td class="lb-state-cell" colspan="10">Loading leaderboard scores...</td>`;
    tbody.appendChild(tr);
    return;
  }

  if (state.leaderboardError) {
    if (dom.lbSubtitle) dom.lbSubtitle.textContent = baseSubtitle;
    const tr = document.createElement("tr");
    tr.innerHTML = `<td class="lb-state-cell error" colspan="10">Failed to load leaderboard: ${escapeHtml(state.leaderboardError)}</td>`;
    tbody.appendChild(tr);
    return;
  }

  const allItems = Array.isArray(state.leaderboardItems) ? state.leaderboardItems : [];
  const items = getSortedFilteredLeaderboardItems();
  const sampleCount = allItems.length > 0 ? Number(allItems[0]?.sample_count || 0) : 0;

  if (dom.lbSubtitle) {
    const countsPart = allItems.length > 0
      ? ` · ${items.length}/${allItems.length} mix${allItems.length === 1 ? "" : "es"} · ${sampleCount} grade${sampleCount === 1 ? "" : "s"}`
      : "";
    dom.lbSubtitle.textContent = `${baseSubtitle}${countsPart}`;
  }

  if (items.length === 0) {
    const tr = document.createElement("tr");
    const msg =
      allItems.length > 0 && dom.lbGradedOnly?.checked
        ? "No graded mixes yet. Uncheck 'Only graded mixes' to see all arrangements."
        : "No arrangements found across projects yet.";
    tr.innerHTML = `<td class="lb-state-cell" colspan="10">${escapeHtml(msg)}</td>`;
    tbody.appendChild(tr);
    return;
  }

  const activeSlugNorm = norm(state.currentSlug);
  const activeMeta = getSlotMeta(state.activeSlot);
  const activeArrNorm = stripJsonExtNorm(activeMeta?.arrangement_id || "");

  items.forEach((item, idx) => {
    const rank = idx + 1;
    const slug = String(item?.project_slug || "");
    const arrId = String(item?.arrangement_id || "");
    const sub = item?.sub_scores || {};
    const hasHuman = isFiniteScore(item?.human_grade);
    const notes = typeof item?.human_notes === "string" ? item.human_notes.trim() : "";

    const isCurrentMix =
      activeSlugNorm &&
      norm(slug) === activeSlugNorm &&
      activeArrNorm &&
      stripJsonExtNorm(arrId) === activeArrNorm;

    const tr = document.createElement("tr");
    tr.className = `lb-row${isCurrentMix ? " active-mix" : ""}`;
    tr.title = notes
      ? `Open ${slug} / ${arrId}\nNote: ${notes}`
      : `Click to open ${slug} / ${arrId}`;

    const rankClass = rank <= 3 ? `lb-rank top-${rank}` : "lb-rank";
    const calText = formatLbNumber(item?.calibrated_score, 2);
    const mathText = formatLbNumber(item?.math_score, 2);
    const humText = hasHuman ? formatLbNumber(item.human_grade, 1) : "—";
    const noteDot = notes ? `<span class="lb-note-dot" title="${escapeHtml(notes)}"></span>` : "";

    tr.innerHTML = `
      <td class="col-rank"><span class="${rankClass}">${rank}</span></td>
      <td class="col-project" title="${escapeHtml(slug)}">${escapeHtml(slug)}</td>
      <td class="col-mix" title="${escapeHtml(arrId)}">${escapeHtml(arrId)}${noteDot}</td>
      <td class="col-num"><span class="lb-score-pill ${isFiniteScore(item?.calibrated_score) ? "calibrated" : "empty"}">${escapeHtml(calText)}</span></td>
      <td class="col-num"><span class="lb-score-pill ${isFiniteScore(item?.math_score) ? "math" : "empty"}">${escapeHtml(mathText)}</span></td>
      <td class="col-num"><span class="lb-score-pill ${hasHuman ? "human" : "empty"}">${escapeHtml(humText)}</span></td>
      <td class="col-sub">${escapeHtml(formatLbNumber(sub.continuity, 2))}</td>
      <td class="col-sub">${escapeHtml(formatLbNumber(sub.overlap_richness, 2))}</td>
      <td class="col-sub">${escapeHtml(formatLbNumber(sub.harmony_lock, 2))}</td>
      <td class="col-sub">${escapeHtml(formatLbNumber(sub.tempo_fit, 2))}</td>
    `;

    tr.addEventListener("click", async () => {
      await openLeaderboardEntry(item);
    });

    tbody.appendChild(tr);
  });
}

async function openLeaderboardEntry(item) {
  if (!item?.project_slug) return;
  dom.leaderboardModalBackdrop?.classList.add("hidden");

  await initProjects(item.project_slug);

  const targetArrRaw = norm(item.arrangement_id);
  const targetArrStem = stripJsonExtNorm(item.arrangement_id);
  const slots = state.projectData?.blind_ab || [];
  const matchedSlot = slots.find((s) => {
    const sRaw = norm(s?.arrangement_id);
    return sRaw === targetArrRaw || stripJsonExtNorm(sRaw) === targetArrStem;
  });

  if (matchedSlot?.blind_id) {
    await selectSlot(matchedSlot.blind_id);
  } else {
    showToast(`Opened ${item.project_slug} (slot for ${item.arrangement_id || "mix"} not in active A/B).`, "info");
  }
}

async function loadLeaderboard() {
  const token = ++leaderboardLoadSeq;
  state.leaderboardLoading = true;
  state.leaderboardError = null;
  if (dom.btnRefreshLeaderboard) dom.btnRefreshLeaderboard.disabled = true;
  renderLeaderboard();

  try {
    const res = await fetch("/api/benchmarks/leaderboard");
    if (token !== leaderboardLoadSeq) return;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    state.leaderboardItems = Array.isArray(data.items) ? data.items : [];
    state.leaderboardError = null;
  } catch (err) {
    if (token !== leaderboardLoadSeq) return;
    state.leaderboardItems = [];
    state.leaderboardError = err?.message || "Unknown error";
  } finally {
    if (token === leaderboardLoadSeq) {
      state.leaderboardLoading = false;
      if (dom.btnRefreshLeaderboard) dom.btnRefreshLeaderboard.disabled = false;
      renderLeaderboard();
    }
  }
}

function bindLeaderboardModal() {
  const openModal = () => {
    dom.leaderboardModalBackdrop?.classList.remove("hidden");
    loadLeaderboard();
  };
  const closeModal = () => {
    dom.leaderboardModalBackdrop?.classList.add("hidden");
  };

  dom.btnOpenLeaderboard?.addEventListener("click", openModal);
  dom.btnCloseLeaderboard?.addEventListener("click", closeModal);
  dom.btnRefreshLeaderboard?.addEventListener("click", () => loadLeaderboard());
  dom.lbSortSelect?.addEventListener("change", () => renderLeaderboard());
  dom.lbGradedOnly?.addEventListener("change", () => renderLeaderboard());
  dom.leaderboardModalBackdrop?.addEventListener("click", (ev) => {
    if (ev.target === dom.leaderboardModalBackdrop) closeModal();
  });
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && dom.leaderboardModalBackdrop && !dom.leaderboardModalBackdrop.classList.contains("hidden")) {
      closeModal();
    }
  });
}

// ===========================================================================
// Standalone New Mashup, Example Stem Hydrator & Gemini Chat GitHub Bridge
// ===========================================================================

function bindNewMashupModal() {
  const backdrop = document.getElementById("newMashupBackdrop");
  const btnOpen = document.getElementById("btnNewMashup");
  const btnClose = document.getElementById("btnCloseNewMashup");
  const btnAdd = document.getElementById("btnAddNewTrack");
  const btnSubmit = document.getElementById("btnNewMashupSubmit");
  const listEl = document.getElementById("newTracksList");
  const statusEl = document.getElementById("newMashupStatus");
  const progressWrap = document.getElementById("newMashupProgressWrap");
  const progressFill = document.getElementById("newMashupProgressFill");
  const pctEl = document.getElementById("newMashupPct");
  const stageEl = document.getElementById("newMashupStageLabel");
  const logEl = document.getElementById("newMashupLog");
  const nameInput = document.getElementById("newProjNameInput");
  const huntCheck = document.getElementById("newHuntStemsCheck");
  const arrangerSel = document.getElementById("newArrangerSelect");

  let pollTimer = null;
  let clockTimer = null;
  let jobStartMs = 0;
  let lastPct = 0;
  const stopPoll = () => {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (clockTimer) {
      clearInterval(clockTimer);
      clockTimer = null;
    }
    progressFill?.classList.remove("is-running");
  };

  const addTrackRow = (placeholder) => {
    if (!listEl || listEl.children.length >= 4) return;
    const idx = listEl.children.length + 1;
    const row = document.createElement("div");
    row.className = "new-track-row";
    row.innerHTML = `
      <input type="text" class="new-track-input" placeholder="${placeholder || `Song ${idx}: YouTube URL or Artist - Title`}" />
      ${idx > 2 ? `<button type="button" class="icon-btn new-track-remove" title="Remove track">✕</button>` : ""}
    `;
    row.querySelector(".new-track-remove")?.addEventListener("click", () => row.remove());
    listEl.appendChild(row);
  };

  if (listEl && listEl.children.length === 0) {
    addTrackRow("Song 1: YouTube URL or e.g. Kanye West - Runaway");
    addTrackRow("Song 2: YouTube URL or e.g. The Cranberries - Zombie");
  }

  const setStatus = (msg, kind = "running") => {
    if (!statusEl) return;
    statusEl.classList.remove("hidden", "error", "done", "running");
    statusEl.classList.add(kind);
    statusEl.textContent = msg;
  };

  const openModal = () => backdrop?.classList.remove("hidden");
  const closeModal = () => {
    stopPoll();
    backdrop?.classList.add("hidden");
  };

  btnOpen?.addEventListener("click", openModal);
  btnClose?.addEventListener("click", closeModal);
  backdrop?.addEventListener("click", (ev) => {
    if (ev.target === backdrop) closeModal();
  });
  btnAdd?.addEventListener("click", () => addTrackRow());

  const pollJob = (jobId, { onStatus, onDone, onError }) => {
    stopPoll();
    jobStartMs = Date.now();
    lastPct = 2;
    clockTimer = setInterval(() => {
      const sec = Math.floor((Date.now() - jobStartMs) / 1000);
      if (pctEl) pctEl.textContent = `${lastPct}% · ${sec}s`;
    }, 1000);
    const tick = async () => {
      try {
        const res = await fetch(`/api/projects/create/jobs/${encodeURIComponent(jobId)}`);
        const data = await res.json();
        if (!res.ok || !data.job) return;
        const job = data.job;
        if (typeof job.progress_pct === "number") lastPct = job.progress_pct;
        onStatus?.(job);
        if (norm(job.status) === "done") {
          stopPoll();
          onDone?.(job);
        } else if (norm(job.status) === "error") {
          stopPoll();
          onError?.(job);
        }
      } catch {}
    };
    tick();
    pollTimer = setInterval(tick, 1500);
  };

  btnSubmit?.addEventListener("click", async () => {
    const inputs = [...(listEl?.querySelectorAll(".new-track-input") || [])]
      .map((el) => el.value.trim())
      .filter(Boolean);
    if (inputs.length < 2) {
      showToast("Enter at least 2 YouTube URLs or song names.", "warn");
      return;
    }

    btnSubmit.disabled = true;
    btnSubmit.textContent = "Pulling Stems...";
    progressWrap?.classList.remove("hidden");
    logEl?.classList.remove("hidden");
    if (logEl) logEl.textContent = "Starting job...";
    if (progressFill) {
      progressFill.style.width = "2%";
      progressFill.classList.add("is-running");
    }
    if (stageEl) stageEl.textContent = "Initializing...";
    if (pctEl) pctEl.textContent = "2% · 0s";
    setStatus(`Starting project build for ${inputs.length} songs...`, "running");
    try {
      const res = await fetch("/api/projects/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_name: nameInput?.value.trim() || null,
          tracks: inputs.map((q) => ({ query_or_url: q })),
          hunt_external_stems: Boolean(huntCheck?.checked),
          arranger: arrangerSel?.value || "export_brief",
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.job_id) throw new Error(data.detail || `HTTP ${res.status}`);

      pollJob(data.job_id, {
        onStatus: (job) => {
          const pct = Number(job.progress_pct ?? lastPct ?? 0);
          const sec = Math.floor(Number(job.elapsed_sec ?? 0));
          if (progressFill) progressFill.style.width = `${pct}%`;
          if (stageEl) stageEl.textContent = (job.stage || "working").toUpperCase();
          if (pctEl) pctEl.textContent = `${pct}% · ${sec}s`;
          if (logEl && Array.isArray(job.logs)) {
            logEl.textContent = job.logs.join("\n");
            logEl.scrollTop = logEl.scrollHeight;
          }
          setStatus(job.message || "", "running");
        },
        onDone: async (job) => {
          btnSubmit.disabled = false;
          btnSubmit.textContent = "🚀 Pull Stems & Build Project";
          if (progressFill) progressFill.style.width = "100%";
          if (pctEl) pctEl.textContent = `100% · ${Math.floor(Number(job.elapsed_sec ?? 0))}s`;
          if (logEl && Array.isArray(job.logs)) {
            logEl.textContent = job.logs.join("\n");
            logEl.scrollTop = logEl.scrollHeight;
          }
          setStatus(job.message || "Ready!", "done");
          showToast(`Project '${job.slug}' ready!`);
          closeModal();
          await initProjects(job.slug);
          if (arrangerSel?.value === "export_brief") {
            document.getElementById("btnGeminiBridge")?.click();
          }
        },
        onError: (job) => {
          btnSubmit.disabled = false;
          btnSubmit.textContent = "🚀 Pull Stems & Build Project";
          if (logEl && Array.isArray(job.logs)) {
            logEl.textContent = job.logs.join("\n");
            logEl.scrollTop = logEl.scrollHeight;
          }
          setStatus(job.error || job.message || "Build failed.", "error");
        },
      });
    } catch (err) {
      stopPoll();
      btnSubmit.disabled = false;
      btnSubmit.textContent = "🚀 Pull Stems & Build Project";
      setStatus(`Error: ${err.message}`, "error");
    }
  });

  // Example project 1-click local stem hydrator
  const btnHydrate = document.getElementById("btnHydrateStems");
  const hydrateStatus = document.getElementById("hydrateStemsStatus");
  btnHydrate?.addEventListener("click", async () => {
    const slug = state.currentSlug;
    if (!slug || norm(slug) === norm(DEMO_SLUG)) return;
    btnHydrate.disabled = true;
    btnHydrate.textContent = "Pulling Stems...";
    if (hydrateStatus) hydrateStatus.textContent = "[2%] Starting local download & Demucs separation...";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(slug)}/hydrate-stems`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hunt_external_stems: true }),
      });
      const data = await res.json();
      if (!res.ok || !data.job_id) throw new Error(data.detail || `HTTP ${res.status}`);

      pollJob(data.job_id, {
        onStatus: (job) => {
          const pct = Number(job.progress_pct ?? 0);
          const sec = Math.floor(Number(job.elapsed_sec ?? 0));
          if (hydrateStatus) hydrateStatus.textContent = `[${pct}% · ${sec}s · ${job.stage || "working"}] ${job.message || ""}`;
        },
        onDone: async () => {
          btnHydrate.disabled = false;
          btnHydrate.textContent = "⬇ Pull Stems Locally";
          showToast(`Stems ready for '${slug}'!`);
          await loadProject(slug);
        },
        onError: (job) => {
          btnHydrate.disabled = false;
          btnHydrate.textContent = "⬇ Pull Stems Locally";
          if (hydrateStatus) hydrateStatus.textContent = `Failed: ${job.error || job.message}`;
        },
      });
    } catch (err) {
      btnHydrate.disabled = false;
      btnHydrate.textContent = "⬇ Pull Stems Locally";
      if (hydrateStatus) hydrateStatus.textContent = `Error: ${err.message}`;
    }
  });
}

function bindGeminiBridgeModal() {
  const backdrop = document.getElementById("geminiBridgeBackdrop");
  const btnOpen = document.getElementById("btnGeminiBridge");
  const btnClose = document.getElementById("btnCloseGeminiBridge");
  const btnCopy = document.getElementById("btnCopyGeminiBrief");
  const btnImport = document.getElementById("btnImportGeminiJson");
  const previewEl = document.getElementById("geminiBriefPreview");
  const statsEl = document.getElementById("geminiBriefStats");
  const jsonInput = document.getElementById("geminiJsonInput");
  const provSel = document.getElementById("geminiImportProvider");
  const statusEl = document.getElementById("geminiBridgeStatus");

  const setStatus = (msg, kind = "running") => {
    if (!statusEl) return;
    statusEl.classList.remove("hidden", "error", "done", "running");
    statusEl.classList.add(kind);
    statusEl.textContent = msg;
  };

  btnOpen?.addEventListener("click", () => backdrop?.classList.remove("hidden"));
  btnClose?.addEventListener("click", () => backdrop?.classList.add("hidden"));
  backdrop?.addEventListener("click", (ev) => {
    if (ev.target === backdrop) backdrop.classList.add("hidden");
  });

  btnCopy?.addEventListener("click", async () => {
    const slug = state.currentSlug;
    if (!slug || norm(slug) === norm(DEMO_SLUG)) {
      showToast("Load a real project first (or create one with ＋ New).", "warn");
      return;
    }
    btnCopy.disabled = true;
    btnCopy.textContent = "Generating Brief...";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(slug)}/export-brief`, { method: "POST" });
      const data = await res.json();
      if (!res.ok || !data.brief_text) throw new Error(data.detail || `HTTP ${res.status}`);
      if (previewEl) previewEl.value = data.brief_text;
      if (statsEl) statsEl.textContent = `${(data.bytes / 1024).toFixed(1)} KB · ~${data.est_tokens} tokens`;
      try {
        await navigator.clipboard.writeText(data.brief_text);
        showToast("Copied Song Brief to clipboard! Paste it into Gemini Chat.");
      } catch {
        showToast("Brief generated — select & copy from the box below.", "info");
      }
    } catch (err) {
      showToast(`Failed to generate brief: ${err.message}`, "error");
    } finally {
      btnCopy.disabled = false;
      btnCopy.textContent = "📋 Generate & Copy Song Brief";
    }
  });

  btnImport?.addEventListener("click", async () => {
    const slug = state.currentSlug;
    if (!slug || norm(slug) === norm(DEMO_SLUG)) {
      showToast("Load a real project first.", "warn");
      return;
    }
    const rawText = (jsonInput?.value || "").trim();
    if (!rawText) {
      showToast("Paste Gemini's JSON response first.", "warn");
      return;
    }
    btnImport.disabled = true;
    btnImport.textContent = "Validating...";
    setStatus("Validating against arrangement.schema.json...", "running");
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(slug)}/import-arrangement`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: provSel?.value || "gemini",
          raw_text: rawText,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setStatus(`Saved ${data.name} (${data.clip_count} clips)!`, "done");
      showToast(`Imported ${data.name} (${data.clip_count} clips) onto timeline!`);
      backdrop?.classList.add("hidden");
      if (jsonInput) jsonInput.value = "";
      await loadProject(slug);
    } catch (err) {
      setStatus(err.message, "error");
    } finally {
      btnImport.disabled = false;
      btnImport.textContent = "✅ Validate & Load on Timeline";
    }
  });
}

function bindSettingsModal() {
  const backdrop = document.getElementById("settingsModalBackdrop");
  const btnOpen = document.getElementById("btnOpenSettings");
  const btnClose = document.getElementById("btnCloseSettings");
  const btnSave = document.getElementById("btnSaveSettings");
  const oaiKey = document.getElementById("setOpenAiKey");
  const oaiStatus = document.getElementById("setOpenAiStatus");
  const oaiModel = document.getElementById("setOpenAiModel");
  const oaiEffort = document.getElementById("setOpenAiEffort");
  const btnTestOai = document.getElementById("btnTestOpenAi");
  const btnClearOai = document.getElementById("btnClearOpenAi");
  const gemKey = document.getElementById("setGeminiKey");
  const gemStatus = document.getElementById("setGeminiStatus");
  const gemModel = document.getElementById("setGeminiModel");
  const btnTestGem = document.getElementById("btnTestGemini");
  const btnClearGem = document.getElementById("btnClearGemini");
  const statusEl = document.getElementById("settingsStatus");

  const setStatus = (msg, kind = "running") => {
    if (!statusEl) return;
    statusEl.classList.remove("hidden", "error", "done", "running");
    statusEl.classList.add(kind);
    statusEl.textContent = msg;
  };

  const applyPublicSettings = (s) => {
    if (oaiStatus) {
      oaiStatus.textContent = s?.has_openai_key ? `Saved (${s.openai_key_hint})` : "Not set";
      oaiStatus.classList.toggle("is-set", Boolean(s?.has_openai_key));
    }
    if (gemStatus) {
      gemStatus.textContent = s?.has_gemini_key ? `Saved (${s.gemini_key_hint})` : "Not set";
      gemStatus.classList.toggle("is-set", Boolean(s?.has_gemini_key));
    }
    if (oaiModel && s?.openai_model) oaiModel.value = s.openai_model;
    if (oaiEffort && s?.openai_reasoning_effort) oaiEffort.value = s.openai_reasoning_effort;
    if (gemModel && s?.gemini_model) gemModel.value = s.gemini_model;
  };

  const loadSettings = async () => {
    try {
      const res = await fetch("/api/settings");
      const data = await res.json();
      if (res.ok && data.settings) applyPublicSettings(data.settings);
    } catch {}
  };

  btnOpen?.addEventListener("click", () => {
    if (oaiKey) oaiKey.value = "";
    if (gemKey) gemKey.value = "";
    statusEl?.classList.add("hidden");
    backdrop?.classList.remove("hidden");
    loadSettings();
  });
  btnClose?.addEventListener("click", () => backdrop?.classList.add("hidden"));
  backdrop?.addEventListener("click", (ev) => {
    if (ev.target === backdrop) backdrop.classList.add("hidden");
  });

  btnSave?.addEventListener("click", async () => {
    const payload = {
      openai_model: oaiModel?.value.trim() || "gpt-5.4",
      openai_reasoning_effort: oaiEffort?.value || "medium",
      gemini_model: gemModel?.value.trim() || "gemini-2.5-pro",
    };
    if (oaiKey && oaiKey.value.trim()) payload.openai_api_key = oaiKey.value.trim();
    if (gemKey && gemKey.value.trim()) payload.gemini_api_key = gemKey.value.trim();

    btnSave.disabled = true;
    try {
      const res = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (oaiKey) oaiKey.value = "";
      if (gemKey) gemKey.value = "";
      applyPublicSettings(data.settings);
      setStatus("Settings saved locally!", "done");
      showToast("API key & model settings saved.");
    } catch (err) {
      setStatus(err.message, "error");
    } finally {
      btnSave.disabled = false;
    }
  });

  const clearKey = async (field) => {
    try {
      const res = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: "" }),
      });
      const data = await res.json();
      if (res.ok && data.settings) applyPublicSettings(data.settings);
      setStatus("Cleared saved key.", "done");
    } catch (err) {
      setStatus(err.message, "error");
    }
  };
  btnClearOai?.addEventListener("click", () => clearKey("openai_api_key"));
  btnClearGem?.addEventListener("click", () => clearKey("gemini_api_key"));

  const testKey = async (provider, rawInput) => {
    setStatus(`Testing ${provider} API key...`, "running");
    try {
      const res = await fetch("/api/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, api_key: rawInput?.value.trim() || null }),
      });
      const data = await res.json();
      setStatus(data.message || (data.ok ? "Valid!" : "Invalid key"), data.ok ? "done" : "error");
    } catch (err) {
      setStatus(err.message, "error");
    }
  };
  btnTestOai?.addEventListener("click", () => testKey("openai", oaiKey));
  btnTestGem?.addEventListener("click", () => testKey("gemini", gemKey));
}

// ===========================================================================
// Bootstrap
// ===========================================================================

async function boot() {
  bindGlobalControls();
  bindTimelineInteractions();
  bindInspectorControls();
  bindTrainingControls();
  bindRaveImportModal();
  bindNewMashupModal();
  bindGeminiBridgeModal();
  bindSettingsModal();
  bindLeaderboardModal();
  bindRateModal();
  startAnimationLoop();
  await initProjects();
}

window.addEventListener("beforeunload", (ev) => {
  logStudioEvent("page_unload", { dirty: Boolean(state.dirty) }, { beacon: true });
  if (state.dirty && state.arrangement) {
    const meta = getSlotMeta(state.activeSlot);
    writeLocalDraft(state.currentSlug, meta?.arrangement_id || state.activeSlot, state.arrangement);
    ev.preventDefault();
    ev.returnValue = "";
  }
});

boot();
