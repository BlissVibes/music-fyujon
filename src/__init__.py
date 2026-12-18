"""Music Fyujon — Core Python Audio & Video Pipeline package."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

__version__ = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECTS_DIR = REPO_ROOT / "projects"
SCHEMAS_DIR = REPO_ROOT / "schemas"
PROMPTS_DIR = REPO_ROOT / "prompts"

DEFAULT_SR = 44100
PROJECT_SUBDIRS = ("media", "stems", "arrangements", "prompts", "renders")


def slugify(text: str) -> str:
    """Create a filesystem-safe lowercase slug (case-insensitive normalization)."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "untitled"


def ci_equals(a: Optional[str], b: Optional[str]) -> bool:
    """Case-insensitive string equality."""
    return (a or "").strip().lower() == (b or "").strip().lower()


def ci_contains(haystack: Optional[str], needle: Optional[str]) -> bool:
    """Case-insensitive substring check."""
    return (needle or "").lower() in (haystack or "").lower()


def find_file_ci(directory: Path, filename: str) -> Optional[Path]:
    """Find a file in `directory` matching `filename` case-insensitively."""
    if not directory.exists() or not directory.is_dir():
        return None
    target = filename.lower()
    for entry in directory.iterdir():
        if entry.is_file() and entry.name.lower() == target:
            return entry
    return None


def resolve_project_slug(slug: str) -> str:
    """Resolve an existing project folder name case-insensitively, or slugify a new name."""
    raw = (slug or "").strip()
    if raw and PROJECTS_DIR.exists():
        direct = PROJECTS_DIR / raw
        if direct.exists() and direct.is_dir():
            return direct.name
        target = raw.lower()
        for entry in PROJECTS_DIR.iterdir():
            if entry.is_dir() and entry.name.lower() == target:
                return entry.name
    return slugify(raw)


def get_project_dir(slug: str) -> Path:
    """Resolve `projects/<slug>` case-insensitively if an existing dir matches."""
    return PROJECTS_DIR / resolve_project_slug(slug)


def ensure_project_dirs(slug: str) -> dict[str, Path]:
    """Create and return standard Music Fyujon project directories."""
    root = get_project_dir(slug)
    root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {"root": root}
    for sub in PROJECT_SUBDIRS:
        p = root / sub
        p.mkdir(parents=True, exist_ok=True)
        paths[sub] = p
    return paths


def load_json(path: Path) -> Any:
    """Load UTF-8 JSON file."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> Path:
    """Write UTF-8 pretty-printed JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return path


def find_ffmpeg() -> str:
    """Locate ffmpeg executable on PATH or standard Windows install location."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    win_default = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
    if win_default.exists():
        return str(win_default)
    raise FileNotFoundError(
        "ffmpeg not found on PATH or at C:\\ffmpeg\\bin\\ffmpeg.exe"
    )


def find_ffprobe() -> str:
    """Locate ffprobe executable on PATH or standard Windows install location."""
    found = shutil.which("ffprobe")
    if found:
        return found
    win_default = Path(r"C:\ffmpeg\bin\ffprobe.exe")
    if win_default.exists():
        return str(win_default)
    raise FileNotFoundError(
        "ffprobe not found on PATH or at C:\\ffmpeg\\bin\\ffprobe.exe"
    )


@lru_cache(maxsize=16)
def ffmpeg_has_filter(filter_name: str) -> bool:
    """Return True if installed ffmpeg supports `filter_name` (case-insensitive)."""
    try:
        ffmpeg = find_ffmpeg()
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        combined = (proc.stdout + "\n" + proc.stderr).lower()
        return re.search(rf"\b{re.escape(filter_name.lower())}\b", combined) is not None
    except Exception:
        return False


@lru_cache(maxsize=16)
def ffmpeg_has_encoder(encoder_name: str) -> bool:
    """Return True if installed ffmpeg supports `encoder_name` (case-insensitive)."""
    try:
        ffmpeg = find_ffmpeg()
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        combined = (proc.stdout + "\n" + proc.stderr).lower()
        return re.search(rf"\b{re.escape(encoder_name.lower())}\b", combined) is not None
    except Exception:
        return False


def probe_media_duration(path: Path) -> Optional[float]:
    """Return duration in seconds via ffprobe, or None on error."""
    try:
        ffprobe = find_ffprobe()
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())
    except Exception:
        pass
    return None
