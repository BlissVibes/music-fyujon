"""Music Fyujon — Zero-Token Hill-Climbing Arrangement Polisher.

Performs fast, deterministic surgical mutations directly against an arrangement
JSON in memory, validating every candidate with `validate_arrangement(...)` and
accepting strict improvements under the calibrated scorecard from `src.scoring`.

Never overwrites the input JSON file.
"""

from __future__ import annotations

import argparse
import copy
import math
import random
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from src import (
    PROJECTS_DIR,
    find_file_ci,
    load_json,
    resolve_project_slug,
    save_json,
)
from src.arrange_runner import validate_arrangement
from src.scoring import (
    CALIBRATION_LOG_PATH,
    DEFAULT_EXTERNAL_CONFIDENCE,
    FEATURE_ORDER,
    _ci_dir,
    _load_analysis_cached,
    _local_master_bpm,
    _parse_beats_per_bar,
    compute_calibrated_score,
    extract_features,
    fit_calibrated_weights,
    get_clip_highpass_hz,
    load_eligible_external_stems,
)

_LOW_END_STEMS = frozenset({"bass", "drums"})
_VOCAL_STEMS = frozenset({"vocals"})


def _track_durations(analysis: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for t in analysis.get("tracks") or []:
        if isinstance(t, dict) and t.get("track_id"):
            try:
                out[str(t["track_id"]).strip().lower()] = float(t.get("duration_sec") or 0.0)
            except (TypeError, ValueError):
                continue
    return out


def _enabled_indices(data: dict[str, Any]) -> list[int]:
    idxs: list[int] = []
    for i, c in enumerate(data.get("clips") or []):
        if not isinstance(c, dict) or bool(c.get("disabled", False)):
            continue
        try:
            if float(c.get("timeline_duration_bars") or 0.0) > 0.0:
                idxs.append(i)
        except (TypeError, ValueError):
            continue
    return idxs


def _find_v_fade_mutations(
    data: dict[str, Any],
    track_durs: dict[str, float],
    rng: random.Random,
) -> list[tuple[str, str, Callable[[dict[str, Any]], None]]]:
    clips = data.get("clips") or []
    master = data.get("master") if isinstance(data.get("master"), dict) else {}
    beats_per_bar = _parse_beats_per_bar(master.get("time_signature"))

    by_key: dict[tuple[str, str], list[int]] = {}
    for idx in _enabled_indices(data):
        c = clips[idx]
        key = (
            str(c.get("track_id") or "").strip().lower(),
            str(c.get("stem") or "").strip().lower(),
        )
        by_key.setdefault(key, []).append(idx)

    muts: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
    for group in by_key.values():
        group.sort(key=lambda i: (float(clips[i]["timeline_start_bar"]), float(clips[i]["timeline_duration_bars"])))
        for p in range(len(group)):
            ia = group[p]
            ca = clips[ia]
            a_end = float(ca["timeline_start_bar"]) + float(ca["timeline_duration_bars"])
            for q in range(p + 1, len(group)):
                ib = group[q]
                cb = clips[ib]
                b_start = float(cb["timeline_start_bar"])
                if b_start - a_end > 0.125:
                    break
                if abs(a_end - b_start) <= 0.125:
                    fo = float(ca.get("fade_out_beats") or 0.0)
                    fi = float(cb.get("fade_in_beats") or 0.0)
                    if fo >= 1.0 and fi >= 1.0:
                        tid = str(ca.get("track_id") or "").strip().lower()
                        declick = round(rng.uniform(0.10, 0.15), 3)
                        cid_a = str(ca.get("clip_id") or ia)
                        cid_b = str(cb.get("clip_id") or ib)

                        def _declick(d: dict[str, Any], _ia: int = ia, _ib: int = ib, _dc: float = declick) -> None:
                            d["clips"][_ia]["fade_out_beats"] = _dc
                            d["clips"][_ib]["fade_in_beats"] = _dc

                        muts.append((
                            f"vfade_declick:{cid_a}:{cid_b}",
                            f"De-click V-fade pair ({cid_a} -> {cid_b}) to {declick} beats",
                            _declick,
                        ))

                        # Alternative: overlap clip A by 1-2 bars if source audio allows
                        ov_bars = 1.0
                        s0 = float(ca.get("source_start_sec") or 0.0)
                        s1 = float(ca.get("source_end_sec") or 0.0)
                        dur_a = float(ca["timeline_duration_bars"])
                        local_bpm = _local_master_bpm(master, a_end)
                        extra_sec = ov_bars * beats_per_bar * (60.0 / local_bpm)
                        max_sec = track_durs.get(tid, 0.0)
                        is_loop = bool(ca.get("loop", False))
                        if is_loop or max_sec <= 0.0 or (s1 + extra_sec) <= max_sec:
                            def _overlap(
                                d: dict[str, Any],
                                _ia: int = ia,
                                _ov: float = ov_bars,
                                _ext_sec: float = extra_sec,
                                _loop: bool = is_loop,
                            ) -> None:
                                clip_a = d["clips"][_ia]
                                clip_a["timeline_duration_bars"] = round(float(clip_a["timeline_duration_bars"]) + _ov, 4)
                                if not _loop:
                                    clip_a["source_end_sec"] = round(float(clip_a["source_end_sec"]) + _ext_sec, 3)

                            muts.append((
                                f"vfade_overlap:{cid_a}:{cid_b}",
                                f"Overlap V-fade pair ({cid_a} by +{ov_bars:g} bar over {cid_b})",
                                _overlap,
                            ))

    # If > 4 V-fade pairs exist, single-pair fixes hit the 1.0-clamped plateau of `min(1, v/4)`;
    # offer a single batch de-click mutation so hill-climbing can climb cleanly out of the plateau.
    v_pairs: list[tuple[int, int]] = []
    for group in by_key.values():
        group.sort(key=lambda i: (float(clips[i]["timeline_start_bar"]), float(clips[i]["timeline_duration_bars"])))
        for p in range(len(group)):
            ia = group[p]
            ca = clips[ia]
            a_end = float(ca["timeline_start_bar"]) + float(ca["timeline_duration_bars"])
            for q in range(p + 1, len(group)):
                ib = group[q]
                cb = clips[ib]
                b_start = float(cb["timeline_start_bar"])
                if b_start - a_end > 0.125:
                    break
                if abs(a_end - b_start) <= 0.125:
                    if float(ca.get("fade_out_beats") or 0.0) >= 1.0 and float(cb.get("fade_in_beats") or 0.0) >= 1.0:
                        v_pairs.append((ia, ib))
    if len(v_pairs) >= 4:
        batch_dc = round(rng.uniform(0.10, 0.15), 3)

        def _batch_declick(d: dict[str, Any], _pairs: list[tuple[int, int]] = v_pairs, _dc: float = batch_dc) -> None:
            for ia, ib in _pairs:
                d["clips"][ia]["fade_out_beats"] = _dc
                d["clips"][ib]["fade_in_beats"] = _dc

        muts.append((
            f"vfade_batch_declick:{len(v_pairs)}",
            f"De-click all {len(v_pairs)} V-fade pairs to {batch_dc} beats (clears plateau)",
            _batch_declick,
        ))
    return muts


def _find_seam_mutations(
    data: dict[str, Any],
    track_durs: dict[str, float],
) -> list[tuple[str, str, Callable[[dict[str, Any]], None]]]:
    clips = data.get("clips") or []
    sections = [s for s in (data.get("sections") or []) if isinstance(s, dict)]
    master = data.get("master") if isinstance(data.get("master"), dict) else {}
    beats_per_bar = _parse_beats_per_bar(master.get("time_signature"))
    enabled = _enabled_indices(data)
    if not sections or not enabled:
        return []

    max_end = max(float(clips[i]["timeline_start_bar"]) + float(clips[i]["timeline_duration_bars"]) for i in enabled)
    total_bars = max(float(master.get("total_bars") or 0.0), max_end, 1.0)

    boundaries: list[float] = []
    seen: set[float] = set()
    for sec in sections:
        sb = round(float(sec.get("start_bar") or 0.0), 4)
        if 0.05 < sb < total_bars - 0.05 and sb not in seen:
            seen.add(sb)
            boundaries.append(sb)

    muts: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
    for b in boundaries:
        spanning = [
            i for i in enabled
            if float(clips[i]["timeline_start_bar"]) < b - 0.05
            and (float(clips[i]["timeline_start_bar"]) + float(clips[i]["timeline_duration_bars"])) > b + 0.05
        ]
        if len(spanning) >= 2:
            continue

        # Prefer extending clips that end right at `b`
        ending_at_b = [
            i for i in enabled
            if abs((float(clips[i]["timeline_start_bar"]) + float(clips[i]["timeline_duration_bars"])) - b) <= 0.125
        ]
        # Prefer non-vocal stems first (beds/drums bridge seams cleanly)
        ending_at_b.sort(key=lambda i: (1 if str(clips[i].get("stem") or "").lower() == "vocals" else 0, float(clips[i].get("gain_db") or 0.0)))

        for i in ending_at_b[:3]:
            c = clips[i]
            tid = str(c.get("track_id") or "").strip().lower()
            ext_bars = 2.0
            local_bpm = _local_master_bpm(master, b)
            ext_sec = ext_bars * beats_per_bar * (60.0 / local_bpm)
            s1 = float(c.get("source_end_sec") or 0.0)
            max_sec = track_durs.get(tid, 0.0)
            is_loop = bool(c.get("loop", False))
            if not is_loop and max_sec > 0.0 and (s1 + ext_sec) > max_sec:
                ext_bars = 1.0
                ext_sec = ext_bars * beats_per_bar * (60.0 / local_bpm)
                if (s1 + ext_sec) > max_sec:
                    continue
            cid = str(c.get("clip_id") or i)

            def _extend(
                d: dict[str, Any],
                _idx: int = i,
                _eb: float = ext_bars,
                _es: float = ext_sec,
                _loop: bool = is_loop,
            ) -> None:
                clip = d["clips"][_idx]
                new_dur = round(float(clip["timeline_duration_bars"]) + _eb, 4)
                clip["timeline_duration_bars"] = new_dur
                if not _loop:
                    clip["source_end_sec"] = round(float(clip["source_end_sec"]) + _es, 3)
                # Ensure total_bars stays consistent if clip pushes past declared end
                m = d.get("master")
                if isinstance(m, dict) and m.get("total_bars") is not None:
                    clip_end = float(clip["timeline_start_bar"]) + new_dur
                    if clip_end > float(m["total_bars"]):
                        m["total_bars"] = round(clip_end, 4)

            muts.append((
                f"seam_extend:{b:g}:{cid}",
                f"Extend {cid} by +{ext_bars:g} bar(s) across bare seam at bar {b:g}",
                _extend,
            ))
    return muts


def _find_low_end_hpf_mutations(
    data: dict[str, Any],
) -> list[tuple[str, str, Callable[[dict[str, Any]], None]]]:
    clips = data.get("clips") or []
    low_idxs = [
        i for i in _enabled_indices(data)
        if str(clips[i].get("stem") or "").strip().lower() in _LOW_END_STEMS
        and get_clip_highpass_hz(clips[i]) < 120.0
    ]
    if len(low_idxs) < 2:
        return []

    clash_candidates: set[int] = set()
    for p in range(len(low_idxs)):
        ia = low_idxs[p]
        ca = clips[ia]
        ta = str(ca.get("track_id") or "").strip().lower()
        a0 = float(ca["timeline_start_bar"])
        a1 = a0 + float(ca["timeline_duration_bars"])
        for q in range(p + 1, len(low_idxs)):
            ib = low_idxs[q]
            cb = clips[ib]
            tb = str(cb.get("track_id") or "").strip().lower()
            if ta == tb:
                continue
            b0 = float(cb["timeline_start_bar"])
            b1 = b0 + float(cb["timeline_duration_bars"])
            if min(a1, b1) - max(a0, b0) > 0.05:
                ga = float(ca.get("gain_db") or 0.0)
                gb = float(cb.get("gain_db") or 0.0)
                # Prefer high-passing the quieter/secondary overlapping clip
                sa = str(ca.get("stem") or "").strip().lower()
                sb = str(cb.get("stem") or "").strip().lower()
                if ga < gb:
                    clash_candidates.add(ia)
                elif gb < ga:
                    clash_candidates.add(ib)
                elif sa == "drums" and sb == "bass":
                    clash_candidates.add(ia)
                else:
                    clash_candidates.add(ib)

    muts: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
    for i in sorted(clash_candidates):
        cid = str(clips[i].get("clip_id") or i)

        def _hpf(d: dict[str, Any], _idx: int = i) -> None:
            clip = d["clips"][_idx]
            eq = dict(clip.get("eq")) if isinstance(clip.get("eq"), dict) else {}
            eq["highpass_hz"] = 140
            clip["eq"] = eq

        muts.append((
            f"lowend_hpf:{cid}",
            f"Apply eq.highpass_hz=140 on secondary low-end clip {cid}",
            _hpf,
        ))
    return muts


def _find_vocal_gain_mutations(
    data: dict[str, Any],
    rng: random.Random,
) -> list[tuple[str, str, Callable[[dict[str, Any]], None]]]:
    clips = data.get("clips") or []
    v_idxs = [
        i for i in _enabled_indices(data)
        if str(clips[i].get("stem") or "").strip().lower() in _VOCAL_STEMS
    ]
    if not v_idxs:
        return []

    overlapping: set[int] = set()
    secondary_to_duck: set[int] = set()
    for p in range(len(v_idxs)):
        ia = v_idxs[p]
        ca = clips[ia]
        ta = str(ca.get("track_id") or "").strip().lower()
        a0 = float(ca["timeline_start_bar"])
        a1 = a0 + float(ca["timeline_duration_bars"])
        for q in range(p + 1, len(v_idxs)):
            ib = v_idxs[q]
            cb = clips[ib]
            tb = str(cb.get("track_id") or "").strip().lower()
            if ta == tb:
                continue
            b0 = float(cb["timeline_start_bar"])
            b1 = b0 + float(cb["timeline_duration_bars"])
            if min(a1, b1) - max(a0, b0) > 0.05:
                overlapping.add(ia)
                overlapping.add(ib)
                ga = float(ca.get("gain_db") or 0.0)
                gb = float(cb.get("gain_db") or 0.0)
                sec = ia if ga <= gb else ib
                if float(clips[sec].get("gain_db") or 0.0) > -6.0:
                    secondary_to_duck.add(sec)

    muts: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
    for i in sorted(secondary_to_duck):
        c = clips[i]
        cur_g = float(c.get("gain_db") or 0.0)
        duck = round(rng.uniform(1.0, 2.0), 2)
        new_g = round(max(-6.0, cur_g - duck), 2)
        if new_g >= cur_g:
            continue
        cid = str(c.get("clip_id") or i)

        def _duck(d: dict[str, Any], _idx: int = i, _ng: float = new_g) -> None:
            d["clips"][_idx]["gain_db"] = _ng

        muts.append((
            f"vocal_duck:{cid}:{new_g}",
            f"Duck overlapping secondary vocal {cid} ({cur_g:+.2f} -> {new_g:+.2f} dB)",
            _duck,
        ))

    for i in v_idxs:
        if i in overlapping:
            continue
        c = clips[i]
        cur_g = float(c.get("gain_db") or 0.0)
        if cur_g < -3.0:
            lift = round(rng.uniform(1.0, 1.5), 2)
            new_g = round(min(-1.0, cur_g + lift), 2)
            if new_g <= cur_g:
                continue
            cid = str(c.get("clip_id") or i)

            def _lift(d: dict[str, Any], _idx: int = i, _ng: float = new_g) -> None:
                d["clips"][_idx]["gain_db"] = _ng

            muts.append((
                f"vocal_lift:{cid}:{new_g}",
                f"Lift buried solo vocal {cid} ({cur_g:+.2f} -> {new_g:+.2f} dB)",
                _lift,
            ))
    return muts


def _find_external_upgrade_mutations(
    data: dict[str, Any],
    eligible_ext: dict[tuple[str, str], float],
) -> list[tuple[str, str, Callable[[dict[str, Any]], None]]]:
    if not eligible_ext:
        return []
    clips = data.get("clips") or []
    muts: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
    for i in _enabled_indices(data):
        c = clips[i]
        tid = str(c.get("track_id") or "").strip().lower()
        stem = str(c.get("stem") or "").strip().lower()
        src = str(c.get("stem_source") or "separated").strip().lower()
        if src == "external_found":
            continue
        conf = eligible_ext.get((tid, stem))
        if conf is None or conf < DEFAULT_EXTERNAL_CONFIDENCE:
            continue
        cid = str(c.get("clip_id") or i)

        def _upgrade(d: dict[str, Any], _idx: int = i) -> None:
            d["clips"][_idx]["stem_source"] = "external_found"

        muts.append((
            f"ext_upgrade:{cid}",
            f"Upgrade {cid} ({tid}/{stem}, conf={conf:.4f}) to stem_source='external_found'",
            _upgrade,
        ))
    return muts


def polish_arrangement(
    project_dir: Path,
    arr_path: Path,
    steps: int = 60,
    seed: int = 42,
    log_path: Path = CALIBRATION_LOG_PATH,
) -> dict[str, Any]:
    """Run deterministic zero-token hill-climbing polish and return the improved arrangement + report."""
    project_dir = Path(project_dir)
    arr_path = Path(arr_path)
    rng = random.Random(seed)

    current = load_json(arr_path)
    analysis = _load_analysis_cached(project_dir)
    track_durs = _track_durations(analysis)
    eligible_ext = load_eligible_external_stems(project_dir, min_confidence=DEFAULT_EXTERNAL_CONFIDENCE)
    weights, bias, sample_count = fit_calibrated_weights(log_path=log_path)

    start_features = extract_features(project_dir, current)
    start_score = compute_calibrated_score(start_features, weights, bias)
    cur_features = start_features
    cur_score = start_score

    accepted_moves: list[str] = []
    tried_keys: set[str] = set()
    steps_run = 0

    for _ in range(max(0, steps)):
        steps_run += 1
        candidates: list[tuple[str, str, Callable[[dict[str, Any]], None]]] = []
        candidates.extend(_find_v_fade_mutations(current, track_durs, rng))
        candidates.extend(_find_seam_mutations(current, track_durs))
        candidates.extend(_find_low_end_hpf_mutations(current))
        candidates.extend(_find_vocal_gain_mutations(current, rng))
        candidates.extend(_find_external_upgrade_mutations(current, eligible_ext))

        untried = [m for m in candidates if m[0] not in tried_keys]
        if not untried:
            break

        m_key, m_desc, m_fn = rng.choice(untried)
        tried_keys.add(m_key)

        trial = copy.deepcopy(current)
        m_fn(trial)

        # Ensure schema + semantic validity before accepting
        val = validate_arrangement(trial)
        if not val["valid"]:
            continue

        t_features = extract_features(project_dir, trial)
        t_score = compute_calibrated_score(t_features, weights, bias)

        # Use unrounded raw float comparison as tie-breaker inside strict improvement
        raw_cur = sum(float(weights.get(k, 0.0)) * float(cur_features.get(k, 0.0)) for k in FEATURE_ORDER) + float(bias)
        raw_trial = sum(float(weights.get(k, 0.0)) * float(t_features.get(k, 0.0)) for k in FEATURE_ORDER) + float(bias)
        if raw_trial > raw_cur + 1e-7:
            current = trial
            cur_features = t_features
            cur_score = t_score
            accepted_moves.append(f"{m_desc} ({raw_cur * 10.0:.3f} -> {raw_trial * 10.0:.3f})")

    final_val = validate_arrangement(current)
    return {
        "arrangement": current,
        "start_score": start_score,
        "final_score": cur_score,
        "start_features": start_features,
        "final_features": cur_features,
        "steps_run": steps_run,
        "accepted_moves": accepted_moves,
        "sample_count": sample_count,
        "validation": final_val,
    }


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


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon zero-token hill-climbing arrangement polisher")
    parser.add_argument("slug", help="Project slug inside projects/")
    parser.add_argument("arr_path", help="Path or filename of input arrangement JSON")
    parser.add_argument("--steps", type=int, default=60, help="Maximum mutation steps (default: 60)")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed (default: 42)")
    parser.add_argument("--out", help="Output JSON path (defaults to <stem>_polished.json; never overwrites input)")
    parser.add_argument("--render", action="store_true", help="Invoke src.render on the polished arrangement")
    args = parser.parse_args(argv)

    resolved_slug = resolve_project_slug(args.slug)
    project_dir = PROJECTS_DIR / resolved_slug
    if not project_dir.exists():
        print(f"ERROR: Project directory not found: {project_dir}", file=sys.stderr)
        return 1

    in_path = _resolve_arr_path(project_dir, args.arr_path)
    if not in_path.exists():
        print(f"ERROR: Arrangement JSON not found: {in_path}", file=sys.stderr)
        return 1

    out_path = Path(args.out) if args.out else in_path.with_name(f"{in_path.stem}_polished.json")
    if out_path.resolve().as_posix().lower() == in_path.resolve().as_posix().lower():
        print(f"ERROR: Refusing to overwrite input arrangement JSON: {in_path}", file=sys.stderr)
        return 2

    report = polish_arrangement(project_dir, in_path, steps=args.steps, seed=args.seed)
    save_json(out_path, report["arrangement"])

    print(f"Project:       {resolved_slug}")
    print(f"Input:         {in_path}")
    print(f"Output:        {out_path}")
    print(f"Score:         {report['start_score']:.2f} -> {report['final_score']:.2f} (delta {report['final_score'] - report['start_score']:+.2f}, samples: {report['sample_count']})")
    print(f"Steps run:     {report['steps_run']} / {args.steps}")
    print(f"Accepted:      {len(report['accepted_moves'])}")
    print(f"Valid:         {report['validation']['valid']}")

    if report["accepted_moves"]:
        print("Moves:")
        for m in report["accepted_moves"]:
            print(f"  + {m}")

    diffs = [
        (k, report["start_features"][k], report["final_features"][k])
        for k in FEATURE_ORDER
        if abs(report["final_features"][k] - report["start_features"][k]) > 1e-6
    ]
    if diffs:
        print("Feature changes:")
        for k, before, after in diffs:
            print(f"  {k:<22} {before:.4f} -> {after:.4f} ({after - before:+.4f})")

    if args.render:
        cmd = [sys.executable, "-m", "src.render", resolved_slug, str(out_path)]
        print(f"Rendering polished arrangement: {' '.join(cmd)}")
        proc = subprocess.run(cmd, check=False)
        return proc.returncode

    return 0 if report["validation"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
