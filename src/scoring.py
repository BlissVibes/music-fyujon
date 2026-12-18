"""Music Fyujon — Math + Human-Reinforced Mashup Scorecard.

Computes a fast, deterministic 10-feature quality scorecard (`0..1` per feature,
`0..10` overall) purely from arrangement JSON + `analysis.json` +
`external_manifest.json` metadata (no audio loading), so 100 hill-climbing steps
complete in well under a second.

Supports regularized ridge-regression calibration against human grades logged to
`benchmarks/calibration_scores.jsonl`, anchored around `PRIOR_WEIGHTS`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np

from src import (
    PROJECTS_DIR,
    REPO_ROOT,
    find_file_ci,
    load_json,
    resolve_project_slug,
)

CALIBRATION_LOG_PATH = REPO_ROOT / "benchmarks" / "calibration_scores.jsonl"
DEFAULT_EXTERNAL_CONFIDENCE = 0.25

FEATURE_ORDER: list[str] = [
    "continuity",
    "seam_smoothness",
    "overlap_richness",
    "no_v_fades",
    "harmony_lock",
    "tempo_fit",
    "low_end_cleanliness",
    "vocal_clarity",
    "external_stem_bonus",
    "energy_arc",
]

PRIOR_WEIGHTS: dict[str, float] = {
    "continuity": 0.14,
    "seam_smoothness": 0.12,
    "overlap_richness": 0.11,
    "no_v_fades": 0.11,
    "harmony_lock": 0.12,
    "tempo_fit": 0.09,
    "low_end_cleanliness": 0.10,
    "vocal_clarity": 0.10,
    "external_stem_bonus": 0.05,
    "energy_arc": 0.06,
}

# Musical stretch ratios considered comfortable (unison, 4:3, 3:4, 3:2, 2:3, 2:1, 1:2)
_TEMPO_SWEET_SPOTS: tuple[float, ...] = (
    1.0,
    4.0 / 3.0,
    3.0 / 4.0,
    3.0 / 2.0,
    2.0 / 3.0,
    2.0,
    0.5,
)

_LOW_END_STEMS = frozenset({"bass", "drums"})
_VOCAL_STEMS = frozenset({"vocals"})

# Lightweight mtime-validated caches for fast repeated hill-climb evaluations
_ANALYSIS_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}
_EXTERNAL_CACHE: dict[str, tuple[tuple[tuple[str, int], ...], dict[tuple[str, str], float]]] = {}
_LOG_CACHE: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}


def _ci_dir(parent: Path, name: str) -> Optional[Path]:
    """Find a subdirectory in `parent` matching `name` case-insensitively."""
    if not parent.exists() or not parent.is_dir():
        return None
    target = name.lower()
    for entry in parent.iterdir():
        if entry.is_dir() and entry.name.lower() == target:
            return entry
    return None


def _parse_beats_per_bar(time_signature: Any) -> float:
    ts = str(time_signature or "4/4").strip()
    try:
        num_str, den_str = ts.split("/", 1)
        return max(1.0, float(num_str) * (4.0 / float(den_str)))
    except Exception:
        return 4.0


def _load_analysis_cached(project_dir: Path) -> dict[str, Any]:
    """Load `projects/<slug>/analysis.json` case-insensitively with mtime caching."""
    analysis_path = find_file_ci(project_dir, "analysis.json")
    if analysis_path is None:
        return {}
    key = str(analysis_path.resolve()).lower()
    try:
        mtime_ns = analysis_path.stat().st_mtime_ns
    except OSError:
        return {}
    cached = _ANALYSIS_CACHE.get(key)
    if cached and cached[0] == mtime_ns:
        return cached[1]
    try:
        data = load_json(analysis_path)
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    _ANALYSIS_CACHE[key] = (mtime_ns, data)
    return data


def load_eligible_external_stems(
    project_dir: Path,
    min_confidence: float = DEFAULT_EXTERNAL_CONFIDENCE,
) -> dict[tuple[str, str], float]:
    """Return mapping `(track_id_lower, stem_type_lower) -> confidence` for eligible external stems."""
    stems_dir = _ci_dir(project_dir, "stems")
    if stems_dir is None:
        return {}

    manifest_paths: list[Path] = []
    for track_dir in sorted(stems_dir.iterdir(), key=lambda p: p.name.lower()):
        if not track_dir.is_dir() or track_dir.name.startswith("_"):
            continue
        ext_dir = _ci_dir(track_dir, "external")
        if ext_dir is None:
            continue
        manifest_path = find_file_ci(ext_dir, "external_manifest.json")
        if manifest_path is not None:
            manifest_paths.append(manifest_path)

    sig_items: list[tuple[str, int]] = []
    for mp in manifest_paths:
        try:
            sig_items.append((str(mp.resolve()).lower(), mp.stat().st_mtime_ns))
        except OSError:
            continue
    sig = tuple(sig_items)
    cache_key = f"{str(project_dir.resolve()).lower()}::{min_confidence:.4f}"
    cached = _EXTERNAL_CACHE.get(cache_key)
    if cached and cached[0] == sig:
        return cached[1]

    eligible: dict[tuple[str, str], float] = {}
    for mp in manifest_paths:
        try:
            manifest = load_json(mp)
        except Exception:
            continue
        if not isinstance(manifest, dict):
            continue
        track_id = str(manifest.get("track_id") or mp.parent.parent.name).strip().lower()
        for item in manifest.get("kept") or []:
            if not isinstance(item, dict):
                continue
            stem_type = str(item.get("stem_type") or "").strip().lower()
            if not stem_type:
                continue
            conf = float(item.get("confidence") or 0.0)
            if conf >= min_confidence:
                pair = (track_id, stem_type)
                if conf > eligible.get(pair, -1.0):
                    eligible[pair] = conf

    _EXTERNAL_CACHE[cache_key] = (sig, eligible)
    return eligible


def get_clip_highpass_hz(clip: dict[str, Any]) -> float:
    """Read effective high-pass cutoff in Hz (`eq.highpass_hz` takes precedence over `filter.highpass_hz`)."""
    eq = clip.get("eq")
    if isinstance(eq, dict) and eq.get("highpass_hz") is not None:
        try:
            return float(eq["highpass_hz"])
        except (TypeError, ValueError):
            pass
    flt = clip.get("filter")
    if isinstance(flt, dict) and flt.get("highpass_hz") is not None:
        try:
            return float(flt["highpass_hz"])
        except (TypeError, ValueError):
            pass
    return 0.0


def _local_master_bpm(master: dict[str, Any], bar: float) -> float:
    """Evaluate baseline or `tempo_automation` BPM at timeline bar position."""
    base_bpm = max(40.0, float(master.get("bpm") or 120.0))
    raw_auto = master.get("tempo_automation") or []
    knots: list[tuple[float, float, str]] = []
    for item in raw_auto:
        if not isinstance(item, dict):
            continue
        curve = str(item.get("curve") or "linear").strip().lower()
        if "bar" in item and "bpm" in item:
            try:
                knots.append((max(0.0, float(item["bar"])), max(40.0, float(item["bpm"])), curve))
            except (TypeError, ValueError):
                continue
    if not knots:
        return base_bpm
    knots.sort(key=lambda k: k[0])

    prev_bar, prev_bpm = 0.0, base_bpm
    for k_bar, k_bpm, k_curve in knots:
        if bar < k_bar:
            if k_curve == "step" or k_bar <= prev_bar:
                return prev_bpm
            t = (bar - prev_bar) / (k_bar - prev_bar)
            return prev_bpm + t * (k_bpm - prev_bpm)
        if abs(bar - k_bar) < 1e-9:
            return k_bpm
        prev_bar, prev_bpm = k_bar, k_bpm
    return prev_bpm


def _enabled_clips(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized list of enabled clip dicts with valid positive duration."""
    out: list[dict[str, Any]] = []
    for c in data.get("clips") or []:
        if not isinstance(c, dict):
            continue
        if bool(c.get("disabled", False)):
            continue
        try:
            dur = float(c.get("timeline_duration_bars") or 0.0)
            start = float(c.get("timeline_start_bar") or 0.0)
        except (TypeError, ValueError):
            continue
        if dur <= 0.0:
            continue
        out.append(c)
    return out


def _resolve_camelot_distance(
    data: dict[str, Any],
    analysis: dict[str, Any],
    track_ids_lower: set[str],
) -> float:
    """Read `compatibility_scores.camelot_distance`, falling back to `analysis.json` `mashability_matrix`."""
    compat = data.get("compatibility_scores")
    if isinstance(compat, dict) and compat.get("camelot_distance") is not None:
        try:
            return max(0.0, float(compat["camelot_distance"]))
        except (TypeError, ValueError):
            pass

    matrix = analysis.get("mashability_matrix") or []
    dists: list[float] = []
    for row in matrix:
        if not isinstance(row, dict):
            continue
        ta = str(row.get("track_a") or "").strip().lower()
        tb = str(row.get("track_b") or "").strip().lower()
        if track_ids_lower and (ta not in track_ids_lower or tb not in track_ids_lower):
            continue
        val = row.get("aligned_camelot_distance")
        if val is None:
            val = row.get("raw_camelot_distance")
        if val is not None:
            try:
                dists.append(max(0.0, float(val)))
            except (TypeError, ValueError):
                continue

    if dists:
        return max(dists)
    if len(track_ids_lower) <= 1:
        return 0.0
    return 1.0


def extract_features(
    project_dir: Path,
    arr_path: Path | str | dict[str, Any],
) -> dict[str, float]:
    """Extract the 10 normalized (`0..1`) scorecard features purely from JSON metadata."""
    project_dir = Path(project_dir)
    if isinstance(arr_path, dict):
        data = arr_path
    else:
        data = load_json(Path(arr_path))
        if not isinstance(data, dict):
            raise ValueError(f"Arrangement at {arr_path} is not a JSON object.")

    analysis = _load_analysis_cached(project_dir)
    eligible_ext = load_eligible_external_stems(project_dir, min_confidence=DEFAULT_EXTERNAL_CONFIDENCE)

    master = data.get("master") if isinstance(data.get("master"), dict) else {}
    beats_per_bar = _parse_beats_per_bar(master.get("time_signature"))
    clips = _enabled_clips(data)

    if not clips:
        return {k: 0.0 for k in FEATURE_ORDER}

    # Precompute clip spans and lowercase metadata for fast evaluation
    records: list[dict[str, Any]] = []
    max_end = 0.0
    active_track_ids: set[str] = set()
    for c in clips:
        start = float(c["timeline_start_bar"])
        dur = float(c["timeline_duration_bars"])
        end = start + dur
        if end > max_end:
            max_end = end
        tid = str(c.get("track_id") or "").strip().lower()
        stem = str(c.get("stem") or "").strip().lower()
        src_mode = str(c.get("stem_source") or "separated").strip().lower()
        gain_db = float(c.get("gain_db") or 0.0)
        fade_in = float(c.get("fade_in_beats") or 0.0)
        fade_out = float(c.get("fade_out_beats") or 0.0)
        hp_hz = get_clip_highpass_hz(c)
        if tid:
            active_track_ids.add(tid)
        records.append(
            {
                "raw": c,
                "tid": tid,
                "stem": stem,
                "stem_source": src_mode,
                "start": start,
                "dur": dur,
                "end": end,
                "gain_db": gain_db,
                "fade_in": fade_in,
                "fade_out": fade_out,
                "hp_hz": hp_hz,
                "loop": bool(c.get("loop", False)),
                "stretch_mode": str(c.get("stretch_mode") or "").strip().lower(),
            }
        )

    declared_total = float(master.get("total_bars") or 0.0)
    total_bars = max(declared_total, max_end, 1.0)
    total_bars_int = max(1, int(round(total_bars)))

    # 1. continuity & 2. overlap_richness (per-bar midpoint scan)
    interior_indices = list(range(1, total_bars_int - 1)) if total_bars_int > 2 else list(range(total_bars_int))
    interior_covered = 0
    overlap_bars = 0
    bar_densities: list[int] = [0] * total_bars_int

    for b_idx in range(total_bars_int):
        mid = b_idx + 0.5
        tids_here: set[str] = set()
        count_here = 0
        for r in records:
            if r["start"] <= mid <= r["end"]:
                count_here += 1
                if r["tid"]:
                    tids_here.add(r["tid"])
        bar_densities[b_idx] = count_here
        if b_idx in interior_indices and count_here >= 1:
            interior_covered += 1
        if len(tids_here) >= 2:
            overlap_bars += 1

    continuity = interior_covered / float(max(1, len(interior_indices)))
    overlap_frac = overlap_bars / float(max(1, total_bars_int))
    overlap_richness = min(1.0, overlap_frac / 0.85)

    # 3. seam_smoothness: interior section boundaries spanned by >= 2 enabled clips
    sections = [s for s in (data.get("sections") or []) if isinstance(s, dict)]
    boundary_set: set[float] = set()
    for sec in sections:
        try:
            sb = float(sec.get("start_bar") or 0.0)
        except (TypeError, ValueError):
            continue
        if 0.05 < sb < total_bars - 0.05:
            boundary_set.add(round(sb, 4))
    if not boundary_set:
        seam_smoothness = 1.0
    else:
        smooth_count = 0
        for b in boundary_set:
            spanning = sum(1 for r in records if r["start"] < b - 0.05 and r["end"] > b + 0.05)
            if spanning >= 2:
                smooth_count += 1
        seam_smoothness = smooth_count / float(len(boundary_set))

    # 4. no_v_fades: back-to-back same-(track_id, stem) pairs with fade_out >= 1 AND fade_in >= 1
    by_track_stem: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in records:
        by_track_stem.setdefault((r["tid"], r["stem"]), []).append(r)

    v_fade_pairs = 0
    for group in by_track_stem.values():
        group.sort(key=lambda r: (r["start"], r["end"]))
        n_grp = len(group)
        for i in range(n_grp):
            a = group[i]
            for j in range(i + 1, n_grp):
                b = group[j]
                if b["start"] - a["end"] > 0.125:
                    break
                if abs(a["end"] - b["start"]) <= 0.125:
                    if a["fade_out"] >= 1.0 and b["fade_in"] >= 1.0:
                        v_fade_pairs += 1
    no_v_fades = max(0.0, 1.0 - min(1.0, v_fade_pairs / 4.0))

    # 5. harmony_lock
    camelot_dist = _resolve_camelot_distance(data, analysis, active_track_ids)
    harmony_lock = max(0.0, min(1.0, 1.0 - camelot_dist / 4.0))

    # 6. tempo_fit: average stretch comfort across non-looped clips
    track_bpm_map: dict[str, float] = {}
    track_stretch_map: dict[str, str] = {}
    for t in analysis.get("tracks") or []:
        if isinstance(t, dict) and t.get("track_id"):
            tid = str(t["track_id"]).strip().lower()
            try:
                track_bpm_map[tid] = float(t.get("bpm") or 0.0)
            except (TypeError, ValueError):
                pass
    for t in data.get("tracks") or []:
        if isinstance(t, dict) and t.get("track_id"):
            tid = str(t["track_id"]).strip().lower()
            if t.get("source_bpm"):
                try:
                    track_bpm_map[tid] = float(t["source_bpm"])
                except (TypeError, ValueError):
                    pass
            track_stretch_map[tid] = str(t.get("stretch_mode") or "normal").strip().lower()

    comforts: list[float] = []
    for r in records:
        if r["loop"]:
            continue
        mid_bar = 0.5 * (r["start"] + r["end"])
        local_bpm = _local_master_bpm(master, mid_bar)
        src_bpm = track_bpm_map.get(r["tid"], 0.0)
        if src_bpm <= 0.0 or local_bpm <= 0.0:
            comforts.append(1.0)
            continue

        mode = r["stretch_mode"] or track_stretch_map.get(r["tid"], "normal")
        raw_c = r["raw"]
        ratio: Optional[float] = None
        if mode == "fit_to_clip":
            try:
                src_dur = float(raw_c.get("source_end_sec") or 0.0) - float(raw_c.get("source_start_sec") or 0.0)
                tl_dur = r["dur"] * beats_per_bar * (60.0 / local_bpm)
                if src_dur > 0.0 and tl_dur > 0.0:
                    ratio = src_dur / tl_dur
            except (TypeError, ValueError):
                ratio = None
        if ratio is None:
            ratio = local_bpm / src_bpm
            if mode == "half_time":
                ratio *= 0.5
            elif mode == "double_time":
                ratio *= 2.0
            elif mode == "metric_4_3":
                ratio *= 4.0 / 3.0

        if ratio <= 0.0:
            comforts.append(0.0)
        else:
            log_dist = min(abs(math.log(ratio / target)) for target in _TEMPO_SWEET_SPOTS)
            comforts.append(math.exp(-((log_dist / 0.14) ** 2)))

    tempo_fit = sum(comforts) / float(len(comforts)) if comforts else 1.0

    # 7. low_end_cleanliness & 8. vocal_clarity (0.5-bar resolution for pickups)
    low_end_records = [r for r in records if r["stem"] in _LOW_END_STEMS]
    vocal_records = [r for r in records if r["stem"] in _VOCAL_STEMS]

    n_half = total_bars_int * 2
    low_end_active_steps = 0
    low_end_clash_steps = 0
    vocal_active_steps = 0
    vocal_penalty_sum = 0.0

    for h_idx in range(n_half):
        pos = (h_idx + 0.5) * 0.5
        if low_end_records:
            unhp_tracks: set[str] = set()
            any_low = False
            for r in low_end_records:
                if r["start"] <= pos <= r["end"]:
                    any_low = True
                    if r["hp_hz"] < 120.0:
                        unhp_tracks.add(r["tid"])
            if any_low:
                low_end_active_steps += 1
                if len(unhp_tracks) >= 2:
                    low_end_clash_steps += 1

        if vocal_records:
            best_gain_by_track: dict[str, float] = {}
            for r in vocal_records:
                if r["start"] <= pos <= r["end"]:
                    prev_g = best_gain_by_track.get(r["tid"])
                    if prev_g is None or r["gain_db"] > prev_g:
                        best_gain_by_track[r["tid"]] = r["gain_db"]
            if best_gain_by_track:
                vocal_active_steps += 1
                if len(best_gain_by_track) >= 2:
                    gains_desc = sorted(best_gain_by_track.values(), reverse=True)
                    # Lead vocal stays clean; secondary vocals ducked <= -6 dB incur 0 penalty,
                    # smoothly scaling down between 0 dB and -6 dB so hill-climb gets a gradient.
                    max_sec_pen = 0.0
                    for g_sec in gains_desc[1:]:
                        if g_sec <= -6.0:
                            pen = 0.0
                        elif g_sec >= 0.0:
                            pen = 1.0
                        else:
                            pen = (g_sec + 6.0) / 6.0
                        if pen > max_sec_pen:
                            max_sec_pen = pen
                    vocal_penalty_sum += max_sec_pen
                else:
                    # Gentle nudge if a solo lead vocal is buried below -3 dB
                    solo_g = next(iter(best_gain_by_track.values()))
                    if solo_g < -3.0:
                        vocal_penalty_sum += min(0.25, (-3.0 - solo_g) / 24.0)

    low_end_cleanliness = (
        1.0 - (low_end_clash_steps / float(low_end_active_steps))
        if low_end_active_steps > 0
        else 1.0
    )
    vocal_clarity = (
        max(0.0, 1.0 - (vocal_penalty_sum / float(vocal_active_steps)))
        if vocal_active_steps > 0
        else 1.0
    )

    # 9. external_stem_bonus
    if not eligible_ext:
        external_stem_bonus = 1.0
    else:
        eligible_clips = [r for r in records if (r["tid"], r["stem"]) in eligible_ext]
        if not eligible_clips:
            external_stem_bonus = 1.0
        else:
            used_ext = sum(1 for r in eligible_clips if r["stem_source"] == "external_found")
            external_stem_bonus = used_ext / float(len(eligible_clips))

    # 10. energy_arc: rewards dynamic intro/build/peak/release contrast over flat constant density
    sec_densities: list[float] = []
    sec_energies: list[float] = []
    has_declared_energy = False
    if len(sections) >= 2:
        sorted_secs = sorted(sections, key=lambda s: float(s.get("start_bar") or 0.0))
        for sec in sorted_secs:
            s0 = max(0, int(math.floor(float(sec.get("start_bar") or 0.0))))
            s1 = min(total_bars_int, int(math.ceil(float(sec.get("end_bar") or total_bars_int))))
            if s1 <= s0:
                continue
            avg_d = sum(bar_densities[s0:s1]) / float(s1 - s0)
            sec_densities.append(avg_d)
            if sec.get("energy") is not None:
                try:
                    sec_energies.append(float(sec["energy"]))
                    has_declared_energy = True
                except (TypeError, ValueError):
                    pass
    else:
        chunk = max(4, total_bars_int // 6)
        for i in range(0, total_bars_int, chunk):
            part = bar_densities[i : i + chunk]
            if part:
                sec_densities.append(sum(part) / float(len(part)))

    if len(sec_densities) >= 2 and max(sec_densities) > 0.0:
        norm_d = [d / max(sec_densities) for d in sec_densities]
        dens_std = float(np.std(norm_d))
        dens_score = min(1.0, dens_std / 0.28)
        arc_bonus = 1.0 if (max(norm_d) > norm_d[0] + 0.05 and max(norm_d) > norm_d[-1] + 0.05) else 0.0
    else:
        dens_score = 0.0
        arc_bonus = 0.0

    if has_declared_energy and len(sec_energies) >= 2:
        e_std = float(np.std(sec_energies))
        e_score = min(1.0, e_std / 0.22)
        energy_arc = 0.60 * dens_score + 0.25 * e_score + 0.15 * arc_bonus
    else:
        energy_arc = 0.80 * dens_score + 0.20 * arc_bonus

    features = {
        "continuity": continuity,
        "seam_smoothness": seam_smoothness,
        "overlap_richness": overlap_richness,
        "no_v_fades": no_v_fades,
        "harmony_lock": harmony_lock,
        "tempo_fit": tempo_fit,
        "low_end_cleanliness": low_end_cleanliness,
        "vocal_clarity": vocal_clarity,
        "external_stem_bonus": external_stem_bonus,
        "energy_arc": energy_arc,
    }
    return {k: round(float(max(0.0, min(1.0, features[k]))), 6) for k in FEATURE_ORDER}


def compute_math_score(features: dict[str, float]) -> float:
    """Compute baseline 0..10 score using `PRIOR_WEIGHTS`."""
    total = sum(PRIOR_WEIGHTS[k] * float(features.get(k, 0.0)) for k in FEATURE_ORDER)
    return round(float(max(0.0, min(10.0, 10.0 * total))), 2)


def compute_calibrated_score(
    features: dict[str, float],
    weights: dict[str, float],
    bias: float = 0.0,
) -> float:
    """Compute calibrated 0..10 score from `weights`, `bias`, and `features`."""
    total = sum(float(weights.get(k, 0.0)) * float(features.get(k, 0.0)) for k in FEATURE_ORDER) + float(bias)
    return round(float(max(0.0, min(10.0, 10.0 * total))), 2)


def _read_calibration_log(log_path: Path = CALIBRATION_LOG_PATH) -> list[dict[str, Any]]:
    """Read valid JSONL entries from `calibration_scores.jsonl` with mtime+size caching."""
    p = Path(log_path)
    if not p.exists():
        return []
    try:
        st = p.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    key = str(p.resolve()).lower()
    cached = _LOG_CACHE.get(key)
    if cached and cached[0] == sig:
        return cached[1]

    entries: list[dict[str, Any]] = []
    try:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        entries.append(obj)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    _LOG_CACHE[key] = (sig, entries)
    return entries


def fit_calibrated_weights(
    log_path: Path = CALIBRATION_LOG_PATH,
    lam: float = 1.5,
) -> tuple[dict[str, float], float, int]:
    """Solve regularized ridge regression around `PRIOR_WEIGHTS`:

    `(X^T X + lam * I) w = X^T y + lam * w_prior`

    where `y = human_grade / 10.0`. Returns `(weights_dict, bias, sample_count)`.
    """
    entries = _read_calibration_log(log_path)
    rows_x: list[list[float]] = []
    rows_y: list[float] = []
    for entry in entries:
        feats = entry.get("features")
        grade = entry.get("human_grade")
        if not isinstance(feats, dict) or grade is None:
            continue
        try:
            y_val = max(0.0, min(1.0, float(grade) / 10.0))
            x_val = [float(feats.get(k, 0.0)) for k in FEATURE_ORDER]
        except (TypeError, ValueError):
            continue
        rows_x.append(x_val)
        rows_y.append(y_val)

    n = len(rows_x)
    if n == 0:
        return dict(PRIOR_WEIGHTS), 0.0, 0

    X = np.asarray(rows_x, dtype=float)
    y = np.asarray(rows_y, dtype=float)
    w_prior = np.asarray([PRIOR_WEIGHTS[k] for k in FEATURE_ORDER], dtype=float)

    A = X.T @ X + float(lam) * np.eye(len(FEATURE_ORDER), dtype=float)
    rhs = X.T @ y + float(lam) * w_prior
    w = np.linalg.solve(A, rhs)

    residuals = y - (X @ w)
    bias = float(np.clip(np.mean(residuals), -0.20, 0.20))

    weights_dict = {k: round(float(w[i]), 6) for i, k in enumerate(FEATURE_ORDER)}
    return weights_dict, round(bias, 6), n


def _latest_human_entry(
    log_path: Path,
    project_slug: str,
    arrangement_id: str,
) -> tuple[Optional[float], str]:
    target_slug = project_slug.strip().lower()
    target_arr = arrangement_id.strip().lower()
    grade: Optional[float] = None
    notes = ""
    for entry in _read_calibration_log(log_path):
        es = str(entry.get("project_slug") or "").strip().lower()
        ea = str(entry.get("arrangement_id") or "").strip().lower()
        if es == target_slug and ea == target_arr:
            if entry.get("human_grade") is not None:
                try:
                    grade = float(entry["human_grade"])
                except (TypeError, ValueError):
                    pass
            notes = str(entry.get("notes") or "")
    return grade, notes


def score_arrangement(
    project_dir: Path,
    arr_path: Path,
    log_path: Path = CALIBRATION_LOG_PATH,
) -> dict[str, Any]:
    """Score an arrangement JSON with both prior math score and calibrated human-reinforced score."""
    project_dir = Path(project_dir)
    arr_path = Path(arr_path)
    project_slug = project_dir.name
    arrangement_id = arr_path.stem

    features = extract_features(project_dir, arr_path)
    math_score = compute_math_score(features)
    weights, bias, sample_count = fit_calibrated_weights(log_path=log_path)
    calibrated_score = compute_calibrated_score(features, weights, bias)
    human_grade, human_notes = _latest_human_entry(log_path, project_slug, arrangement_id)

    return {
        "project_slug": project_slug,
        "arrangement_id": arrangement_id,
        "math_score": math_score,
        "calibrated_score": calibrated_score,
        "human_grade": human_grade,
        "human_notes": human_notes,
        "sub_scores": {k: round(float(features[k]), 4) for k in FEATURE_ORDER},
        "weights": {k: round(float(weights[k]), 4) for k in FEATURE_ORDER},
        "sample_count": sample_count,
    }


def record_human_grade(
    project_dir: Path,
    arr_path: Path,
    human_grade: float,
    notes: str = "",
    log_path: Path = CALIBRATION_LOG_PATH,
) -> dict[str, Any]:
    """Append a human grade record to `calibration_scores.jsonl` and return updated scorecard."""
    project_dir = Path(project_dir)
    arr_path = Path(arr_path)
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    clamped_grade = round(float(max(0.0, min(10.0, human_grade))), 2)
    features = extract_features(project_dir, arr_path)
    math_score = compute_math_score(features)

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "project_slug": project_dir.name,
        "arrangement_id": arr_path.stem,
        "human_grade": clamped_grade,
        "notes": notes or "",
        "features": features,
        "math_score": math_score,
    }
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    # Bust cache immediately for this log file
    _LOG_CACHE.pop(str(log_path.resolve()).lower(), None)
    return score_arrangement(project_dir, arr_path, log_path=log_path)


def build_leaderboard(
    projects_dir: Path = PROJECTS_DIR,
    log_path: Path = CALIBRATION_LOG_PATH,
) -> list[dict[str, Any]]:
    """Score every `arrangements/*.json` across all project dirs, sorted descending by `calibrated_score`."""
    projects_dir = Path(projects_dir)
    if not projects_dir.exists() or not projects_dir.is_dir():
        return []

    results: list[dict[str, Any]] = []
    for pdir in sorted(projects_dir.iterdir(), key=lambda p: p.name.lower()):
        if not pdir.is_dir() or pdir.name.startswith((".", "_")):
            continue
        arr_dir = _ci_dir(pdir, "arrangements")
        if arr_dir is None:
            continue
        for arr_file in sorted(arr_dir.iterdir(), key=lambda p: p.name.lower()):
            if not arr_file.is_file() or arr_file.suffix.lower() != ".json":
                continue
            try:
                results.append(score_arrangement(pdir, arr_file, log_path=log_path))
            except Exception as exc:
                print(f"[scoring] Skipping {pdir.name}/{arr_file.name}: {exc}", file=sys.stderr)

    results.sort(
        key=lambda r: (
            -float(r["calibrated_score"]),
            -float(r["math_score"]),
            r["project_slug"].lower(),
            r["arrangement_id"].lower(),
        )
    )
    return results


def _resolve_arr_path(project_dir: Path, arr_arg: str) -> Path:
    p = Path(arr_arg)
    if p.exists():
        return p
    arr_dir = _ci_dir(project_dir, "arrangements")
    if arr_dir is not None:
        found = find_file_ci(arr_dir, arr_arg)
        if found is not None:
            return found
        if not arr_arg.lower().endswith(".json"):
            found = find_file_ci(arr_dir, f"{arr_arg}.json")
            if found is not None:
                return found
    return p


def _format_leaderboard(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No arrangements found."
    n_samples = rows[0].get("sample_count", 0)
    lines = [
        f"Music Fyujon Leaderboard ({len(rows)} arrangements, calibration samples: {n_samples})",
        "-" * 116,
        f"{'#':>2}  {'Project':<34} {'Arrangement':<16} {'Cal':>5} {'Math':>5} {'Hum':>5}  "
        f"{'Cnt':>4} {'Sem':>4} {'Ovl':>4} {'VFd':>4} {'Hrm':>4} {'Tmp':>4} {'Low':>4} {'Voc':>4} {'Ext':>4} {'Arc':>4}",
        "-" * 116,
    ]
    for idx, r in enumerate(rows, start=1):
        sub = r["sub_scores"]
        hum_str = f"{r['human_grade']:5.2f}" if r["human_grade"] is not None else "    -"
        lines.append(
            f"{idx:>2}  {r['project_slug']:<34} {r['arrangement_id']:<16} "
            f"{r['calibrated_score']:5.2f} {r['math_score']:5.2f} {hum_str}  "
            f"{sub['continuity']:4.2f} {sub['seam_smoothness']:4.2f} {sub['overlap_richness']:4.2f} "
            f"{sub['no_v_fades']:4.2f} {sub['harmony_lock']:4.2f} {sub['tempo_fit']:4.2f} "
            f"{sub['low_end_cleanliness']:4.2f} {sub['vocal_clarity']:4.2f} "
            f"{sub['external_stem_bonus']:4.2f} {sub['energy_arc']:4.2f}"
        )
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon math + human-reinforced mashup scorecard")
    parser.add_argument("slug", nargs="?", help="Project slug inside projects/")
    parser.add_argument("arr_path", nargs="?", help="Path or filename of arrangement JSON")
    parser.add_argument("--grade", type=float, default=None, help="Record a human grade (0..10)")
    parser.add_argument("--notes", default="", help="Optional producer notes for --grade")
    parser.add_argument("--leaderboard", action="store_true", help="Score and rank all arrangements")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    if args.leaderboard:
        rows = build_leaderboard()
        if args.json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))
        else:
            print(_format_leaderboard(rows))
        return 0

    if not args.slug or not args.arr_path:
        parser.error("Provide `<slug> <arr_path>` or `--leaderboard`.")

    resolved_slug = resolve_project_slug(args.slug)
    project_dir = PROJECTS_DIR / resolved_slug
    if not project_dir.exists():
        print(f"ERROR: Project directory not found: {project_dir}", file=sys.stderr)
        return 1

    arr_file = _resolve_arr_path(project_dir, args.arr_path)
    if not arr_file.exists():
        print(f"ERROR: Arrangement JSON not found: {arr_file}", file=sys.stderr)
        return 1

    if args.grade is not None:
        result = record_human_grade(project_dir, arr_file, human_grade=args.grade, notes=args.notes)
    else:
        result = score_arrangement(project_dir, arr_file)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Project:     {result['project_slug']}")
        print(f"Arrangement: {result['arrangement_id']}")
        print(f"Calibrated:  {result['calibrated_score']:.2f} / 10 (samples: {result['sample_count']})")
        print(f"Math score:  {result['math_score']:.2f} / 10")
        if result["human_grade"] is not None:
            note_part = f" — {result['human_notes']}" if result["human_notes"] else ""
            print(f"Human grade: {result['human_grade']:.2f} / 10{note_part}")
        print("Sub-scores:")
        for k in FEATURE_ORDER:
            print(f"  {k:<22} {result['sub_scores'][k]:.4f}  (w={result['weights'][k]:+.4f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
