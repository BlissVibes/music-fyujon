"""Music Fyujon — FastAPI backend for the Live Stem Mixer & Timeline Studio.

Run locally with:
    uvicorn src.api:app --reload --port 8000
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

try:
    from src import find_ffmpeg as _pkg_find_ffmpeg
except Exception:
    _pkg_find_ffmpeg = None

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
PROJECTS_DIR = REPO_ROOT / "projects"
BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
RATINGS_FILE = BENCHMARKS_DIR / "ratings.jsonl"

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
MEDIA_EXTS = AUDIO_EXTS | IMAGE_EXTS | {".mp4", ".webm", ".mov"}
KNOWN_STEMS = ("vocals", "drums", "bass", "other", "guitar", "piano", "instrumental", "full")

MIME_OVERRIDES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".opus": "audio/opus",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

app = FastAPI(
    title="Music Fyujon Studio API",
    version="0.1.0",
    description="Local API for live stem mixing, arrangement editing, pinning moments, offline rendering, and Blind A/B model calibration.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class PinMomentRequest(BaseModel):
    moment_id: Optional[str] = None
    track_id: str = "mix"
    label: str
    stems: list[str] = Field(default_factory=list)
    start_bar: Optional[float] = None
    end_bar: Optional[float] = None
    source_start_sec: float = 0.0
    source_end_sec: float = 0.0
    pinned_by: str = "user"
    notes: str = ""
    arrangement_name: Optional[str] = None


class MixScore(BaseModel):
    smoothness: float = Field(ge=1, le=10)
    hook_creativity: float = Field(ge=1, le=10)
    energy_flow: float = Field(ge=1, le=10)
    overall: float = Field(ge=1, le=10)


class BenchmarkRatingRequest(BaseModel):
    project_slug: str
    mix_a_id: str
    mix_b_id: str
    mix_a_provider: str = "unknown"
    mix_b_provider: str = "unknown"
    mix_a_model: str = "unknown"
    mix_b_model: str = "unknown"
    revealed_before_rating: bool = False
    scores_a: MixScore
    scores_b: MixScore
    winner: str  # "mix_a" | "mix_b" | "tie"
    notes: str = ""


class AuditionSliceRequest(BaseModel):
    start_bar: float = Field(ge=0)
    end_bar: float = Field(gt=0)
    arrangement_name: str = "mix_a"
    note: str = ""
    target_model: str = "both"  # "both" | "gemini" | "chatgpt"
    stems: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Filesystem & Case-Insensitive Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", value.strip())
    if not cleaned or cleaned in {".", ".."}:
        raise HTTPException(status_code=400, detail=f"Invalid identifier: {value!r}")
    return cleaned


def _read_json(path: Path) -> Optional[Any]:
    if not path.exists() or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def _find_project_dir(slug: str) -> Optional[Path]:
    if not PROJECTS_DIR.exists():
        return None
    target = slug.strip().lower()
    for entry in PROJECTS_DIR.iterdir():
        if entry.is_dir() and entry.name.lower() == target:
            return entry
    return None


def _require_project_dir(slug: str) -> Path:
    project_dir = _find_project_dir(slug)
    if project_dir is None:
        raise HTTPException(status_code=404, detail=f"Project '{slug}' not found")
    return project_dir


def _find_child_ci(parent: Path, target_name: str, *, want_dir: bool = False) -> Optional[Path]:
    if not parent.exists() or not parent.is_dir():
        return None
    needle = target_name.lower()
    for entry in parent.iterdir():
        if entry.name.lower() == needle:
            if want_dir and entry.is_dir():
                return entry
            if not want_dir and entry.is_file():
                return entry
    return None


def _resolve_subpath_ci(base_dir: Path, relative_path: str) -> Optional[Path]:
    """Safely resolve a relative subpath inside base_dir case-insensitively."""
    parts = [p for p in relative_path.replace("\\", "/").split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise HTTPException(status_code=400, detail="Invalid media path")
    current = base_dir
    for idx, part in enumerate(parts):
        if not current.exists() or not current.is_dir():
            return None
        needle = part.lower()
        match = None
        for entry in current.iterdir():
            if entry.name.lower() == needle:
                match = entry
                break
        if match is None:
            return None
        current = match
    try:
        resolved = current.resolve()
        resolved.relative_to(base_dir.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Path escapes project boundary") from exc
    return resolved if resolved.is_file() else None


def _guess_stem_name(filename: str) -> str:
    stem_lower = Path(filename).stem.lower()
    for known in KNOWN_STEMS:
        if stem_lower == known or stem_lower.endswith(f"_{known}") or stem_lower.endswith(f"-{known}"):
            return known
    return stem_lower


WEB_CACHE_DIRNAME = "_web_cache"
PEAKS_BINS = 256
_CACHE_LOCKS_GUARD = threading.Lock()
_CACHE_LOCKS: dict[str, threading.Lock] = {}


def _get_cache_lock(key: str) -> threading.Lock:
    norm_key = key.lower()
    with _CACHE_LOCKS_GUARD:
        lock = _CACHE_LOCKS.get(norm_key)
        if lock is None:
            lock = threading.Lock()
            _CACHE_LOCKS[norm_key] = lock
        return lock


def _get_ffmpeg() -> str:
    if callable(_pkg_find_ffmpeg):
        try:
            return _pkg_find_ffmpeg()
        except FileNotFoundError:
            pass
    found = shutil.which("ffmpeg")
    if found:
        return found
    win_default = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
    if win_default.exists():
        return str(win_default)
    raise HTTPException(status_code=500, detail="ffmpeg executable not found")


def _is_in_web_cache(path: Path, stems_root: Path) -> bool:
    try:
        rel_parts = path.relative_to(stems_root).parts
    except ValueError:
        rel_parts = path.parts
    return any(part.lower() == WEB_CACHE_DIRNAME for part in rel_parts)


def _scan_stems(project_dir: Path) -> tuple[dict[str, dict[str, dict[str, Any]]], list[dict[str, Any]]]:
    """Scan projects/{slug}/stems for separated or external stems."""
    stems_root = _find_child_ci(project_dir, "stems", want_dir=True)
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    flat: list[dict[str, Any]] = []
    if stems_root is None:
        return grouped, flat

    slug = project_dir.name
    for file_path in sorted(stems_root.rglob("*")):
        if not file_path.is_file():
            continue
        if _is_in_web_cache(file_path, stems_root):
            continue
        if file_path.suffix.lower() not in AUDIO_EXTS:
            continue
        rel = file_path.relative_to(stems_root).as_posix()
        rel_parts = rel.split("/")
        track_key = rel_parts[0].lower() if len(rel_parts) > 1 else "default"
        stem_key = _guess_stem_name(file_path.name)
        item = {
            "track_id": track_key,
            "stem": stem_key,
            "filename": file_path.name,
            "relative_path": rel,
            "url": f"/media/{slug}/stems/{rel}",
            "web_url": f"/api/projects/{slug}/web-stems/{track_key}/{stem_key}",
            "size_bytes": file_path.stat().st_size,
        }
        grouped.setdefault(track_key, {})[stem_key] = item
        flat.append(item)
    return grouped, flat


def _find_stem_wav_ci(project_dir: Path, track_id: str, stem: str) -> tuple[Path, Path, str, str]:
    """Resolve matching stem WAV case-insensitively: returns (stems_root, wav_path, track_key, stem_key)."""
    stems_root = _find_child_ci(project_dir, "stems", want_dir=True)
    if stems_root is None:
        raise HTTPException(status_code=404, detail=f"No stems folder in project '{project_dir.name}'")

    raw_track = _safe_segment(track_id).lower()
    raw_stem = stem.strip()
    for ext in AUDIO_EXTS:
        if raw_stem.lower().endswith(ext):
            raw_stem = raw_stem[: -len(ext)]
            break
    stem_clean = _safe_segment(raw_stem).lower()

    if raw_track == "default":
        search_dir = _find_child_ci(stems_root, "default", want_dir=True) or stems_root
    else:
        search_dir = _find_child_ci(stems_root, raw_track, want_dir=True)
        if search_dir is None:
            raise HTTPException(status_code=404, detail=f"Track '{track_id}' stems not found")

    target_wav = f"{stem_clean}.wav"
    exact_match: Optional[Path] = None
    fallback_match: Optional[Path] = None
    for entry in sorted(search_dir.iterdir()):
        if not entry.is_file() or entry.suffix.lower() != ".wav":
            continue
        name_lower = entry.name.lower()
        if name_lower == target_wav:
            exact_match = entry
            break
        if _guess_stem_name(entry.name) == stem_clean or entry.stem.lower() == stem_clean:
            fallback_match = fallback_match or entry

    wav_path = exact_match or fallback_match
    if wav_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"WAV stem '{stem}' not found for track '{track_id}' in project '{project_dir.name}'",
        )
    return stems_root, wav_path, raw_track, _guess_stem_name(wav_path.name)


def _ensure_web_stem_mp3(project_dir: Path, track_id: str, stem: str) -> Path:
    """Transcode stem WAV to cached 128k stereo MP3 once (atomic rename, mtime-checked)."""
    stems_root, wav_path, track_key, stem_key = _find_stem_wav_ci(project_dir, track_id, stem)
    cache_dir = stems_root / WEB_CACHE_DIRNAME
    cache_path = cache_dir / f"{track_key}__{stem_key}.mp3"

    wav_mtime = wav_path.stat().st_mtime
    if cache_path.exists() and cache_path.stat().st_size > 0 and cache_path.stat().st_mtime >= wav_mtime:
        return cache_path

    lock = _get_cache_lock(f"mp3::{cache_path}")
    with lock:
        wav_mtime = wav_path.stat().st_mtime
        if cache_path.exists() and cache_path.stat().st_size > 0 and cache_path.stat().st_mtime >= wav_mtime:
            return cache_path

        cache_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = _get_ffmpeg()
        tmp_path = cache_dir / f".{track_key}__{stem_key}.{uuid.uuid4().hex[:8]}.tmp.mp3"
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(wav_path),
                    "-vn",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    str(tmp_path),
                ],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            if proc.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
                err_msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                raise HTTPException(status_code=500, detail=f"ffmpeg transcode failed: {err_msg}")
            tmp_path.replace(cache_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
    return cache_path


def _compute_wav_peaks(wav_path: Path, bins: int = PEAKS_BINS) -> list[float]:
    """Compute normalized max-abs peak bins [0.0..1.0] via block-wise SoundFile + numpy."""
    with sf.SoundFile(str(wav_path)) as sf_file:
        total_frames = int(sf_file.frames)
        if total_frames <= 0:
            return [0.0] * bins
        peaks = np.zeros(bins, dtype=np.float32)
        edges = np.linspace(0, total_frames, bins + 1, dtype=np.int64)
        pos = 0
        bin_idx = 0
        for block in sf_file.blocks(blocksize=65536, dtype="float32", always_2d=True):
            n = block.shape[0]
            if n == 0:
                continue
            block_end = pos + n
            while bin_idx < bins and edges[bin_idx] < block_end:
                lo = max(0, int(edges[bin_idx] - pos))
                hi = min(n, int(edges[bin_idx + 1] - pos))
                if hi > lo:
                    val = float(np.abs(block[lo:hi]).max())
                    if val > peaks[bin_idx]:
                        peaks[bin_idx] = val
                if edges[bin_idx + 1] <= block_end:
                    bin_idx += 1
                else:
                    break
            pos = block_end
    max_peak = float(peaks.max()) if peaks.size else 0.0
    if max_peak > 1.0:
        peaks = peaks / max_peak
    peaks = np.clip(peaks, 0.0, 1.0)
    return [round(float(v), 3) for v in peaks]


def _get_or_compute_peaks(project_dir: Path) -> dict[str, Any]:
    """Return cached or freshly computed 256-bin stem waveform peaks for a project."""
    stems_root = _find_child_ci(project_dir, "stems", want_dir=True)
    if stems_root is None:
        return {"slug": project_dir.name, "bins": PEAKS_BINS, "peaks": {}}

    wav_entries: dict[str, Path] = {}
    latest_mtime = 0.0
    for file_path in sorted(stems_root.rglob("*")):
        if not file_path.is_file() or _is_in_web_cache(file_path, stems_root):
            continue
        if file_path.suffix.lower() != ".wav":
            continue
        rel_parts = file_path.relative_to(stems_root).parts
        track_key = rel_parts[0].lower() if len(rel_parts) > 1 else "default"
        stem_key = _guess_stem_name(file_path.name)
        wav_entries[f"{track_key}::{stem_key}"] = file_path
        mtime = file_path.stat().st_mtime
        if mtime > latest_mtime:
            latest_mtime = mtime

    cache_dir = stems_root / WEB_CACHE_DIRNAME
    cache_path = cache_dir / "peaks.json"

    def _valid_cached() -> Optional[dict[str, Any]]:
        if not cache_path.exists():
            return None
        if wav_entries and cache_path.stat().st_mtime < latest_mtime:
            return None
        data = _read_json(cache_path)
        if not isinstance(data, dict):
            return None
        if data.get("bins") != PEAKS_BINS or data.get("slug") != project_dir.name:
            return None
        peaks_obj = data.get("peaks")
        if not isinstance(peaks_obj, dict) or set(peaks_obj.keys()) != set(wav_entries.keys()):
            return None
        return data

    cached = _valid_cached()
    if cached is not None:
        return cached

    lock = _get_cache_lock(f"peaks::{cache_path}")
    with lock:
        cached = _valid_cached()
        if cached is not None:
            return cached
        peaks_map: dict[str, list[float]] = {}
        for key, wav_path in wav_entries.items():
            peaks_map[key] = _compute_wav_peaks(wav_path, bins=PEAKS_BINS)
        payload: dict[str, Any] = {
            "slug": project_dir.name,
            "bins": PEAKS_BINS,
            "peaks": peaks_map,
        }
        _write_json_atomic(cache_path, payload)
        return payload


def _scan_renders(project_dir: Path) -> list[dict[str, Any]]:
    renders_root = _find_child_ci(project_dir, "renders", want_dir=True)
    if renders_root is None:
        return []
    slug = project_dir.name
    results: list[dict[str, Any]] = []
    for file_path in sorted(renders_root.rglob("*")):
        if not file_path.is_file() or file_path.suffix.lower() not in MEDIA_EXTS:
            continue
        rel = file_path.relative_to(renders_root).as_posix()
        stat = file_path.stat()
        results.append(
            {
                "name": file_path.stem,
                "filename": file_path.name,
                "relative_path": rel,
                "url": f"/media/{slug}/renders/{rel}",
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return results


def _scan_arrangements(project_dir: Path) -> list[dict[str, Any]]:
    arr_dir = _find_child_ci(project_dir, "arrangements", want_dir=True)
    if arr_dir is None:
        return []
    items: list[dict[str, Any]] = []
    for file_path in sorted(arr_dir.iterdir()):
        if not file_path.is_file() or file_path.suffix.lower() != ".json":
            continue
        data = _read_json(file_path) or {}
        gen = data.get("generator") if isinstance(data, dict) else {}
        if not isinstance(gen, dict):
            gen = {}
        master = data.get("master") if isinstance(data, dict) else {}
        if not isinstance(master, dict):
            master = {}
        stat = file_path.stat()
        items.append(
            {
                "id": file_path.stem,
                "filename": file_path.name,
                "provider": str(gen.get("provider", "unknown")),
                "model": str(gen.get("model", "unknown")),
                "iteration": data.get("iteration", 1) if isinstance(data, dict) else 1,
                "bpm": master.get("bpm"),
                "key": master.get("key"),
                "camelot": master.get("camelot"),
                "clip_count": len(data.get("clips", [])) if isinstance(data, dict) else 0,
                "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return items


def _build_blind_slots(slug: str, arrangements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put each provider's latest iteration into Mix A / Mix B (shuffled), then older versions."""
    if not arrangements:
        return []

    def sort_hash(item: dict[str, Any]) -> str:
        raw = f"{slug.lower()}::{item['id'].lower()}::fyujon-blind-v1".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    # Pick the newest iteration per provider for the primary Mix A / Mix B showdown
    by_provider: dict[str, list[dict[str, Any]]] = {}
    for item in arrangements:
        prov = str(item.get("provider", "unknown")).strip().lower()
        by_provider.setdefault(prov, []).append(item)

    primary: list[dict[str, Any]] = []
    older: list[dict[str, Any]] = []
    for prov_items in by_provider.values():
        ranked = sorted(
            prov_items,
            key=lambda x: (int(x.get("iteration") or 1), str(x.get("id", "")).lower()),
            reverse=True,
        )
        primary.append(ranked[0])
        older.extend(ranked[1:])

    ordered = sorted(primary, key=sort_hash) + sorted(older, key=lambda x: (-int(x.get("iteration") or 1), sort_hash(x)))
    slots: list[dict[str, Any]] = []
    for idx, arr in enumerate(ordered):
        letter = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
        slots.append(
            {
                "blind_id": f"mix_{letter.lower()}",
                "label": f"Mix {letter}",
                "arrangement_id": arr["id"],
                "provider": arr["provider"],
                "model": arr["model"],
                "iteration": arr.get("iteration", 1),
            }
        )
    return slots


def _resolve_arrangement_path(project_dir: Path, name: str, *, allow_create: bool = False) -> tuple[Path, str]:
    """Resolve an arrangement name or blind_id (e.g., 'mix_a') to its JSON path."""
    arr_dir = _find_child_ci(project_dir, "arrangements", want_dir=True)
    if arr_dir is None:
        arr_dir = project_dir / "arrangements"

    needle = name.strip()
    if needle.lower().endswith(".json"):
        needle = needle[:-5]
    needle_lower = needle.lower()

    # First check if it's a blind slot alias (mix_a, mix_b, ...)
    arrangements = _scan_arrangements(project_dir)
    blind_slots = _build_blind_slots(project_dir.name, arrangements)
    for slot in blind_slots:
        if slot["blind_id"].lower() == needle_lower:
            needle = slot["arrangement_id"]
            needle_lower = needle.lower()
            break

    if arr_dir.exists():
        for entry in arr_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".json":
                if entry.stem.lower() == needle_lower or entry.name.lower() == f"{needle_lower}.json":
                    return entry, entry.stem

    if allow_create:
        safe = _safe_segment(needle)
        return arr_dir / f"{safe}.json", safe

    raise HTTPException(status_code=404, detail=f"Arrangement '{name}' not found in project '{project_dir.name}'")


def _load_pins(project_dir: Path) -> list[dict[str, Any]]:
    pins_path = _find_child_ci(project_dir, "pinned_moments.json")
    if pins_path is not None:
        data = _read_json(pins_path)
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("pinned_moments"), list):
            return data["pinned_moments"]

    analysis_path = _find_child_ci(project_dir, "analysis.json")
    analysis = _read_json(analysis_path) if analysis_path else None
    if isinstance(analysis, dict) and isinstance(analysis.get("pinned_moments"), list):
        return analysis["pinned_moments"]
    return []


def _mask_blind_arrangement(data: dict[str, Any], blind_label: Optional[str] = None) -> dict[str, Any]:
    masked = json.loads(json.dumps(data))
    gen = masked.get("generator")
    if not isinstance(gen, dict):
        gen = {}
        masked["generator"] = gen
    gen["provider"] = "blind"
    gen["model"] = blind_label or "Blind Candidate"
    if isinstance(gen.get("notes"), str):
        notes = re.sub(r"\b(gemini|chatgpt|openai|gpt-[0-9a-z.-]+|claude|codex)\b", "[Model]", gen["notes"], flags=re.IGNORECASE)
        gen["notes"] = notes
    masked["_blind_masked"] = True
    return masked


def _serve_media_file(file_path: Path) -> FileResponse:
    ext = file_path.suffix.lower()
    media_type = MIME_OVERRIDES.get(ext)
    if not media_type:
        guessed, _ = mimetypes.guess_type(str(file_path))
        media_type = guessed or "application/octet-stream"
    cache_control = "public, max-age=86400" if ext in AUDIO_EXTS else "no-cache"
    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": cache_control,
        },
    )


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "music-fyujon-studio",
        "projects_dir": str(PROJECTS_DIR),
        "web_dir": str(WEB_DIR),
    }


@app.get("/api/projects")
def list_projects() -> dict[str, Any]:
    projects: list[dict[str, Any]] = []
    if PROJECTS_DIR.exists():
        for entry in sorted(PROJECTS_DIR.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            analysis_path = _find_child_ci(entry, "analysis.json")
            analysis = _read_json(analysis_path) if analysis_path else None
            arrangements = _scan_arrangements(entry)
            _, flat_stems = _scan_stems(entry)
            renders = _scan_renders(entry)
            pins = _load_pins(entry)

            tracks_summary: list[dict[str, Any]] = []
            if isinstance(analysis, dict) and isinstance(analysis.get("tracks"), list):
                for t in analysis["tracks"]:
                    if isinstance(t, dict):
                        tracks_summary.append(
                            {
                                "track_id": t.get("track_id"),
                                "title": t.get("title"),
                                "artist": t.get("artist"),
                                "bpm": t.get("bpm") or t.get("source_bpm"),
                                "key": t.get("key") or t.get("source_key"),
                                "camelot": t.get("camelot") or t.get("source_camelot"),
                            }
                        )

            projects.append(
                {
                    "slug": entry.name,
                    "name": (analysis.get("project_name") if isinstance(analysis, dict) else None) or entry.name,
                    "has_analysis": analysis is not None,
                    "tracks": tracks_summary,
                    "stem_count": len(flat_stems),
                    "arrangements": arrangements,
                    "blind_ab": _build_blind_slots(entry.name, arrangements),
                    "renders": renders,
                    "pin_count": len(pins),
                }
            )
    return {"projects": projects}


@app.get("/api/projects/{slug}")
def get_project(slug: str) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    analysis_path = _find_child_ci(project_dir, "analysis.json")
    analysis = _read_json(analysis_path) if analysis_path else None
    stems_grouped, stems_flat = _scan_stems(project_dir)
    arrangements = _scan_arrangements(project_dir)
    blind_ab = _build_blind_slots(project_dir.name, arrangements)
    renders = _scan_renders(project_dir)
    pinned_moments = _load_pins(project_dir)

    return {
        "slug": project_dir.name,
        "name": (analysis.get("project_name") if isinstance(analysis, dict) else None) or project_dir.name,
        "analysis": analysis,
        "stems": stems_grouped,
        "stems_list": stems_flat,
        "arrangements": arrangements,
        "blind_ab": blind_ab,
        "renders": renders,
        "pinned_moments": pinned_moments,
    }


@app.get("/api/projects/{slug}/web-stems/{track_id}/{stem}")
def get_web_stem(slug: str, track_id: str, stem: str) -> FileResponse:
    project_dir = _require_project_dir(slug)
    mp3_path = _ensure_web_stem_mp3(project_dir, track_id, stem)
    return FileResponse(
        path=str(mp3_path),
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Accept-Ranges": "bytes",
        },
    )


@app.get("/api/projects/{slug}/peaks")
def get_project_peaks(slug: str) -> JSONResponse:
    project_dir = _require_project_dir(slug)
    payload = _get_or_compute_peaks(project_dir)
    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/projects/{slug}/arrangements/{name}")
def get_arrangement(slug: str, name: str, blind: bool = Query(default=False)) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    arr_path, real_name = _resolve_arrangement_path(project_dir, name, allow_create=False)
    data = _read_json(arr_path)
    if not isinstance(data, dict):
        raise HTTPException(status_code=500, detail=f"Arrangement '{real_name}' contains invalid JSON")

    blind_label = None
    if blind:
        for slot in _build_blind_slots(project_dir.name, _scan_arrangements(project_dir)):
            if slot["arrangement_id"].lower() == real_name.lower():
                blind_label = slot["label"]
                break
        data = _mask_blind_arrangement(data, blind_label=blind_label)

    return {
        "name": real_name if not blind else (blind_label or "Mix"),
        "arrangement": data,
    }


@app.put("/api/projects/{slug}/arrangements/{name}")
async def save_arrangement(slug: str, name: str, request: Request) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

    if isinstance(payload, dict) and "arrangement" in payload and isinstance(payload["arrangement"], dict):
        arrangement = payload["arrangement"]
    elif isinstance(payload, dict):
        arrangement = payload
    else:
        raise HTTPException(status_code=400, detail="Request body must be a JSON object")

    for required_key in ("master", "tracks", "clips"):
        if required_key not in arrangement:
            raise HTTPException(status_code=422, detail=f"Arrangement missing required field '{required_key}'")

    arrangement.setdefault("schema_version", "0.1.0")
    arrangement.setdefault("project_name", project_dir.name)
    arrangement.pop("_blind_masked", None)

    arr_path, real_name = _resolve_arrangement_path(project_dir, name, allow_create=True)
    _write_json_atomic(arr_path, arrangement)

    return {
        "status": "saved",
        "project": project_dir.name,
        "name": real_name,
        "path": str(arr_path.relative_to(REPO_ROOT).as_posix()),
        "clip_count": len(arrangement.get("clips", [])),
        "saved_at": _utc_now(),
    }


@app.post("/api/projects/{slug}/pins")
def create_pin(slug: str, pin: PinMomentRequest) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    pins = _load_pins(project_dir)

    moment_id = pin.moment_id or f"pin_{uuid.uuid4().hex[:8]}"
    record = {
        "moment_id": moment_id,
        "track_id": pin.track_id,
        "label": pin.label.strip(),
        "stems": [s.lower() for s in pin.stems],
        "start_bar": pin.start_bar,
        "end_bar": pin.end_bar,
        "source_start_sec": round(float(pin.source_start_sec), 3),
        "source_end_sec": round(float(pin.source_end_sec), 3),
        "pinned_by": pin.pinned_by.lower(),
        "notes": pin.notes.strip(),
        "arrangement_name": pin.arrangement_name,
        "created_at": _utc_now(),
    }

    # Update existing pin with same moment_id (case-insensitive) or append
    replaced = False
    for idx, existing in enumerate(pins):
        if isinstance(existing, dict) and str(existing.get("moment_id", "")).lower() == moment_id.lower():
            pins[idx] = record
            replaced = True
            break
    if not replaced:
        pins.append(record)

    pins_path = project_dir / "pinned_moments.json"
    _write_json_atomic(pins_path, pins)

    return {
        "status": "pinned",
        "pin": record,
        "total_pins": len(pins),
    }


@app.delete("/api/projects/{slug}/pins/{moment_id}")
def delete_pin(slug: str, moment_id: str) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    pins = _load_pins(project_dir)
    needle = moment_id.strip().lower()
    remaining = [
        p for p in pins if not (isinstance(p, dict) and str(p.get("moment_id", "")).lower() == needle)
    ]
    if len(remaining) == len(pins):
        raise HTTPException(status_code=404, detail=f"Pin '{moment_id}' not found")
    _write_json_atomic(project_dir / "pinned_moments.json", remaining)
    return {"status": "deleted", "moment_id": moment_id, "total_pins": len(remaining)}


@app.post("/api/projects/{slug}/render/{name}")
def render_arrangement_endpoint(slug: str, name: str) -> JSONResponse:
    project_dir = _require_project_dir(slug)
    arr_path, real_name = _resolve_arrangement_path(project_dir, name, allow_create=False)
    _, flat_stems = _scan_stems(project_dir)

    if not flat_stems:
        return JSONResponse(
            status_code=409,
            content={
                "status": "missing_stems",
                "message": f"No separated stems found in projects/{project_dir.name}/stems/. Run stem separation before rendering offline.",
                "project": project_dir.name,
                "arrangement": real_name,
            },
        )

    renders_dir = project_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    expected_out = renders_dir / f"{real_name}.wav"

    # Try importing src.render dynamically (works with function or CLI module)
    try:
        render_mod = importlib.import_module("src.render")
    except ModuleNotFoundError:
        return JSONResponse(
            status_code=501,
            content={
                "status": "renderer_unavailable",
                "message": "Offline renderer module (src.render) is not installed yet. Your arrangement JSON is saved and ready to render once src/render.py is available.",
                "arrangement_path": str(arr_path.relative_to(REPO_ROOT).as_posix()),
            },
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": f"Failed to import src.render: {exc}"},
        )

    rendered_path: Optional[Path] = None
    try:
        fn = None
        for candidate in ("render_arrangement", "render_mix", "render_project", "render"):
            maybe = getattr(render_mod, candidate, None)
            if callable(maybe):
                fn = maybe
                break

        if fn is not None:
            sig = inspect.signature(fn)
            params = list(sig.parameters.keys())
            kwargs: dict[str, Any] = {}
            for p_name in params:
                pl = p_name.lower()
                if pl in {"project_dir", "project_path"}:
                    kwargs[p_name] = project_dir
                elif pl in {"project", "slug", "project_slug"}:
                    kwargs[p_name] = project_dir.name
                elif pl in {"arrangement_path", "arrangement_file"}:
                    kwargs[p_name] = arr_path
                elif pl in {"arrangement", "arrangement_name", "name"}:
                    kwargs[p_name] = real_name
                elif pl in {"out_name", "output_name"}:
                    kwargs[p_name] = real_name
                elif pl in {"output_path", "out_path", "output"}:
                    kwargs[p_name] = expected_out
            result = fn(**kwargs) if kwargs else fn(project_dir, arr_path, expected_out)
            if isinstance(result, (str, Path)):
                rendered_path = Path(result)
            elif isinstance(result, dict):
                for key in ("wav_path", "mp3_path", "output_path", "path", "audio_path", "file"):
                    if result.get(key):
                        rendered_path = Path(result[key])
                        break
        else:
            # Fallback: invoke python -m src.render
            proc = subprocess.run(
                [sys.executable, "-m", "src.render", "--project", project_dir.name, "--arrangement", str(arr_path), "--output", str(expected_out)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode != 0:
                return JSONResponse(
                    status_code=500,
                    content={
                        "status": "render_failed",
                        "message": proc.stderr.strip() or proc.stdout.strip() or f"src.render exited with code {proc.returncode}",
                    },
                )
            rendered_path = expected_out
    except FileNotFoundError as exc:
        return JSONResponse(
            status_code=409,
            content={"status": "missing_stems", "message": f"Render requires missing file: {exc}"},
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"status": "render_failed", "message": f"Offline render error: {exc}"},
        )

    # Locate the rendered file inside projects/{slug}/renders
    if rendered_path is None or not rendered_path.exists():
        renders = _scan_renders(project_dir)
        for item in renders:
            if item["name"].lower() == real_name.lower():
                return JSONResponse(
                    status_code=200,
                    content={
                        "status": "rendered",
                        "arrangement": real_name,
                        "audio_url": item["url"],
                        "filename": item["filename"],
                    },
                )
        return JSONResponse(
            status_code=200,
            content={
                "status": "rendered",
                "arrangement": real_name,
                "audio_url": f"/media/{project_dir.name}/renders/{expected_out.name}",
                "message": "Render completed.",
            },
        )

    try:
        rel_render = rendered_path.resolve().relative_to(renders_dir.resolve()).as_posix()
        audio_url = f"/media/{project_dir.name}/renders/{rel_render}"
    except ValueError:
        audio_url = f"/media/{project_dir.name}/renders/{rendered_path.name}"

    return JSONResponse(
        status_code=200,
        content={
            "status": "rendered",
            "arrangement": real_name,
            "audio_url": audio_url,
            "filename": rendered_path.name,
        },
    )


@app.post("/api/projects/{slug}/audition")
def audition_slice_endpoint(slug: str, req: AuditionSliceRequest) -> JSONResponse:
    """Render an audition audio+visual slice for a loop range and queue multimodal AI DAW feedback."""
    if req.end_bar <= req.start_bar:
        raise HTTPException(status_code=422, detail="end_bar must be greater than start_bar")

    project_dir = _find_project_dir(slug)
    is_demo = project_dir is None and slug.strip().lower().startswith("__demo")
    if project_dir is None and not is_demo:
        raise HTTPException(status_code=404, detail=f"Project '{slug}' not found")

    feedback_id = f"fb_{uuid.uuid4().hex[:10]}"
    arr_name = req.arrangement_name.strip() or "mix_a"
    arr_path: Optional[Path] = None
    real_name = arr_name

    if project_dir is not None:
        try:
            arr_path, real_name = _resolve_arrangement_path(project_dir, arr_name, allow_create=False)
        except HTTPException:
            arr_path = None
        queue_path = project_dir / "prompts" / "feedback_queue.jsonl"
        auditions_dir = project_dir / "auditions"
    else:
        queue_path = BENCHMARKS_DIR / "demo_feedback_queue.jsonl"
        auditions_dir = None

    record: dict[str, Any] = {
        "feedback_id": feedback_id,
        "timestamp": _utc_now(),
        "project_slug": project_dir.name if project_dir is not None else slug,
        "arrangement_name": real_name,
        "start_bar": req.start_bar,
        "end_bar": req.end_bar,
        "target_model": req.target_model.strip().lower() or "both",
        "stems": [s.lower() for s in req.stems],
        "note": req.note.strip(),
        "audio_url": None,
        "spectrogram_url": None,
        "render_status": "queued_only",
    }

    # Try rendering audio + waveform/spectrogram slice if stems & src.render.render_audition_slice exist
    render_message = "Loop feedback queued for Gemini / Codex multimodal pass."
    if project_dir is not None and arr_path is not None:
        _, flat_stems = _scan_stems(project_dir)
        if flat_stems:
            try:
                render_mod = importlib.import_module("src.render")
                slice_fn = getattr(render_mod, "render_audition_slice", None)
                if callable(slice_fn):
                    auditions_dir.mkdir(parents=True, exist_ok=True)
                    sig = inspect.signature(slice_fn)
                    kwargs: dict[str, Any] = {}
                    for p_name in sig.parameters:
                        pl = p_name.lower()
                        if pl in {"project_dir", "project_path"}:
                            kwargs[p_name] = project_dir
                        elif pl in {"project", "slug", "project_slug"}:
                            kwargs[p_name] = project_dir.name
                        elif pl in {"arrangement_path", "arrangement_file"}:
                            kwargs[p_name] = arr_path
                        elif pl in {"arrangement", "arrangement_name", "name"}:
                            kwargs[p_name] = real_name
                        elif pl in {"start_bar", "bar_start"}:
                            kwargs[p_name] = req.start_bar
                        elif pl in {"end_bar", "bar_end"}:
                            kwargs[p_name] = req.end_bar
                        elif pl in {"output_dir", "out_dir", "auditions_dir"}:
                            kwargs[p_name] = auditions_dir
                        elif pl in {"feedback_id", "slice_id"}:
                            kwargs[p_name] = feedback_id
                    res = slice_fn(**kwargs) if kwargs else slice_fn(project_dir, arr_path, req.start_bar, req.end_bar)

                    def _to_media_url(path_val: Any) -> Optional[str]:
                        if not path_val:
                            return None
                        p = Path(path_val)
                        if not p.is_absolute():
                            p = (REPO_ROOT / p).resolve()
                        else:
                            p = p.resolve()
                        for cat in ("auditions", "renders", "prompts"):
                            cat_dir = (project_dir / cat).resolve()
                            try:
                                rel = p.relative_to(cat_dir).as_posix()
                                return f"/media/{project_dir.name}/{cat}/{rel}"
                            except ValueError:
                                continue
                        return None

                    if isinstance(res, dict):
                        record["audio_url"] = _to_media_url(res.get("audio_path") or res.get("audio") or res.get("wav_path"))
                        record["spectrogram_url"] = _to_media_url(
                            res.get("spectrogram_path") or res.get("waveform_path") or res.get("image_path") or res.get("png_path")
                        )
                        record["render_status"] = "rendered"
                        render_message = "Rendered audition slice + visual feedback and queued for AI DAW pass!"
                    elif isinstance(res, (str, Path)):
                        record["audio_url"] = _to_media_url(res)
                        record["render_status"] = "rendered"
                        render_message = "Rendered audition slice and queued for AI DAW pass!"
                else:
                    render_message = "Queued in feedback_queue.jsonl (src.render.render_audition_slice not available yet)."
            except ModuleNotFoundError:
                render_message = "Queued in feedback_queue.jsonl (src.render not installed yet)."
            except Exception as exc:
                record["render_error"] = str(exc)
                render_message = f"Queued in feedback_queue.jsonl (audition render skipped: {exc})."
        else:
            render_message = "Queued in feedback_queue.jsonl (generate stems first to attach rendered audio/spectrogram slice)."

    queue_path.parent.mkdir(parents=True, exist_ok=True)
    with queue_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    return JSONResponse(
        status_code=200,
        content={
            "status": "rendered_and_queued" if record["render_status"] == "rendered" else "queued",
            "message": render_message,
            "queue_path": str(queue_path.relative_to(REPO_ROOT).as_posix()),
            "audio_url": record["audio_url"],
            "spectrogram_url": record["spectrogram_url"],
            "request": record,
        },
    )


@app.post("/api/benchmarks/rate")
def rate_benchmark(payload: BenchmarkRatingRequest) -> dict[str, Any]:
    winner_norm = payload.winner.strip().lower()
    if winner_norm not in {"mix_a", "mix_b", "tie"}:
        raise HTTPException(status_code=422, detail="winner must be 'mix_a', 'mix_b', or 'tie'")

    if winner_norm == "mix_a":
        winner_provider = payload.mix_a_provider
        winner_model = payload.mix_a_model
    elif winner_norm == "mix_b":
        winner_provider = payload.mix_b_provider
        winner_model = payload.mix_b_model
    else:
        winner_provider = "tie"
        winner_model = "tie"

    entry = {
        "rating_id": f"rate_{uuid.uuid4().hex[:10]}",
        "timestamp": _utc_now(),
        "project_slug": payload.project_slug,
        "revealed_before_rating": payload.revealed_before_rating,
        "mix_a": {
            "arrangement_id": payload.mix_a_id,
            "provider": payload.mix_a_provider,
            "model": payload.mix_a_model,
            "scores": payload.scores_a.model_dump(),
        },
        "mix_b": {
            "arrangement_id": payload.mix_b_id,
            "provider": payload.mix_b_provider,
            "model": payload.mix_b_model,
            "scores": payload.scores_b.model_dump(),
        },
        "winner": winner_norm,
        "winner_provider": winner_provider,
        "winner_model": winner_model,
        "notes": payload.notes.strip(),
    }

    BENCHMARKS_DIR.mkdir(parents=True, exist_ok=True)
    with RATINGS_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return {"status": "recorded", "rating": entry}


@app.get("/api/benchmarks/ratings")
def get_benchmark_ratings() -> dict[str, Any]:
    ratings: list[dict[str, Any]] = []
    wins: dict[str, int] = {}
    if RATINGS_FILE.exists():
        for line in RATINGS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            ratings.append(rec)
            wp = str(rec.get("winner_provider", "unknown")).lower()
            wins[wp] = wins.get(wp, 0) + 1
    return {"total": len(ratings), "wins_by_provider": wins, "ratings": ratings[-50:]}


# ---------------------------------------------------------------------------
# Media Streaming Routes (Range-capable audio/video serving)
# ---------------------------------------------------------------------------


@app.get("/media/{slug}/{category}/{file_path:path}")
@app.get("/projects/{slug}/{category}/{file_path:path}")
def serve_project_media(slug: str, category: str, file_path: str) -> FileResponse:
    cat_lower = category.strip().lower()
    if cat_lower not in {"stems", "renders", "audio", "video", "auditions", "prompts"}:
        raise HTTPException(status_code=404, detail="Unsupported media category")
    project_dir = _require_project_dir(slug)
    cat_dir = _find_child_ci(project_dir, cat_lower, want_dir=True)
    if cat_dir is None:
        raise HTTPException(status_code=404, detail=f"No '{cat_lower}' folder in project '{slug}'")
    resolved = _resolve_subpath_ci(cat_dir, file_path)
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"Media file '{file_path}' not found")
    return _serve_media_file(resolved)


# ---------------------------------------------------------------------------
# Static Frontend Serving (Zero-Build Web Studio)
# ---------------------------------------------------------------------------


@app.get("/")
def serve_index() -> FileResponse:
    index_path = WEB_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="web/index.html not found")
    return FileResponse(path=str(index_path), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/{asset_path:path}")
def serve_web_asset(asset_path: str) -> FileResponse:
    if asset_path.lower().startswith(("api/", "media/", "projects/")):
        raise HTTPException(status_code=404, detail="Not found")
    resolved = _resolve_subpath_ci(WEB_DIR, asset_path)
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"Asset '{asset_path}' not found")
    return _serve_media_file(resolved)
