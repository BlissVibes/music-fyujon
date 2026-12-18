"""Music Fyujon — Baseline Snapshot & User Edit-Diff Learning Tracker.

Whenever the user saves edits to an arrangement in the Web Studio, this module:
1. Preserves an immutable baseline snapshot of the AI's original arrangement
   under `projects/<slug>/training/baselines/<arr_id>.baseline.json`.
2. Computes a structured diff between the baseline and the user's edited version
   (deletions, additions, disables, parked clips, moves, trims/stretches, gain/fade/keyframe tweaks).
3. Logs the diff to `projects/<slug>/training/edit_diffs.jsonl` AND a compact
   summary to `benchmarks/user_edit_preferences.jsonl` for future AI prompts & DPO training.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src import REPO_ROOT

GLOBAL_EDIT_PREFS_PATH = REPO_ROOT / "benchmarks" / "user_edit_preferences.jsonl"
_EDIT_IO_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_child_ci(parent: Path, target_name: str, *, want_dir: Optional[bool] = None) -> Optional[Path]:
    if not parent.exists() or not parent.is_dir():
        return None
    needle = target_name.lower()
    for entry in parent.iterdir():
        if entry.name.lower() == needle:
            if want_dir is True and not entry.is_dir():
                continue
            if want_dir is False and not entry.is_file():
                continue
            return entry
    return None


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
        return v if v == v else default
    except Exception:
        return default


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _EDIT_IO_LOCK:
        with path.open("a", encoding="utf-8") as f:
            f.write(line)


def ensure_baseline_snapshot(
    project_dir: Path,
    arr_id: str,
    pre_edit_arrangement: dict[str, Any],
) -> Path:
    """Write `<arr_id>.baseline.json` under `projects/<slug>/training/baselines/` once (never overwrites)."""
    training_dir = _find_child_ci(project_dir, "training", want_dir=True) or (project_dir / "training")
    baselines_dir = _find_child_ci(training_dir, "baselines", want_dir=True) or (training_dir / "baselines")
    baselines_dir.mkdir(parents=True, exist_ok=True)

    target_name = f"{arr_id}.baseline.json"
    existing = _find_child_ci(baselines_dir, target_name, want_dir=False)
    if existing is not None:
        return existing

    out_path = baselines_dir / target_name
    tmp_path = baselines_dir / f".{target_name}.tmp"
    tmp_path.write_text(json.dumps(pre_edit_arrangement, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(out_path)
    return out_path


def _norm_clip_map(arr: dict[str, Any], field: str = "clips") -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    items = arr.get(field) or []
    for idx, c in enumerate(items):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("clip_id") or f"__idx_{idx}").strip().lower()
        out[cid] = c
    return out


def compute_arrangement_diff(baseline: dict[str, Any], edited: dict[str, Any]) -> dict[str, Any]:
    """Compute a structured producer-level diff between a baseline arrangement and an edited one."""
    base_clips = _norm_clip_map(baseline, "clips")
    edit_clips = _norm_clip_map(edited, "clips")
    edit_parked = _norm_clip_map(edited, "parked_clips")
    base_parked = _norm_clip_map(baseline, "parked_clips")

    clips_deleted: list[dict[str, Any]] = []
    clips_added: list[dict[str, Any]] = []
    clips_disabled: list[dict[str, Any]] = []
    clips_parked: list[dict[str, Any]] = []
    clips_moved: list[dict[str, Any]] = []
    clips_trimmed_or_stretched: list[dict[str, Any]] = []
    gain_changes: list[dict[str, Any]] = []
    fade_changes: list[dict[str, Any]] = []
    gain_curve_changes: list[dict[str, Any]] = []
    master_changes: dict[str, dict[str, Any]] = {}

    vocal_deltas: list[float] = []
    backing_deltas: list[float] = []

    # Master diffs
    base_m = baseline.get("master") if isinstance(baseline.get("master"), dict) else {}
    edit_m = edited.get("master") if isinstance(edited.get("master"), dict) else {}
    for mk in ("bpm", "key", "camelot", "total_bars"):
        bv, ev = base_m.get(mk), edit_m.get(mk)
        if bv != ev and (bv is not None or ev is not None):
            master_changes[mk] = {"from": bv, "to": ev}

    # Deleted or parked
    for cid, bc in base_clips.items():
        if cid in edit_clips:
            continue
        stem = str(bc.get("stem") or "").strip().lower()
        track_id = str(bc.get("track_id") or "").strip()
        info = {"clip_id": bc.get("clip_id", cid), "track_id": track_id, "stem": stem}
        if cid in edit_parked:
            clips_parked.append(info)
        else:
            clips_deleted.append(info)

    # Newly parked clips that were added straight into parked_clips
    for cid, pc in edit_parked.items():
        if cid not in base_clips and cid not in base_parked:
            clips_parked.append(
                {
                    "clip_id": pc.get("clip_id", cid),
                    "track_id": str(pc.get("track_id") or "").strip(),
                    "stem": str(pc.get("stem") or "").strip().lower(),
                }
            )

    # Added clips
    for cid, ec in edit_clips.items():
        if cid not in base_clips:
            clips_added.append(
                {
                    "clip_id": ec.get("clip_id", cid),
                    "track_id": str(ec.get("track_id") or "").strip(),
                    "stem": str(ec.get("stem") or "").strip().lower(),
                    "timeline_start_bar": _safe_float(ec.get("timeline_start_bar")),
                    "timeline_duration_bars": _safe_float(ec.get("timeline_duration_bars")),
                }
            )

    # Modified clips
    for cid, bc in base_clips.items():
        ec = edit_clips.get(cid)
        if ec is None:
            continue
        label_id = bc.get("clip_id", cid)
        stem = str(ec.get("stem") or bc.get("stem") or "").strip().lower()
        track_id = str(ec.get("track_id") or bc.get("track_id") or "").strip()

        b_dis = bool(bc.get("disabled", False))
        e_dis = bool(ec.get("disabled", False))
        if b_dis != e_dis:
            clips_disabled.append(
                {"clip_id": label_id, "track_id": track_id, "stem": stem, "disabled": e_dis}
            )

        b_start = _safe_float(bc.get("timeline_start_bar"))
        e_start = _safe_float(ec.get("timeline_start_bar"))
        b_dur = _safe_float(bc.get("timeline_duration_bars"))
        e_dur = _safe_float(ec.get("timeline_duration_bars"))
        b_ss = _safe_float(bc.get("source_start_sec"))
        e_ss = _safe_float(ec.get("source_start_sec"))
        b_se = _safe_float(bc.get("source_end_sec"))
        e_se = _safe_float(ec.get("source_end_sec"))
        b_sm = str(bc.get("stretch_mode") or "normal").strip().lower()
        e_sm = str(ec.get("stretch_mode") or "normal").strip().lower()

        if abs(e_start - b_start) > 0.01 and abs(e_dur - b_dur) <= 0.01 and abs(e_ss - b_ss) <= 0.02 and abs(e_se - b_se) <= 0.02:
            clips_moved.append(
                {"clip_id": label_id, "track_id": track_id, "stem": stem, "from_bar": round(b_start, 3), "to_bar": round(e_start, 3)}
            )
        elif abs(e_dur - b_dur) > 0.01 or abs(e_ss - b_ss) > 0.02 or abs(e_se - b_se) > 0.02 or b_sm != e_sm:
            clips_trimmed_or_stretched.append(
                {
                    "clip_id": label_id,
                    "track_id": track_id,
                    "stem": stem,
                    "from_dur_bars": round(b_dur, 3),
                    "to_dur_bars": round(e_dur, 3),
                    "from_src": [round(b_ss, 3), round(b_se, 3)],
                    "to_src": [round(e_ss, 3), round(e_se, 3)],
                    "stretch_mode": e_sm,
                }
            )

        b_gain = _safe_float(bc.get("gain_db"))
        e_gain = _safe_float(ec.get("gain_db"))
        if abs(e_gain - b_gain) >= 0.25:
            delta = round(e_gain - b_gain, 2)
            gain_changes.append(
                {"clip_id": label_id, "track_id": track_id, "stem": stem, "from_db": round(b_gain, 2), "to_db": round(e_gain, 2), "delta_db": delta}
            )
            if "vocal" in stem:
                vocal_deltas.append(delta)
            else:
                backing_deltas.append(delta)

        b_fi = _safe_float(bc.get("fade_in_beats"))
        e_fi = _safe_float(ec.get("fade_in_beats"))
        b_fo = _safe_float(bc.get("fade_out_beats"))
        e_fo = _safe_float(ec.get("fade_out_beats"))
        if abs(e_fi - b_fi) >= 0.05 or abs(e_fo - b_fo) >= 0.05:
            fade_changes.append(
                {
                    "clip_id": label_id,
                    "track_id": track_id,
                    "stem": stem,
                    "from_fade": [round(b_fi, 2), round(b_fo, 2)],
                    "to_fade": [round(e_fi, 2), round(e_fo, 2)],
                }
            )

        b_gc = bc.get("gain_curve") or []
        e_gc = ec.get("gain_curve") or []
        if json.dumps(b_gc, sort_keys=True) != json.dumps(e_gc, sort_keys=True):
            gain_curve_changes.append(
                {"clip_id": label_id, "track_id": track_id, "stem": stem, "from_points": len(b_gc), "to_points": len(e_gc)}
            )

    avg_vocal_delta = round(sum(vocal_deltas) / len(vocal_deltas), 2) if vocal_deltas else None
    avg_backing_delta = round(sum(backing_deltas) / len(backing_deltas), 2) if backing_deltas else None

    counts = {
        "deleted": len(clips_deleted),
        "added": len(clips_added),
        "disabled": len(clips_disabled),
        "parked": len(clips_parked),
        "moved": len(clips_moved),
        "trimmed_or_stretched": len(clips_trimmed_or_stretched),
        "gain_changes": len(gain_changes),
        "fade_changes": len(fade_changes),
        "gain_curve_changes": len(gain_curve_changes),
        "master_changes": len(master_changes),
    }
    total_changes = sum(counts.values())

    bullets: list[str] = []
    if avg_vocal_delta is not None:
        verb = "Raised" if avg_vocal_delta >= 0 else "Lowered"
        bullets.append(f"{verb} vocals by avg {avg_vocal_delta:+.1f} dB ({len(vocal_deltas)} clip(s))")
    if avg_backing_delta is not None:
        verb = "Raised" if avg_backing_delta >= 0 else "Lowered"
        bullets.append(f"{verb} backing stems by avg {avg_backing_delta:+.1f} dB ({len(backing_deltas)} clip(s))")
    if clips_disabled:
        stems_str = ", ".join(sorted({c["stem"] for c in clips_disabled if c["stem"]})) or "mixed"
        bullets.append(f"Disabled/toggled {len(clips_disabled)} clip(s) (e.g. {stems_str})")
    if clips_parked:
        bullets.append(f"Parked {len(clips_parked)} clip(s) into song bin")
    if clips_deleted:
        bullets.append(f"Deleted {len(clips_deleted)} clip(s)")
    if clips_added:
        bullets.append(f"Added {len(clips_added)} clip(s)")
    if clips_moved:
        bullets.append(f"Shifted timeline position on {len(clips_moved)} clip(s)")
    if clips_trimmed_or_stretched:
        bullets.append(f"Trimmed/stretched {len(clips_trimmed_or_stretched)} clip edge(s)")
    if fade_changes:
        bullets.append(f"Adjusted fades on {len(fade_changes)} clip(s)")
    if gain_curve_changes:
        bullets.append(f"Edited volume keyframes on {len(gain_curve_changes)} clip(s)")
    if master_changes:
        bullets.append("Updated master settings: " + ", ".join(sorted(master_changes.keys())))

    return {
        "total_changes": total_changes,
        "counts": counts,
        "avg_vocal_gain_delta_db": avg_vocal_delta,
        "avg_backing_gain_delta_db": avg_backing_delta,
        "summary_bullets": bullets,
        "master_changes": master_changes,
        "clips_deleted": clips_deleted,
        "clips_added": clips_added,
        "clips_disabled": clips_disabled,
        "clips_parked": clips_parked,
        "clips_moved": clips_moved,
        "clips_trimmed_or_stretched": clips_trimmed_or_stretched,
        "gain_changes": gain_changes,
        "fade_changes": fade_changes,
        "gain_curve_changes": gain_curve_changes,
    }


def record_user_edit(
    project_dir: Path,
    arr_id: str,
    pre_edit_arrangement: Optional[dict[str, Any]],
    edited_arrangement: dict[str, Any],
    global_log_path: Path = GLOBAL_EDIT_PREFS_PATH,
) -> Optional[dict[str, Any]]:
    """Snapshot baseline on first save, diff against it, and append changes to per-project & global JSONL logs."""
    if not isinstance(edited_arrangement, dict):
        return None

    baseline_path: Optional[Path] = None
    if isinstance(pre_edit_arrangement, dict):
        baseline_path = ensure_baseline_snapshot(project_dir, arr_id, pre_edit_arrangement)
    else:
        training_dir = _find_child_ci(project_dir, "training", want_dir=True)
        baselines_dir = _find_child_ci(training_dir, "baselines", want_dir=True) if training_dir else None
        if baselines_dir:
            baseline_path = _find_child_ci(baselines_dir, f"{arr_id}.baseline.json", want_dir=False)

    if baseline_path is None or not baseline_path.exists():
        return None

    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except Exception:
        return None

    diff = compute_arrangement_diff(baseline, edited_arrangement)
    if diff["total_changes"] <= 0:
        return diff

    gen = edited_arrangement.get("generator") if isinstance(edited_arrangement.get("generator"), dict) else {}
    now = _utc_now()
    project_log = project_dir / "training" / "edit_diffs.jsonl"

    _append_jsonl(
        project_log,
        {
            "timestamp": now,
            "project_slug": project_dir.name,
            "arrangement_id": arr_id,
            "provider": str(gen.get("provider") or "unknown").lower(),
            "model": str(gen.get("model") or "unknown"),
            "baseline_path": str(baseline_path),
            "diff": diff,
        },
    )
    _append_jsonl(
        global_log_path,
        {
            "timestamp": now,
            "project_slug": project_dir.name,
            "arrangement_id": arr_id,
            "provider": str(gen.get("provider") or "unknown").lower(),
            "total_changes": diff["total_changes"],
            "avg_vocal_gain_delta_db": diff["avg_vocal_gain_delta_db"],
            "avg_backing_gain_delta_db": diff["avg_backing_gain_delta_db"],
            "summary_bullets": diff["summary_bullets"],
        },
    )
    return diff


def format_learned_edit_habits(
    max_entries: int = 8,
    global_log_path: Path = GLOBAL_EDIT_PREFS_PATH,
) -> str:
    """Format recent user edit-diff habits into a compact prompt section for AI arrangers."""
    if not global_log_path.exists():
        return ""
    rows: list[dict[str, Any]] = []
    try:
        for line in global_log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
            except Exception:
                continue
    except Exception:
        return ""

    if not rows:
        return ""

    recent = rows[-max_entries:]
    voc = [float(r["avg_vocal_gain_delta_db"]) for r in recent if r.get("avg_vocal_gain_delta_db") is not None]
    bak = [float(r["avg_backing_gain_delta_db"]) for r in recent if r.get("avg_backing_gain_delta_db") is not None]

    lines = [
        "## Learned User Edit Habits (How the User Consistently Tweaks Your Baselines)",
        "Bias your arrangement toward these proven user adjustments:",
    ]
    if voc:
        lines.append(f"- **Overall vocal gain preference:** avg `{sum(voc)/len(voc):+.2f} dB` relative to prior baselines ({len(voc)} edit session(s)).")
    if bak:
        lines.append(f"- **Overall backing gain preference:** avg `{sum(bak)/len(bak):+.2f} dB` relative to prior baselines ({len(bak)} edit session(s)).")
    for r in recent[-5:]:
        bullets = r.get("summary_bullets") or []
        if bullets:
            lines.append(f"- `{r.get('project_slug')}/{r.get('arrangement_id')}`: " + "; ".join(bullets[:4]))
    lines.append("")
    return "\n".join(lines)
