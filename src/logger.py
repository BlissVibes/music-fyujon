"""Music Fyujon — Persistent JSONL Event Logger & Arrangement History Snapshots.

Writes thread-safe, fail-safe structured JSONL logs under:
- `logs/<stream>.jsonl` (global across all projects: `api`, `timeline`, `pipeline`, ...)
- `projects/<slug>/logs/<stream>.jsonl` (per-project mirror when `project_dir` is given)

Also saves rolling immutable arrangement JSON snapshots under:
- `projects/<slug>/arrangements/_history/<stem>_<YYYYMMDD_HHMMSS_ffffff>.json`
so timeline saves can always be audited and rolled back.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
from pathlib import Path
from typing import Any, Optional

from src import REPO_ROOT

LOGS_DIR = REPO_ROOT / "logs"
_WRITE_LOCK = threading.Lock()
_SAFE_NAME_RE = re.compile(r"[^a-z0-9._-]+", flags=re.IGNORECASE)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _safe_stream(stream: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(stream or "app").strip().lower()).strip("._-")
    return cleaned or "app"


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)


def log_event(
    stream: str,
    event: str,
    data: Optional[dict[str, Any]] = None,
    project_dir: Optional[Path] = None,
) -> None:
    """Append a structured JSONL log event globally and optionally per-project. Never raises."""
    try:
        s_name = _safe_stream(stream)
        entry: dict[str, Any] = {
            "ts": _utc_now_iso(),
            "stream": s_name,
            "event": str(event or "unknown").strip(),
        }
        if isinstance(data, dict):
            for k, v in data.items():
                if k not in ("ts", "stream", "event"):
                    entry[k] = v

        with _WRITE_LOCK:
            _append_jsonl(LOGS_DIR / f"{s_name}.jsonl", entry)
            if project_dir is not None:
                p_dir = Path(project_dir)
                if p_dir.exists() and p_dir.is_dir():
                    _append_jsonl(p_dir / "logs" / f"{s_name}.jsonl", entry)
    except Exception:
        # Logging must never break production audio/API workflows
        return


def snapshot_arrangement(
    project_dir: Path,
    real_name: str,
    arrangement: dict[str, Any],
    max_keep: int = 60,
) -> Optional[Path]:
    """Write an immutable timestamped snapshot of an arrangement JSON and prune old copies."""
    try:
        p_dir = Path(project_dir)
        stem = _SAFE_NAME_RE.sub("_", Path(real_name).stem.lower()).strip("._-") or "arrangement"
        hist_dir = p_dir / "arrangements" / "_history"
        hist_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        snap_path = hist_dir / f"{stem}_{stamp}.json"
        snap_path.write_text(json.dumps(arrangement, indent=2, ensure_ascii=False), encoding="utf-8")

        # Prune oldest snapshots for this stem beyond max_keep
        keep = max(1, int(max_keep))
        matches = sorted(
            (p for p in hist_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json" and p.name.lower().startswith(f"{stem}_")),
            key=lambda p: p.name.lower(),
        )
        for old_p in matches[:-keep]:
            try:
                old_p.unlink()
            except Exception:
                pass
        return snap_path
    except Exception:
        return None


def read_recent_logs(
    stream: str = "timeline",
    project_dir: Optional[Path] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read the most recent `limit` JSONL entries from global or per-project log stream."""
    try:
        s_name = _safe_stream(stream)
        log_path = (Path(project_dir) / "logs" / f"{s_name}.jsonl") if project_dir is not None else (LOGS_DIR / f"{s_name}.jsonl")
        if not log_path.exists():
            return []
        cap = max(1, min(1000, int(limit)))
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[dict[str, Any]] = []
        for raw in lines[-cap:]:
            raw = raw.strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    out.append(parsed)
            except Exception:
                out.append({"raw": raw})
        return out
    except Exception:
        return []
