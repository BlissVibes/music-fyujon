"""Music Fyujon — Musical Analysis & Cross-Track Mashability Matrix.

Analyzes all tracks in `projects/<slug>/` and outputs `projects/<slug>/analysis.json`:
- BPM, beat timestamps, and downbeat timestamps (`beat_this` if installed, else librosa)
- Musical key & Camelot wheel code (Krumhansl-Schmuckler on harmonic/other+bass stems)
- Structural sections (`allin1` if installed, else self-similarity/agglomerative segmentation)
- Per-bar metrics: RMS energy (0..1), vocal activity density (0..1 on vocals.wav), bass energy (0..1)
- Cross-track Mashability Matrix: Camelot distance, pitch-shift semitones (within +/-3),
  BPM ratio (with half-time/double-time check), and blend strategy recommendation.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import librosa
import numpy as np
import soundfile as sf

from src import (
    ci_equals,
    ensure_project_dirs,
    find_file_ci,
    resolve_project_slug,
    save_json,
    slugify,
)
from src.ingest import load_project_manifest

ANALYSIS_SR = 22050

# Pitch classes (0 = C ... 11 = B)
PITCH_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# Krumhansl-Schmuckler key profiles (major and minor)
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)

# Camelot wheel mapping: (pitch_class_0_11, mode) -> (number_1_12, letter_A_or_B)
CAMELOT_MAJOR: dict[int, int] = {
    0: 8,   # C major -> 8B
    1: 3,   # C# / Db major -> 3B
    2: 10,  # D major -> 10B
    3: 5,   # Eb major -> 5B
    4: 12,  # E major -> 12B
    5: 7,   # F major -> 7B
    6: 2,   # F# / Gb major -> 2B
    7: 9,   # G major -> 9B
    8: 4,   # Ab major -> 4B
    9: 11,  # A major -> 11B
    10: 6,  # Bb major -> 6B
    11: 1,  # B major -> 1B
}

CAMELOT_MINOR: dict[int, int] = {
    0: 5,   # C minor -> 5A
    1: 12,  # C# minor -> 12A
    2: 7,   # D minor -> 7A
    3: 2,   # Eb / D# minor -> 2A
    4: 9,   # E minor -> 9A
    5: 4,   # F minor -> 4A
    6: 11,  # F# minor -> 11A
    7: 6,   # G minor -> 6A
    8: 1,   # Ab / G# minor -> 1A
    9: 8,   # A minor -> 8A
    10: 3,  # Bb minor -> 3A
    11: 10, # B minor -> 10A
}


def key_to_camelot(pitch_class: int, mode: str) -> str:
    """Convert pitch class (0..11) + mode ('major'|'minor') to Camelot code (e.g. '11A')."""
    pc = int(pitch_class) % 12
    m = mode.strip().lower()
    if m == "minor":
        return f"{CAMELOT_MINOR[pc]}A"
    return f"{CAMELOT_MAJOR[pc]}B"


def parse_camelot(code: str) -> tuple[int, str]:
    """Parse Camelot string like '11A' -> (11, 'A')."""
    s = (code or "").strip().upper()
    letter = s[-1] if s and s[-1] in ("A", "B") else "A"
    num = int("".join(ch for ch in s if ch.isdigit()) or "8")
    return ((num - 1) % 12) + 1, letter


def camelot_distance(code_a: str, code_b: str) -> int:
    """Compute harmonic distance on the Camelot wheel (0=exact, 1=compatible neighbor/relative)."""
    num_a, let_a = parse_camelot(code_a)
    num_b, let_b = parse_camelot(code_b)
    ring_dist = min((num_a - num_b) % 12, (num_b - num_a) % 12)
    letter_dist = 0 if let_a == let_b else 1
    return int(ring_dist + letter_dist)


def _load_mono(path: Path, sr: int = ANALYSIS_SR) -> tuple[np.ndarray, int]:
    """Load audio as float32 mono at `sr`."""
    data, orig_sr = sf.read(str(path), always_2d=True, dtype="float32")
    y = np.mean(data, axis=1, dtype=np.float32)
    if orig_sr != sr and y.size > 0:
        y = librosa.resample(y, orig_sr=orig_sr, target_sr=sr)
    return y, sr


def _detect_beats_and_downbeats(
    full_path: Path,
    y_full: np.ndarray,
    y_drums: Optional[np.ndarray],
    sr: int,
) -> tuple[float, list[float], list[float], str]:
    """Detect BPM, beat timestamps, and downbeat timestamps.

    Tries `beat_this` if installed, else uses `librosa.beat.beat_track` on drums
    (if present and non-silent) or full mix + onset/harmonic-change downbeat phase estimation.
    """
    duration = len(y_full) / float(sr) if sr > 0 else 0.0

    # 1) Optional beat_this backend
    try:
        from beat_this.inference import File2Beats  # type: ignore

        f2b = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
        beats_arr, downbeats_arr = f2b(str(full_path))
        beats = [round(float(t), 4) for t in np.asarray(beats_arr).ravel() if 0.0 <= t <= duration]
        downbeats = [round(float(t), 4) for t in np.asarray(downbeats_arr).ravel() if 0.0 <= t <= duration]
        if len(beats) >= 2:
            ibis = np.diff(beats)
            med_ibi = float(np.median(ibis[ibis > 0.1]))
            bpm = round(60.0 / med_ibi, 2) if med_ibi > 0 else 120.0
            if not downbeats:
                downbeats = beats[::4]
            return bpm, beats, downbeats, "beat_this"
    except Exception:
        pass

    # 2) Built-in librosa beat tracker + onset/chroma downbeat phase estimator
    use_drums = y_drums is not None and y_drums.size > 0 and float(np.sqrt(np.mean(y_drums**2))) > 1e-3
    y_rhythm = y_drums if use_drums else y_full

    if y_rhythm.size < sr // 2:
        return 120.0, [0.0], [0.0], "librosa_fallback"

    hop = 512
    onset_env = librosa.onset.onset_strength(y=y_rhythm, sr=sr, hop_length=hop)
    tempo_val, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop,
        units="frames",
    )
    if isinstance(tempo_val, np.ndarray):
        bpm = float(tempo_val.ravel()[0]) if tempo_val.size else 120.0
    else:
        bpm = float(tempo_val)

    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)
    beats = [round(float(t), 4) for t in beat_times if 0.0 <= t <= duration]

    # Synthesize clean grid if very short/synthetic audio yielded <2 beats
    if len(beats) < 2:
        bpm = bpm if 50.0 <= bpm <= 220.0 else 120.0
        step = 60.0 / bpm
        beats = [round(t, 4) for t in np.arange(0.0, max(step, duration), step)]
        beat_frames = librosa.time_to_frames(np.array(beats), sr=sr, hop_length=hop)

    # Refine BPM from median inter-beat interval if beat_track returned a reasonable sequence
    if len(beats) >= 4:
        ibis = np.diff(beats)
        valid_ibis = ibis[(ibis > 0.2) & (ibis < 1.5)]
        if valid_ibis.size >= 3:
            bpm = float(60.0 / np.median(valid_ibis))

    # Estimate downbeat phase (0, 1, 2, 3 in 4/4) using onset + chroma change accents
    if len(beat_frames) >= 4:
        clipped_frames = np.clip(beat_frames, 0, max(0, len(onset_env) - 1))
        beat_onsets = onset_env[clipped_frames]
        try:
            chroma = librosa.feature.chroma_stft(y=y_full, sr=sr, hop_length=hop)
            beat_chroma = librosa.util.sync(chroma, clipped_frames, aggregate=np.median)
            chroma_diff = np.zeros(len(clipped_frames), dtype=np.float64)
            if beat_chroma.shape[1] >= 2:
                diffs = np.linalg.norm(np.diff(beat_chroma, axis=1), axis=0)
                n_d = min(len(diffs), len(chroma_diff) - 1)
                chroma_diff[1 : 1 + n_d] = diffs[:n_d]
        except Exception:
            chroma_diff = np.zeros(len(clipped_frames), dtype=np.float64)

        norm_o = beat_onsets / (float(np.max(beat_onsets)) + 1e-9)
        norm_c = chroma_diff / (float(np.max(chroma_diff)) + 1e-9)
        accent = 0.6 * norm_o + 0.4 * norm_c

        phase_scores = [float(np.mean(accent[p::4])) for p in range(4)]
        best_phase = int(np.argmax(phase_scores))
        downbeats = beats[best_phase::4]
        if not downbeats:
            downbeats = [beats[0]]
    else:
        downbeats = [beats[0]] if beats else [0.0]

    return round(float(bpm), 2), beats, downbeats, "librosa"


def _detect_key_and_camelot(
    y_full: np.ndarray,
    y_other: Optional[np.ndarray],
    y_bass: Optional[np.ndarray],
    sr: int,
) -> dict[str, Any]:
    """Detect musical key & Camelot code using Krumhansl-Schmuckler on harmonic stems."""
    harmonic_src = "full_harmonic"
    if y_other is not None and y_bass is not None:
        min_len = min(len(y_other), len(y_bass))
        y_harm = y_other[:min_len] + 0.7 * y_bass[:min_len]
        harmonic_src = "other+bass"
    elif y_other is not None:
        y_harm = y_other
        harmonic_src = "other"
    elif y_bass is not None:
        y_harm = y_bass
        harmonic_src = "bass"
    else:
        try:
            y_harm = librosa.effects.harmonic(y_full)
        except Exception:
            y_harm = y_full

    if y_harm.size < 2048 or float(np.max(np.abs(y_harm))) < 1e-5:
        return {
            "key": "C major",
            "pitch_class": 0,
            "mode": "major",
            "camelot": "8B",
            "confidence": 0.0,
            "source": harmonic_src,
        }

    try:
        chroma = librosa.feature.chroma_cqt(y=y_harm, sr=sr)
    except Exception:
        chroma = librosa.feature.chroma_stft(y=y_harm, sr=sr)

    profile = np.mean(chroma, axis=1).astype(np.float64)
    if float(np.std(profile)) < 1e-9:
        return {
            "key": "C major",
            "pitch_class": 0,
            "mode": "major",
            "camelot": "8B",
            "confidence": 0.0,
            "source": harmonic_src,
        }

    candidates: list[tuple[float, int, str]] = []
    for pc in range(12):
        maj_rot = np.roll(KK_MAJOR, pc)
        min_rot = np.roll(KK_MINOR, pc)
        maj_corr = float(np.corrcoef(profile, maj_rot)[0, 1])
        min_corr = float(np.corrcoef(profile, min_rot)[0, 1])
        candidates.append((maj_corr, pc, "major"))
        candidates.append((min_corr, pc, "minor"))

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_corr, best_pc, best_mode = candidates[0]
    runner_corr, runner_pc, runner_mode = candidates[1]

    # Confidence reflects correlation strength + margin over runner-up
    margin = max(0.0, best_corr - runner_corr)
    conf = max(0.0, min(1.0, 0.5 * max(0.0, best_corr) + 2.5 * margin))

    return {
        "key": f"{PITCH_NAMES[best_pc]} {best_mode}",
        "pitch_class": int(best_pc),
        "mode": best_mode,
        "camelot": key_to_camelot(best_pc, best_mode),
        "confidence": round(float(conf), 3),
        "runner_up_key": f"{PITCH_NAMES[runner_pc]} {runner_mode}",
        "runner_up_camelot": key_to_camelot(runner_pc, runner_mode),
        "source": harmonic_src,
    }


def _compute_bar_metrics(
    downbeats: list[float],
    duration: float,
    bpm: float,
    y_full: np.ndarray,
    y_vocals: Optional[np.ndarray],
    y_bass: Optional[np.ndarray],
    y_drums: Optional[np.ndarray],
    sr: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute per-bar RMS energy, vocal activity (0..1), bass energy (0..1), and vocal windows."""
    bar_len_est = (60.0 / max(bpm, 40.0)) * 4.0

    # Ensure bar boundaries span the full track cleanly
    boundaries = list(downbeats) if downbeats else [0.0]
    if boundaries[0] > bar_len_est * 0.5:
        boundaries.insert(0, 0.0)
    while boundaries[-1] + bar_len_est * 0.5 < duration:
        boundaries.append(round(boundaries[-1] + bar_len_est, 4))
    if boundaries[-1] < duration:
        boundaries.append(round(duration, 4))

    def _rms_in_span(y: np.ndarray, t0: float, t1: float) -> float:
        i0 = max(0, int(round(t0 * sr)))
        i1 = min(len(y), int(round(t1 * sr)))
        if i1 <= i0:
            return 0.0
        seg = y[i0:i1]
        return float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))

    # Fallback vocal proxy (bandpass 300-3400Hz) if vocals.wav isn't separated yet
    if y_vocals is None:
        from scipy import signal as sp_sig

        sos_vox = sp_sig.butter(4, [300.0, 3400.0], btype="bandpass", fs=sr, output="sos")
        y_vox_eff = sp_sig.sosfilt(sos_vox, y_full).astype(np.float32)
    else:
        y_vox_eff = y_vocals

    # Fallback bass proxy (<150Hz) if bass.wav isn't separated yet
    if y_bass is None:
        from scipy import signal as sp_sig

        sos_bass = sp_sig.butter(4, 150.0, btype="lowpass", fs=sr, output="sos")
        y_bass_eff = sp_sig.sosfilt(sos_bass, y_full).astype(np.float32)
    else:
        y_bass_eff = y_bass

    raw_rms: list[float] = []
    raw_vox: list[float] = []
    raw_bass: list[float] = []
    raw_drums: list[float] = []
    spans: list[tuple[float, float]] = []

    for idx in range(len(boundaries) - 1):
        t0, t1 = float(boundaries[idx]), float(boundaries[idx + 1])
        if t1 - t0 < 0.05:
            continue
        spans.append((t0, t1))
        raw_rms.append(_rms_in_span(y_full, t0, t1))
        raw_vox.append(_rms_in_span(y_vox_eff, t0, t1))
        raw_bass.append(_rms_in_span(y_bass_eff, t0, t1))
        raw_drums.append(_rms_in_span(y_drums, t0, t1) if y_drums is not None else 0.0)

    def _norm(vals: list[float], floor_rms: float = 0.004) -> list[float]:
        if not vals:
            return []
        mx = max(vals)
        if mx < floor_rms:
            return [0.0 for _ in vals]
        p95 = float(np.percentile(vals, 95))
        scale = max(p95, mx * 0.85, 1e-6)
        return [round(min(1.0, max(0.0, v / scale)), 3) for v in vals]

    n_rms = _norm(raw_rms, floor_rms=0.002)
    n_vox = _norm(raw_vox, floor_rms=0.003)
    n_bass = _norm(raw_bass, floor_rms=0.002)
    n_drums = _norm(raw_drums, floor_rms=0.002)

    bars: list[dict[str, Any]] = []
    for idx, (t0, t1) in enumerate(spans):
        bars.append(
            {
                "bar": idx,
                "start_sec": round(t0, 3),
                "end_sec": round(t1, 3),
                "rms_energy": n_rms[idx],
                "vocal_activity": n_vox[idx],
                "bass_energy": n_bass[idx],
                "drums_energy": n_drums[idx],
            }
        )

    # Merge contiguous active vocal bars into `vocal_windows`
    vocal_windows: list[dict[str, Any]] = []
    active_thresh = 0.25
    cur: Optional[dict[str, Any]] = None
    for b in bars:
        if b["vocal_activity"] >= active_thresh:
            if cur is None:
                cur = {
                    "start_bar": b["bar"],
                    "end_bar": b["bar"] + 1,
                    "start_sec": b["start_sec"],
                    "end_sec": b["end_sec"],
                    "peak_vocal_activity": b["vocal_activity"],
                }
            else:
                cur["end_bar"] = b["bar"] + 1
                cur["end_sec"] = b["end_sec"]
                cur["peak_vocal_activity"] = max(cur["peak_vocal_activity"], b["vocal_activity"])
        else:
            if cur is not None:
                vocal_windows.append(cur)
                cur = None
    if cur is not None:
        vocal_windows.append(cur)

    return bars, vocal_windows


def _detect_sections(
    full_path: Path,
    y_full: np.ndarray,
    sr: int,
    bars: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    """Detect structural song sections (intro, verse, chorus, breakdown, outro).

    Uses `allin1` if installed, else bar-synchronized chroma/MFCC agglomerative
    segmentation with heuristic energy/vocal/position labeling.
    """
    if not bars:
        return [], "empty"

    # 1) Optional allin1 backend
    try:
        import allin1  # type: ignore

        res = allin1.analyze(str(full_path))
        segs = getattr(res, "segments", None) or []
        if segs:
            out: list[dict[str, Any]] = []
            for seg in segs:
                s0 = float(seg.start)
                s1 = float(seg.end)
                sb = min(range(len(bars)), key=lambda i: abs(bars[i]["start_sec"] - s0))
                eb = min(len(bars), max(sb + 1, min(range(len(bars)), key=lambda i: abs(bars[i]["end_sec"] - s1)) + 1))
                out.append(
                    {
                        "label": str(seg.label).lower(),
                        "start_sec": round(s0, 3),
                        "end_sec": round(s1, 3),
                        "start_bar": int(sb),
                        "end_bar": int(eb),
                    }
                )
            return out, "allin1"
    except Exception:
        pass

    # 2) Built-in bar-synchronized self-similarity / agglomerative segmentation
    n_bars = len(bars)
    if n_bars <= 4:
        avg_e = round(float(np.mean([b["rms_energy"] for b in bars])), 3)
        avg_v = round(float(np.mean([b["vocal_activity"] for b in bars])), 3)
        return (
            [
                {
                    "label": "chorus" if avg_e >= 0.5 else "verse",
                    "start_sec": bars[0]["start_sec"],
                    "end_sec": bars[-1]["end_sec"],
                    "start_bar": 0,
                    "end_bar": n_bars,
                    "avg_energy": avg_e,
                    "avg_vocal_activity": avg_v,
                }
            ],
            "librosa_short",
        )

    hop = 512
    bar_frames = librosa.time_to_frames(
        np.array([b["start_sec"] for b in bars], dtype=np.float64),
        sr=sr,
        hop_length=hop,
    )
    chroma = librosa.feature.chroma_stft(y=y_full, sr=sr, hop_length=hop)
    mfcc = librosa.feature.mfcc(y=y_full, sr=sr, n_mfcc=13, hop_length=hop)

    max_frame = max(0, chroma.shape[1] - 1)
    bar_frames = np.clip(bar_frames, 0, max_frame)
    # Build feature vector per bar
    c_sync = librosa.util.sync(chroma, bar_frames, aggregate=np.mean)[:, :n_bars]
    m_sync = librosa.util.sync(mfcc, bar_frames, aggregate=np.mean)[:, :n_bars]
    # Standardize features so chroma & MFCC contribute evenly
    c_norm = c_sync / (np.linalg.norm(c_sync, axis=0, keepdims=True) + 1e-9)
    m_norm = (m_sync - np.mean(m_sync, axis=1, keepdims=True)) / (np.std(m_sync, axis=1, keepdims=True) + 1e-9)
    energy_row = np.array([[b["rms_energy"] for b in bars[: c_norm.shape[1]]]])
    vox_row = np.array([[b["vocal_activity"] for b in bars[: c_norm.shape[1]]]])
    feat = np.vstack([c_norm * 1.5, m_norm * 0.5, energy_row * 1.5, vox_row * 1.2])

    n_cols = feat.shape[1]
    target_k = max(2, min(8, int(round(n_cols / 8.0)) + 1))
    target_k = min(target_k, n_cols)

    try:
        bounds = librosa.segment.agglomerative(feat, k=target_k)
        bound_bars = sorted({0, n_bars} | {int(b) for b in bounds if 0 < int(b) < n_bars})
    except Exception:
        step = max(4, n_bars // target_k)
        bound_bars = list(range(0, n_bars, step))
        if bound_bars[-1] != n_bars:
            bound_bars.append(n_bars)

    # Merge tiny 1-2 bar slivers (when total bars > 12)
    if n_bars > 12 and len(bound_bars) > 3:
        merged = [bound_bars[0]]
        for b_idx in bound_bars[1:-1]:
            if b_idx - merged[-1] >= 3:
                merged.append(b_idx)
        merged.append(bound_bars[-1])
        bound_bars = merged

    # Score & label each segment heuristically
    raw_segs: list[dict[str, Any]] = []
    for i in range(len(bound_bars) - 1):
        sb, eb = bound_bars[i], bound_bars[i + 1]
        seg_bars = bars[sb:eb]
        avg_e = float(np.mean([b["rms_energy"] for b in seg_bars]))
        avg_v = float(np.mean([b["vocal_activity"] for b in seg_bars]))
        raw_segs.append(
            {
                "start_bar": sb,
                "end_bar": eb,
                "start_sec": seg_bars[0]["start_sec"],
                "end_sec": seg_bars[-1]["end_sec"],
                "avg_energy": round(avg_e, 3),
                "avg_vocal_activity": round(avg_v, 3),
            }
        )

    med_energy = float(np.median([s["avg_energy"] for s in raw_segs]))
    max_energy = max(s["avg_energy"] for s in raw_segs)

    sections: list[dict[str, Any]] = []
    for idx, seg in enumerate(raw_segs):
        is_first = idx == 0 and len(raw_segs) >= 3
        is_last = idx == len(raw_segs) - 1 and len(raw_segs) >= 3
        e = seg["avg_energy"]
        v = seg["avg_vocal_activity"]

        if is_first and (e < med_energy * 0.95 or v < 0.25):
            label = "intro"
        elif is_last and (e < med_energy * 0.95 or v < 0.3):
            label = "outro"
        elif e >= max_energy * 0.82 and e >= med_energy:
            label = "chorus"
        elif e < med_energy * 0.72:
            label = "breakdown"
        else:
            label = "verse"

        sections.append({"label": label, **seg})

    return sections, "librosa_agglomerative"


def compute_mashability_pair(track_a: dict[str, Any], track_b: dict[str, Any]) -> dict[str, Any]:
    """Compute AutoMashUpper / Epistemic-inspired compatibility between two analyzed tracks."""
    bpm_a = float(track_a["bpm"])
    bpm_b = float(track_b["bpm"])
    pc_a = int(track_a["pitch_class"])
    mode_a = str(track_a["mode"]).lower()
    cam_a = str(track_a["camelot"])

    pc_b = int(track_b["pitch_class"])
    mode_b = str(track_b["mode"]).lower()
    cam_b = str(track_b["camelot"])

    raw_cam_dist = camelot_distance(cam_a, cam_b)

    # Search pitch shift for track B in [-3, +3] semitones to minimize Camelot distance
    best_shift_b = 0
    best_shifted_cam_b = cam_b
    best_shifted_dist = raw_cam_dist
    best_cost = (raw_cam_dist, 0)

    for shift in range(-3, 4):
        shifted_cam = key_to_camelot((pc_b + shift) % 12, mode_b)
        d = camelot_distance(cam_a, shifted_cam)
        # Prefer smallest Camelot distance, then smallest absolute semitone shift
        cost = (d, abs(shift))
        if cost < best_cost:
            best_cost = cost
            best_shift_b = shift
            best_shifted_cam_b = shifted_cam
            best_shifted_dist = d

    # Also check balanced split shift (e.g. A shifts +1, B shifts -1) if single-track shift > 2
    shift_a_rec = 0
    shift_b_rec = best_shift_b
    if abs(best_shift_b) == 3:
        shift_a_rec = -1 if best_shift_b > 0 else 1
        shift_b_rec = best_shift_b + shift_a_rec

    # BPM compatibility: check normal (1x), half_time (0.5x), double_time (2x)
    tempo_options: list[tuple[float, str, float]] = []
    for stretch_mode, mult in (("normal", 1.0), ("half_time", 0.5), ("double_time", 2.0)):
        eff_b = bpm_b * mult
        if eff_b <= 0 or bpm_a <= 0:
            continue
        pct_diff = abs(eff_b - bpm_a) / min(bpm_a, eff_b) * 100.0
        # Slight penalty for half/double time so normal wins when similar
        penalized = pct_diff + (0.0 if stretch_mode == "normal" else 2.0)
        tempo_options.append((penalized, stretch_mode, pct_diff))

    tempo_options.sort(key=lambda x: x[0])
    _, best_stretch_mode_b, bpm_diff_pct = tempo_options[0]
    mult_b = 1.0 if best_stretch_mode_b == "normal" else (0.5 if best_stretch_mode_b == "half_time" else 2.0)
    eff_bpm_b = bpm_b * mult_b
    bpm_ratio = round(eff_bpm_b / bpm_a, 4) if bpm_a > 0 else 1.0

    # Strategy classification per Music Fyujon spec
    if bpm_diff_pct <= 8.0:
        strategy = "direct_lock"
        rec_master_bpm = round((bpm_a + eff_bpm_b) / 2.0, 1)
    elif bpm_diff_pct <= 16.0:
        strategy = "midpoint_stretch"
        rec_master_bpm = round((bpm_a + eff_bpm_b) / 2.0, 1)
    else:
        strategy = "dj_bridge_or_halftime"
        rec_master_bpm = round(bpm_a, 1)

    # Target key & Camelot after recommended split shift
    target_pc = (pc_a + shift_a_rec) % 12
    target_key = f"{PITCH_NAMES[target_pc]} {mode_a}"
    target_camelot = key_to_camelot(target_pc, mode_a)

    # Overall mashability score (0..100)
    tempo_score = max(0.0, 50.0 - bpm_diff_pct * 2.0)
    harmonic_score = max(0.0, 50.0 - best_shifted_dist * 12.0 - abs(best_shift_b) * 4.0)
    mash_score = round(max(0.0, min(100.0, tempo_score + harmonic_score)), 1)

    notes = (
        f"BPM {bpm_a:.1f} vs {bpm_b:.1f} ({best_stretch_mode_b}, diff {bpm_diff_pct:.1f}%) -> {strategy}. "
        f"Keys {track_a['key']} ({cam_a}) vs {track_b['key']} ({cam_b}): "
        f"shift {track_b['track_id']} by {best_shift_b:+d} st -> {best_shifted_cam_b} (Camelot dist {best_shifted_dist})."
    )

    return {
        "track_a": track_a["track_id"],
        "track_b": track_b["track_id"],
        "camelot_a": cam_a,
        "camelot_b": cam_b,
        "raw_camelot_distance": raw_cam_dist,
        "recommended_pitch_shift_a_semitones": shift_a_rec,
        "recommended_pitch_shift_b_semitones": shift_b_rec,
        "aligned_camelot_distance": best_shifted_dist,
        "bpm_a": bpm_a,
        "bpm_b": bpm_b,
        "recommended_stretch_mode_b": best_stretch_mode_b,
        "bpm_ratio": bpm_ratio,
        "bpm_diff_pct": round(bpm_diff_pct, 2),
        "recommended_strategy": strategy,
        "recommended_master_bpm": rec_master_bpm,
        "recommended_target_key": target_key,
        "recommended_target_camelot": target_camelot,
        "mashability_score": mash_score,
        "notes": notes,
    }


def analyze_track(
    project_root: Path,
    track_id: str,
    audio_path: Path,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    video_path: Optional[str] = None,
    video_audio_offset_sec: float = 0.0,
) -> dict[str, Any]:
    """Run full MIR analysis on a single track using its audio + separated stems if available."""
    tid = slugify(track_id)
    stem_dir = project_root / "stems" / tid

    y_full, sr = _load_mono(audio_path, sr=ANALYSIS_SR)
    duration = round(len(y_full) / float(sr), 3) if sr > 0 else 0.0

    # Load separated stems if present (case-insensitive)
    available_stems: list[str] = []
    stem_audio: dict[str, np.ndarray] = {}
    if stem_dir.exists():
        for stem_name in ("vocals", "drums", "bass", "other", "guitar", "piano", "instrumental"):
            p = find_file_ci(stem_dir, f"{stem_name}.wav")
            if p is not None:
                available_stems.append(stem_name)
                if stem_name in ("vocals", "drums", "bass", "other"):
                    stem_audio[stem_name], _ = _load_mono(p, sr=ANALYSIS_SR)

    bpm, beats, downbeats, beat_backend = _detect_beats_and_downbeats(
        full_path=audio_path,
        y_full=y_full,
        y_drums=stem_audio.get("drums"),
        sr=sr,
    )
    key_info = _detect_key_and_camelot(
        y_full=y_full,
        y_other=stem_audio.get("other"),
        y_bass=stem_audio.get("bass"),
        sr=sr,
    )
    bars, vocal_windows = _compute_bar_metrics(
        downbeats=downbeats,
        duration=duration,
        bpm=bpm,
        y_full=y_full,
        y_vocals=stem_audio.get("vocals"),
        y_bass=stem_audio.get("bass"),
        y_drums=stem_audio.get("drums"),
        sr=sr,
    )
    sections, section_backend = _detect_sections(
        full_path=audio_path,
        y_full=y_full,
        sr=sr,
        bars=bars,
    )

    return {
        "track_id": tid,
        "title": title or tid.replace("_", " ").title(),
        "artist": artist or "Unknown Artist",
        "audio_path": str(audio_path.relative_to(project_root)).replace("\\", "/"),
        "video_path": video_path,
        "video_audio_offset_sec": float(video_audio_offset_sec),
        "duration_sec": duration,
        "bpm": bpm,
        "time_signature": "4/4",
        "beat_backend": beat_backend,
        "beats_sec": beats,
        "downbeats_sec": downbeats,
        "key": key_info["key"],
        "pitch_class": key_info["pitch_class"],
        "mode": key_info["mode"],
        "camelot": key_info["camelot"],
        "key_confidence": key_info["confidence"],
        "key_source": key_info["source"],
        "available_stems": available_stems,
        "section_backend": section_backend,
        "sections": sections,
        "bars": bars,
        "vocal_windows": vocal_windows,
        "total_bars": len(bars),
    }


def analyze_project(slug: str) -> dict[str, Any]:
    """Analyze all tracks in `projects/<slug>/` and save `projects/<slug>/analysis.json`."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    manifest = load_project_manifest(clean_slug)
    root = dirs["root"]

    track_inputs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for tr in manifest.get("tracks", []):
        tid = slugify(tr.get("track_id") or "")
        ap_rel = tr.get("audio_path")
        ap = (root / ap_rel) if ap_rel else find_file_ci(dirs["media"], f"{tid}.wav")
        if ap and ap.exists():
            seen_ids.add(tid.lower())
            track_inputs.append(
                {
                    "track_id": tid,
                    "audio_path": ap,
                    "title": tr.get("title"),
                    "artist": tr.get("artist"),
                    "video_path": tr.get("video_path"),
                    "video_audio_offset_sec": tr.get("video_audio_offset_sec", 0.0),
                }
            )

    # Also discover any unindexed WAV/MP3/FLAC files in media/ case-insensitively
    for entry in sorted(dirs["media"].iterdir()):
        if entry.is_file() and entry.suffix.lower() in (".wav", ".flac", ".mp3"):
            tid = slugify(entry.stem)
            if tid.lower() not in seen_ids:
                seen_ids.add(tid.lower())
                vid = find_file_ci(dirs["media"], f"{entry.stem}.mp4")
                track_inputs.append(
                    {
                        "track_id": tid,
                        "audio_path": entry,
                        "title": entry.stem.replace("_", " ").title(),
                        "artist": "Unknown Artist",
                        "video_path": f"media/{vid.name}" if vid else None,
                        "video_audio_offset_sec": 0.0,
                    }
                )

    if not track_inputs:
        raise FileNotFoundError(f"No audio tracks found in {dirs['media']} for project '{clean_slug}'.")

    analyzed_tracks: list[dict[str, Any]] = []
    for item in track_inputs:
        analyzed_tracks.append(analyze_track(project_root=root, **item))

    # Build Cross-Track Mashability Matrix
    matrix: list[dict[str, Any]] = []
    for i in range(len(analyzed_tracks)):
        for j in range(i + 1, len(analyzed_tracks)):
            matrix.append(compute_mashability_pair(analyzed_tracks[i], analyzed_tracks[j]))

    packet: dict[str, Any] = {
        "schema_version": "0.1.0",
        "project_slug": clean_slug,
        "project_name": manifest.get("project_name", clean_slug),
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "tracks": analyzed_tracks,
        "mashability_matrix": matrix,
        "pinned_moments": manifest.get("pinned_moments", []),
    }

    out_path = root / "analysis.json"
    save_json(out_path, packet)
    return packet


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon MIR analyzer & mashability matrix")
    parser.add_argument("slug", help="Project slug inside projects/")
    args = parser.parse_args(argv)

    packet = analyze_project(args.slug)
    print(f"Analyzed project '{packet['project_slug']}' ({len(packet['tracks'])} tracks):")
    for t in packet["tracks"]:
        print(
            f"  - {t['track_id']}: {t['bpm']} BPM | {t['key']} ({t['camelot']}) | "
            f"{t['total_bars']} bars | {len(t['sections'])} sections | "
            f"{len(t['vocal_windows'])} vocal windows | stems={t['available_stems']}"
        )
    for pair in packet["mashability_matrix"]:
        print(f"  * Pair {pair['track_a']} x {pair['track_b']}: score={pair['mashability_score']}/100 | {pair['notes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
