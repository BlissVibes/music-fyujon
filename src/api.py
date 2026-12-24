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
from time import perf_counter as _time_perf
from typing import Any, Optional

_API_SLUG_RE = re.compile(r"^/api/projects/([^/]+)", flags=re.IGNORECASE)

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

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


@app.middleware("http")
async def _api_request_logger(request: Request, call_next):
    path = request.url.path
    if not path.lower().startswith("/api/"):
        return await call_next(request)
    # Skip high-frequency static/poll noise on /api/logs itself
    skip_log = path.lower() == "/api/logs"
    t0 = _time_perf()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        if not skip_log:
            from src.logger import log_event

            dur_ms = round((_time_perf() - t0) * 1000.0, 1)
            m = _API_SLUG_RE.match(path)
            slug = m.group(1) if m else None
            log_event(
                "api",
                "http_request",
                {
                    "method": request.method,
                    "path": path,
                    "query": str(request.url.query or ""),
                    "status_code": status_code,
                    "duration_ms": dur_ms,
                    "slug": slug,
                },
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


TRAINING_SENTIMENTS = {"cooked_gold", "good", "interesting_good", "interesting", "interesting_bad", "bad"}
TRAINING_VERDICTS = {"horrible", "bad", "meh", "good", "fire"}
VALID_REASONING_EFFORTS = {"low", "medium", "high", "xhigh"}
VALID_RECOOK_SCOPES = {
    "full",
    "region",
    "new_from_cooked",
    "rework_around_cooked",
    "keep_good_remake_bad",
}
VALID_REGION_STRATEGIES = {"freestyle_bridge", "improve_existing"}

REASON_LABELS: dict[str, str] = {
    "bpm_mismatch": "BPM did not blend / felt off-grid",
    "voices_overlap": "Voices overlapped / fought for attention",
    "hard_dropout": "Hard dropout / awkward silence dip",
    "changed_too_soon": "Almost worked, then switched/changed too soon",
    "key_clash": "Key / harmony clash",
    "low_end_clash": "Bass / low-end mud or clash",
    "vocals_quiet": "Vocals too quiet / buried",
    "vocals_loud": "Vocals too loud / overpowering",
    "awkward_cut": "Awkward mid-phrase or mid-word cut",
    "great_blend": "Great blend — keep this feel",
    "great_transition": "Great transition — preserve this move",
}


class TrainingRegion(BaseModel):
    id: str
    start_bar: float = Field(ge=0)
    end_bar: float = Field(ge=0)
    sentiment: str
    reasons: list[str] = Field(default_factory=list)
    note: str = ""

    @field_validator("sentiment", mode="before")
    @classmethod
    def _validate_sentiment(cls, value: Any) -> str:
        norm = str(value or "").strip().lower()
        if norm not in TRAINING_SENTIMENTS:
            allowed = ", ".join(sorted(TRAINING_SENTIMENTS))
            raise ValueError(f"sentiment must be one of: {allowed}")
        return norm


class TrainingAnnotationRequest(BaseModel):
    verdict: Optional[str] = None
    reasons: list[str] = Field(default_factory=list)
    overall_note: str = ""
    regions: list[TrainingRegion] = Field(default_factory=list)

    @field_validator("verdict", mode="before")
    @classmethod
    def _validate_verdict(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        norm = str(value).strip().lower()
        if not norm:
            return None
        if norm not in TRAINING_VERDICTS:
            allowed = ", ".join(sorted(TRAINING_VERDICTS))
            raise ValueError(f"verdict must be one of: {allowed}")
        return norm


class RecookRequest(TrainingAnnotationRequest):
    reasoning_effort: Optional[str] = "medium"
    scope: str = "full"  # "full" | "region"
    target_start_bar: Optional[float] = Field(default=None, ge=0)
    target_end_bar: Optional[float] = Field(default=None, ge=0)
    region_strategy: str = "improve_existing"  # "freestyle_bridge" | "improve_existing"

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _validate_reasoning_effort(cls, value: Any) -> Optional[str]:
        if value is None:
            return "medium"
        norm = str(value).strip().lower()
        if not norm:
            return "medium"
        if norm not in VALID_REASONING_EFFORTS:
            allowed = ", ".join(sorted(VALID_REASONING_EFFORTS))
            raise ValueError(f"reasoning_effort must be one of: {allowed}")
        return norm

    @field_validator("scope", mode="before")
    @classmethod
    def _validate_scope(cls, value: Any) -> str:
        norm = str(value or "full").strip().lower() or "full"
        if norm not in VALID_RECOOK_SCOPES:
            allowed = ", ".join(sorted(VALID_RECOOK_SCOPES))
            raise ValueError(f"scope must be one of: {allowed}")
        return norm

    @field_validator("region_strategy", mode="before")
    @classmethod
    def _validate_region_strategy(cls, value: Any) -> str:
        norm = str(value or "improve_existing").strip().lower() or "improve_existing"
        if norm not in VALID_REGION_STRATEGIES:
            allowed = ", ".join(sorted(VALID_REGION_STRATEGIES))
            raise ValueError(f"region_strategy must be one of: {allowed}")
        return norm


class GoldExemplarRequest(BaseModel):
    start_bar: float = Field(ge=0)
    end_bar: float = Field(ge=0)
    note: str = ""
    active_clips: list[dict[str, Any]] = Field(default_factory=list)
    mixer_snapshot: dict[str, Any] = Field(default_factory=dict)
    region_id: Optional[str] = None


class RaveImportRequest(BaseModel):
    url: str
    slug: Optional[str] = None
    human_grade: Optional[float] = Field(default=None, ge=1, le=10)
    notes: str = ""
    reconstruct: bool = True
    download_video: bool = True


class HumanGradeRequest(BaseModel):
    human_grade: float = Field(ge=1, le=10)
    notes: str = ""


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
    """Transcode stem WAV to cached 320k stereo MP3 once (atomic rename, mtime-checked)."""
    stems_root, wav_path, track_key, stem_key = _find_stem_wav_ci(project_dir, track_id, stem)
    cache_dir = stems_root / WEB_CACHE_DIRNAME
    cache_path = cache_dir / f"{track_key}__{stem_key}__320k.mp3"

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
                    "320k",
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


def _scan_rave_ref_media(project_dir: Path) -> dict[str, Any]:
    """Scan a project's media/ folder case-insensitively for Rave.dj reference files."""
    media_dir = _find_child_ci(project_dir, "media", want_dir=True)
    if media_dir is None:
        return {
            "has_rave_ref": False,
            "rave_ref_audio_url": None,
            "rave_ref_video_url": None,
        }

    wav_file: Optional[Path] = None
    raw_mp3_file: Optional[Path] = None
    raw_audio_file: Optional[Path] = None
    other_audio_file: Optional[Path] = None
    video_file: Optional[Path] = None
    meta_file: Optional[Path] = None

    for entry in sorted(media_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file():
            continue
        name_lower = entry.name.lower()
        ext_lower = entry.suffix.lower()
        if name_lower == "rave_ref_meta.json":
            meta_file = entry
        elif name_lower == "rave_ref.wav":
            wav_file = entry
        elif name_lower == "rave_ref_raw.mp3":
            raw_mp3_file = entry
        elif name_lower.startswith("rave_ref_raw.") and ext_lower in AUDIO_EXTS:
            raw_audio_file = raw_audio_file or entry
        elif name_lower.startswith("rave_ref") and ext_lower in AUDIO_EXTS:
            other_audio_file = other_audio_file or entry
        elif name_lower == "rave_ref.mp4":
            video_file = entry

    audio_file = wav_file or raw_mp3_file or raw_audio_file or other_audio_file
    slug = project_dir.name
    audio_url = f"/media/{slug}/media/{audio_file.name}" if audio_file else None
    video_url = f"/media/{slug}/media/{video_file.name}" if video_file else None
    return {
        "has_rave_ref": bool(audio_file or video_file or meta_file),
        "rave_ref_audio_url": audio_url,
        "rave_ref_video_url": video_url,
    }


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
    rave_ref = _scan_rave_ref_media(project_dir)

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
        **rave_ref,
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
    pre_edit = _read_json(arr_path) if arr_path.exists() else None
    _write_json_atomic(arr_path, arrangement)

    edit_diff_summary: list[str] = []
    try:
        from src.edit_tracker import record_user_edit

        edit_diff = record_user_edit(project_dir, real_name, pre_edit, arrangement)
        if edit_diff:
            edit_diff_summary = list(edit_diff.get("summary_bullets") or [])
    except Exception:
        pass

    snap_name: Optional[str] = None
    try:
        from src.logger import log_event, snapshot_arrangement

        snap = snapshot_arrangement(project_dir, real_name, arrangement, max_keep=60)
        snap_name = snap.name if snap else None
        log_event(
            "timeline",
            "arrangement_saved",
            {
                "slug": project_dir.name,
                "name": real_name,
                "clip_count": len(arrangement.get("clips", [])),
                "edit_diff_summary": edit_diff_summary,
                "snapshot": snap_name,
            },
            project_dir=project_dir,
        )
    except Exception:
        pass

    return {
        "status": "saved",
        "project": project_dir.name,
        "name": real_name,
        "path": str(arr_path.relative_to(REPO_ROOT).as_posix()),
        "clip_count": len(arrangement.get("clips", [])),
        "saved_at": _utc_now(),
        "edit_diff_summary": edit_diff_summary,
        "snapshot": snap_name,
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


def _build_web_player_matched_arrangement(
    raw_arr: dict[str, Any],
    mixer: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Return a render-only copy of `raw_arr` matching what Web Studio plays live.

    - Zeroes `pitch_shift_semitones` (Web Player plays stems at original pitch)
    - Strips `eq.lowpass_hz` / `eq.mid_db` / `eq.high_db` / `eq.low_db` (keeps only `highpass_hz`)
    - Bakes left-sidebar mixer `volume`, `mute`, `solo`, and `hpf` (140 Hz) into clips
    """
    import copy
    import math

    arr = copy.deepcopy(raw_arr)
    for t in arr.get("tracks") or []:
        if isinstance(t, dict):
            t["pitch_shift_semitones"] = 0

    mixer_ci: dict[str, dict[str, Any]] = {}
    if isinstance(mixer, dict):
        for k, v in mixer.items():
            if isinstance(v, dict):
                mixer_ci[str(k).strip().lower()] = v
    any_solo = any(bool(v.get("solo")) for v in mixer_ci.values())

    matched_clips: list[dict[str, Any]] = []
    for c in arr.get("clips") or []:
        if not isinstance(c, dict):
            continue
        lane_k = f"{str(c.get('track_id', '')).strip().lower()}::{str(c.get('stem', '')).strip().lower()}"
        m_cfg = mixer_ci.get(lane_k) or {}
        if m_cfg.get("mute") or (any_solo and not m_cfg.get("solo")):
            continue

        # Strip muffling EQ cuts; keep only highpass_hz if set
        if isinstance(c.get("eq"), dict):
            hp = c["eq"].get("highpass_hz")
            if hp is not None:
                c["filter"] = c.get("filter") if isinstance(c.get("filter"), dict) else {}
                c["filter"].setdefault("highpass_hz", hp)
            c.pop("eq", None)

        # Bake channel volume fader (linear gain -> dB)
        if "volume" in m_cfg:
            vol = float(m_cfg.get("volume", 1.0))
            if vol <= 0.0001:
                continue
            c["gain_db"] = round(float(c.get("gain_db", 0.0)) + 20.0 * math.log10(vol), 2)

        # Bake channel 140 Hz HPF toggle
        if m_cfg.get("hpf"):
            flt = c.get("filter") if isinstance(c.get("filter"), dict) else {}
            cur_hp = float(flt.get("highpass_hz") or 0.0)
            flt["highpass_hz"] = max(cur_hp, 140.0)
            c["filter"] = flt

        matched_clips.append(c)

    arr["clips"] = matched_clips
    return arr


@app.post("/api/projects/{slug}/render/{name}")
async def render_arrangement_endpoint(slug: str, name: str, request: Request) -> JSONResponse:
    project_dir = _require_project_dir(slug)
    arr_path, real_name = _resolve_arrangement_path(project_dir, name, allow_create=False)
    _, flat_stems = _scan_stems(project_dir)

    body: dict[str, Any] = {}
    try:
        raw_body = await request.body()
        if raw_body:
            parsed = json.loads(raw_body.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict):
                body = parsed
    except Exception:
        body = {}

    match_web_player = bool(body.get("match_web_player", False))
    mixer_cfg = body.get("mixer") if isinstance(body.get("mixer"), dict) else None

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
    tmp_arr_path: Optional[Path] = None
    render_arr_path = arr_path
    try:
        if match_web_player:
            import tempfile

            raw_arr = _read_json(arr_path)
            matched_arr = _build_web_player_matched_arrangement(raw_arr, mixer=mixer_cfg)
            tf = tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", prefix="fyujon_webmatch_", delete=False, encoding="utf-8"
            )
            json.dump(matched_arr, tf, indent=2, ensure_ascii=False)
            tf.close()
            tmp_arr_path = Path(tf.name)
            render_arr_path = tmp_arr_path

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
                    kwargs[p_name] = render_arr_path
                elif pl in {"arrangement", "arrangement_name", "name"}:
                    kwargs[p_name] = real_name
                elif pl in {"out_name", "output_name"}:
                    kwargs[p_name] = real_name
                elif pl in {"output_path", "out_path", "output"}:
                    kwargs[p_name] = expected_out
                elif pl == "auto_bass_hpf" and match_web_player:
                    kwargs[p_name] = False
            result = fn(**kwargs) if kwargs else fn(project_dir, render_arr_path, expected_out)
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
    finally:
        if tmp_arr_path is not None and tmp_arr_path.exists():
            try:
                tmp_arr_path.unlink()
            except Exception:
                pass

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


@app.post("/api/projects/{slug}/render-live/{name}")
async def render_live_web_endpoint(slug: str, name: str, request: Request) -> JSONResponse:
    """Save a browser OfflineAudioContext WAV export verbatim and encode a 320k MP3 sibling."""
    project_dir = _require_project_dir(slug)
    _, real_name = _resolve_arrangement_path(project_dir, name, allow_create=True)
    raw_wav = await request.body()
    if not raw_wav or len(raw_wav) < 44:
        raise HTTPException(status_code=400, detail="Empty or invalid WAV payload.")

    renders_dir = project_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    stem_name = f"{real_name}_live"
    wav_path = renders_dir / f"{stem_name}.wav"
    mp3_path = renders_dir / f"{stem_name}.mp3"

    tmp_wav = renders_dir / f".{stem_name}.{uuid.uuid4().hex[:8]}.tmp.wav"
    tmp_wav.write_bytes(raw_wav)
    tmp_wav.replace(wav_path)

    mp3_ok = False
    try:
        ffmpeg_bin = _get_ffmpeg()
        tmp_mp3 = renders_dir / f".{stem_name}.{uuid.uuid4().hex[:8]}.tmp.mp3"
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
                "320k",
                str(tmp_mp3),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and tmp_mp3.exists() and tmp_mp3.stat().st_size > 0:
            tmp_mp3.replace(mp3_path)
            mp3_ok = True
        elif tmp_mp3.exists():
            tmp_mp3.unlink()
    except Exception:
        mp3_ok = False

    try:
        from src.logger import log_event

        log_event(
            "pipeline",
            "render_live_web",
            {
                "slug": project_dir.name,
                "name": real_name,
                "wav_bytes": len(raw_wav),
                "mp3_ok": mp3_ok,
            },
            project_dir=project_dir,
        )
    except Exception:
        pass

    out_file = mp3_path if mp3_ok else wav_path
    return JSONResponse(
        status_code=200,
        content={
            "status": "rendered",
            "arrangement": real_name,
            "mode": "live_web",
            "audio_url": f"/media/{project_dir.name}/renders/{out_file.name}",
            "wav_url": f"/media/{project_dir.name}/renders/{wav_path.name}",
            "filename": out_file.name,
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
# Training Mode Annotations, DPO Feedback Logging & Recook Jobs
# ---------------------------------------------------------------------------

_TRAINING_JOBS: dict[str, dict[str, Any]] = {}
_TRAINING_JOBS_LOCK = threading.Lock()
_TRAINING_IO_LOCK = threading.Lock()

_SENTIMENT_HEADINGS: list[tuple[str, str]] = [
    ("cooked_gold", "🔥 OMG I COOKED — GOLD EXEMPLAR (LONG-TERM NORTH-STAR / HIGHEST WEIGHT)"),
    ("good", "WHAT WORKED (KEEP / PRESERVE)"),
    ("interesting_good", "ALMOST RIGHT — LEAN INTO THIS"),
    ("interesting", "MIDDLE / INTERESTING (EXPLORE CAREFULLY)"),
    ("interesting_bad", "ALMOST RIGHT THEN RUINED IT — KEEP SETUP, FIX TURN"),
    ("bad", "WRONG / HORRIBLE HERE — FIX OR REPLACE"),
]


def _fmt_bar_num(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:g}"


def _format_bar_range(start_bar: float, end_bar: float) -> str:
    s = min(float(start_bar), float(end_bar))
    e = max(float(start_bar), float(end_bar))
    json_range = f"JSON [{_fmt_bar_num(s)}, {_fmt_bar_num(e)})"
    if e <= s:
        return f"Bar {_fmt_bar_num(s + 1)} ({json_range})"
    if abs(s - round(s)) < 1e-6 and abs(e - round(e)) < 1e-6:
        return f"Bars {_fmt_bar_num(s + 1)}–{_fmt_bar_num(e)} ({json_range})"
    return f"Bars {_fmt_bar_num(s + 1)}–{_fmt_bar_num(e + 1)} ({json_range})"


def _format_reason_label(code: str) -> str:
    cleaned = str(code or "").strip()
    if not cleaned:
        return ""
    return REASON_LABELS.get(cleaned.lower(), cleaned)


def _compile_recook_feedback(arr_id: str, req: TrainingAnnotationRequest) -> str:
    lines: list[str] = []

    if (
        isinstance(req, RecookRequest)
        and (req.scope or "full").strip().lower() == "keep_good_remake_bad"
    ):
        def _reg_sort_key(r: TrainingRegion) -> tuple[float, float]:
            return (min(float(r.start_bar), float(r.end_bar)), max(float(r.start_bar), float(r.end_bar)))

        def _format_reg_bullet(reg: TrainingRegion, tag: str) -> str:
            bar_label = _format_bar_range(reg.start_bar, reg.end_bar)
            reason_labels = [_format_reason_label(r) for r in reg.reasons if _format_reason_label(r)]
            details: list[str] = []
            if reason_labels:
                details.append("; ".join(reason_labels))
            if reg.note.strip():
                details.append(f"Note: {reg.note.strip()}")
            detail_str = f" — {' | '.join(details)}" if details else ""
            return f"- **{bar_label}** `[{reg.sentiment.lower()}]` ({tag}){detail_str}"

        good_regs = sorted(
            [r for r in req.regions if r.sentiment.lower() in {"cooked_gold", "good"}],
            key=_reg_sort_key,
        )
        bad_regs = sorted(
            [r for r in req.regions if r.sentiment.lower() in {"bad", "interesting_bad"}],
            key=_reg_sort_key,
        )

        lines.extend(
            [
                "## 🔁 KEEP GOOD & GOLD SECTIONS, REMAKE BAD SECTIONS",
                "",
                "### STRICTLY LOCKED — KEEP & PRESERVE VERBATIM",
                "Preserve every clip, timing, blend, and feel inside these sections verbatim (and closely recreate their blend if upgrading a Rave.dj reference):",
            ]
        )
        if good_regs:
            for reg in good_regs:
                lines.append(_format_reg_bullet(reg, "STRICTLY LOCKED — KEEP & PRESERVE VERBATIM"))
        else:
            lines.append("- (None marked — preserve any strong, cohesive moments where possible.)")

        lines.extend(
            [
                "",
                "### REMAKE / REPLACE",
                "Fix the issues noted below and bridge seamlessly into adjacent locked good sections with zero hard seams or dropouts:",
            ]
        )
        if bad_regs:
            for reg in bad_regs:
                lines.append(_format_reg_bullet(reg, "REMAKE / REPLACE"))
        else:
            lines.append("- (None marked — focus on seamless transitions and polishing the remaining unrated areas.)")
        lines.append("")

    elif (
        isinstance(req, RecookRequest)
        and (req.scope or "full").strip().lower() in {"region", "rework_around_cooked", "new_from_cooked"}
        and req.target_start_bar is not None
        and req.target_end_bar is not None
    ):
        scope_norm = (req.scope or "full").strip().lower()
        s = min(float(req.target_start_bar), float(req.target_end_bar))
        e = max(float(req.target_start_bar), float(req.target_end_bar))
        s_str = _fmt_bar_num(s)
        e_str = _fmt_bar_num(e)
        s_disp = _fmt_bar_num(s + 1)
        e_disp = _fmt_bar_num(e + 1)
        before_str = _fmt_bar_num(max(0.0, s - 4.0))
        after_str = _fmt_bar_num(e + 4.0)

        if scope_norm == "rework_around_cooked":
            lines.extend(
                [
                    "## 🔥 REWORK SONG AROUND COOKED CENTERPIECE (LOCK HIGHLIGHTED SECTION)",
                    f"- **Cooked Centerpiece Boundary:** Bars {s_disp}–{e_disp} (0-indexed JSON `[{s_str}, {e_str})`).",
                    f"- **STRICT LOCK:** **DO NOT modify, delete, or shift any clip inside `[{s_str}, {e_str})`** — preserve the user's cooked moment verbatim from the previous arrangement!",
                    f"- **Goal:** Rebuild and re-arrange the **entire rest of the song** (`0..{s_str}` and `{e_str}..total_bars`) so it builds seamlessly into this cooked centerpiece, matches its energy/blend density/harmonic pocket, and flows smoothly out of it with zero hard seams or dropouts.",
                    "",
                ]
            )
        elif scope_norm == "new_from_cooked":
            lines.extend(
                [
                    "## 🔥 NEW VERSION INSPIRED BY COOKED SECTION (STYLE & VIBE BLUEPRINT)",
                    f"- **Anchor Blueprint:** Bars {s_disp}–{e_disp} (0-indexed JSON `[{s_str}, {e_str})`).",
                    f"- **Goal:** Treat the user's cooked moment in `[{s_str}, {e_str})` as the north-star aesthetic, groove, density, and blend signature. Compose a **fresh, cohesive new version** of the full song that feels like that moment from start to finish (you may reprise, expand, or evolve the cooked section as the emotional peak).",
                    "",
                ]
            )
        else:
            strategy = (req.region_strategy or "improve_existing").strip().lower()
            lines.extend(
                [
                    "## SURGICAL SECTION RE-COOK (INPAINTING — LOCK REST OF SONG)",
                    f"- **Target Locked Boundary:** Bars {s_disp}–{e_disp} (0-indexed JSON `[{s_str}, {e_str})`).",
                    f"- **STRICT LOCK:** **DO NOT modify, delete, or shift any clip completely outside `[{s_str}, {e_str})`** — preserve them verbatim from the previous arrangement!",
                ]
            )
            if strategy == "freestyle_bridge":
                lines.append(
                    f"- **Strategy (`freestyle_bridge`):** Freely replace/invent clips inside `[{s_str}, {e_str})` to create the smoothest possible bridge between the moments immediately before (`bars {before_str}–{s_str}`) and immediately after (`bars {e_str}–{after_str}`)."
                )
            else:
                lines.append(
                    f"- **Strategy (`improve_existing`):** Keep the user's core clip layout/ideas inside `[{s_str}, {e_str})` and refine their timing, fades, `fit_to_clip` stretch, `gain_curve`, and EQ so they blend seamlessly with the moments immediately before (`bars {before_str}–{s_str}`) and after (`bars {e_str}–{after_str}`)."
                )
            lines.append("")

    lines.extend([f"# Producer Training Critique for `{arr_id}`", ""])

    verdict_display = req.verdict.strip().upper() if req.verdict else "UNRATED"
    lines.append(f"**Overall Verdict:** {verdict_display}")

    global_reasons = [_format_reason_label(r) for r in req.reasons if _format_reason_label(r)]
    if global_reasons:
        lines.append("**Global Reasons:**")
        for label in global_reasons:
            lines.append(f"- {label}")

    if req.overall_note.strip():
        lines.append(f"**Overall Producer Note:** {req.overall_note.strip()}")

    grouped: dict[str, list[TrainingRegion]] = {key: [] for key, _ in _SENTIMENT_HEADINGS}
    for region in req.regions:
        grouped.setdefault(region.sentiment.lower(), []).append(region)

    for sentiment_key, heading in _SENTIMENT_HEADINGS:
        regs = sorted(
            grouped.get(sentiment_key) or [],
            key=lambda r: (min(float(r.start_bar), float(r.end_bar)), max(float(r.start_bar), float(r.end_bar))),
        )
        if not regs:
            continue
        lines.extend(["", f"## {heading}"])
        for reg in regs:
            bar_label = _format_bar_range(reg.start_bar, reg.end_bar)
            reason_labels = [_format_reason_label(r) for r in reg.reasons if _format_reason_label(r)]
            details: list[str] = []
            if reason_labels:
                details.append("; ".join(reason_labels))
            if reg.note.strip():
                details.append(f"Note: {reg.note.strip()}")
            detail_str = f" — {' | '.join(details)}" if details else ""
            lines.append(f"- **{bar_label}**{detail_str}")

    lines.extend(
        [
            "",
            "## Mandatory Round-2 Continuity Rules",
            "- Keep `hard_seams == 0` (stagger/overlap cross-track stems across every section boundary).",
            "- Keep `dropout_windows == 0` (no awkward interior silences).",
            "- Keep `overlap_bars_pct >= 70%` (continuous cohesive mashup blending).",
            "- No V-shaped dip-to-zero fades across transitions; use smooth equal-power crossfades and highpass filtering instead of killing energy.",
        ]
    )
    return "\n".join(lines).strip()


def _training_dir(project_dir: Path) -> Path:
    existing = _find_child_ci(project_dir, "training", want_dir=True)
    return existing if existing is not None else (project_dir / "training")


def _training_file(project_dir: Path, filename: str) -> Path:
    tdir = _training_dir(project_dir)
    existing = _find_child_ci(tdir, filename, want_dir=False)
    return existing if existing is not None else (tdir / filename)


def _empty_training_record(arr_id: str) -> dict[str, Any]:
    return {
        "arrangement_id": arr_id,
        "verdict": None,
        "reasons": [],
        "overall_note": "",
        "regions": [],
        "updated_at": None,
    }


def _load_training_annotations(project_dir: Path) -> dict[str, dict[str, Any]]:
    ann_path = _training_file(project_dir, "annotations.json")
    raw = _read_json(ann_path)
    if not isinstance(raw, dict):
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for k, v in raw.items():
        if isinstance(v, dict):
            normalized[str(k).strip().lower()] = v
    return normalized


def _save_training_annotation(project_dir: Path, arr_id: str, req: TrainingAnnotationRequest) -> dict[str, Any]:
    record = {
        "arrangement_id": arr_id,
        "verdict": req.verdict,
        "reasons": [r.strip().lower() for r in req.reasons if isinstance(r, str) and r.strip()],
        "overall_note": (req.overall_note or "").strip(),
        "regions": [
            {
                "id": r.id.strip() or f"reg_{idx + 1}",
                "start_bar": min(float(r.start_bar), float(r.end_bar)),
                "end_bar": max(float(r.start_bar), float(r.end_bar)),
                "sentiment": r.sentiment,
                "reasons": [x.strip().lower() for x in r.reasons if isinstance(x, str) and x.strip()],
                "note": (r.note or "").strip(),
            }
            for idx, r in enumerate(req.regions)
        ],
        "updated_at": _utc_now(),
    }
    key = arr_id.strip().lower()
    with _TRAINING_IO_LOCK:
        ann_path = _training_file(project_dir, "annotations.json")
        store = _load_training_annotations(project_dir)
        store[key] = record
        _write_json_atomic(ann_path, store)
    return record


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    with _TRAINING_IO_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _next_version_for_provider(project_dir: Path, provider: str, current_iteration: int = 1) -> int:
    prov_lower = (provider or "unknown").strip().lower()
    max_ver = 0
    for item in _scan_arrangements(project_dir):
        if str(item.get("provider", "")).strip().lower() != prov_lower:
            continue
        try:
            iter_val = int(item.get("iteration") or 0)
        except (TypeError, ValueError):
            iter_val = 0
        max_ver = max(max_ver, iter_val)
        m = re.search(r"_v(\d+)$", str(item.get("id", "")), flags=re.IGNORECASE)
        if m:
            max_ver = max(max_ver, int(m.group(1)))
    if max_ver <= 0:
        max_ver = max(1, int(current_iteration or 1))
    return max_ver + 1


def _update_training_job(job_id: str, **updates: Any) -> None:
    with _TRAINING_JOBS_LOCK:
        job = _TRAINING_JOBS.get(job_id)
        if job is None:
            return
        job.update(updates)
        job["updated_at"] = _utc_now()


def _snippet(stdout: str, stderr: str, limit: int = 1200) -> str:
    combined = "\n".join(part for part in ((stderr or "").strip(), (stdout or "").strip()) if part).strip()
    if len(combined) > limit:
        return combined[-limit:]
    return combined


@app.get("/api/projects/{slug}/training/{name}")
def get_training_annotation(slug: str, name: str) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    _, arr_id = _resolve_arrangement_path(project_dir, name)
    store = _load_training_annotations(project_dir)
    record = store.get(arr_id.lower()) or _empty_training_record(arr_id)
    return {"ok": True, "arrangement_id": arr_id, "data": record}


@app.put("/api/projects/{slug}/training/{name}")
def save_training_annotation(slug: str, name: str, payload: TrainingAnnotationRequest) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    _, arr_id = _resolve_arrangement_path(project_dir, name)
    record = _save_training_annotation(project_dir, arr_id, payload)
    return {"ok": True, "arrangement_id": arr_id, "data": record}


@app.post("/api/projects/{slug}/training/{name}/recook")
def recook_training_arrangement(slug: str, name: str, payload: RecookRequest) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    clean_slug = project_dir.name
    arr_path, arr_id = _resolve_arrangement_path(project_dir, name)

    record = _save_training_annotation(project_dir, arr_id, payload)
    arr_data = _read_json(arr_path)
    if not isinstance(arr_data, dict):
        arr_data = {}
    gen = arr_data.get("generator") if isinstance(arr_data.get("generator"), dict) else {}

    provider = str(gen.get("provider") or "unknown").strip() or "unknown"
    model = str(gen.get("model") or "unknown").strip() or "unknown"
    try:
        iteration = int(arr_data.get("iteration") or 1)
    except (TypeError, ValueError):
        iteration = 1

    if provider.lower() == "chatgpt" and model.lower() in {"unknown", ""}:
        from src.arrange_runner import DEFAULT_CODEX_MODEL

        model = DEFAULT_CODEX_MODEL

    next_version = _next_version_for_provider(project_dir, provider, current_iteration=iteration)
    compiled = _compile_recook_feedback(arr_id, payload)
    effort = (payload.reasoning_effort or "medium").strip().lower()
    scope = (payload.scope or "full").strip().lower()
    region_strategy = (payload.region_strategy or "improve_existing").strip().lower()
    target_start_bar = payload.target_start_bar
    target_end_bar = payload.target_end_bar

    feedback_log_entry = {
        "timestamp": _utc_now(),
        "project_slug": clean_slug,
        "arrangement_id": arr_id,
        "provider": provider,
        "model": model,
        "iteration": iteration,
        "verdict": record["verdict"],
        "reasons": record["reasons"],
        "overall_note": record["overall_note"],
        "regions": record["regions"],
        "scope": scope,
        "target_start_bar": target_start_bar,
        "target_end_bar": target_end_bar,
        "region_strategy": region_strategy,
        "compiled_feedback": compiled,
        "next_version": next_version,
    }
    _append_jsonl(_training_file(project_dir, "feedback_log.jsonl"), feedback_log_entry)

    if provider.lower() == "chatgpt":
        job_id = f"recook_{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        with _TRAINING_JOBS_LOCK:
            _TRAINING_JOBS[job_id] = {
                "job_id": job_id,
                "project_slug": clean_slug,
                "source_arrangement_id": arr_id,
                "provider": provider,
                "model": model,
                "next_version": next_version,
                "reasoning_effort": effort,
                "scope": scope,
                "target_start_bar": target_start_bar,
                "target_end_bar": target_end_bar,
                "region_strategy": region_strategy,
                "status": "arranging",
                "stage": "arranging",
                "message": f"Running ChatGPT arranger for {provider}_v{next_version}...",
                "created_at": now,
                "updated_at": now,
                "completed_at": None,
                "new_arrangement_id": None,
                "new_arrangement_path": None,
                "render_mp3": None,
                "render_mp3_path": None,
                "error": None,
                "log_tail": "",
            }

        def _run_recook_job() -> None:
            try:
                arrange_cmd = [
                    sys.executable,
                    "-m",
                    "src.arrange_runner",
                    clean_slug,
                    "--provider",
                    "chatgpt",
                    "--model",
                    model,
                    "--version",
                    str(next_version),
                    "--iterate-from",
                    str(arr_path),
                    "--reasoning-effort",
                    effort,
                    "--timeout",
                    "600",
                    "--feedback",
                    compiled,
                ]
                arrange_proc = subprocess.run(
                    arrange_cmd,
                    cwd=str(REPO_ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                arrange_log = _snippet(arrange_proc.stdout, arrange_proc.stderr)
                if arrange_proc.returncode != 0:
                    _update_training_job(
                        job_id,
                        status="error",
                        stage="arranging",
                        message="Arrangement generation failed.",
                        error=arrange_log or f"arrange_runner exited with code {arrange_proc.returncode}",
                        log_tail=arrange_log,
                        completed_at=_utc_now(),
                    )
                    return

                arr_dir = _find_child_ci(project_dir, "arrangements", want_dir=True) or (project_dir / "arrangements")
                new_arr_path = _find_child_ci(arr_dir, f"chatgpt_v{next_version}.json", want_dir=False)
                if new_arr_path is None:
                    new_arr_path = arr_dir / f"chatgpt_v{next_version}.json"
                if not new_arr_path.exists():
                    _update_training_job(
                        job_id,
                        status="error",
                        stage="arranging",
                        message="Expected arrangement output file was not created.",
                        error=f"Missing output file: {new_arr_path}",
                        log_tail=arrange_log,
                        completed_at=_utc_now(),
                    )
                    return

                new_arr_id = new_arr_path.stem
                _update_training_job(
                    job_id,
                    status="rendering",
                    stage="rendering",
                    message=f"Rendering {new_arr_id}...",
                    new_arrangement_id=new_arr_id,
                    new_arrangement_path=str(new_arr_path),
                    log_tail=arrange_log,
                )

                render_cmd = [
                    sys.executable,
                    "-m",
                    "src.render",
                    clean_slug,
                    str(new_arr_path),
                ]
                render_proc = subprocess.run(
                    render_cmd,
                    cwd=str(REPO_ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                render_log = _snippet(render_proc.stdout, render_proc.stderr)
                if render_proc.returncode != 0:
                    _update_training_job(
                        job_id,
                        status="error",
                        stage="rendering",
                        message="Audio render failed.",
                        error=render_log or f"render exited with code {render_proc.returncode}",
                        log_tail=render_log,
                        completed_at=_utc_now(),
                    )
                    return

                renders_dir = _find_child_ci(project_dir, "renders", want_dir=True)
                mp3_file = _find_child_ci(renders_dir, f"{new_arr_id}.mp3", want_dir=False) if renders_dir else None
                render_mp3_url = f"/media/{clean_slug}/renders/{mp3_file.name}" if mp3_file else None
                _update_training_job(
                    job_id,
                    status="done",
                    stage="done",
                    message=f"Recooked and rendered {new_arr_id}.",
                    new_arrangement_id=new_arr_id,
                    new_arrangement_path=str(new_arr_path),
                    render_mp3=render_mp3_url,
                    render_mp3_path=str(mp3_file) if mp3_file else None,
                    log_tail=render_log,
                    completed_at=_utc_now(),
                )
            except Exception as exc:
                _update_training_job(
                    job_id,
                    status="error",
                    message=f"Recook job crashed: {exc}",
                    error=str(exc),
                    completed_at=_utc_now(),
                )

        threading.Thread(target=_run_recook_job, name=f"fyujon-{job_id}", daemon=True).start()
        return {
            "ok": True,
            "mode": "background_job",
            "job_id": job_id,
            "provider": provider,
            "model": model,
            "next_version": next_version,
            "compiled_feedback": compiled,
        }

    from src.arrange_runner import build_prompt_packet

    brief_path = build_prompt_packet(
        slug=clean_slug,
        version=next_version,
        provider_label=provider,
        iterate_from=arr_path,
        feedback=compiled,
    )
    queue_entry = {
        "timestamp": _utc_now(),
        "project_slug": clean_slug,
        "source_arrangement_id": arr_id,
        "provider": provider,
        "model": model,
        "next_version": next_version,
        "brief_path": str(brief_path),
        "verdict": record["verdict"],
        "reasons": record["reasons"],
        "overall_note": record["overall_note"],
        "regions": record["regions"],
        "scope": scope,
        "target_start_bar": target_start_bar,
        "target_end_bar": target_end_bar,
        "region_strategy": region_strategy,
        "compiled_feedback": compiled,
        "status": "queued",
    }
    _append_jsonl(_training_file(project_dir, "recook_queue.jsonl"), queue_entry)
    return {
        "ok": True,
        "mode": "brief_queued",
        "provider": provider,
        "model": model,
        "next_version": next_version,
        "brief_path": str(brief_path),
        "compiled_feedback": compiled,
    }


@app.post("/api/projects/{slug}/training/{name}/gold-exemplar")
def save_gold_exemplar(slug: str, name: str, payload: GoldExemplarRequest) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    clean_slug = project_dir.name
    arr_path, arr_id = _resolve_arrangement_path(project_dir, name, allow_create=False)
    arr_data = load_json(arr_path) if arr_path.exists() else {}
    gen = arr_data.get("generator") if isinstance(arr_data.get("generator"), dict) else {}
    provider = str(gen.get("provider") or "unknown").strip().lower()
    model = str(gen.get("model") or "unknown").strip()
    iteration = int(gen.get("iteration") or 1)

    s_bar = min(float(payload.start_bar), float(payload.end_bar))
    e_bar = max(float(payload.start_bar), float(payload.end_bar))
    exemplar_id = f"gold_{uuid.uuid4().hex[:10]}"
    entry = {
        "exemplar_id": exemplar_id,
        "timestamp": _utc_now(),
        "project_slug": clean_slug,
        "arrangement_id": arr_id,
        "provider": provider,
        "model": model,
        "iteration": iteration,
        "region_id": payload.region_id,
        "start_bar": s_bar,
        "end_bar": e_bar,
        "note": payload.note.strip(),
        "reward_weight": 3.0,
        "is_gold_exemplar": True,
        "active_clips": payload.active_clips,
        "mixer_snapshot": payload.mixer_snapshot,
    }
    _append_jsonl(_training_file(project_dir, "gold_exemplars.jsonl"), entry)
    return {"ok": True, "exemplar_id": exemplar_id, "arrangement_id": arr_id}


@app.get("/api/projects/{slug}/jobs/{job_id}")
def get_training_job(slug: str, job_id: str) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    with _TRAINING_JOBS_LOCK:
        job = _TRAINING_JOBS.get(job_id)
        if job is None or str(job.get("project_slug", "")).lower() != project_dir.name.lower():
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        snapshot = dict(job)
    return {"ok": True, "job": snapshot}


# ---------------------------------------------------------------------------
# Rave.dj Reference Import Jobs
# ---------------------------------------------------------------------------

_RAVE_JOBS: dict[str, dict[str, Any]] = {}
_RAVE_JOBS_LOCK = threading.Lock()


def _update_rave_job(job_id: str, **updates: Any) -> None:
    with _RAVE_JOBS_LOCK:
        job = _RAVE_JOBS.get(job_id)
        if job is None:
            return
        job.update(updates)
        job["updated_at"] = _utc_now()


def _extract_rave_slug_from_stdout(stdout: str) -> Optional[str]:
    """Extract the resulting project slug from `src.reconstruct import` stdout."""
    text = stdout or ""
    # Try parsing the trailing JSON summary printed by src.reconstruct import.
    pos = len(text)
    while True:
        idx = text.rfind("{", 0, pos)
        if idx == -1:
            break
        try:
            candidate = json.loads(text[idx:])
        except json.JSONDecodeError:
            pos = idx
            continue
        if isinstance(candidate, dict):
            slug_val = candidate.get("slug")
            if isinstance(slug_val, str) and slug_val.strip():
                return slug_val.strip()
        pos = idx

    # Fallback: match a "slug": "..." or slug=... line case-insensitively.
    m = re.search(r'"slug"\s*:\s*"([^"]+)"', text, flags=re.IGNORECASE)
    if m and m.group(1).strip():
        return m.group(1).strip()
    m = re.search(r'\bslug\s*[:=]\s*([a-zA-Z0-9._-]+)', text, flags=re.IGNORECASE)
    if m and m.group(1).strip():
        return m.group(1).strip()
    return None


@app.post("/api/rave/import")
def start_rave_import(payload: RaveImportRequest) -> dict[str, Any]:
    url = (payload.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="url must not be empty")

    requested_slug: Optional[str] = None
    if payload.slug is not None and payload.slug.strip():
        requested_slug = _safe_segment(payload.slug)

    job_id = f"rave_{uuid.uuid4().hex[:10]}"
    now = _utc_now()
    with _RAVE_JOBS_LOCK:
        _RAVE_JOBS[job_id] = {
            "job_id": job_id,
            "url": url,
            "requested_slug": requested_slug,
            "slug": requested_slug,
            "reconstruct": bool(payload.reconstruct),
            "download_video": bool(payload.download_video),
            "human_grade": payload.human_grade,
            "notes": (payload.notes or "").strip(),
            "status": "importing",
            "stage": "importing",
            "message": f"Importing Rave.dj reference from {url}...",
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
            "error": None,
            "log_tail": "",
            "grade_recorded": False,
            "grade_error": None,
        }

    def _run_rave_import_job() -> None:
        try:
            before_dirs: set[str] = set()
            if PROJECTS_DIR.exists():
                before_dirs = {
                    p.name.lower() for p in PROJECTS_DIR.iterdir() if p.is_dir()
                }

            cmd = [sys.executable, "-m", "src.reconstruct", "import", url]
            if requested_slug:
                cmd.extend(["--slug", requested_slug])
            if payload.reconstruct:
                cmd.append("--reconstruct")
            if payload.download_video:
                cmd.append("--download-video")

            proc = subprocess.run(
                cmd,
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            log_tail = _snippet(proc.stdout, proc.stderr, limit=2000)

            if proc.returncode != 0:
                _update_rave_job(
                    job_id,
                    status="error",
                    stage="importing",
                    message="Rave.dj import failed.",
                    error=log_tail or f"src.reconstruct exited with code {proc.returncode}",
                    log_tail=log_tail,
                    completed_at=_utc_now(),
                )
                return

            resolved_slug: Optional[str] = requested_slug
            if not resolved_slug:
                resolved_slug = _extract_rave_slug_from_stdout(proc.stdout)
            if not resolved_slug and PROJECTS_DIR.exists():
                new_dirs = [
                    p
                    for p in PROJECTS_DIR.iterdir()
                    if p.is_dir() and p.name.lower() not in before_dirs
                ]
                candidates = new_dirs or [p for p in PROJECTS_DIR.iterdir() if p.is_dir()]
                if candidates:
                    newest = max(candidates, key=lambda p: p.stat().st_mtime)
                    resolved_slug = newest.name

            project_dir: Optional[Path] = _find_project_dir(resolved_slug) if resolved_slug else None
            if project_dir is not None:
                resolved_slug = project_dir.name

            grade_recorded = False
            grade_error: Optional[str] = None
            if payload.human_grade is not None and project_dir is not None:
                arr_dir = _find_child_ci(project_dir, "arrangements", want_dir=True)
                ref_arr_path = (
                    _find_child_ci(arr_dir, "rave_ref_v1.json", want_dir=False)
                    if arr_dir is not None
                    else None
                )
                if ref_arr_path is not None and ref_arr_path.exists():
                    try:
                        from src.scoring import record_human_grade

                        record_human_grade(
                            project_dir,
                            ref_arr_path,
                            payload.human_grade,
                            (payload.notes or "").strip(),
                        )
                        grade_recorded = True
                    except Exception as grade_exc:
                        grade_error = str(grade_exc)

            _update_rave_job(
                job_id,
                status="done",
                stage="done",
                slug=resolved_slug,
                message=(
                    f"Imported Rave.dj reference into '{resolved_slug}'."
                    if resolved_slug
                    else "Rave.dj import completed."
                ),
                log_tail=log_tail,
                grade_recorded=grade_recorded,
                grade_error=grade_error,
                completed_at=_utc_now(),
            )
        except Exception as exc:
            _update_rave_job(
                job_id,
                status="error",
                stage="importing",
                message=f"Rave.dj import crashed: {exc}",
                error=str(exc),
                completed_at=_utc_now(),
            )

    threading.Thread(target=_run_rave_import_job, name=f"fyujon-{job_id}", daemon=True).start()
    return {"ok": True, "job_id": job_id}


@app.get("/api/rave/jobs/{job_id}")
def get_rave_job(job_id: str) -> dict[str, Any]:
    with _RAVE_JOBS_LOCK:
        job = _RAVE_JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Rave import job '{job_id}' not found")
        snapshot = dict(job)
    return {"ok": True, "job": snapshot}


# ---------------------------------------------------------------------------
# Math + Human-Reinforced Scorecard & Leaderboard Routes
# ---------------------------------------------------------------------------


@app.get("/api/projects/{slug}/score/{name}")
def get_arrangement_score(slug: str, name: str) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    arr_path, arr_id = _resolve_arrangement_path(project_dir, name, allow_create=False)
    from src.scoring import score_arrangement

    result = score_arrangement(project_dir, arr_path)
    return {"ok": True, "arrangement_id": arr_id, "scorecard": result}


@app.post("/api/projects/{slug}/score/{name}")
def post_arrangement_human_grade(slug: str, name: str, payload: HumanGradeRequest) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    arr_path, arr_id = _resolve_arrangement_path(project_dir, name, allow_create=False)
    from src.scoring import record_human_grade

    result = record_human_grade(project_dir, arr_path, payload.human_grade, payload.notes)
    return {"ok": True, "arrangement_id": arr_id, "scorecard": result}


class SettingsUpdateRequest(BaseModel):
    openai_api_key: Optional[str] = None
    openai_model: Optional[str] = None
    openai_reasoning_effort: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None


class TestKeyRequest(BaseModel):
    provider: str
    api_key: Optional[str] = None


@app.get("/api/settings")
def get_api_settings() -> dict[str, Any]:
    from src.arrange_runner import check_codex_status
    from src.settings_store import get_public_settings

    return {"ok": True, "settings": get_public_settings(), "codex": check_codex_status()}


@app.put("/api/settings")
def put_api_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
    from src.settings_store import get_public_settings, save_settings

    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    save_settings(updates)
    return {"ok": True, "settings": get_public_settings()}


@app.post("/api/settings/test")
def test_api_key_endpoint(payload: TestKeyRequest) -> dict[str, Any]:
    import urllib.error
    import urllib.parse
    import urllib.request
    from src.settings_store import load_settings

    prov = str(payload.provider or "").strip().lower()
    cfg = load_settings()
    if prov in {"openai", "chatgpt"}:
        key = (payload.api_key or "").strip() or str(cfg.get("openai_api_key") or "")
        if not key:
            return {"ok": False, "message": "No OpenAI API key entered or saved."}
        req = urllib.request.Request(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {key}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                if resp.status == 200:
                    return {"ok": True, "message": "OpenAI API key is valid!"}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "message": f"OpenAI rejected key (HTTP {exc.code})."}
        except Exception as exc:
            return {"ok": False, "message": f"Connection error: {exc}"}
    elif prov == "gemini":
        key = (payload.api_key or "").strip() or str(cfg.get("gemini_api_key") or "")
        if not key:
            return {"ok": False, "message": "No Gemini API key entered or saved."}
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(key)}"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                if resp.status == 200:
                    return {"ok": True, "message": "Gemini API key is valid!"}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "message": f"Gemini rejected key (HTTP {exc.code})."}
        except Exception as exc:
            return {"ok": False, "message": f"Connection error: {exc}"}
    raise HTTPException(status_code=400, detail="Unsupported provider; use 'openai' or 'gemini'.")


@app.get("/api/benchmarks/leaderboard")
def get_benchmarks_leaderboard() -> dict[str, Any]:
    from src.scoring import build_leaderboard

    return {"ok": True, "items": build_leaderboard(PROJECTS_DIR)}


# ---------------------------------------------------------------------------
# Standalone Song/Stem Creation, Example Hydration & Gemini GitHub Bridge
# ---------------------------------------------------------------------------

class CreateTrackInput(BaseModel):
    query_or_url: str
    track_id: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None


class CreateProjectRequest(BaseModel):
    project_name: Optional[str] = None
    slug: Optional[str] = None
    tracks: list[CreateTrackInput]
    hunt_external_stems: bool = True
    arranger: str = "export_brief"  # "none" | "export_brief" | "astra"
    device: str = "auto"


class HydrateStemsRequest(BaseModel):
    hunt_external_stems: bool = True
    device: str = "auto"


class ImportArrangementRequest(BaseModel):
    provider: str = "gemini"
    raw_text: str
    name: Optional[str] = None


_CREATE_JOBS: dict[str, dict[str, Any]] = {}
_CREATE_JOBS_LOCK = threading.Lock()


def _update_create_job(job_id: str, **updates: Any) -> None:
    with _CREATE_JOBS_LOCK:
        job = _CREATE_JOBS.get(job_id)
        if job is None:
            return
        job.update(updates)
        job["updated_at"] = _utc_now()


def _log_create_step(
    job_id: str,
    message: str,
    *,
    stage: Optional[str] = None,
    progress_pct: Optional[int] = None,
) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    with _CREATE_JOBS_LOCK:
        job = _CREATE_JOBS.get(job_id)
        if job is None:
            return
        logs = job.setdefault("logs", [])
        logs.append(f"[{stamp}] {message}")
        if len(logs) > 80:
            del logs[:-80]
        job["message"] = message
        if stage is not None:
            job["stage"] = stage
        if progress_pct is not None:
            job["progress_pct"] = max(0, min(100, int(progress_pct)))
        job["updated_at"] = _utc_now()


def _resolve_query_to_youtube(query_or_url: str) -> tuple[str, Optional[str], Optional[str]]:
    """Resolve a song search string or URL into `(url, guessed_title, guessed_artist)`."""
    raw = (query_or_url or "").strip()
    lower = raw.lower()
    if lower.startswith(("http://", "https://")):
        return raw, None, None

    import yt_dlp

    ydl_opts = {"quiet": True, "extract_flat": True, "no_warnings": True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch1:{raw} official audio", download=False) or {}
    entries = info.get("entries") or []
    if not entries:
        raise RuntimeError(f"No YouTube results found for '{raw}'")
    top = entries[0] or {}
    vid_id = str(top.get("id") or "").strip()
    vid_url = str(top.get("webpage_url") or top.get("url") or "").strip()
    if not vid_url or not vid_url.lower().startswith("http"):
        if not vid_id:
            raise RuntimeError(f"Could not extract YouTube ID for '{raw}'")
        vid_url = f"https://www.youtube.com/watch?v={vid_id}"
    return vid_url, top.get("title"), top.get("uploader") or top.get("channel")


def _prewarm_project_web_cache(project_dir: Path) -> int:
    _get_or_compute_peaks(project_dir)
    _, flat = _scan_stems(project_dir)
    warmed = 0
    seen: set[tuple[str, str]] = set()
    for item in flat:
        key = (str(item.get("track_id", "")).lower(), str(item.get("stem", "")).lower())
        if key in seen:
            continue
        seen.add(key)
        try:
            _ensure_web_stem_mp3(project_dir, item["track_id"], item["stem"])
            warmed += 1
        except Exception:
            continue
    return warmed


@app.post("/api/projects/create")
def create_project_from_tracks(payload: CreateProjectRequest) -> dict[str, Any]:
    raw_tracks = [t for t in (payload.tracks or []) if (t.query_or_url or "").strip()]
    if len(raw_tracks) < 2:
        raise HTTPException(status_code=400, detail="Provide at least 2 YouTube URLs or song names.")
    if len(raw_tracks) > 4:
        raise HTTPException(status_code=400, detail="Maximum 4 tracks per mashup project.")

    job_id = f"create_{uuid.uuid4().hex[:10]}"
    now = _utc_now()
    with _CREATE_JOBS_LOCK:
        _CREATE_JOBS[job_id] = {
            "job_id": job_id,
            "kind": "create",
            "status": "running",
            "stage": "searching",
            "progress_pct": 2,
            "started_mono": _time_perf(),
            "slug": (payload.slug or "").strip() or None,
            "message": f"Resolving {len(raw_tracks)} tracks...",
            "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Starting build for {len(raw_tracks)} songs..."],
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
            "error": None,
            "brief_path": None,
            "arrangement_name": None,
        }

    def _run_create_job() -> None:
        try:
            from src import slugify
            from src.analyze import analyze_project
            from src.arrange_runner import build_prompt_packet, run_chatgpt_codex, DEFAULT_CODEX_MODEL
            from src.ingest import init_project, ingest_url, _parse_artist_title
            from src.stems import separate_track

            resolved: list[dict[str, Any]] = []
            used_tids: set[str] = set()
            total_n = len(raw_tracks)
            for idx, tr in enumerate(raw_tracks, start=1):
                pct = 5 + int(10 * (idx - 1) / max(1, total_n))
                _log_create_step(job_id, f"[{idx}/{total_n}] Searching YouTube: {tr.query_or_url}...", stage="searching", progress_pct=pct)
                yt_url, yt_title, yt_uploader = _resolve_query_to_youtube(tr.query_or_url)
                g_artist, g_title = _parse_artist_title(yt_title or tr.query_or_url, yt_uploader or "")
                title = (tr.title or g_title or f"Track {idx}").strip()
                artist = (tr.artist or g_artist or "").strip()
                base_tid = slugify(tr.track_id or title or f"track_{idx}") or f"track_{idx}"
                tid = base_tid
                n = 2
                while tid.lower() in used_tids:
                    tid = f"{base_tid}_{n}"
                    n += 1
                used_tids.add(tid.lower())
                resolved.append({"url": yt_url, "track_id": tid, "title": title, "artist": artist})
                _log_create_step(job_id, f"Found [{tid}]: {artist + ' - ' if artist else ''}{title}", progress_pct=pct + 3)

            clean_slug = slugify(payload.slug) if (payload.slug or "").strip() else slugify("_x_".join(r["track_id"] for r in resolved[:3]))
            proj_name = (payload.project_name or "").strip() or " X ".join(r["title"] for r in resolved[:3])
            init_project(clean_slug, project_name=proj_name)
            _update_create_job(job_id, slug=clean_slug)
            _log_create_step(job_id, f"Initialized project '{clean_slug}'", stage="downloading", progress_pct=15)

            for idx, r in enumerate(resolved, start=1):
                pct = 15 + int(20 * (idx - 1) / max(1, len(resolved)))
                _log_create_step(job_id, f"[{idx}/{len(resolved)}] Downloading {r['title']}...", stage="downloading", progress_pct=pct)
                ingest_url(
                    slug=clean_slug,
                    url=r["url"],
                    track_id=r["track_id"],
                    title=r["title"],
                    artist=r["artist"],
                    audio_only=False,
                )
                _log_create_step(job_id, f"Downloaded {r['title']} audio + video", progress_pct=pct + int(18 / max(1, len(resolved))))

            for idx, r in enumerate(resolved, start=1):
                pct = 35 + int(33 * (idx - 1) / max(1, len(resolved)))
                _log_create_step(job_id, f"[{idx}/{len(resolved)}] Separating stems for {r['title']} (Demucs htdemucs_ft)...", stage="separating", progress_pct=pct)
                sep_res = separate_track(clean_slug, r["track_id"], model="htdemucs_ft", device=payload.device)
                _log_create_step(job_id, f"Separated {r['title']} on {sep_res.get('device', 'auto')} (skipped={sep_res.get('skipped')})", progress_pct=pct + int(30 / max(1, len(resolved))))

            if payload.hunt_external_stems:
                _log_create_step(job_id, "Hunting YouTube studio acapellas & instrumentals + FFT alignment...", stage="hunting_stems", progress_pct=68)
                try:
                    hunt_proc = subprocess.run(
                        [sys.executable, "-m", "src.ingest", "hunt", clean_slug],
                        cwd=str(REPO_ROOT),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=300,
                        check=False,
                    )
                    for line in [ln.strip() for ln in (hunt_proc.stdout or "").splitlines() if ln.strip()][-5:]:
                        _log_create_step(job_id, f"[hunt] {line}")
                except Exception as exc:
                    _log_create_step(job_id, f"[hunt] skipped ({exc})")

            _log_create_step(job_id, "Analyzing BPM, key, Camelot, and sections...", stage="analyzing", progress_pct=78)
            analyze_project(clean_slug)
            project_dir = _require_project_dir(clean_slug)
            _log_create_step(job_id, "Pre-warming waveform peaks & 320k web stems...", stage="warming", progress_pct=86)
            warmed = _prewarm_project_web_cache(project_dir)
            _log_create_step(job_id, f"Warmed {warmed} web stem MP3s", progress_pct=92)

            arranger_mode = (payload.arranger or "export_brief").strip().lower()
            brief_path_str: Optional[str] = None
            arr_name: Optional[str] = None
            if arranger_mode == "astra":
                _log_create_step(job_id, "Arranging mashup with Astra (Codex CLI)...", stage="arranging", progress_pct=93)
                brief_path = build_prompt_packet(clean_slug, version=1, provider_label="chatgpt", compact_playbook=True)
                brief_path_str = str(brief_path)
                res = run_chatgpt_codex(clean_slug, brief_path, version=1, model=DEFAULT_CODEX_MODEL, reasoning_effort="medium")
                if not res.get("ok"):
                    raise RuntimeError(f"Astra arrangement failed: {res.get('error')}")
                arr_name = "chatgpt_v1"
                from src.render import render_arrangement
                _log_create_step(job_id, "Rendering initial Astra MP3...", stage="arranging", progress_pct=97)
                render_arrangement(clean_slug, res["arrangement_path"], out_name=arr_name, export_mp3=True)
            elif arranger_mode == "openai_api":
                from src.arrange_runner import run_openai_api
                from src.settings_store import load_settings
                cfg = load_settings()
                _log_create_step(job_id, f"Arranging mashup with OpenAI API ({cfg['openai_model']})...", stage="arranging", progress_pct=93)
                brief_path = build_prompt_packet(clean_slug, version=1, provider_label="chatgpt", compact_playbook=True)
                brief_path_str = str(brief_path)
                res = run_openai_api(
                    clean_slug,
                    brief_path,
                    api_key=cfg.get("openai_api_key", ""),
                    version=1,
                    model=cfg.get("openai_model", "gpt-5.4"),
                    reasoning_effort=cfg.get("openai_reasoning_effort", "medium"),
                )
                if not res.get("ok"):
                    raise RuntimeError(f"OpenAI API arrangement failed: {res.get('error')}")
                arr_name = "chatgpt_v1"
                from src.render import render_arrangement
                _log_create_step(job_id, "Rendering initial ChatGPT MP3...", stage="arranging", progress_pct=97)
                render_arrangement(clean_slug, res["arrangement_path"], out_name=arr_name, export_mp3=True)
            elif arranger_mode == "gemini_api":
                from src.arrange_runner import run_gemini_api
                from src.settings_store import load_settings
                cfg = load_settings()
                _log_create_step(job_id, f"Arranging mashup with Gemini API ({cfg['gemini_model']})...", stage="arranging", progress_pct=93)
                brief_path = build_prompt_packet(clean_slug, version=1, provider_label="gemini", compact_playbook=True)
                brief_path_str = str(brief_path)
                res = run_gemini_api(
                    clean_slug,
                    brief_path,
                    api_key=cfg.get("gemini_api_key", ""),
                    version=1,
                    model=cfg.get("gemini_model", "gemini-2.5-pro"),
                )
                if not res.get("ok"):
                    raise RuntimeError(f"Gemini API arrangement failed: {res.get('error')}")
                arr_name = "gemini_v1"
                from src.render import render_arrangement
                _log_create_step(job_id, "Rendering initial Gemini MP3...", stage="arranging", progress_pct=97)
                render_arrangement(clean_slug, res["arrangement_path"], out_name=arr_name, export_mp3=True)
            elif arranger_mode == "export_brief":
                _log_create_step(job_id, "Writing Song Brief for Gemini Chat...", stage="arranging", progress_pct=95)
                brief_path = build_prompt_packet(clean_slug, version=1, provider_label="export", compact_playbook=True)
                brief_path_str = str(brief_path)

            _log_create_step(job_id, f"Project '{project_dir.name}' is ready!", stage="done", progress_pct=100)
            _update_create_job(
                job_id,
                status="done",
                slug=project_dir.name,
                brief_path=brief_path_str,
                arrangement_name=arr_name,
                completed_at=_utc_now(),
            )
        except Exception as exc:
            _log_create_step(job_id, f"ERROR: {exc}", stage="error")
            _update_create_job(
                job_id,
                status="error",
                error=str(exc),
                completed_at=_utc_now(),
            )

    threading.Thread(target=_run_create_job, name=f"fyujon-{job_id}", daemon=True).start()
    return {"ok": True, "job_id": job_id}


@app.post("/api/projects/{slug}/hydrate-stems")
def hydrate_project_stems(slug: str, payload: Optional[HydrateStemsRequest] = None) -> dict[str, Any]:
    """Download & separate stems locally for an example project whose JSONs already exist."""
    project_dir = _require_project_dir(slug)
    clean_slug = project_dir.name
    req = payload or HydrateStemsRequest()

    manifest = _read_json(project_dir / "project.json") or {}
    tracks = [t for t in (manifest.get("tracks") or []) if isinstance(t, dict) and t.get("track_id")]
    if not tracks:
        raise HTTPException(status_code=400, detail=f"Project '{clean_slug}' has no tracks in project.json.")

    job_id = f"hydrate_{uuid.uuid4().hex[:10]}"
    now = _utc_now()
    with _CREATE_JOBS_LOCK:
        _CREATE_JOBS[job_id] = {
            "job_id": job_id,
            "kind": "hydrate",
            "status": "running",
            "stage": "downloading",
            "progress_pct": 2,
            "started_mono": _time_perf(),
            "slug": clean_slug,
            "message": f"Checking {len(tracks)} tracks for '{clean_slug}'...",
            "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Hydrating {len(tracks)} tracks for '{clean_slug}'..."],
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
            "error": None,
        }

    def _run_hydrate_job() -> None:
        try:
            from src.ingest import ingest_url
            from src.stems import separate_track

            media_dir = project_dir / "media"
            media_dir.mkdir(parents=True, exist_ok=True)
            total_n = len(tracks)
            for idx, tr in enumerate(tracks, start=1):
                tid = str(tr["track_id"]).strip()
                title = str(tr.get("title") or tid).strip()
                artist = str(tr.get("artist") or "").strip()
                src_url = str(tr.get("source_url") or "").strip()
                wav_exists = any(
                    f.is_file() and f.stem.lower() == tid.lower() and f.suffix.lower() == ".wav" and f.stat().st_size > 0
                    for f in media_dir.iterdir()
                )
                if not wav_exists:
                    pct_dl = 5 + int(30 * (idx - 1) / max(1, total_n))
                    _log_create_step(job_id, f"[{idx}/{total_n}] Downloading {title}...", stage="downloading", progress_pct=pct_dl)
                    target_url = src_url
                    try:
                        if not target_url:
                            raise RuntimeError("Missing source_url")
                        ingest_url(slug=clean_slug, url=target_url, track_id=tid, title=title, artist=artist, audio_only=False)
                    except Exception:
                        fallback_url, _, _ = _resolve_query_to_youtube(f"{artist} {title}".strip())
                        ingest_url(slug=clean_slug, url=fallback_url, track_id=tid, title=title, artist=artist, audio_only=False)

                pct_sep = 35 + int(38 * (idx - 1) / max(1, total_n))
                _log_create_step(job_id, f"[{idx}/{total_n}] Separating stems for {title} (Demucs)...", stage="separating", progress_pct=pct_sep)
                sep_res = separate_track(clean_slug, tid, model="htdemucs_ft", device=req.device)
                _log_create_step(job_id, f"Separated {title} on {sep_res.get('device', 'auto')}", progress_pct=pct_sep + int(34 / max(1, total_n)))

            if req.hunt_external_stems:
                _log_create_step(job_id, "Hunting YouTube studio acapellas & instrumentals...", stage="hunting_stems", progress_pct=75)
                try:
                    subprocess.run(
                        [sys.executable, "-m", "src.ingest", "hunt", clean_slug],
                        cwd=str(REPO_ROOT),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=300,
                        check=False,
                    )
                except Exception:
                    pass

            _log_create_step(job_id, "Building waveform peaks & 320k web stems...", stage="warming", progress_pct=88)
            _prewarm_project_web_cache(project_dir)
            _log_create_step(job_id, f"All stems ready for '{clean_slug}'!", stage="done", progress_pct=100)
            _update_create_job(
                job_id,
                status="done",
                slug=clean_slug,
                completed_at=_utc_now(),
            )
        except Exception as exc:
            _log_create_step(job_id, f"ERROR: {exc}", stage="error")
            _update_create_job(
                job_id,
                status="error",
                error=str(exc),
                completed_at=_utc_now(),
            )

    threading.Thread(target=_run_hydrate_job, name=f"fyujon-{job_id}", daemon=True).start()
    return {"ok": True, "job_id": job_id, "slug": clean_slug}


@app.get("/api/projects/create/jobs/{job_id}")
def get_create_job(job_id: str) -> dict[str, Any]:
    with _CREATE_JOBS_LOCK:
        job = _CREATE_JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        snapshot = {k: v for k, v in job.items() if k != "started_mono"}
        started = float(job.get("started_mono") or _time_perf())
        snapshot["elapsed_sec"] = round(max(0.0, _time_perf() - started), 1)
    return {"ok": True, "job": snapshot}


@app.post("/api/projects/{slug}/export-brief")
def export_gemini_brief(slug: str) -> dict[str, Any]:
    """Generate a compact Song Brief for pasting into Gemini Chat (with GitHub repo attached)."""
    project_dir = _require_project_dir(slug)
    clean_slug = project_dir.name
    from src.arrange_runner import build_prompt_packet

    existing_arrs = _scan_arrangements(project_dir)
    next_ver = max([int(a.get("iteration") or 1) for a in existing_arrs], default=0) + 1
    brief_path = build_prompt_packet(
        slug=clean_slug,
        version=next_ver,
        provider_label="export",
        compact_playbook=True,
    )
    text = brief_path.read_text(encoding="utf-8")
    size_bytes = len(text.encode("utf-8"))
    return {
        "ok": True,
        "slug": clean_slug,
        "brief_path": str(brief_path.relative_to(REPO_ROOT).as_posix()),
        "bytes": size_bytes,
        "est_tokens": size_bytes // 4,
        "brief_text": text,
    }


@app.post("/api/projects/{slug}/import-arrangement")
def import_pasted_arrangement(slug: str, payload: ImportArrangementRequest) -> dict[str, Any]:
    """Parse, validate, and save an arrangement JSON pasted back from Gemini Chat or another AI."""
    project_dir = _require_project_dir(slug)
    clean_slug = project_dir.name
    from src.arrange_runner import _extract_json_from_text, validate_arrangement

    try:
        arr_data = _extract_json_from_text(payload.raw_text)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse valid JSON: {exc}") from exc

    prov = _safe_segment(payload.provider or "gemini").lower() or "gemini"
    if not isinstance(arr_data.get("generator"), dict):
        arr_data["generator"] = {"provider": prov if prov in {"gemini", "chatgpt", "human", "hybrid"} else "gemini", "model": "gemini-chat"}
    else:
        arr_data["generator"].setdefault("provider", prov if prov in {"gemini", "chatgpt", "human", "hybrid"} else "gemini")
        arr_data["generator"].setdefault("model", "gemini-chat")

    validation = validate_arrangement(arr_data)
    if not validation.get("valid"):
        raise HTTPException(
            status_code=422,
            detail="Arrangement failed schema validation: " + "; ".join(validation.get("errors", [])[:5]),
        )

    arr_dir = project_dir / "arrangements"
    arr_dir.mkdir(parents=True, exist_ok=True)
    if (payload.name or "").strip():
        target_name = _safe_segment(payload.name)
    else:
        n = 1
        while (arr_dir / f"{prov}_v{n}.json").exists():
            n += 1
        target_name = f"{prov}_v{n}"

    arr_path = arr_dir / f"{target_name}.json"
    _write_json_atomic(arr_path, arr_data)
    try:
        from src.logger import log_event, snapshot_arrangement

        snap = snapshot_arrangement(project_dir, target_name, arr_data, max_keep=60)
        log_event(
            "timeline",
            "arrangement_imported",
            {"slug": clean_slug, "name": target_name, "provider": prov, "clip_count": len(arr_data.get("clips") or []), "snapshot": snap.name if snap else None},
            project_dir=project_dir,
        )
    except Exception:
        pass

    return {
        "ok": True,
        "slug": clean_slug,
        "name": target_name,
        "clip_count": len(arr_data.get("clips") or []),
        "warnings": validation.get("warnings", []),
    }


# ---------------------------------------------------------------------------
# Media Streaming Routes (Range-capable audio/video serving)
# ---------------------------------------------------------------------------


@app.get("/media/{slug}/{category}/{file_path:path}")
@app.get("/projects/{slug}/{category}/{file_path:path}")
def serve_project_media(slug: str, category: str, file_path: str) -> FileResponse:
    cat_lower = category.strip().lower()
    if cat_lower not in {"stems", "renders", "audio", "video", "auditions", "prompts", "media"}:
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
# Persistent Event Logs Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/projects/{slug}/events")
async def record_studio_event(slug: str, request: Request) -> dict[str, Any]:
    project_dir = _require_project_dir(slug)
    try:
        raw_bytes = await request.body()
        payload = json.loads(raw_bytes.decode("utf-8", errors="replace")) if raw_bytes else {}
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    event_name = str(payload.get("event") or "ui_event").strip()
    from src.logger import log_event

    log_event(
        "timeline",
        event_name,
        {
            "slug": project_dir.name,
            "slot": payload.get("slot"),
            "arrangement": payload.get("arrangement"),
            "details": payload.get("details") if isinstance(payload.get("details"), dict) else {},
        },
        project_dir=project_dir,
    )
    return {"ok": True, "slug": project_dir.name, "event": event_name}


@app.get("/api/logs")
def get_logs(stream: str = "timeline", slug: Optional[str] = None, limit: int = 100) -> dict[str, Any]:
    from src.logger import read_recent_logs

    project_dir = _require_project_dir(slug) if slug else None
    items = read_recent_logs(stream=stream, project_dir=project_dir, limit=limit)
    return {"stream": stream, "slug": project_dir.name if project_dir else None, "count": len(items), "events": items}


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
