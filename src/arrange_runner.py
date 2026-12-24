"""Music Fyujon — AI Arranger Prompt Packet Builder, Schema Validator & Runner.

Combines `prompts/ARRANGER_PLAYBOOK.md` (if present), `schemas/arrangement.schema.json`,
`projects/<slug>/analysis.json`, user creative notes / pinned moments, and optional
Round-2+ multimodal audition audio + waveform/spectrogram PNG diagnostics into a
self-contained prompt packet `projects/<slug>/prompts/brief_v<N>.md`.

Supports:
- `--provider export`: writes prompt packet for Gemini / ChatGPT Web / manual paste
- `--provider chatgpt`: invokes `codex exec` cleanly (gracefully reporting if `codex login` is needed)
- `--validate <file>`: validates any arrangement JSON against `arrangement.schema.json` + semantic checks
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

import jsonschema

from src import (
    PROMPTS_DIR,
    REPO_ROOT,
    SCHEMAS_DIR,
    ci_equals,
    ensure_project_dirs,
    load_json,
    resolve_project_slug,
    save_json,
    slugify,
)

DEFAULT_CODEX_MODEL = "gpt-6.3-astra"

DEFAULT_PLAYBOOK = """# Music Fyujon — AI Mashup Arranger Guidelines

You are an expert DJ, mashup producer, and music director. Your job is to turn the
provided multi-track `analysis.json` into a cohesive, musical, bar-aligned mashup
or DJ-set remix strictly conforming to `arrangement.schema.json`.

## Core Musical Rules
1. **Harmonic Lock**: Keep pitch shifts within ±3 semitones whenever possible. Use the
   `mashability_matrix` to pick a shared `master.key` and `master.camelot`.
2. **Tempo Strategy**:
   - `<= 8%` BPM gap: direct lock at midpoint or primary track BPM.
   - `8%–16%`: midpoint stretch or formant-preserved vocals over groove.
   - `> 16%`: use half-time/double-time (`stretch_mode`) or DJ-style breakdown/bridge transitions.
3. **Never Clash Two Basslines or Two Busy Vocals**:
   - Only one track should carry the primary low-end (`bass` / `instrumental`) per bar range
     unless you explicitly apply `filter.highpass_hz >= 140` on the secondary track.
   - Check `vocal_windows` and per-bar `vocal_activity`! Call-and-response vocal alternation
     or layering one track's vocals over the other track's instrumental/drums works best.
4. **Bar Alignment & Phrasing**:
   - Place clips on clean musical bar boundaries (multiples of 4 or 8 bars for sections).
   - Use `fade_in_beats`, `fade_out_beats`, and short `loop: true` vocal/instrumental hooks
     for builds and transitions.
5. **Music Video Sync (`visual_priority` & `visual_mode`)**:
   - Give active lead `vocals` clips `visual_priority: 9` or `10` so lip-synced video takes focus.
   - Use `visual_mode: "split_screen"` during deliberate dual-vocal hook overlaps.
6. **Strict JSON Output**:
   - Return ONLY valid JSON matching `arrangement.schema.json` (no surrounding prose).
"""


DEFAULT_EXTERNAL_CONFIDENCE = 0.25

COMPACT_ASTRA_PLAYBOOK = """# Music Fyujon — Compact Arranger Rules (v0.2.0)

Build a cohesive, club/radio-grade mashup JSON conforming to `arrangement.schema.json` (`schema_version: "0.2.0"`).
- **Clip count & phrasing**: Target **18–36 cohesive musical clips** (4–16+ bar phrases aligned to 4/8/16-bar hypermeasures). NEVER chop into choppy 2-bar micro-samples. Respect pickup notes (`timeline_start_bar: 15.5/15.75` so accented words hit `16.0`).
- **Tempo & chunk stretch**: Use `stretch_mode: "fit_to_clip"` (Rubber Band R3, formant-preserved) to warp `[source_start_sec, source_end_sec]` onto `timeline_duration_bars` cleanly for continuous blends (transparent ≤±8%, solid ±8%–±28%). For >±30% gaps use `metric_4_3`, `half_time`/`double_time`, or overlapping `tempo_automation` ramps.
- **Harmony & pitch**: Keep lead vocal shifts within **±3 semitones** (`0/±1/±2` ideal; never `±4+` on continuous lead vocals). Camelot exact (`XA+XA`), relative (`XA+XB`), or adjacent (`XA+(X±1)A` at `0 st`). Never overlay tracks 1 semitone apart unshifted. Drums stay unpitched.
- **Frequency pockets & gain**:
  - Lead `vocals`: `0.0 to +1.5 dB`, `eq.highpass_hz: 100–130`. Max **1** dense lead vocal per bar (use 2–4 bar call-and-response or brief breath-gap ad-libs).
  - Primary `drums`: `0.0 to -1.0 dB`. Max **1** full kick/snare kit.
  - Primary `bass`: `0.0 to -1.5 dB`. **NEVER overlap two sub-basslines (<120 Hz).**
  - Secondary `drums`/`full`: `-3 to -6 dB`, mandatory `eq.highpass_hz: 160–250`.
  - Backing `other`/`guitar`/`piano` under vocals: `-3 to -6 dB`, optional HPF `140–200` / LPF `3200–5000`.
  - Teases/swells/bridges: `-2 to -4.5 dB`, HPF `300–900` or LPF `800–1800`.
- **Continuous overlapping blends (ZERO dropouts/cliffs)**:
  - **NEVER end all Track A stems and start all Track B stems on the same bar.** Stagger **2–8 bar crossfade overlaps** across EVERY section boundary so ≥1 rhythmic or harmonic stem always bridges across.
  - Zero empty interior bars. No `fade_out_beats: 0` on sustained stems unless `hard_cut: true` (at most **1** pre-drop breath in the whole song).
  - Beds/pads/risers: `fade_in_beats: 4–8`, `fade_out_beats: 4–8`.
  - Vocal exits: `fade_out_beats: 0.5–2.0`, `fx.echo_out_beats: 2–4`, `fx.reverb_send: 0.15–0.30`.
  - Use `gain_curve` keyframes (`[{"bar_offset": 0, "gain_db": -12}, {"bar_offset": 2, "gain_db": 0}]`) for swells and ducking (`-3 to -5 dB` under lead vocals).
- **Arc & stems**: Sculpt Intro (0.30–0.45) → Tease (0.45–0.60) → Lock-In (0.60–0.72) → Chorus 1 (0.85–0.95) → Breakdown/Swap (0.30–0.50) → Climax (0.92–1.00) → Outro (0.20–0.38). Set `stem_source: "external_found"` ONLY for verified external stems listed below (`confidence >= 0.25`); all others `"separated"`. Set `visual_priority: 9–10` on lead vocals, `6–7` on riffs, `3–5` on rhythm; `split_screen` only for brief dual-vocal hooks.
- **Output**: Return ONLY valid JSON matching `arrangement.schema.json` (no surrounding prose)."""


def _compact_analysis_for_prompt(analysis: dict[str, Any]) -> dict[str, Any]:
    """Keep all musical signal (sections, 4-bar anchors, vocal windows, mashability) while trimming per-bar bloat."""
    compact = {
        "schema_version": analysis.get("schema_version", "0.1.0"),
        "project_slug": analysis.get("project_slug"),
        "project_name": analysis.get("project_name"),
        "mashability_matrix": analysis.get("mashability_matrix", []),
        "pinned_moments": analysis.get("pinned_moments", []),
        "tracks": [],
    }
    for t in analysis.get("tracks", []):
        t_copy = dict(t)
        beats = t_copy.get("beats_sec") or []
        downbeats = t_copy.get("downbeats_sec") or []
        t_copy["beat_count"] = len(beats)
        t_copy["downbeat_count"] = len(downbeats)
        t_copy["first_downbeats_sec"] = [round(float(x), 3) for x in downbeats[:16]]
        t_copy.pop("beats_sec", None)
        t_copy.pop("downbeats_sec", None)

        bars = t_copy.pop("bars", None) or []
        t_copy["bar_count"] = len(bars)
        anchors: list[list[float]] = []
        for idx, b in enumerate(bars):
            if idx % 4 == 0 or idx == len(bars) - 1:
                if isinstance(b, dict):
                    sec = b.get("start_sec", b.get("start", 0.0))
                else:
                    sec = b
                anchors.append([idx, round(float(sec), 3)])
        t_copy["bar_starts_every_4_sec"] = anchors
        t_copy["bar_grid_note"] = (
            "4-bar anchors [bar_idx, start_sec]; interpolate linearly or use bar_0 + idx*(240/bpm) for intermediate bars."
        )
        compact["tracks"].append(t_copy)
    return compact


def _strip_schema_descriptions(obj: Any) -> Any:
    """Recursively strip verbose prose metadata keys from JSON schema while keeping validation rules intact."""
    if isinstance(obj, dict):
        return {
            k: _strip_schema_descriptions(v)
            for k, v in obj.items()
            if k not in ("description", "title", "$comment")
        }
    if isinstance(obj, list):
        return [_strip_schema_descriptions(item) for item in obj]
    return obj


def _minify_schema_for_prompt(schema_text: str) -> str:
    """Return a compact, single-line JSON schema string for prompt packets."""
    try:
        parsed = json.loads(schema_text)
        stripped = _strip_schema_descriptions(parsed)
        return json.dumps(stripped, separators=(",", ":"), ensure_ascii=False)
    except Exception:
        return schema_text.strip()


def _collect_external_stems_summary(
    stems_dir: Path,
    min_confidence: float = DEFAULT_EXTERNAL_CONFIDENCE,
) -> str:
    """Scan `stems/*/external/external_manifest.json` case-insensitively and format an upfront stem availability table."""
    if not stems_dir.exists() or not stems_dir.is_dir():
        return ""

    eligible_rows: list[str] = []
    low_conf_rows: list[str] = []
    for track_dir in sorted(stems_dir.iterdir(), key=lambda p: p.name.lower()):
        if not track_dir.is_dir() or track_dir.name.startswith("_"):
            continue
        ext_dir = next(
            (d for d in track_dir.iterdir() if d.is_dir() and d.name.lower() == "external"),
            None,
        )
        if ext_dir is None:
            continue
        manifest_path = next(
            (f for f in ext_dir.iterdir() if f.is_file() and f.name.lower() == "external_manifest.json"),
            None,
        )
        if manifest_path is None:
            continue
        try:
            manifest = load_json(manifest_path)
        except Exception:
            continue

        track_id = str(manifest.get("track_id") or track_dir.name).strip()
        for item in manifest.get("kept") or []:
            if not isinstance(item, dict):
                continue
            stem_type = str(item.get("stem_type") or "").strip().lower()
            conf = float(item.get("confidence") or 0.0)
            offset_sec = float(item.get("offset_sec") or 0.0)
            yt_id = str(item.get("youtube_id") or "").strip()
            src_info = f" (`{yt_id}`, offset `{offset_sec:+.3f}s`)" if yt_id else f" (offset `{offset_sec:+.3f}s`)"
            if conf >= min_confidence:
                eligible_rows.append(
                    f"- **`{track_id}` / `{stem_type}`**: confidence `{conf:.4f}`{src_info} -> set `\"stem_source\": \"external_found\"`"
                )
            else:
                low_conf_rows.append(
                    f"- `{track_id}` / `{stem_type}`: confidence `{conf:.4f}` (< `{min_confidence:.2f}`) -> keep `\"stem_source\": \"separated\"`"
                )

    if not eligible_rows and not low_conf_rows:
        return ""

    lines = [
        "## Verified External Studio Stems (`external_manifest.json`)",
        f"Use `\"stem_source\": \"external_found\"` ONLY for aligned external stems with confidence `>= {min_confidence:.2f}` (all others remain `\"separated\"`):",
        "",
    ]
    lines.extend(eligible_rows)
    if low_conf_rows:
        if eligible_rows:
            lines.append("")
        lines.extend(low_conf_rows)
    lines.append("")
    return "\n".join(lines)


def validate_arrangement(
    data_or_path: dict[str, Any] | Path | str,
    schema_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Validate an arrangement JSON against `arrangement.schema.json` + musical sanity checks."""
    if isinstance(data_or_path, (str, Path)):
        p = Path(data_or_path)
        if not p.exists():
            return {"valid": False, "errors": [f"File not found: {p}"], "warnings": []}
        try:
            data = load_json(p)
        except Exception as exc:
            return {"valid": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}
    else:
        data = data_or_path

    sp = schema_path or (SCHEMAS_DIR / "arrangement.schema.json")
    errors: list[str] = []
    warnings: list[str] = []

    if sp.exists():
        schema = load_json(sp)
        validator = jsonschema.Draft202012Validator(schema)
        for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
            loc = ".".join(str(x) for x in err.absolute_path) or "<root>"
            errors.append(f"[schema] {loc}: {err.message}")
    else:
        warnings.append(f"Schema file missing at {sp}; ran semantic checks only.")

    # Semantic checks
    track_ids = {str(t.get("track_id", "")).strip().lower() for t in data.get("tracks", []) if isinstance(t, dict)}
    clips = data.get("clips", []) if isinstance(data, dict) else []
    if not clips:
        errors.append("[semantic] Arrangement has zero clips.")

    for idx, c in enumerate(clips):
        if not isinstance(c, dict):
            continue
        cid = c.get("clip_id", f"clip_{idx}")
        tid = str(c.get("track_id", "")).strip().lower()
        if track_ids and tid not in track_ids:
            errors.append(f"[semantic] Clip '{cid}' references unknown track_id '{c.get('track_id')}'.")
        s0 = float(c.get("source_start_sec", 0.0))
        s1 = float(c.get("source_end_sec", 0.0))
        if s1 <= s0:
            errors.append(f"[semantic] Clip '{cid}' has source_end_sec ({s1}) <= source_start_sec ({s0}).")

    # Warn on simultaneous un-filtered cross-track vocals
    vocal_clips = [c for c in clips if isinstance(c, dict) and ci_equals(c.get("stem"), "vocals")]
    for i in range(len(vocal_clips)):
        for j in range(i + 1, len(vocal_clips)):
            a, b = vocal_clips[i], vocal_clips[j]
            if ci_equals(a.get("track_id"), b.get("track_id")):
                continue
            a0, a1 = float(a["timeline_start_bar"]), float(a["timeline_start_bar"]) + float(a["timeline_duration_bars"])
            b0, b1 = float(b["timeline_start_bar"]), float(b["timeline_start_bar"]) + float(b["timeline_duration_bars"])
            if min(a1, b1) > max(a0, b0):
                warnings.append(
                    f"[musical] Overlapping vocals from '{a['track_id']}' and '{b['track_id']}' "
                    f"on bars {max(a0, b0):.1f}-{min(a1, b1):.1f} (ensure intentional duet / split_screen)."
                )

    # Warn on hard section seams where zero clips span across a section boundary
    sections = data.get("sections", []) if isinstance(data, dict) else []
    clip_spans = [
        (float(c["timeline_start_bar"]), float(c["timeline_start_bar"]) + float(c["timeline_duration_bars"]))
        for c in clips
        if isinstance(c, dict)
    ]
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        b = float(sec.get("start_bar", 0.0))
        if b <= 0.0:
            continue
        spanning = any(s0 < b - 0.05 and s1 > b + 0.05 for s0, s1 in clip_spans)
        ending_at_b = any(abs(s1 - b) <= 0.05 for _, s1 in clip_spans)
        starting_at_b = any(abs(s0 - b) <= 0.05 for s0, _ in clip_spans)
        if not spanning and ending_at_b and starting_at_b:
            warnings.append(
                f"[musical] Hard section seam at bar {b:g} ('{sec.get('name', 'section')}'): "
                "zero overlapping stems span across boundary — stagger/overlap clips by 2-4 bars for a smooth blend."
            )

    # Warn on empty interior bars or low cross-track overlap
    if clip_spans:
        total_b = int(round(max(float((data.get("master") or {}).get("total_bars") or 0), max(s1 for _, s1 in clip_spans))))
        empty_bars = 0
        overlap_bars = 0
        for b_idx in range(max(1, total_b)):
            b_mid = b_idx + 0.5
            active_tids = {
                str(c.get("track_id", "")).strip().lower()
                for c in clips
                if isinstance(c, dict)
                and float(c["timeline_start_bar"]) <= b_mid <= float(c["timeline_start_bar"]) + float(c["timeline_duration_bars"])
            }
            if len(active_tids) == 0 and 0 < b_idx < total_b - 1:
                empty_bars += 1
            if len(active_tids) >= 2:
                overlap_bars += 1
        overlap_pct = 100.0 * overlap_bars / float(max(1, total_b))
        if empty_bars > 0:
            warnings.append(f"[musical] Found {empty_bars} empty interior bar(s) with zero active stems.")
        if len(track_ids) >= 2 and overlap_pct < 50.0:
            warnings.append(f"[musical] Low cross-track blend overlap ({overlap_pct:.1f}% of bars < 50%); target >= 70% for continuous blends.")

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


def _discover_audition_artifacts(project_root: Path) -> list[dict[str, str]]:
    """Find rendered audition audio + waveform/spectrogram PNG diagnostics in `renders/auditions/`."""
    aud_dir = project_root / "renders" / "auditions"
    if not aud_dir.exists():
        return []
    grouped: dict[str, dict[str, str]] = {}
    for f in sorted(aud_dir.iterdir()):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext in (".wav", ".mp3", ".png"):
            key = f.stem.lower()
            entry = grouped.setdefault(key, {"name": f.stem})
            entry[ext.lstrip(".")] = str(f)
    return list(grouped.values())


def build_prompt_packet(
    slug: str,
    version: int = 1,
    provider_label: str = "gemini_or_chatgpt",
    creative_notes: str = "",
    pinned_moments: Optional[list[dict[str, Any]]] = None,
    iterate_from: Optional[Path | str] = None,
    feedback: str = "",
    audition_artifacts: Optional[list[dict[str, str] | str]] = None,
    auto_include_auditions: bool = True,
    compact_playbook: bool = False,
    omit_schema: bool = False,
) -> Path:
    """Build `projects/<slug>/prompts/brief_v<N>.md` combining playbook, schema, analysis, and notes."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    root = dirs["root"]

    analysis_path = root / "analysis.json"
    if not analysis_path.exists():
        raise FileNotFoundError(
            f"analysis.json not found at {analysis_path}. Run `python -m src.analyze {clean_slug}` first."
        )
    analysis = load_json(analysis_path)
    compact_analysis = _compact_analysis_for_prompt(analysis)

    if compact_playbook:
        playbook_text = COMPACT_ASTRA_PLAYBOOK
    else:
        playbook_path = PROMPTS_DIR / "ARRANGER_PLAYBOOK.md"
        playbook_text = playbook_path.read_text(encoding="utf-8") if playbook_path.exists() else DEFAULT_PLAYBOOK

    schema_path = SCHEMAS_DIR / "arrangement.schema.json"
    schema_text = schema_path.read_text(encoding="utf-8") if schema_path.exists() else "{}"

    # Merge pinned moments from analysis + explicit args
    all_pinned = list(analysis.get("pinned_moments") or [])
    if pinned_moments:
        all_pinned.extend(pinned_moments)

    # Collect audition diagnostic artifacts (audio + waveform/spectrogram PNGs)
    aud_items: list[dict[str, str]] = []
    if audition_artifacts:
        for item in audition_artifacts:
            if isinstance(item, dict):
                aud_items.append({k: str(v) for k, v in item.items() if v})
            else:
                p = Path(str(item))
                ext = p.suffix.lower().lstrip(".") or "file"
                aud_items.append({"name": p.stem, ext: str(p)})
    elif auto_include_auditions and (iterate_from is not None or feedback):
        aud_items = _discover_audition_artifacts(root)

    sections: list[str] = [
        f"# Music Fyujon — Arrangement Brief v{version} (`{clean_slug}`)",
        "",
        f"- **Project**: {analysis.get('project_name', clean_slug)}",
        f"- **Iteration**: {version}",
        f"- **Target Provider**: {provider_label}",
        "",
        "---",
        "",
        playbook_text.strip(),
        "",
        "---",
        "",
        "## User Creative Direction & Notes",
        creative_notes.strip() if creative_notes.strip() else "_No extra creative constraints; propose your strongest musical mashup._",
        "",
    ]

    if all_pinned:
        sections.extend(
            [
                "## Pinned Moments & Signature Loops",
                "```json",
                json.dumps(all_pinned, indent=2, ensure_ascii=False),
                "```",
                "",
            ]
        )

    if iterate_from is not None:
        prev_p = Path(iterate_from)
        if prev_p.exists():
            try:
                prev_json_compact = json.dumps(load_json(prev_p), separators=(",", ":"), ensure_ascii=False)
            except Exception:
                prev_json_compact = prev_p.read_text(encoding="utf-8").strip()
            sections.extend(
                [
                    "## Round-2+ Refinement Context (Previous Arrangement)",
                    f"Source file: `{prev_p}`",
                    "",
                    "### User / Producer Critique & Requested Surgical Edits",
                    feedback.strip() if feedback.strip() else "_Refine transitions, phrasing, and groove tightnesses while keeping standout hooks._",
                    "",
                    "### Previous Arrangement JSON",
                    "```json",
                    prev_json_compact,
                    "```",
                    "",
                ]
            )
    elif feedback.strip():
        sections.extend(["## Refinement Feedback", feedback.strip(), ""])

    if aud_items:
        sections.extend(
            [
                "## Multimodal Audition Diagnostics (Audio Previews + Waveform/Spectrogram PNGs)",
                "Inspect these bar-range audition renders (listen to the audio clips and examine the stacked waveform + spectrogram PNGs) before applying surgical bar-level edits:",
                "",
            ]
        )
        for idx, item in enumerate(aud_items, start=1):
            label = item.get("name", f"audition_{idx}")
            parts_str = ", ".join(f"{k.upper()}: `{v}`" for k, v in item.items() if k != "name")
            sections.append(f"{idx}. **{label}** — {parts_str}")
        sections.append("")

    ext_summary = _collect_external_stems_summary(dirs["stems"])
    if ext_summary:
        sections.append(ext_summary)

    try:
        from src.edit_tracker import format_learned_edit_habits

        learned_habits = format_learned_edit_habits()
        if learned_habits:
            sections.append(learned_habits)
    except Exception:
        pass

    sections.extend(
        [
            "---",
            "",
            "## Song Analysis Packet (`analysis.json`)",
            "```json",
            json.dumps(compact_analysis, separators=(",", ":"), ensure_ascii=False),
            "```",
            "",
        ]
    )

    if omit_schema:
        sections.extend(
            [
                "---",
                "",
                "## Required Output Contract",
                "Return ONLY a single valid JSON object conforming strictly to the enforced `--output-schema` (`schemas/arrangement.schema.json`, no markdown commentary outside the JSON).",
                "",
            ]
        )
    else:
        sections.extend(
            [
                "---",
                "",
                "## Required Output Contract (`schemas/arrangement.schema.json`)",
                "Return ONLY a single valid JSON object conforming strictly to this schema (no markdown commentary outside the JSON):",
                "```json",
                _minify_schema_for_prompt(schema_text),
                "```",
                "",
            ]
        )

    brief_path = dirs["prompts"] / f"brief_v{version}.md"
    brief_path.write_text("\n".join(sections), encoding="utf-8")
    return brief_path


def _extract_json_from_text(raw: str) -> dict[str, Any]:
    """Extract a JSON object from raw model output (handling markdown code fences)."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Model returned empty output.")

    # Try fenced ```json ... ``` blocks first (case-insensitive)
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    for candidate in reversed(fenced):
        try:
            return json.loads(candidate)
        except Exception:
            continue

    # Try direct parse
    try:
        return json.loads(text)
    except Exception:
        pass

    # Fallback: largest balanced outer {...}
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        return json.loads(text[first : last + 1])

    raise ValueError("Could not extract valid JSON object from model output.")


def check_codex_status() -> dict[str, Any]:
    """Check whether `codex` CLI is installed and logged in."""
    codex_bin = shutil.which("codex")
    if not codex_bin:
        return {
            "installed": False,
            "logged_in": False,
            "message": "Codex CLI (`codex`) is not on PATH. Use `--provider export` or install `@openai/codex`.",
        }
    try:
        proc = subprocess.run(
            [codex_bin, "login", "status"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        lower = combined.lower()
        logged_in = proc.returncode == 0 and (
            "logged in" in lower or "authenticated" in lower or "chatgpt" in lower or "api key" in lower
        ) and "not logged in" not in lower
        return {
            "installed": True,
            "codex_bin": codex_bin,
            "logged_in": logged_in,
            "message": combined or ("Logged in" if logged_in else "Not logged in"),
        }
    except Exception as exc:
        return {
            "installed": True,
            "codex_bin": codex_bin,
            "logged_in": False,
            "message": f"Failed to check codex login status: {exc}",
        }


def run_chatgpt_codex(
    slug: str,
    brief_path: Path,
    version: int = 1,
    model: Optional[str] = None,
    image_paths: Optional[list[Path]] = None,
    timeout_sec: int = 600,
    reasoning_effort: Optional[str] = None,
    output_schema_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Invoke `codex exec` using the user's ChatGPT subscription and save validated arrangement JSON."""
    status = check_codex_status()
    if not status["installed"]:
        return {"ok": False, "needs_login": False, "error": status["message"], "brief_path": str(brief_path)}
    if not status["logged_in"]:
        return {
            "ok": False,
            "needs_login": True,
            "error": (
                "Codex CLI is not authenticated with your ChatGPT subscription yet. "
                "Run `codex login` in PowerShell, verify with `codex login status`, then re-run.\n"
                f"Status output: {status['message']}\n"
                f"Meanwhile, your prompt packet is ready for manual paste at: {brief_path}"
            ),
            "brief_path": str(brief_path),
        }

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    codex_bin = status["codex_bin"]
    effective_model = (model or DEFAULT_CODEX_MODEL).strip() or DEFAULT_CODEX_MODEL
    prompt_text = brief_path.read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="fyujon_codex_") as tmp:
        out_msg_file = Path(tmp) / "last_message.txt"
        cmd = [
            codex_bin,
            "exec",
            "-m",
            effective_model,
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--trust",
            "--skip-git-repo-check",
            "-C",
            str(REPO_ROOT),
            "--output-last-message",
            str(out_msg_file),
        ]
        if output_schema_path is not None and Path(output_schema_path).exists():
            cmd.extend(["--output-schema", str(output_schema_path)])
        if reasoning_effort and reasoning_effort.strip():
            cmd.extend(["-c", f"model_reasoning_effort={reasoning_effort.strip().lower()}"])
        for img in image_paths or []:
            if Path(img).exists():
                cmd.extend(["-i", str(img)])
        # Pass prompt via stdin ("-") to avoid Windows command-line length limits
        cmd.append("-")

        import time as _time
        _t0 = _time.perf_counter()
        proc = subprocess.run(
            cmd,
            input=prompt_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_sec,
            check=False,
        )
        _elapsed = round(_time.perf_counter() - _t0, 2)

        raw_response = ""
        if out_msg_file.exists():
            raw_response = out_msg_file.read_text(encoding="utf-8").strip()
        if not raw_response:
            raw_response = (proc.stdout or "").strip()

        if proc.returncode != 0 and not raw_response:
            stderr_lower = (proc.stderr or "").lower()
            needs_login = "login" in stderr_lower or "auth" in stderr_lower or "unauthorized" in stderr_lower
            err_msg = f"codex exec failed (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()[-1200:]}"
            try:
                from src.logger import log_event

                prompt_bytes = len(prompt_text.encode("utf-8"))
                log_event(
                    "pipeline",
                    "astra_arrange",
                    {
                        "slug": clean_slug,
                        "version": version,
                        "model": effective_model,
                        "reasoning_effort": reasoning_effort,
                        "brief_bytes": prompt_bytes,
                        "est_tokens": prompt_bytes // 4,
                        "elapsed_sec": _elapsed,
                        "ok": False,
                        "needs_login": needs_login,
                        "error": err_msg[:500],
                    },
                    project_dir=dirs["root"],
                )
            except Exception:
                pass
            return {
                "ok": False,
                "needs_login": needs_login,
                "error": err_msg,
                "brief_path": str(brief_path),
            }

    try:
        arr_data = _extract_json_from_text(raw_response)
    except Exception as exc:
        raw_dump = dirs["arrangements"] / f"chatgpt_v{version}_raw.txt"
        raw_dump.write_text(raw_response, encoding="utf-8")
        try:
            from src.logger import log_event

            prompt_bytes = len(prompt_text.encode("utf-8"))
            log_event(
                "pipeline",
                "astra_arrange",
                {
                    "slug": clean_slug,
                    "version": version,
                    "model": effective_model,
                    "reasoning_effort": reasoning_effort,
                    "brief_bytes": prompt_bytes,
                    "est_tokens": prompt_bytes // 4,
                    "elapsed_sec": _elapsed,
                    "ok": False,
                    "error": f"json_parse_error: {exc}",
                },
                project_dir=dirs["root"],
            )
        except Exception:
            pass
        return {
            "ok": False,
            "needs_login": False,
            "error": f"Failed to parse JSON from Codex output ({exc}). Raw response saved to {raw_dump}",
            "brief_path": str(brief_path),
        }

    if not isinstance(arr_data.get("generator"), dict):
        arr_data["generator"] = {"provider": "chatgpt", "model": effective_model}
    else:
        arr_data["generator"]["provider"] = arr_data["generator"].get("provider") or "chatgpt"
        arr_data["generator"]["model"] = effective_model

    arr_out = dirs["arrangements"] / f"chatgpt_v{version}.json"
    save_json(arr_out, arr_data)
    validation = validate_arrangement(arr_data)
    try:
        from src.logger import log_event

        prompt_bytes = len(prompt_text.encode("utf-8"))
        log_event(
            "pipeline",
            "astra_arrange",
            {
                "slug": clean_slug,
                "version": version,
                "model": effective_model,
                "reasoning_effort": reasoning_effort,
                "brief_bytes": prompt_bytes,
                "est_tokens": prompt_bytes // 4,
                "elapsed_sec": _elapsed,
                "ok": validation["valid"],
                "clip_count": len(arr_data.get("clips") or []),
                "errors": validation.get("errors", [])[:10],
                "warnings": validation.get("warnings", [])[:10],
            },
            project_dir=dirs["root"],
        )
    except Exception:
        pass
    return {
        "ok": validation["valid"],
        "needs_login": False,
        "arrangement_path": str(arr_out),
        "brief_path": str(brief_path),
        "validation": validation,
    }


def run_openai_api(
    slug: str,
    brief_path: Path,
    api_key: str,
    version: int = 1,
    model: str = "gpt-5.4",
    reasoning_effort: Optional[str] = "medium",
    timeout_sec: int = 300,
) -> dict[str, Any]:
    """Call the OpenAI Chat Completions API directly with a user-supplied API key."""
    import time as _time
    import urllib.error
    import urllib.request

    key = (api_key or "").strip()
    if not key:
        return {"ok": False, "error": "No OpenAI API key configured in Settings.", "brief_path": str(brief_path)}

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    effective_model = (model or "gpt-5.4").strip() or "gpt-5.4"
    prompt_text = brief_path.read_text(encoding="utf-8")

    def _call(include_effort: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": effective_model,
            "messages": [{"role": "user", "content": prompt_text}],
            "response_format": {"type": "json_object"},
        }
        if include_effort and reasoning_effort and reasoning_effort.strip():
            body["reasoning_effort"] = reasoning_effort.strip().lower()
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    t0 = _time.perf_counter()
    try:
        try:
            resp_json = _call(include_effort=True)
        except urllib.error.HTTPError as http_err:
            err_body = http_err.read().decode("utf-8", errors="replace")
            if http_err.code == 400 and "reasoning_effort" in err_body.lower():
                resp_json = _call(include_effort=False)
            else:
                return {"ok": False, "error": f"OpenAI API HTTP {http_err.code}: {err_body[:400]}", "brief_path": str(brief_path)}
    except Exception as exc:
        return {"ok": False, "error": f"OpenAI API error: {exc}", "brief_path": str(brief_path)}

    elapsed = round(_time.perf_counter() - t0, 2)
    raw_text = ""
    try:
        raw_text = resp_json["choices"][0]["message"]["content"] or ""
    except Exception:
        pass

    try:
        arr_data = _extract_json_from_text(raw_text)
    except Exception as exc:
        raw_dump = dirs["arrangements"] / f"chatgpt_v{version}_raw.txt"
        raw_dump.write_text(raw_text, encoding="utf-8")
        return {"ok": False, "error": f"Failed to parse JSON from OpenAI API ({exc}).", "brief_path": str(brief_path)}

    arr_data["generator"] = {"provider": "chatgpt", "model": effective_model}
    arr_out = dirs["arrangements"] / f"chatgpt_v{version}.json"
    save_json(arr_out, arr_data)
    validation = validate_arrangement(arr_data)
    try:
        from src.logger import log_event

        prompt_bytes = len(prompt_text.encode("utf-8"))
        log_event(
            "pipeline",
            "openai_api_arrange",
            {
                "slug": clean_slug,
                "version": version,
                "model": effective_model,
                "brief_bytes": prompt_bytes,
                "est_tokens": prompt_bytes // 4,
                "elapsed_sec": elapsed,
                "ok": validation["valid"],
                "clip_count": len(arr_data.get("clips") or []),
            },
            project_dir=dirs["root"],
        )
    except Exception:
        pass
    return {"ok": validation["valid"], "arrangement_path": str(arr_out), "brief_path": str(brief_path), "validation": validation}


def run_gemini_api(
    slug: str,
    brief_path: Path,
    api_key: str,
    version: int = 1,
    model: str = "gemini-2.5-pro",
    timeout_sec: int = 300,
) -> dict[str, Any]:
    """Call the Google Gemini API directly with a user-supplied API key."""
    import time as _time
    import urllib.error
    import urllib.parse
    import urllib.request

    key = (api_key or "").strip()
    if not key:
        return {"ok": False, "error": "No Gemini API key configured in Settings.", "brief_path": str(brief_path)}

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    effective_model = (model or "gemini-2.5-pro").strip() or "gemini-2.5-pro"
    prompt_text = brief_path.read_text(encoding="utf-8")

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(effective_model)}:generateContent?key={urllib.parse.quote(key)}"
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = _time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            resp_json = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as http_err:
        err_body = http_err.read().decode("utf-8", errors="replace")
        return {"ok": False, "error": f"Gemini API HTTP {http_err.code}: {err_body[:400]}", "brief_path": str(brief_path)}
    except Exception as exc:
        return {"ok": False, "error": f"Gemini API error: {exc}", "brief_path": str(brief_path)}

    elapsed = round(_time.perf_counter() - t0, 2)
    raw_text = ""
    try:
        parts = resp_json["candidates"][0]["content"]["parts"]
        raw_text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
    except Exception:
        pass

    try:
        arr_data = _extract_json_from_text(raw_text)
    except Exception as exc:
        raw_dump = dirs["arrangements"] / f"gemini_v{version}_raw.txt"
        raw_dump.write_text(raw_text, encoding="utf-8")
        return {"ok": False, "error": f"Failed to parse JSON from Gemini API ({exc}).", "brief_path": str(brief_path)}

    arr_data["generator"] = {"provider": "gemini", "model": effective_model}
    arr_out = dirs["arrangements"] / f"gemini_v{version}.json"
    save_json(arr_out, arr_data)
    validation = validate_arrangement(arr_data)
    try:
        from src.logger import log_event

        prompt_bytes = len(prompt_text.encode("utf-8"))
        log_event(
            "pipeline",
            "gemini_api_arrange",
            {
                "slug": clean_slug,
                "version": version,
                "model": effective_model,
                "brief_bytes": prompt_bytes,
                "est_tokens": prompt_bytes // 4,
                "elapsed_sec": elapsed,
                "ok": validation["valid"],
                "clip_count": len(arr_data.get("clips") or []),
            },
            project_dir=dirs["root"],
        )
    except Exception:
        pass
    return {"ok": validation["valid"], "arrangement_path": str(arr_out), "brief_path": str(brief_path), "validation": validation}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon AI arranger prompt builder, validator & runner")
    parser.add_argument("slug", nargs="?", help="Project slug inside projects/")
    parser.add_argument(
        "--provider",
        choices=["export", "chatgpt"],
        default="export",
        help="'export' builds brief_vN.md for Gemini/manual paste; 'chatgpt' invokes `codex exec`",
    )
    parser.add_argument("--version", type=int, default=1, help="Iteration version number (default: 1)")
    parser.add_argument("--notes", default="", help="Creative direction notes for the AI arranger")
    parser.add_argument("--notes-file", help="Path to a text/markdown file with creative notes")
    parser.add_argument("--iterate-from", help="Path to previous arrangement JSON for Round-2+ refinement")
    parser.add_argument("--feedback", default="", help="Critique / surgical edit instructions for Round-2+")
    parser.add_argument(
        "--audition-files",
        nargs="*",
        help="Optional audition audio/PNG paths to include in the multimodal refinement brief",
    )
    parser.add_argument("--model", help="Optional model override for `codex exec` (e.g. gpt-5.4)")
    parser.add_argument(
        "--reasoning-effort",
        choices=["low", "medium", "high", "xhigh"],
        default=None,
        help="Optional Codex reasoning effort override (e.g. medium for Round-2 polish)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="Subprocess timeout in seconds for codex exec (default: 600)",
    )
    parser.add_argument(
        "--full-prompt",
        action="store_true",
        help="Use full ARRANGER_PLAYBOOK.md instead of compact Astra playbook for chatgpt runs",
    )
    parser.add_argument(
        "--use-output-schema",
        action="store_true",
        help="Pass --output-schema schemas/arrangement.schema.json to codex exec and omit embedded schema from brief",
    )
    parser.add_argument("--validate", help="Validate an existing arrangement JSON file against the schema and exit")
    args = parser.parse_args(argv)

    if args.validate:
        res = validate_arrangement(Path(args.validate))
        if res["valid"]:
            print(f"VALID: {args.validate}")
        else:
            print(f"INVALID: {args.validate}")
            for err in res["errors"]:
                print(f"  ERROR: {err}")
        for warn in res["warnings"]:
            print(f"  WARN:  {warn}")
        return 0 if res["valid"] else 2

    if not args.slug:
        parser.error("Provide `<slug>` unless using `--validate <path>`.")

    notes = args.notes
    if args.notes_file:
        notes = (notes + "\n\n" + Path(args.notes_file).read_text(encoding="utf-8")).strip()

    use_compact = (args.provider == "chatgpt") and (not args.full_prompt)
    schema_path = SCHEMAS_DIR / "arrangement.schema.json"
    use_output_schema = (args.provider == "chatgpt") and args.use_output_schema and schema_path.exists()

    brief = build_prompt_packet(
        slug=args.slug,
        version=args.version,
        provider_label=args.provider,
        creative_notes=notes,
        iterate_from=args.iterate_from,
        feedback=args.feedback,
        audition_artifacts=args.audition_files,
        compact_playbook=use_compact,
        omit_schema=use_output_schema,
    )
    brief_bytes = brief.stat().st_size
    print(f"Wrote arrangement prompt packet: {brief} ({brief_bytes / 1024.0:.1f} KB, ~{int(brief_bytes / 4):,} est. tokens)")

    if args.provider == "export":
        print(
            "Paste this brief into Gemini or ChatGPT Web, save the returned JSON into "
            f"`projects/{slugify(args.slug)}/arrangements/`, and verify with `--validate <path>`."
        )
        return 0

    # Collect PNG diagnostics for multimodal Codex attachment if provided
    pngs = [Path(p) for p in (args.audition_files or []) if Path(p).suffix.lower() == ".png" and Path(p).exists()]
    res = run_chatgpt_codex(
        slug=args.slug,
        brief_path=brief,
        version=args.version,
        model=args.model,
        image_paths=pngs,
        timeout_sec=args.timeout,
        reasoning_effort=args.reasoning_effort,
        output_schema_path=schema_path if use_output_schema else None,
    )
    if not res["ok"]:
        print(f"[arrange_runner] {res.get('error')}")
        if res.get("validation"):
            for err in res["validation"]["errors"]:
                print(f"  ERROR: {err}")
        return 1

    print(f"Saved validated ChatGPT arrangement: {res['arrangement_path']}")
    for warn in res["validation"].get("warnings", []):
        print(f"  WARN: {warn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
