"""Music Fyujon — Media Ingest & External Stem Hunter.

Creates project workspaces (`projects/<slug>/`), downloads high-quality audio
(standardized 44.1 kHz stereo WAV) and up to 1080p official music videos via
`yt-dlp`, supports local track import, and hunts YouTube for clean official
acapellas / instrumentals / isolated stems.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src import (
    DEFAULT_SR,
    ci_equals,
    ensure_project_dirs,
    find_ffmpeg,
    load_json,
    probe_media_duration,
    resolve_project_slug,
    save_json,
    slugify,
)

STEM_HUNT_QUERIES: list[tuple[str, str]] = [
    ("vocals", "official acapella isolated vocals"),
    ("instrumental", "official instrumental"),
    ("drums", "drums stem isolated"),
    ("multitrack", "multitrack stem"),
]

POSITIVE_STEM_KEYWORDS: dict[str, int] = {
    "official": 25,
    "studio": 22,
    "master": 18,
    "multitrack": 20,
    "stem": 16,
    "stems": 16,
    "isolated": 18,
    "acapella": 18,
    "a cappella": 18,
    "vocals only": 18,
    "vocal stem": 20,
    "instrumental": 16,
    "drums only": 16,
    "drum stem": 18,
    "bass stem": 16,
    "hq": 6,
    "lossless": 10,
    "flac": 10,
    "wav": 8,
    "clean": 8,
    "almost studio": 12,
    "diy": 4,
}

NEGATIVE_STEM_KEYWORDS: dict[str, int] = {
    "nightcore": -40,
    "slowed": -35,
    "reverb": -25,
    "8d": -40,
    "reaction": -50,
    "tutorial": -35,
    "lesson": -35,
    "piano cover": -35,
    "guitar cover": -35,
    "drum cover": -30,
    "cover": -20,
    "live": -18,
    "concert": -25,
    "remix": -18,
    "mashup": -25,
    "shorts": -25,
    "tiktok": -20,
    "1 hour": -35,
    "looped": -20,
    "earrape": -50,
}

AUDIO_EXTENSIONS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".aac", ".webm"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_project_manifest(slug: str) -> dict[str, Any]:
    """Load or initialize `projects/<slug>/project.json`."""
    dirs = ensure_project_dirs(slug)
    manifest_path = dirs["root"] / "project.json"
    if manifest_path.exists():
        return load_json(manifest_path)
    manifest: dict[str, Any] = {
        "slug": slug,
        "project_name": slug.replace("_", " ").replace("-", " ").title(),
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "tracks": [],
        "pinned_moments": [],
    }
    save_json(manifest_path, manifest)
    return manifest


def save_project_manifest(slug: str, manifest: dict[str, Any]) -> Path:
    """Persist `projects/<slug>/project.json`."""
    dirs = ensure_project_dirs(slug)
    manifest["updated_at"] = _now_iso()
    return save_json(dirs["root"] / "project.json", manifest)


def init_project(slug: str, project_name: Optional[str] = None) -> dict[str, Any]:
    """Create project workspace and manifest."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    manifest = load_project_manifest(clean_slug)
    if project_name:
        manifest["project_name"] = project_name
    save_project_manifest(clean_slug, manifest)
    return {"slug": clean_slug, "dirs": {k: str(v) for k, v in dirs.items()}, "manifest": manifest}


def standardize_audio_to_wav(
    input_path: Path,
    output_wav: Path,
    sample_rate: int = DEFAULT_SR,
    channels: int = 2,
) -> Path:
    """Convert any audio/video file to standardized 44.1 kHz stereo PCM16 WAV via ffmpeg."""
    ffmpeg = find_ffmpeg()
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_wav.with_suffix(".tmp.wav")
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        str(tmp_out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg audio standardization failed: {proc.stderr.strip()}")
    if output_wav.exists():
        output_wav.unlink()
    tmp_out.rename(output_wav)
    return output_wav


def _parse_artist_title(raw_title: str, uploader: str = "") -> tuple[str, str]:
    """Heuristically split 'Artist - Title' strings cleanly."""
    cleaned = re.sub(
        r"\s*[\(\[]\s*(official\s*(music\s*)?video|official\s*audio|hd|4k|lyrics?|remastered|visualizer)[^\)\]]*[\)\]]",
        "",
        raw_title or "",
        flags=re.IGNORECASE,
    ).strip()
    for sep in (" - ", " – ", " — ", " | "):
        if sep in cleaned:
            parts = cleaned.split(sep, 1)
            return parts[0].strip(), parts[1].strip()
    artist = re.sub(r"\s*-\s*topic$", "", uploader or "", flags=re.IGNORECASE).strip()
    return artist or "Unknown Artist", cleaned or "Untitled"


def _upsert_track(manifest: dict[str, Any], track_entry: dict[str, Any]) -> None:
    """Insert or update track entry in manifest by case-insensitive track_id."""
    tracks = manifest.setdefault("tracks", [])
    tid = track_entry["track_id"]
    for idx, existing in enumerate(tracks):
        if ci_equals(existing.get("track_id"), tid):
            tracks[idx] = {**existing, **track_entry}
            return
    tracks.append(track_entry)


def ingest_url(
    slug: str,
    url: str,
    track_id: Optional[str] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    audio_only: bool = False,
    max_video_height: int = 1080,
) -> dict[str, Any]:
    """Download best audio (standardized WAV) and music video (MP4 <=1080p) using yt-dlp."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("yt-dlp is not installed in the active environment.") from exc

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    manifest = load_project_manifest(clean_slug)
    media_dir = dirs["media"]

    # 1) Probe metadata without downloading first
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl:
        info = ydl.extract_info(url, download=False)

    raw_title = info.get("title") or "untitled"
    uploader = info.get("uploader") or info.get("channel") or ""
    inferred_artist, inferred_title = _parse_artist_title(raw_title, uploader)
    final_artist = artist or info.get("artist") or inferred_artist
    final_title = title or info.get("track") or inferred_title
    final_track_id = slugify(track_id or f"{final_artist}_{final_title}")

    # 2) Download best audio stream and standardize to 44.1 kHz stereo WAV
    raw_audio_template = str(media_dir / f"{final_track_id}_raw_audio.%(ext)s")
    js_runtimes = {"node": {"path": None}} if shutil.which("node") else {}
    audio_opts: dict[str, Any] = {
        "format": "bestaudio/best[protocol*=m3u8]/best",
        "outtmpl": raw_audio_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "overwrites": True,
    }
    if js_runtimes:
        audio_opts["js_runtimes"] = js_runtimes
    try:
        with yt_dlp.YoutubeDL(audio_opts) as ydl:
            ydl.download([url])
    except Exception:
        # Fallback explicitly to HLS m3u8 audio if YouTube DASH returns 403
        hls_opts = {
            **audio_opts,
            "format": "bestaudio[protocol*=m3u8]/234/233/best[protocol*=m3u8]/best",
        }
        with yt_dlp.YoutubeDL(hls_opts) as ydl:
            ydl.download([url])

    raw_audio_files = [
        p
        for p in media_dir.iterdir()
        if p.is_file() and p.name.lower().startswith(f"{final_track_id}_raw_audio.".lower())
    ]
    if not raw_audio_files:
        raise RuntimeError(f"yt-dlp did not produce an audio file for {url}")
    raw_audio_path = max(raw_audio_files, key=lambda p: p.stat().st_mtime)

    wav_path = media_dir / f"{final_track_id}.wav"
    standardize_audio_to_wav(raw_audio_path, wav_path, sample_rate=DEFAULT_SR, channels=2)
    raw_audio_path.unlink(missing_ok=True)

    # 3) Download official music video up to 1080p MP4 (unless audio_only)
    video_rel: Optional[str] = None
    video_path = media_dir / f"{final_track_id}.mp4"
    if not audio_only:
        ffmpeg_dir = str(Path(find_ffmpeg()).parent)
        raw_video_template = str(media_dir / f"{final_track_id}_video.%(ext)s")
        video_fmt = (
            f"bestvideo[height<={max_video_height}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={max_video_height}]+bestaudio/"
            f"best[height<={max_video_height}]/best"
        )
        video_opts: dict[str, Any] = {
            "format": video_fmt,
            "outtmpl": raw_video_template,
            "merge_output_format": "mp4",
            "ffmpeg_location": ffmpeg_dir,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "overwrites": True,
        }
        if js_runtimes:
            video_opts["js_runtimes"] = js_runtimes
        try:
            try:
                with yt_dlp.YoutubeDL(video_opts) as ydl:
                    ydl.download([url])
            except Exception:
                hls_vid_opts = {
                    **video_opts,
                    "format": (
                        f"bestvideo[height<={max_video_height}][protocol*=m3u8]+bestaudio[protocol*=m3u8]/"
                        f"best[height<={max_video_height}][protocol*=m3u8]/best"
                    ),
                }
                with yt_dlp.YoutubeDL(hls_vid_opts) as ydl:
                    ydl.download([url])
            dl_vids = [
                p
                for p in media_dir.iterdir()
                if p.is_file()
                and p.name.lower().startswith(f"{final_track_id}_video.".lower())
                and p.suffix.lower() in VIDEO_EXTENSIONS
            ]
            if dl_vids:
                dl_vid = max(dl_vids, key=lambda p: p.stat().st_mtime)
                if dl_vid.suffix.lower() == ".mp4":
                    if video_path.exists():
                        video_path.unlink()
                    dl_vid.rename(video_path)
                else:
                    # Remux / transcode to MP4
                    ffmpeg = find_ffmpeg()
                    subprocess.run(
                        [
                            ffmpeg,
                            "-y",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-i",
                            str(dl_vid),
                            "-c:v",
                            "copy",
                            "-c:a",
                            "aac",
                            str(video_path),
                        ],
                        check=False,
                    )
                    dl_vid.unlink(missing_ok=True)
                if video_path.exists():
                    video_rel = f"media/{video_path.name}"
        except Exception as exc:
            print(f"[ingest] Warning: music video download failed ({exc}); continuing audio-only.", file=sys.stderr)

    duration_sec = probe_media_duration(wav_path) or float(info.get("duration") or 0.0)
    track_entry = {
        "track_id": final_track_id,
        "title": final_title,
        "artist": final_artist,
        "source_url": url,
        "youtube_id": info.get("id"),
        "audio_path": f"media/{wav_path.name}",
        "video_path": video_rel,
        "video_audio_offset_sec": 0.0,
        "duration_sec": round(duration_sec, 3),
        "sample_rate": DEFAULT_SR,
        "ingested_at": _now_iso(),
    }
    _upsert_track(manifest, track_entry)
    save_project_manifest(clean_slug, manifest)
    return track_entry


def ingest_local_track(
    slug: str,
    audio_file: Path,
    video_file: Optional[Path] = None,
    track_id: Optional[str] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> dict[str, Any]:
    """Import a local audio file (and optional video) into a project workspace."""
    audio_src = Path(audio_file).resolve()
    if not audio_src.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_src}")

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    manifest = load_project_manifest(clean_slug)
    media_dir = dirs["media"]

    inferred_artist, inferred_title = _parse_artist_title(audio_src.stem)
    final_artist = artist or inferred_artist
    final_title = title or inferred_title
    final_track_id = slugify(track_id or audio_src.stem)

    wav_path = media_dir / f"{final_track_id}.wav"
    standardize_audio_to_wav(audio_src, wav_path, sample_rate=DEFAULT_SR, channels=2)

    video_rel: Optional[str] = None
    if video_file is not None:
        vid_src = Path(video_file).resolve()
        if not vid_src.exists():
            raise FileNotFoundError(f"Video file not found: {vid_src}")
        vid_dst = media_dir / f"{final_track_id}.mp4"
        if vid_src.suffix.lower() == ".mp4":
            shutil.copy2(vid_src, vid_dst)
        else:
            ffmpeg = find_ffmpeg()
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(vid_src),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-c:a",
                    "aac",
                    str(vid_dst),
                ],
                check=True,
            )
        video_rel = f"media/{vid_dst.name}"

    duration_sec = probe_media_duration(wav_path) or 0.0
    track_entry = {
        "track_id": final_track_id,
        "title": final_title,
        "artist": final_artist,
        "source_url": None,
        "audio_path": f"media/{wav_path.name}",
        "video_path": video_rel,
        "video_audio_offset_sec": 0.0,
        "duration_sec": round(duration_sec, 3),
        "sample_rate": DEFAULT_SR,
        "ingested_at": _now_iso(),
    }
    _upsert_track(manifest, track_entry)
    save_project_manifest(clean_slug, manifest)
    return track_entry


def _score_stem_candidate(
    title: str,
    query: str,
    target_stem_type: str,
    duration_sec: Optional[float] = None,
    reference_duration_sec: Optional[float] = None,
) -> tuple[int, str, list[str]]:
    """Case-insensitively score a YouTube stem candidate and classify stem type."""
    t_lower = (title or "").lower()
    q_tokens = [tok for tok in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(tok) >= 3]
    score = 0
    reasons: list[str] = []

    # Query token relevance (case-insensitive)
    if q_tokens:
        matched = sum(1 for tok in q_tokens if tok in t_lower)
        overlap_ratio = matched / len(q_tokens)
        token_pts = int(round(overlap_ratio * 35))
        score += token_pts
        if overlap_ratio < 0.35:
            score -= 25
            reasons.append("low_query_match")

    # Positive / negative keywords
    for kw, pts in POSITIVE_STEM_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw.lower())}\b", t_lower, flags=re.IGNORECASE):
            score += pts
            reasons.append(f"+{kw}")

    for kw, penalty in NEGATIVE_STEM_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw.lower())}\b", t_lower, flags=re.IGNORECASE):
            score += penalty
            reasons.append(f"-{kw}")

    # Penalize karaoke when hunting vocals, slightly OK for instrumental
    if re.search(r"\bkaraoke\b", t_lower, flags=re.IGNORECASE):
        if target_stem_type.lower() == "vocals":
            score -= 30
            reasons.append("-karaoke_for_vocals")
        else:
            score -= 5

    # Infer actual stem type case-insensitively
    inferred_type = target_stem_type.lower()
    if re.search(r"\b(acapella|a cappella|vocals?\s*(only|stem)?|isolated\s*vocals?)\b", t_lower, flags=re.IGNORECASE):
        inferred_type = "vocals"
    elif re.search(r"\b(instrumental|karaoke|no\s*vocals?)\b", t_lower, flags=re.IGNORECASE):
        inferred_type = "instrumental"
    elif re.search(r"\b(drums?\s*(only|stem)?|isolated\s*drums?)\b", t_lower, flags=re.IGNORECASE):
        inferred_type = "drums"
    elif re.search(r"\b(bass\s*(only|stem)?|isolated\s*bass)\b", t_lower, flags=re.IGNORECASE):
        inferred_type = "bass"
    elif re.search(r"\b(multitrack|stems?)\b", t_lower, flags=re.IGNORECASE):
        inferred_type = "multitrack"

    # Duration sanity bonus if reference duration is known
    if duration_sec and reference_duration_sec and reference_duration_sec > 10:
        diff_ratio = abs(duration_sec - reference_duration_sec) / reference_duration_sec
        if diff_ratio <= 0.12:
            score += 15
            reasons.append("+duration_match")
        elif diff_ratio > 0.45:
            score -= 20
            reasons.append("-duration_mismatch")

    return score, inferred_type, reasons


def search_external_stems(
    query: str,
    max_results: int = 5,
    stem_types: Optional[list[str]] = None,
    reference_duration_sec: Optional[float] = None,
) -> list[dict[str, Any]]:
    """Search YouTube via yt-dlp for clean acapellas, instrumentals, and isolated stems."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("yt-dlp is not installed in the active environment.") from exc

    allowed_types = {s.lower() for s in stem_types} if stem_types else None
    queries_to_run = [
        (stype, suffix)
        for stype, suffix in STEM_HUNT_QUERIES
        if allowed_types is None or stype.lower() in allowed_types
    ]

    seen_urls: set[str] = set()
    candidates: list[dict[str, Any]] = []
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        for stype, suffix in queries_to_run:
            search_term = f"ytsearch{max_results}:{query} {suffix}"
            try:
                res = ydl.extract_info(search_term, download=False)
            except Exception:
                continue
            entries = (res or {}).get("entries") or []
            for entry in entries:
                if not entry:
                    continue
                vid_id = entry.get("id")
                url = entry.get("webpage_url") or entry.get("url")
                if vid_id and (not url or not str(url).lower().startswith("http")):
                    url = f"https://www.youtube.com/watch?v={vid_id}"
                if not url:
                    continue
                url_key = url.strip().lower()
                if url_key in seen_urls:
                    continue
                seen_urls.add(url_key)

                cand_title = entry.get("title") or ""
                duration = entry.get("duration")
                score, inferred_type, reasons = _score_stem_candidate(
                    title=cand_title,
                    query=query,
                    target_stem_type=stype,
                    duration_sec=float(duration) if duration else None,
                    reference_duration_sec=reference_duration_sec,
                )
                candidates.append(
                    {
                        "title": cand_title,
                        "url": url,
                        "youtube_id": vid_id,
                        "channel": entry.get("channel") or entry.get("uploader") or "",
                        "duration_sec": float(duration) if duration else None,
                        "search_category": stype,
                        "inferred_stem_type": inferred_type,
                        "score": score,
                        "reasons": reasons,
                    }
                )

    candidates.sort(key=lambda c: c["score"], reverse=True)
    return candidates


def hunt_and_log_stems(
    slug: str,
    query: str,
    track_id: Optional[str] = None,
    max_results: int = 5,
    stem_types: Optional[list[str]] = None,
    reference_duration_sec: Optional[float] = None,
) -> dict[str, Any]:
    """Run Stem Hunter and persist results into `projects/<slug>/media/stem_candidates.json`."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    log_path = dirs["media"] / "stem_candidates.json"

    existing: dict[str, Any] = load_json(log_path) if log_path.exists() else {"searches": {}}
    candidates = search_external_stems(
        query=query,
        max_results=max_results,
        stem_types=stem_types,
        reference_duration_sec=reference_duration_sec,
    )
    key = slugify(track_id or query)
    entry = {
        "track_id": track_id,
        "query": query,
        "searched_at": _now_iso(),
        "candidates": candidates,
    }
    existing.setdefault("searches", {})[key] = entry
    save_json(log_path, existing)
    return entry


def download_external_stem(
    slug: str,
    track_id: str,
    url: str,
    stem_type: str = "vocals",
) -> Path:
    """Download an external stem candidate and standardize to 44.1 kHz stereo WAV."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("yt-dlp is not installed in the active environment.") from exc

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    stem_dir = dirs["stems"] / slugify(track_id)
    stem_dir.mkdir(parents=True, exist_ok=True)
    stem_clean = slugify(stem_type)

    raw_template = str(stem_dir / f"external_{stem_clean}_raw.%(ext)s")
    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": raw_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])

    matches = [
        p
        for p in stem_dir.iterdir()
        if p.is_file() and p.name.lower().startswith(f"external_{stem_clean}_raw.".lower())
    ]
    if not matches:
        raise RuntimeError(f"Failed to download external stem from {url}")
    raw_file = max(matches, key=lambda p: p.stat().st_mtime)
    out_wav = stem_dir / f"external_{stem_clean}_unaligned.wav"
    standardize_audio_to_wav(raw_file, out_wav, sample_rate=DEFAULT_SR, channels=2)
    raw_file.unlink(missing_ok=True)
    return out_wav


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon media ingest & stem hunter")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new mashup project folder")
    p_init.add_argument("slug", help="Project folder slug")
    p_init.add_argument("--name", help="Human-friendly project title")

    p_add = sub.add_parser("add", help="Download a track (audio WAV + video MP4) via yt-dlp")
    p_add.add_argument("slug", help="Project slug")
    p_add.add_argument("--url", required=True, help="YouTube or supported media URL")
    p_add.add_argument("--track-id", help="Optional track identifier")
    p_add.add_argument("--title", help="Override song title")
    p_add.add_argument("--artist", help="Override artist name")
    p_add.add_argument("--audio-only", action="store_true", help="Skip music video download")
    p_add.add_argument("--hunt-stems", action="store_true", help="Also run Stem Hunter for this track")

    p_local = sub.add_parser("add-local", help="Import local audio (and optional video) into a project")
    p_local.add_argument("slug", help="Project slug")
    p_local.add_argument("--audio", required=True, help="Path to local audio file")
    p_local.add_argument("--video", help="Optional path to local music video file")
    p_local.add_argument("--track-id", help="Optional track identifier")
    p_local.add_argument("--title", help="Override song title")
    p_local.add_argument("--artist", help="Override artist name")

    p_hunt = sub.add_parser("hunt", help="Hunt YouTube for external clean stems / acapellas")
    p_hunt.add_argument("slug", help="Project slug")
    p_hunt.add_argument("--query", required=True, help="Search query, e.g. 'Billy Idol Rebel Yell'")
    p_hunt.add_argument("--track-id", help="Track ID to associate candidates with")
    p_hunt.add_argument("--max-results", type=int, default=5, help="Results per stem category")
    p_hunt.add_argument("--download-top", action="store_true", help="Download top vocals candidate automatically")

    p_dl = sub.add_parser("download-stem", help="Download a selected external stem URL")
    p_dl.add_argument("slug", help="Project slug")
    p_dl.add_argument("--track-id", required=True, help="Track ID")
    p_dl.add_argument("--url", required=True, help="Candidate URL")
    p_dl.add_argument("--stem-type", default="vocals", help="Stem type (vocals, instrumental, drums, etc.)")

    args = parser.parse_args(argv)

    if args.command == "init":
        res = init_project(args.slug, project_name=args.name)
        print(f"Initialized project '{res['slug']}' at {res['dirs']['root']}")
        return 0

    if args.command == "add":
        entry = ingest_url(
            slug=args.slug,
            url=args.url,
            track_id=args.track_id,
            title=args.title,
            artist=args.artist,
            audio_only=args.audio_only,
        )
        print(f"Ingested {entry['track_id']}: {entry['artist']} - {entry['title']} ({entry['duration_sec']}s)")
        if args.hunt_stems:
            query = f"{entry['artist']} {entry['title']}"
            hunted = hunt_and_log_stems(
                slug=args.slug,
                query=query,
                track_id=entry["track_id"],
                reference_duration_sec=entry["duration_sec"],
            )
            print(f"Logged {len(hunted['candidates'])} stem candidates for {entry['track_id']}")
        return 0

    if args.command == "add-local":
        entry = ingest_local_track(
            slug=args.slug,
            audio_file=Path(args.audio),
            video_file=Path(args.video) if args.video else None,
            track_id=args.track_id,
            title=args.title,
            artist=args.artist,
        )
        print(f"Imported local track {entry['track_id']} ({entry['duration_sec']}s)")
        return 0

    if args.command == "hunt":
        hunted = hunt_and_log_stems(
            slug=args.slug,
            query=args.query,
            track_id=args.track_id,
            max_results=args.max_results,
        )
        cands = hunted["candidates"]
        print(f"Found {len(cands)} external stem candidates:")
        for i, c in enumerate(cands[:10], start=1):
            print(f"  {i}. [{c['score']:+d}] ({c['inferred_stem_type']}) {c['title']} -> {c['url']}")
        if args.download_top and cands and args.track_id:
            top = cands[0]
            out = download_external_stem(args.slug, args.track_id, top["url"], top["inferred_stem_type"])
            print(f"Downloaded top candidate to {out}")
        return 0

    if args.command == "download-stem":
        out = download_external_stem(args.slug, args.track_id, args.url, args.stem_type)
        print(f"Downloaded external stem to {out}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
