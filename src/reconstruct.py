"""Music Fyujon — Rave.dj Public-HTML Extractor & Stem-Level DSP Reconstructor.

Extracts public metadata, media links, and YouTube source entries from a Rave.dj
mashup URL (using standard `urllib.request`, no anti-bot/CAPTCHA bypassing),
ingests & separates the source tracks plus an isolated Rave.dj reference stem
set under `stems/_rave_ref/` (never registering `rave_ref` as a song in
`project.json`), and reconstructs a schema-valid v0.2.0 `arrangements/rave_ref_v1.json`
via sliding normalized cosine similarity across Demucs stems.
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

import librosa
import numpy as np
import soundfile as sf
from scipy import signal

from src import (
    DEFAULT_SR,
    ci_equals,
    ensure_project_dirs,
    find_ffmpeg,
    find_file_ci,
    load_json,
    probe_media_duration,
    resolve_project_slug,
    save_json,
    slugify,
)
from src.analyze import (
    PITCH_NAMES,
    analyze_project,
    camelot_distance,
    key_to_camelot,
)
from src.arrange_runner import (
    DEFAULT_CODEX_MODEL,
    build_prompt_packet,
    run_chatgpt_codex,
    validate_arrangement,
)
from src.ingest import (
    _parse_artist_title,
    init_project,
    ingest_url,
    load_project_manifest,
    standardize_audio_to_wav,
)
from src.render import render_arrangement
from src.stems import STANDARD_STEMS_4, resolve_device, separate_track

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

RAVE_REF_DIRNAME = "_rave_ref"
DIRECT_MEDIA_EXTS = {".mp4", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".webm"}
RECON_STEMS = ("vocals", "drums", "bass", "other")
FEATURE_SR = 22050
FEATURE_HOP = 2048
MIN_ACTIVE_DB = -42.0
MIN_SRC_RMS_DB = -36.0
CHROMA_SIM_THRESH = 0.45
DRUM_SIM_THRESH = 0.30
MERGE_TIME_TOL_SEC = 1.25


def _extract_rave_id(url_or_id: str) -> Optional[str]:
    """Extract Rave.dj mashup ID case-insensitively from a URL or bare ID."""
    raw = (url_or_id or "").strip()
    if not raw:
        return None
    m = re.search(
        r"rave\.dj/(?:embed/)?([A-Za-z0-9_-]{6,32})",
        raw,
        flags=re.IGNORECASE,
    )
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{8,24}", raw) and not raw.lower().startswith("http"):
        return raw
    return None


def _is_direct_media_source(target: str) -> bool:
    """Return True if `target` is a local media file or direct audio/video URL."""
    raw = (target or "").strip()
    p = Path(raw)
    if p.exists() and p.is_file():
        return True
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() in ("http", "https"):
        path_lower = parsed.path.lower()
        if any(path_lower.endswith(ext) for ext in DIRECT_MEDIA_EXTS):
            return True
    return False


def _parse_meta_tags(page_html: str) -> dict[str, list[str]]:
    """Extract OpenGraph / Twitter meta tags case-insensitively."""
    tags: dict[str, list[str]] = {}
    for tag in re.findall(r"<meta\b[^>]*>", page_html, flags=re.IGNORECASE):
        attrs: dict[str, str] = {}
        for m in re.finditer(
            r'([a-zA-Z0-9:_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))',
            tag,
        ):
            key = m.group(1).lower()
            val = m.group(2) if m.group(2) is not None else (
                m.group(3) if m.group(3) is not None else (m.group(4) or "")
            )
            attrs[key] = html_lib.unescape(val.strip())
        name = attrs.get("property") or attrs.get("name")
        content = attrs.get("content")
        if name and content:
            tags.setdefault(name.lower(), []).append(content)
    return tags


def _decode_enclosing_json_object(text: str, pos: int, max_back: int = 8000) -> Optional[dict[str, Any]]:
    """Find the enclosing JSON object around `pos` and decode it with raw_decode."""
    decoder = json.JSONDecoder()
    search_floor = max(0, pos - max_back)
    idx = pos
    while idx >= search_floor:
        brace_pos = text.rfind("{", search_floor, idx)
        if brace_pos == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(text, brace_pos)
            if isinstance(obj, dict) and end_idx > pos:
                return obj
        except json.JSONDecodeError:
            pass
        idx = brace_pos
    return None


def _extract_embedded_mashup_json(page_html: str, rave_id: str) -> Optional[dict[str, Any]]:
    """Locate the embedded JSON object containing `"id":"<rave_id>"`."""
    pattern = re.compile(rf'"id"\s*:\s*"{re.escape(rave_id)}"', flags=re.IGNORECASE)
    candidates: list[dict[str, Any]] = []
    for match in pattern.finditer(page_html):
        obj = _decode_enclosing_json_object(page_html, match.start(), max_back=12000)
        if not isinstance(obj, dict):
            continue
        if not ci_equals(str(obj.get("id") or ""), rave_id):
            continue
        candidates.append(obj)

    if not candidates:
        return None

    def _score(d: dict[str, Any]) -> int:
        s = 0
        if isinstance(d.get("media"), list) and len(d["media"]) > 0:
            s += 10
        if isinstance(d.get("urls"), dict):
            s += 5
        if d.get("videoUrl") or d.get("video_url"):
            s += 3
        if d.get("duration"):
            s += 2
        if d.get("title"):
            s += 1
        return s

    candidates.sort(key=_score, reverse=True)
    return candidates[0]


def _pick_first_url(values: list[str], preferred_exts: tuple[str, ...]) -> Optional[str]:
    """Select the first URL matching preferred extensions (case-insensitive)."""
    for ext in preferred_exts:
        for val in values:
            low = val.lower().split("?", 1)[0]
            if low.endswith(ext):
                return val
    return None


def _ci_get(d: dict[str, Any], *keys: str) -> Any:
    """Case-insensitive dict lookup returning the first matching non-empty value."""
    lower_map = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        v = lower_map.get(k.lower())
        if v not in (None, ""):
            return v
    return None


def inspect_rave(rave_url: str, timeout: int = 25) -> dict[str, Any]:
    """Fetch and parse public Rave.dj HTML into a clean JSON metadata dict."""
    raw = (rave_url or "").strip()
    rave_id = _extract_rave_id(raw)
    if not rave_id:
        raise ValueError(f"Could not extract a Rave.dj ID from: {rave_url}")

    canonical_url = f"https://rave.dj/{rave_id}"
    req = urllib.request.Request(
        canonical_url,
        headers={
            "User-Agent": BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status != 200:
                raise RuntimeError(f"Rave.dj returned HTTP {status} for {canonical_url}")
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Rave.dj HTTP error {exc.code} ({exc.reason}) for {canonical_url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to fetch {canonical_url}: {exc.reason}") from exc

    body_lower = body.lower()
    if any(
        marker in body_lower
        for marker in ("cf-browser-verification", "captcha-delivery", "just a moment...")
    ) and len(body) < 20000:
        raise RuntimeError(f"Access to {canonical_url} appears blocked by an anti-bot challenge.")

    embedded = _extract_embedded_mashup_json(body, rave_id) or {}
    meta = _parse_meta_tags(body)

    urls_obj = _ci_get(embedded, "urls")
    urls_dict = urls_obj if isinstance(urls_obj, dict) else {}

    meta_videos = (
        meta.get("og:video:secure_url", [])
        + meta.get("og:video:url", [])
        + meta.get("twitter:player:stream", [])
    )
    video_url = (
        _ci_get(urls_dict, "default", "720", "1080", "360")
        or _ci_get(embedded, "videoUrl", "video_url")
        or _pick_first_url(meta_videos, (".mp4", ".webm"))
    )
    audio_url = (
        _ci_get(urls_dict, "audio", "mp3")
        or _ci_get(embedded, "audioUrl", "audio_url")
        or _pick_first_url(meta_videos, (".mp3", ".m4a"))
    )

    raw_title = _ci_get(embedded, "title")
    if not raw_title:
        og_titles = meta.get("og:title") or meta.get("twitter:title") or []
        if og_titles:
            raw_title = re.sub(r"\s*[-|]\s*ravedj\s*$", "", og_titles[0], flags=re.IGNORECASE).strip()

    raw_artist = _ci_get(embedded, "artist")
    if not raw_artist:
        og_descs = meta.get("og:description") or meta.get("twitter:description") or []
        if og_descs:
            dm = re.search(r"featuring\s+(.+?)\s+made\s+at\s+rave\.dj", og_descs[0], flags=re.IGNORECASE)
            if dm:
                raw_artist = dm.group(1).strip()

    duration_raw = _ci_get(embedded, "duration")
    duration: Optional[float] = None
    if duration_raw is not None:
        try:
            duration = round(float(duration_raw), 3)
        except (TypeError, ValueError):
            duration = None

    media_out: list[dict[str, Any]] = []
    raw_media = _ci_get(embedded, "media")
    if isinstance(raw_media, list):
        for item in raw_media:
            if not isinstance(item, dict):
                continue
            provider = _ci_get(item, "provider")
            provider_id = _ci_get(item, "providerId", "provider_id")
            if not provider or not provider_id:
                continue
            media_out.append(
                {
                    "provider": str(provider).upper(),
                    "providerId": str(provider_id),
                    "title": str(_ci_get(item, "title") or "").strip(),
                    "artist": str(_ci_get(item, "artist") or "").strip(),
                }
            )

    if not video_url and not audio_url and not media_out:
        raise RuntimeError(
            f"Could not extract mashup metadata or media streams from {canonical_url}. "
            "Page structure may have changed or mashup may be private/purged."
        )

    return {
        "id": str(_ci_get(embedded, "id") or rave_id),
        "url": canonical_url,
        "title": str(raw_title or f"Rave.dj {rave_id}").strip(),
        "artist": str(raw_artist or "").strip(),
        "duration": duration,
        "video_url": str(video_url) if video_url else None,
        "audio_url": str(audio_url) if audio_url else None,
        "media": media_out,
    }


def _download_file(url: str, dest: Path, timeout: int = 120) -> Path:
    """Download a direct URL to `dest` atomically with a browser User-Agent."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": BROWSER_UA,
            "Accept": "*/*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status != 200:
                raise RuntimeError(f"HTTP {status} downloading {url}")
            with open(tmp_path, "wb") as out_f:
                shutil.copyfileobj(resp, out_f, length=256 * 1024)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    if not tmp_path.exists() or tmp_path.stat().st_size == 0:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded empty file from {url}")
    if dest.exists():
        dest.unlink()
    tmp_path.rename(dest)
    return dest


def _clean_song_identity(raw_title: str, raw_artist: str = "") -> tuple[str, str, str]:
    """Return `(track_id_slug, clean_title, clean_artist)` from a YouTube media entry."""
    cleaned = raw_title or ""
    # Strip trailing resolution / decorative tags
    cleaned = re.sub(r"\s*\|\|\s*(hd|4k|hq|1080p|720p)\b.*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"\s*[\(\[]\s*(?:official\s*(?:music\s*)?(?:video|audio|lyric\s*video)?|hd|4k|1080p|720p|lyrics?|remastered|visualizer|hq)[^\)\]]*[\)\]]",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()

    artist, title = _parse_artist_title(cleaned, raw_artist)
    # Build slug purely from core song title (dropping feat./mix brackets)
    slug_src = re.sub(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|instrumental\s*mix|radio\s*edit|original\s*mix)[^\)\]]*[\)\]]", "", title, flags=re.IGNORECASE).strip()
    slug_src = re.sub(r"\s+(?:feat\.?|ft\.?)\s+.*$", "", slug_src, flags=re.IGNORECASE).strip()
    tid = slugify(slug_src or title)
    return tid, title.strip() or cleaned or "Untitled", artist.strip() or raw_artist or "Unknown Artist"


def _separate_rave_ref(project_root: Path, rave_wav: Path, model: str = "htdemucs_ft", device: str = "auto") -> Path:
    """Separate `media/rave_ref.wav` into `stems/_rave_ref/` without touching `project.json`."""
    ref_dir = project_root / "stems" / RAVE_REF_DIRNAME
    ref_dir.mkdir(parents=True, exist_ok=True)
    if all(find_file_ci(ref_dir, f"{s}.wav") is not None for s in STANDARD_STEMS_4):
        return ref_dir

    resolved_dev = resolve_device(device)
    with tempfile.TemporaryDirectory(prefix="fyujon_rave_demucs_") as tmp_str:
        tmp_dir = Path(tmp_str)
        cmd = [
            sys.executable,
            "-m",
            "demucs",
            "-n",
            model,
            "-d",
            resolved_dev,
            "--out",
            str(tmp_dir),
            str(rave_wav),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Demucs failed for rave_ref (exit {proc.returncode}):\n"
                f"STDOUT: {proc.stdout[-1000:]}\nSTDERR: {proc.stderr[-1000:]}"
            )
        produced = {
            wav.stem.lower(): wav
            for wav in tmp_dir.rglob("*")
            if wav.is_file() and wav.suffix.lower() == ".wav"
        }
        if not produced:
            raise RuntimeError("Demucs produced no WAV files for rave_ref.")
        stems_map: dict[str, str] = {}
        for stem_name, src_wav in produced.items():
            dst_wav = ref_dir / f"{stem_name}.wav"
            info = sf.info(str(src_wav))
            if info.samplerate == DEFAULT_SR and info.channels == 2:
                shutil.copy2(src_wav, dst_wav)
            else:
                standardize_audio_to_wav(src_wav, dst_wav, sample_rate=DEFAULT_SR, channels=2)
            stems_map[stem_name] = str(dst_wav)

    save_json(
        ref_dir / "stems_manifest.json",
        {
            "track_id": RAVE_REF_DIRNAME,
            "model": model,
            "device": resolved_dev,
            "skipped": False,
            "stems": stems_map,
        },
    )
    return ref_dir


def _run_analyze_excluding_rave_ref(slug: str, media_dir: Path) -> dict[str, Any]:
    """Run `analyze_project` while hiding `rave_ref*` files so they aren't auto-discovered."""
    stashed: list[tuple[Path, Path]] = []
    try:
        for entry in sorted(media_dir.iterdir()):
            if (
                entry.is_file()
                and entry.name.lower().startswith("rave_ref")
                and entry.suffix.lower() in (".wav", ".flac", ".mp3")
            ):
                bak = entry.with_name(entry.name + ".fyujon_hold")
                entry.rename(bak)
                stashed.append((entry, bak))
        return analyze_project(slug)
    finally:
        for orig, bak in stashed:
            if bak.exists() and not orig.exists():
                bak.rename(orig)


def _load_mono(path: Path, sr: int = FEATURE_SR) -> np.ndarray:
    """Load audio as float32 mono at `sr`."""
    data, orig_sr = sf.read(str(path), always_2d=True, dtype="float32")
    y = np.mean(data, axis=1, dtype=np.float32)
    if orig_sr != sr and y.size > 0:
        y = librosa.resample(y, orig_sr=orig_sr, target_sr=sr)
    return y


def _rms_db(y: np.ndarray) -> float:
    if y.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(y.astype(np.float64) ** 2)))
    return 20.0 * math.log10(max(rms, 1e-6))


def _frame_rms(y: np.ndarray, hop_length: int = FEATURE_HOP, n_frames: Optional[int] = None) -> np.ndarray:
    """Compute per-frame RMS aligned with librosa hop grid."""
    rms = librosa.feature.rms(y=y, frame_length=hop_length * 2, hop_length=hop_length, center=True)[0]
    if n_frames is not None:
        if rms.size >= n_frames:
            rms = rms[:n_frames]
        else:
            rms = np.pad(rms, (0, n_frames - rms.size), mode="constant")
    return rms.astype(np.float32)


def _extract_stem_features(y: np.ndarray, stem: str, sr: int = FEATURE_SR, hop_length: int = FEATURE_HOP) -> tuple[np.ndarray, np.ndarray]:
    """Return `(feature_matrix [D, T], frame_rms [T])` for a stem."""
    stem_l = stem.lower()
    if stem_l == "drums":
        onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13, hop_length=hop_length)
        t = min(onset.shape[0], mfcc.shape[1])
        onset_v = onset[:t].reshape(1, t).astype(np.float64)
        mfcc_v = mfcc[1:13, :t].astype(np.float64)  # drop c0 loudness bias
        rms = _frame_rms(y, hop_length=hop_length, n_frames=t)
        active = rms > (10.0 ** (MIN_ACTIVE_DB / 20.0))
        if np.sum(active) >= 4:
            o_mu, o_sd = float(np.mean(onset_v[0, active])), float(np.std(onset_v[0, active])) + 1e-6
            m_mu = np.mean(mfcc_v[:, active], axis=1, keepdims=True)
            m_sd = np.std(mfcc_v[:, active], axis=1, keepdims=True) + 1e-6
        else:
            o_mu, o_sd = float(np.mean(onset_v)), float(np.std(onset_v)) + 1e-6
            m_mu = np.mean(mfcc_v, axis=1, keepdims=True)
            m_sd = np.std(mfcc_v, axis=1, keepdims=True) + 1e-6
        onset_n = ((onset_v - o_mu) / o_sd) * 1.5
        mfcc_n = (mfcc_v - m_mu) / m_sd
        feat = np.vstack([onset_n, mfcc_n]).astype(np.float32)
        feat[:, ~active] = 0.0
        return feat, rms

    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop_length).astype(np.float32)
    rms = _frame_rms(y, hop_length=hop_length, n_frames=chroma.shape[1])
    # Mean-center chroma per frame so cosine similarity measures harmonic contrast
    # rather than sharing a ~0.80 positive-orthant baseline across unrelated audio.
    chroma = chroma - np.mean(chroma, axis=0, keepdims=True)
    return chroma.astype(np.float32), rms


def _resample_patch(patch: np.ndarray, target_len: int) -> np.ndarray:
    """Linearly resample a 2D feature patch `[D, L]` along time to `target_len`."""
    d, l_orig = patch.shape
    target_len = max(2, int(target_len))
    if l_orig == target_len:
        return patch.astype(np.float32, copy=False)
    if l_orig <= 1:
        return np.repeat(patch, target_len, axis=1).astype(np.float32)
    x_old = np.linspace(0.0, 1.0, l_orig)
    x_new = np.linspace(0.0, 1.0, target_len)
    out = np.empty((d, target_len), dtype=np.float32)
    for row in range(d):
        out[row] = np.interp(x_new, x_old, patch[row])
    return out


def _sliding_cosine_similarity(
    ref_feat: np.ndarray,
    ref_rms: np.ndarray,
    patch: np.ndarray,
    min_rms_amp: float,
) -> tuple[float, int, float]:
    """Fast FFT-based sliding Frobenius cosine similarity.

    Returns `(best_sim, best_start_frame, best_src_rms)`.
    """
    d, t_ref = ref_feat.shape
    _, l_patch = patch.shape
    if l_patch < 2 or t_ref < l_patch:
        return -1.0, 0, 0.0

    p64 = patch.astype(np.float64, copy=False)
    p_norm = float(np.linalg.norm(p64))
    if p_norm < 1e-8:
        return -1.0, 0, 0.0

    r64 = ref_feat.astype(np.float64, copy=False)
    n_pos = t_ref - l_patch + 1
    num = np.zeros(n_pos, dtype=np.float64)
    for ch in range(d):
        num += signal.correlate(r64[ch], p64[ch], mode="valid", method="fft")

    # Exact sliding squared Frobenius norm via cumulative sum
    col_sq = np.sum(r64 * r64, axis=0)
    cs_sq = np.concatenate(([0.0], np.cumsum(col_sq)))
    win_sq = np.maximum(cs_sq[l_patch:] - cs_sq[:-l_patch], 0.0)
    denom = p_norm * np.sqrt(win_sq)

    # Exact sliding mean-square RMS to ignore silent source windows
    rms_sq = ref_rms.astype(np.float64) ** 2
    cs_rms = np.concatenate(([0.0], np.cumsum(rms_sq)))
    win_rms = np.sqrt(np.maximum((cs_rms[l_patch:] - cs_rms[:-l_patch]) / float(l_patch), 0.0))

    sims = np.full(n_pos, -1.0, dtype=np.float64)
    valid = (denom > 1e-8) & (win_rms >= min_rms_amp)
    if not np.any(valid):
        return -1.0, 0, 0.0

    sims[valid] = num[valid] / denom[valid]
    best_idx = int(np.argmax(sims))
    return float(sims[best_idx]), best_idx, float(win_rms[best_idx])


def _effective_source_bpm(source_bpm: float, master_bpm: float) -> float:
    """Snap source BPM by 0.5x or 2x if half/double-time matches master BPM better."""
    if source_bpm <= 0 or master_bpm <= 0:
        return source_bpm
    candidates = [source_bpm, source_bpm * 0.5, source_bpm * 2.0]
    return min(candidates, key=lambda b: abs(b - master_bpm) / max(master_bpm, 1.0))


def _estimate_rave_beatgrid(
    rave_wav: Path,
    rave_drums_wav: Optional[Path],
    source_bpms: list[float],
) -> tuple[float, list[float], list[float], list[tuple[int, int, float, float]]]:
    """Estimate master BPM, beatgrid, bar starts, and 2-bar windows on `rave_ref.wav`."""
    y_full = _load_mono(rave_wav, sr=FEATURE_SR)
    duration = len(y_full) / float(FEATURE_SR)
    y_drums = _load_mono(rave_drums_wav, sr=FEATURE_SR) if rave_drums_wav and rave_drums_wav.exists() else None
    use_drums = y_drums is not None and _rms_db(y_drums) > -42.0
    y_rhythm = y_drums if use_drums else y_full

    hop = 512
    onset_env = librosa.onset.onset_strength(y=y_rhythm, sr=FEATURE_SR, hop_length=hop)
    tempo_val, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env,
        sr=FEATURE_SR,
        hop_length=hop,
        units="frames",
    )
    raw_bpm = float(tempo_val.ravel()[0]) if isinstance(tempo_val, np.ndarray) else float(tempo_val)
    beat_times = librosa.frames_to_time(beat_frames, sr=FEATURE_SR, hop_length=hop).tolist()

    if len(beat_times) >= 4:
        ibis = np.diff(beat_times)
        valid_ibis = ibis[(ibis > 0.2) & (ibis < 1.5)]
        if valid_ibis.size >= 3:
            raw_bpm = float(60.0 / np.median(valid_ibis))

    bpm = raw_bpm
    if source_bpms:
        target_ref = float(np.median(source_bpms))
        mult_cands = [(1.0, raw_bpm), (2.0, raw_bpm * 2.0), (0.5, raw_bpm * 0.5)]
        best_mult, best_bpm = min(
            mult_cands,
            key=lambda pair: abs(pair[1] - target_ref) / max(target_ref, 1.0)
            + (0.0 if pair[0] == 1.0 else 0.04),
        )
        if best_mult != 1.0 and abs(best_bpm - target_ref) / target_ref < abs(raw_bpm - target_ref) / target_ref * 0.5:
            bpm = best_bpm
            if best_mult == 2.0 and len(beat_times) >= 2:
                expanded: list[float] = []
                for i in range(len(beat_times) - 1):
                    expanded.append(beat_times[i])
                    expanded.append(0.5 * (beat_times[i] + beat_times[i + 1]))
                expanded.append(beat_times[-1])
                beat_times = expanded
            elif best_mult == 0.5 and len(beat_times) >= 2:
                beat_times = beat_times[::2]

    bpm = round(max(40.0, min(240.0, bpm)), 2)

    # Downbeat phase estimation on the final beat grid
    beat_frames_final = np.clip(
        librosa.time_to_frames(np.array(beat_times, dtype=np.float64), sr=FEATURE_SR, hop_length=hop),
        0,
        max(0, len(onset_env) - 1),
    )
    if len(beat_frames_final) >= 4:
        beat_onsets = onset_env[beat_frames_final]
        try:
            chroma = librosa.feature.chroma_stft(y=y_full, sr=FEATURE_SR, hop_length=hop)
            b_chroma = librosa.util.sync(chroma, beat_frames_final, aggregate=np.median)
            c_diff = np.zeros(len(beat_frames_final), dtype=np.float64)
            if b_chroma.shape[1] >= 2:
                diffs = np.linalg.norm(np.diff(b_chroma, axis=1), axis=0)
                c_diff[1 : 1 + min(len(diffs), len(c_diff) - 1)] = diffs[: len(c_diff) - 1]
        except Exception:
            c_diff = np.zeros(len(beat_frames_final), dtype=np.float64)
        accent = 0.6 * (beat_onsets / (float(np.max(beat_onsets)) + 1e-9)) + 0.4 * (
            c_diff / (float(np.max(c_diff)) + 1e-9)
        )
        phase = int(np.argmax([float(np.mean(accent[p::4])) for p in range(4)]))
        downbeats = [round(float(t), 4) for t in beat_times[phase::4]]
    else:
        downbeats = [0.0]

    bar_sec = 4.0 * (60.0 / bpm)
    bar_starts = list(downbeats) if downbeats else [0.0]
    while bar_starts[0] > bar_sec * 0.5:
        bar_starts.insert(0, round(max(0.0, bar_starts[0] - bar_sec), 4))
    if bar_starts[0] > 0.0:
        bar_starts[0] = 0.0
    while bar_starts[-1] + bar_sec * 0.5 < duration:
        bar_starts.append(round(bar_starts[-1] + bar_sec, 4))
    if bar_starts[-1] < duration:
        bar_starts.append(round(duration, 4))

    total_bars = max(1, len(bar_starts) - 1)
    windows: list[tuple[int, int, float, float]] = []
    for b0 in range(0, total_bars, 2):
        b1 = min(total_bars, b0 + 2)
        t0 = float(bar_starts[b0])
        t1 = float(bar_starts[b1])
        if t1 - t0 >= 0.4:
            windows.append((b0, b1, t0, t1))

    return bpm, [round(float(t), 4) for t in beat_times], bar_starts, windows


def _estimate_pitch_shift(
    tid: str,
    src_stems_feat: dict[str, tuple[np.ndarray, np.ndarray]],
    src_bpm_eff: float,
    rave_stems_feat: dict[str, tuple[np.ndarray, np.ndarray]],
    master_bpm: float,
    windows: list[tuple[int, int, float, float]],
    frame_rate: float,
) -> tuple[int, dict[int, float]]:
    """Find best global pitch shift in `-6..+6` semitones by maximizing mean cosine similarity."""
    min_src_amp = 10.0 ** (MIN_SRC_RMS_DB / 20.0)
    min_rave_amp = 10.0 ** (MIN_ACTIVE_DB / 20.0)
    tonal_stems = [s for s in ("vocals", "bass", "other") if s in src_stems_feat and s in rave_stems_feat]
    if not tonal_stems:
        return 0, {0: 0.0}

    # Score windows by combined tonal RMS energy and keep loudest ~40% (max 24 windows)
    scored_windows: list[tuple[float, tuple[int, int, float, float]]] = []
    for w in windows:
        _, _, t0, t1 = w
        f0 = max(0, int(round(t0 * frame_rate)))
        f1 = max(f0 + 2, int(round(t1 * frame_rate)))
        energy = 0.0
        for s in tonal_stems:
            _, r_rms = rave_stems_feat[s]
            seg = r_rms[f0:min(f1, r_rms.size)]
            if seg.size:
                energy += float(np.mean(seg * seg))
        scored_windows.append((energy, w))
    scored_windows.sort(key=lambda x: x[0], reverse=True)
    n_keep = min(len(scored_windows), max(8, min(24, int(round(len(scored_windows) * 0.45)))))
    loud_windows = [w for _, w in scored_windows[:n_keep]]

    # Pre-extract resampled rave patches for each (window, stem)
    ratio = master_bpm / max(src_bpm_eff, 1e-3)
    patches: list[tuple[str, np.ndarray]] = []
    for _, _, t0, t1 in loud_windows:
        f0 = max(0, int(round(t0 * frame_rate)))
        f1 = max(f0 + 2, int(round(t1 * frame_rate)))
        for s in tonal_stems:
            r_feat, r_rms = rave_stems_feat[s]
            end_f = min(f1, r_feat.shape[1])
            if end_f - f0 < 2:
                continue
            seg_rms = float(np.sqrt(np.mean(r_rms[f0:end_f].astype(np.float64) ** 2)))
            if seg_rms < min_rave_amp:
                continue
            raw_patch = r_feat[:, f0:end_f]
            target_len = max(4, int(round(raw_patch.shape[1] * ratio)))
            patches.append((s, _resample_patch(raw_patch, target_len)))

    if not patches:
        return 0, {0: 0.0}

    shift_scores: dict[int, float] = {}
    for shift_st in range(-6, 7):
        rolled_src = {
            s: np.roll(src_stems_feat[s][0], shift=shift_st, axis=0)
            for s in tonal_stems
        }
        sims: list[float] = []
        for s, patch in patches:
            sim, _, _ = _sliding_cosine_similarity(
                rolled_src[s], src_stems_feat[s][1], patch, min_rms_amp=min_src_amp
            )
            if sim > -0.5:
                sims.append(sim)
        shift_scores[shift_st] = round(float(np.mean(sims)) if sims else 0.0, 4)

    best_shift = max(shift_scores.keys(), key=lambda st: (shift_scores[st], -abs(st)))
    print(f"[reconstruct] Pitch-shift scan for '{tid}': best={best_shift:+d} st (score={shift_scores[best_shift]:.4f})")
    return int(best_shift), shift_scores


def _merge_consecutive_windows(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge consecutive 2-bar matches from the same `(track_id, stem)` advancing continuously."""
    if not hits:
        return []
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for h in hits:
        grouped.setdefault((h["track_id"], h["stem"]), []).append(h)

    merged_all: list[dict[str, Any]] = []
    for (tid, stem), items in grouped.items():
        items.sort(key=lambda x: x["timeline_start_bar"])
        cur = dict(items[0])
        cur["_weight"] = max(0.5, float(cur["timeline_duration_bars"]))
        cur["_gain_acc"] = float(cur["gain_db"]) * cur["_weight"]
        cur["_sim_acc"] = float(cur["similarity"]) * cur["_weight"]
        cur["_win_count"] = 1

        for nxt in items[1:]:
            prev_end_bar = cur["timeline_start_bar"] + cur["timeline_duration_bars"]
            bars_contiguous = abs(nxt["timeline_start_bar"] - prev_end_bar) <= 0.15
            expected_src = cur["source_end_sec"]
            src_continuous = (
                abs(expected_src - nxt["source_start_sec"]) <= MERGE_TIME_TOL_SEC
                and nxt["source_end_sec"] > cur["source_start_sec"] + 0.1
            )
            if bars_contiguous and src_continuous:
                w = max(0.5, float(nxt["timeline_duration_bars"]))
                cur["timeline_duration_bars"] = round(
                    (nxt["timeline_start_bar"] + nxt["timeline_duration_bars"]) - cur["timeline_start_bar"],
                    3,
                )
                cur["source_end_sec"] = max(cur["source_end_sec"], float(nxt["source_end_sec"]))
                cur["_weight"] += w
                cur["_gain_acc"] += float(nxt["gain_db"]) * w
                cur["_sim_acc"] += float(nxt["similarity"]) * w
                cur["_win_count"] += 1
            else:
                cur["gain_db"] = round(max(-18.0, min(4.0, cur["_gain_acc"] / cur["_weight"])), 2)
                cur["similarity"] = round(cur["_sim_acc"] / cur["_weight"], 3)
                merged_all.append(cur)
                cur = dict(nxt)
                cur["_weight"] = max(0.5, float(cur["timeline_duration_bars"]))
                cur["_gain_acc"] = float(cur["gain_db"]) * cur["_weight"]
                cur["_sim_acc"] = float(cur["similarity"]) * cur["_weight"]
                cur["_win_count"] = 1

        cur["gain_db"] = round(max(-18.0, min(4.0, cur["_gain_acc"] / cur["_weight"])), 2)
        cur["similarity"] = round(cur["_sim_acc"] / cur["_weight"], 3)
        merged_all.append(cur)

    merged_all.sort(key=lambda x: (x["timeline_start_bar"], x["stem"], x["track_id"]))
    return merged_all


def _build_sections(clips: list[dict[str, Any]], total_bars: int) -> list[dict[str, Any]]:
    """Build clean 16-bar (or 8-bar) timeline sections summarizing active stems."""
    step = 16 if total_bars >= 48 else 8
    sections: list[dict[str, Any]] = []
    idx = 1
    for sb in range(0, total_bars, step):
        eb = min(total_bars, sb + step)
        if eb - sb < 4 and sections:
            sections[-1]["end_bar"] = eb
            continue
        active = [
            c for c in clips
            if c["timeline_start_bar"] < eb
            and (c["timeline_start_bar"] + c["timeline_duration_bars"]) > sb
        ]
        tids = sorted({c["track_id"] for c in active})
        stems = sorted({c["stem"] for c in active})
        density = min(1.0, len(active) / 6.0)
        if idx == 1:
            label = "Intro"
        elif eb >= total_bars:
            label = "Outro"
        elif "vocals" in stems and len(tids) >= 2:
            label = "Blend"
        elif "vocals" in stems:
            label = "Vocal"
        else:
            label = "Groove"
        sections.append(
            {
                "name": f"{idx:02d} - {label}",
                "start_bar": sb,
                "end_bar": eb,
                "energy": round(max(0.2, min(1.0, density)), 2),
                "blend_note": (
                    f"Tracks: {', '.join(tids) or 'none'} | Stems: {', '.join(stems) or 'none'}"
                ),
            }
        )
        idx += 1
    return sections


def reconstruct_from_rave_ref(
    slug: str,
    rave_url: str,
    analysis: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Run stem-level DSP reconstruction and write `arrangements/rave_ref_v1.json`."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    root = dirs["root"]
    manifest = load_project_manifest(clean_slug)

    if analysis is None:
        analysis_path = root / "analysis.json"
        if not analysis_path.exists():
            raise FileNotFoundError(f"analysis.json missing at {analysis_path}")
        analysis = load_json(analysis_path)

    rave_wav = find_file_ci(dirs["media"], "rave_ref.wav")
    if rave_wav is None:
        raise FileNotFoundError(f"rave_ref.wav not found in {dirs['media']}")
    rave_stem_dir = dirs["stems"] / RAVE_REF_DIRNAME
    if not rave_stem_dir.exists():
        raise FileNotFoundError(f"Separated rave reference stems not found at {rave_stem_dir}")

    analyzed_tracks = analysis.get("tracks") or []
    if len(analyzed_tracks) < 1:
        raise RuntimeError("No analyzed source tracks available for reconstruction.")

    source_bpms = [float(t["bpm"]) for t in analyzed_tracks if t.get("bpm")]
    rave_drums_wav = find_file_ci(rave_stem_dir, "drums.wav")
    master_bpm, _beats, bar_starts, windows = _estimate_rave_beatgrid(
        rave_wav=rave_wav,
        rave_drums_wav=rave_drums_wav,
        source_bpms=source_bpms,
    )
    total_bars = max(1, len(bar_starts) - 1)
    frame_rate = FEATURE_SR / float(FEATURE_HOP)
    print(f"[reconstruct] Rave.dj master BPM={master_bpm:.2f}, total_bars={total_bars}, windows={len(windows)}")

    # Extract features for rave reference stems
    rave_feat: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for stem in RECON_STEMS:
        sp = find_file_ci(rave_stem_dir, f"{stem}.wav")
        if sp is None:
            continue
        y_s = _load_mono(sp, sr=FEATURE_SR)
        rave_feat[stem] = _extract_stem_features(y_s, stem, sr=FEATURE_SR, hop_length=FEATURE_HOP)

    # Extract features for each source track's stems
    src_feat: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
    src_meta: dict[str, dict[str, Any]] = {}
    for tr in analyzed_tracks:
        tid = str(tr["track_id"])
        src_meta[tid] = tr
        t_stem_dir = dirs["stems"] / slugify(tid)
        if not t_stem_dir.exists():
            continue
        feats: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for stem in RECON_STEMS:
            sp = find_file_ci(t_stem_dir, f"{stem}.wav")
            if sp is None:
                continue
            y_s = _load_mono(sp, sr=FEATURE_SR)
            feats[stem] = _extract_stem_features(y_s, stem, sr=FEATURE_SR, hop_length=FEATURE_HOP)
        src_feat[tid] = feats

    # Detect best global pitch shift per source track
    track_shifts: dict[str, int] = {}
    track_shift_scores: dict[str, dict[int, float]] = {}
    eff_bpms: dict[str, float] = {}
    for tid, tr in src_meta.items():
        eff_bpm = _effective_source_bpm(float(tr["bpm"]), master_bpm)
        eff_bpms[tid] = eff_bpm
        shift_st, scores = _estimate_pitch_shift(
            tid=tid,
            src_stems_feat=src_feat.get(tid, {}),
            src_bpm_eff=eff_bpm,
            rave_stems_feat=rave_feat,
            master_bpm=master_bpm,
            windows=windows,
            frame_rate=frame_rate,
        )
        track_shifts[tid] = shift_st
        track_shift_scores[tid] = scores

    # Pre-roll chroma matrices by each track's detected shift
    src_feat_shifted: dict[str, dict[str, np.ndarray]] = {}
    for tid, feats in src_feat.items():
        shift = track_shifts.get(tid, 0)
        shifted_map: dict[str, np.ndarray] = {}
        for stem, (mat, _rms) in feats.items():
            if stem == "drums":
                shifted_map[stem] = mat
            else:
                shifted_map[stem] = np.roll(mat, shift=shift, axis=0)
        src_feat_shifted[tid] = shifted_map

    # Match every 2-bar window per stem
    min_rave_amp = 10.0 ** (MIN_ACTIVE_DB / 20.0)
    min_src_amp = 10.0 ** (MIN_SRC_RMS_DB / 20.0)
    active_slots = 0
    matched_slots = 0
    matched_bar_indices: set[int] = set()
    raw_hits: list[dict[str, Any]] = []

    for b0, b1, t0, t1 in windows:
        f0 = max(0, int(round(t0 * frame_rate)))
        f1 = max(f0 + 2, int(round(t1 * frame_rate)))
        dur_bars = float(b1 - b0)

        for stem in RECON_STEMS:
            if stem not in rave_feat:
                continue
            r_mat, r_rms = rave_feat[stem]
            end_f = min(f1, r_mat.shape[1])
            if end_f - f0 < 2:
                continue
            seg_rms = float(np.sqrt(np.mean(r_rms[f0:end_f].astype(np.float64) ** 2)))
            if seg_rms < min_rave_amp:
                continue
            active_slots += 1

            raw_patch = r_mat[:, f0:end_f]
            thresh = DRUM_SIM_THRESH if stem == "drums" else CHROMA_SIM_THRESH

            cands: list[dict[str, Any]] = []
            for tid, tr in src_meta.items():
                if stem not in src_feat_shifted.get(tid, {}):
                    continue
                ratio = master_bpm / max(eff_bpms[tid], 1e-3)
                target_len = max(4, int(round(raw_patch.shape[1] * ratio)))
                patch = _resample_patch(raw_patch, target_len)
                sim, start_f, src_rms_val = _sliding_cosine_similarity(
                    ref_feat=src_feat_shifted[tid][stem],
                    ref_rms=src_feat[tid][stem][1],
                    patch=patch,
                    min_rms_amp=min_src_amp,
                )
                if sim >= thresh:
                    src_dur = float(tr.get("duration_sec") or 0.0)
                    s_start = max(0.0, start_f / frame_rate)
                    s_end = (start_f + target_len) / frame_rate
                    if src_dur > 0:
                        s_end = min(src_dur, s_end)
                    if s_end <= s_start + 0.05:
                        continue
                    gain_db = 20.0 * math.log10(seg_rms / max(src_rms_val, 1e-6))
                    gain_db = max(-18.0, min(4.0, gain_db))
                    cands.append(
                        {
                            "track_id": tid,
                            "stem": stem,
                            "timeline_start_bar": float(b0),
                            "timeline_duration_bars": dur_bars,
                            "source_start_sec": round(s_start, 3),
                            "source_end_sec": round(s_end, 3),
                            "gain_db": round(gain_db, 2),
                            "similarity": round(sim, 4),
                        }
                    )

            if not cands:
                continue
            cands.sort(key=lambda c: c["similarity"], reverse=True)
            best_sim = cands[0]["similarity"]
            accepted = [cands[0]]
            for extra in cands[1:]:
                # Allow secondary track when it clearly plays too (not a weak bleed echo)
                if extra["similarity"] >= best_sim - 0.12 or (
                    stem != "drums" and extra["similarity"] >= 0.65
                ):
                    accepted.append(extra)

            matched_slots += 1
            for bx in range(b0, b1):
                matched_bar_indices.add(bx)
            raw_hits.extend(accepted)

    merged = _merge_consecutive_windows(raw_hits)
    slot_coverage_pct = round(100.0 * matched_slots / float(max(1, active_slots)), 1)
    bar_coverage_pct = round(100.0 * len(matched_bar_indices) / float(max(1, total_bars)), 1)

    # Mark split-screen dual vocals
    vocal_entries = [m for m in merged if m["stem"] == "vocals"]
    dual_vocal_ids: set[int] = set()
    for i in range(len(vocal_entries)):
        for j in range(i + 1, len(vocal_entries)):
            a, b = vocal_entries[i], vocal_entries[j]
            if ci_equals(a["track_id"], b["track_id"]):
                continue
            a0, a1 = a["timeline_start_bar"], a["timeline_start_bar"] + a["timeline_duration_bars"]
            b0, b1 = b["timeline_start_bar"], b["timeline_start_bar"] + b["timeline_duration_bars"]
            if min(a1, b1) > max(a0, b0) + 0.05:
                dual_vocal_ids.add(id(a))
                dual_vocal_ids.add(id(b))

    # Build schema-valid v0.2.0 clips
    clips: list[dict[str, Any]] = []
    for idx, m in enumerate(merged, start=1):
        stem = m["stem"]
        is_drum = stem == "drums"
        fade = 0.15 if is_drum else 0.35
        vis_prio = 9 if stem == "vocals" else (6 if stem == "other" else (5 if stem == "bass" else 4))
        vis_mode = "split_screen" if id(m) in dual_vocal_ids else "auto"
        s_start = max(0.0, round(float(m["source_start_sec"]), 3))
        s_end = max(s_start + 0.1, round(float(m["source_end_sec"]), 3))
        clips.append(
            {
                "clip_id": f"rave_{idx:03d}_{m['track_id']}_{stem}",
                "track_id": m["track_id"],
                "stem": stem,
                "stem_source": "separated",
                "timeline_start_bar": round(float(m["timeline_start_bar"]), 3),
                "timeline_duration_bars": round(float(m["timeline_duration_bars"]), 3),
                "source_start_sec": s_start,
                "source_end_sec": s_end,
                "loop": False,
                "stretch_mode": "fit_to_clip",
                "gain_db": round(float(m["gain_db"]), 2),
                "fade_in_beats": fade,
                "fade_out_beats": fade,
                "visual_priority": vis_prio,
                "visual_mode": vis_mode,
                "rationale": (
                    f"Matched {m['_win_count']}x 2-bar window(s) from rave_ref {stem} "
                    f"(avg cosine sim {m['similarity']:.3f})."
                ),
            }
        )

    # Determine master key/camelot after applying detected pitch shifts
    lead_tr = analyzed_tracks[0]
    lead_shift = track_shifts.get(lead_tr["track_id"], 0)
    master_pc = (int(lead_tr["pitch_class"]) + lead_shift) % 12
    master_mode = str(lead_tr["mode"]).lower()
    master_key = f"{PITCH_NAMES[master_pc]} {master_mode}"
    master_camelot = key_to_camelot(master_pc, master_mode)

    cam_dist = 0
    if len(analyzed_tracks) >= 2:
        t_b = analyzed_tracks[1]
        b_pc = (int(t_b["pitch_class"]) + track_shifts.get(t_b["track_id"], 0)) % 12
        b_cam = key_to_camelot(b_pc, str(t_b["mode"]).lower())
        cam_dist = min(6, camelot_distance(master_camelot, b_cam))

    # Build tracks[] referencing video paths from manifest
    manifest_by_id = {str(t["track_id"]).lower(): t for t in manifest.get("tracks", [])}
    arr_tracks: list[dict[str, Any]] = []
    for tr in analyzed_tracks:
        tid = str(tr["track_id"])
        m_entry = manifest_by_id.get(tid.lower(), {})
        t_obj: dict[str, Any] = {
            "track_id": tid,
            "title": tr.get("title") or m_entry.get("title") or tid,
            "artist": tr.get("artist") or m_entry.get("artist") or "Unknown Artist",
            "source_bpm": float(tr["bpm"]),
            "source_key": str(tr["key"]),
            "source_camelot": str(tr["camelot"]),
            "pitch_shift_semitones": int(track_shifts.get(tid, 0)),
            "stretch_mode": "fit_to_clip",
        }
        vid = m_entry.get("video_path") or tr.get("video_path")
        if vid:
            t_obj["video_source"] = vid
            t_obj["video_audio_offset_sec"] = float(m_entry.get("video_audio_offset_sec", 0.0))
        arr_tracks.append(t_obj)

    shift_summary = ", ".join(f"{tid}={st:+d}st" for tid, st in track_shifts.items())
    arrangement: dict[str, Any] = {
        "schema_version": "0.2.0",
        "project_name": manifest.get("project_name", clean_slug.replace("_", " ").title()),
        "mode": "mashup",
        "iteration": 1,
        "generator": {
            "provider": "hybrid",
            "model": "rave_dj_reconstruct",
            "notes": (
                f"DSP stem-level reconstruction from {rave_url}. "
                f"Master BPM: {master_bpm:.2f} | Pitch shifts: {shift_summary} | "
                f"Active stem-window match coverage: {slot_coverage_pct:.1f}% ({matched_slots}/{active_slots}) | "
                f"Bar coverage: {bar_coverage_pct:.1f}% ({len(matched_bar_indices)}/{total_bars} bars) | "
                f"Merged clips: {len(clips)}."
            ),
        },
        "master": {
            "bpm": master_bpm,
            "key": master_key,
            "camelot": master_camelot,
            "time_signature": "4/4",
            "total_bars": total_bars,
        },
        "compatibility_scores": {
            "camelot_distance": int(cam_dist),
            "overall": round(min(1.0, slot_coverage_pct / 100.0), 3),
            "sub_bass_clash_guard_applied": True,
        },
        "video_plan": {
            "fps": 30,
            "resolution": "1920x1080",
            "cut_density_mode": "energy_wave",
            "split_screen_on_dual_vocals": True,
            "frame_locked": True,
            "lip_sync_vocal_priority": True,
            "encoder": "auto",
        },
        "tracks": arr_tracks,
        "pinned_moments": list(manifest.get("pinned_moments") or []),
        "sections": _build_sections(clips, total_bars),
        "clips": clips,
    }

    arr_out = dirs["arrangements"] / "rave_ref_v1.json"
    save_json(arr_out, arrangement)

    return {
        "arrangement_path": str(arr_out),
        "master_bpm": master_bpm,
        "master_key": master_key,
        "master_camelot": master_camelot,
        "total_bars": total_bars,
        "pitch_shifts": track_shifts,
        "pitch_shift_scores": track_shift_scores,
        "active_slots": active_slots,
        "matched_slots": matched_slots,
        "slot_coverage_pct": slot_coverage_pct,
        "bar_coverage_pct": bar_coverage_pct,
        "clip_count": len(clips),
    }


def measure_loudness(media_path: Path) -> dict[str, Optional[float]]:
    """Measure integrated LUFS and true peak dBTP via ffmpeg `ebur128=peak=true`."""
    try:
        ffmpeg = find_ffmpeg()
        proc = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-nostats",
                "-i",
                str(media_path),
                "-af",
                "ebur128=peak=true",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        text = proc.stderr + "\n" + proc.stdout
        m_i = re.findall(r"\bI:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS", text, flags=re.IGNORECASE)
        m_tp = re.findall(r"\bPeak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS", text, flags=re.IGNORECASE)
        return {
            "lufs_integrated": float(m_i[-1]) if m_i else None,
            "true_peak_dbtp": float(m_tp[-1]) if m_tp else None,
        }
    except Exception:
        return {"lufs_integrated": None, "true_peak_dbtp": None}


def _prewarm_web_cache(project_root: Path, track_ids: list[str]) -> int:
    """Pre-warm peaks cache and web stem MP3s via `src.api` helpers."""
    from src.api import _ensure_web_stem_mp3, _get_or_compute_peaks

    _get_or_compute_peaks(project_root)
    warmed = 0
    for tid in track_ids:
        stem_dir = project_root / "stems" / slugify(tid)
        if not stem_dir.exists():
            continue
        for stem in ("vocals", "drums", "bass", "other", "instrumental"):
            if find_file_ci(stem_dir, f"{stem}.wav") is None:
                continue
            _ensure_web_stem_mp3(project_root, tid, stem)
            warmed += 1
    return warmed


def import_rave(
    target: str,
    slug: Optional[str] = None,
    reconstruct: bool = False,
    download_video: bool = False,
    device: str = "auto",
    arranger: str = "astra",
    reasoning_effort: str = "medium",
) -> dict[str, Any]:
    """Import a Rave.dj mashup (or direct media URL/file) into a Music Fyujon project."""
    direct_mode = _is_direct_media_source(target)
    if direct_mode:
        p = Path(target)
        stem_name = p.stem if p.exists() else Path(urllib.parse.urlparse(target).path).stem
        meta: dict[str, Any] = {
            "id": slugify(stem_name),
            "url": target,
            "title": stem_name.replace("_", " ").title(),
            "artist": "",
            "duration": probe_media_duration(p) if p.exists() else None,
            "video_url": target if target.lower().endswith(".mp4") else None,
            "audio_url": target if not target.lower().endswith(".mp4") else None,
            "media": [],
        }
    else:
        meta = inspect_rave(target)

    # Derive track identities from YOUTUBE entries in media[]
    yt_tracks: list[dict[str, str]] = []
    used_tids: set[str] = set()
    for item in meta.get("media", []):
        if not ci_equals(item.get("provider"), "youtube"):
            continue
        pid = str(item.get("providerId") or "").strip()
        if not pid:
            continue
        tid, clean_title, clean_artist = _clean_song_identity(
            item.get("title", ""), item.get("artist", "")
        )
        base_tid = tid
        counter = 2
        while tid.lower() in used_tids:
            tid = f"{base_tid}_{counter}"
            counter += 1
        used_tids.add(tid.lower())
        yt_tracks.append(
            {
                "track_id": tid,
                "title": clean_title,
                "artist": clean_artist,
                "youtube_id": pid,
                "url": f"https://www.youtube.com/watch?v={pid}",
            }
        )

    if slug:
        clean_slug = resolve_project_slug(slug)
    elif yt_tracks:
        clean_slug = slugify("_x_".join(t["track_id"] for t in yt_tracks[:3]))
    else:
        clean_slug = slugify(meta.get("title") or meta.get("id") or "rave_import")

    project_name = (
        " X ".join(t["title"] for t in yt_tracks[:2]) if yt_tracks else meta.get("title") or clean_slug
    )
    init_res = init_project(clean_slug, project_name=project_name)
    dirs = ensure_project_dirs(clean_slug)
    root = dirs["root"]
    media_dir = dirs["media"]

    # Download reference audio/video
    rave_raw_path: Optional[Path] = None
    rave_video_path: Optional[Path] = None
    if direct_mode and Path(target).exists():
        src_p = Path(target)
        ext = src_p.suffix.lower() or ".mp3"
        rave_raw_path = media_dir / f"rave_ref_raw{ext}"
        if not rave_raw_path.exists():
            shutil.copy2(src_p, rave_raw_path)
        if download_video and ext == ".mp4":
            rave_video_path = media_dir / "rave_ref.mp4"
            if not rave_video_path.exists():
                shutil.copy2(src_p, rave_video_path)
    else:
        stream_url = meta.get("audio_url") or meta.get("video_url")
        if not stream_url:
            raise RuntimeError("No downloadable audio_url or video_url found in Rave.dj metadata.")
        url_ext = Path(urllib.parse.urlparse(stream_url).path).suffix.lower()
        raw_ext = ".mp4" if url_ext == ".mp4" else ".mp3"
        rave_raw_path = media_dir / f"rave_ref_raw{raw_ext}"
        if not rave_raw_path.exists() or rave_raw_path.stat().st_size == 0:
            print(f"[reconstruct] Downloading reference stream -> {rave_raw_path.name}")
            _download_file(stream_url, rave_raw_path)
        else:
            print(f"[reconstruct] Cached reference stream found: {rave_raw_path.name}")

        if download_video and meta.get("video_url"):
            rave_video_path = media_dir / "rave_ref.mp4"
            if not rave_video_path.exists() or rave_video_path.stat().st_size == 0:
                if raw_ext == ".mp4" and ci_equals(meta.get("video_url"), stream_url):
                    shutil.copy2(rave_raw_path, rave_video_path)
                else:
                    print(f"[reconstruct] Downloading reference video -> {rave_video_path.name}")
                    _download_file(meta["video_url"], rave_video_path)
            else:
                print(f"[reconstruct] Cached reference video found: {rave_video_path.name}")

    # Convert reference audio to 44.1 kHz stereo PCM16 WAV
    rave_wav = media_dir / "rave_ref.wav"
    if not rave_wav.exists() or rave_wav.stat().st_size == 0:
        print(f"[reconstruct] Converting {rave_raw_path.name} -> rave_ref.wav (44.1 kHz stereo PCM16)")
        standardize_audio_to_wav(rave_raw_path, rave_wav, sample_rate=DEFAULT_SR, channels=2)
    else:
        print("[reconstruct] Cached rave_ref.wav found.")

    # Download each YouTube source track via src.ingest
    manifest = load_project_manifest(clean_slug)
    existing_tids = {str(t.get("track_id", "")).lower(): t for t in manifest.get("tracks", [])}
    for yt in yt_tracks:
        tid = yt["track_id"]
        wav_path = find_file_ci(media_dir, f"{tid}.wav")
        if tid.lower() in existing_tids and wav_path is not None and wav_path.stat().st_size > 0:
            print(f"[reconstruct] Track '{tid}' already ingested; skipping download.")
            continue
        print(f"[reconstruct] Ingesting '{tid}': {yt['artist']} - {yt['title']} ({yt['url']})")
        ingest_url(
            slug=clean_slug,
            url=yt["url"],
            track_id=tid,
            title=yt["title"],
            artist=yt["artist"],
            audio_only=False,
        )

    # Separate source tracks using htdemucs_ft
    manifest = load_project_manifest(clean_slug)
    track_ids = [str(t["track_id"]) for t in manifest.get("tracks", []) if t.get("track_id")]
    for tid in track_ids:
        print(f"[reconstruct] Separating source track '{tid}' (htdemucs_ft, device={device})...")
        sep_res = separate_track(clean_slug, tid, model="htdemucs_ft", device=device)
        print(f"  -> device={sep_res['device']} skipped={sep_res['skipped']}")

    arranger_mode = (arranger or "astra").strip().lower()
    if arranger_mode == "dsp":
        # Legacy DSP reference-stem separation (only when explicitly requested)
        print(f"[reconstruct] Separating rave_ref.wav -> stems/{RAVE_REF_DIRNAME}/ (htdemucs_ft, device={device})...")
        _separate_rave_ref(root, rave_wav, model="htdemucs_ft", device=device)
    else:
        print("[reconstruct] Keeping media/rave_ref.* strictly as listen-only reference audio (skipping _rave_ref separation).")
        # Best-effort external studio stem hunt (YouTube acapella / instrumental + FFT align)
        try:
            print(f"[reconstruct] Hunting external studio stems for '{clean_slug}'...")
            hunt_proc = subprocess.run(
                [sys.executable, "-m", "src.ingest", "hunt", clean_slug],
                cwd=str(Path(__file__).resolve().parent.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                check=False,
            )
            if hunt_proc.returncode != 0:
                print(f"[reconstruct] External stem hunt exited {hunt_proc.returncode} (continuing with separated stems).")
        except Exception as exc:
            print(f"[reconstruct] External stem hunt skipped ({exc}).")

    # Save Rave.dj reference metadata alongside (outside project.json tracks[])
    save_json(
        media_dir / "rave_ref_meta.json",
        {
            **meta,
            "slug": clean_slug,
            "source_tracks": yt_tracks,
            "rave_raw_path": f"media/{rave_raw_path.name}" if rave_raw_path else None,
            "rave_wav_path": "media/rave_ref.wav",
            "rave_video_path": "media/rave_ref.mp4" if (rave_video_path and rave_video_path.exists()) else None,
        },
    )

    # Run src.analyze while hiding rave_ref* files so analysis.json stays pure
    print(f"[reconstruct] Running src.analyze on '{clean_slug}'...")
    analysis = _run_analyze_excluding_rave_ref(clean_slug, media_dir)

    summary: dict[str, Any] = {
        "slug": clean_slug,
        "project_root": str(root),
        "rave_meta": meta,
        "source_tracks": yt_tracks,
        "rave_wav": str(rave_wav),
        "rave_mp4": str(rave_video_path) if (rave_video_path and rave_video_path.exists()) else None,
        "rave_mp4_size_bytes": (
            rave_video_path.stat().st_size if (rave_video_path and rave_video_path.exists()) else None
        ),
        "analyzed_tracks": [
            {
                "track_id": t["track_id"],
                "title": t["title"],
                "artist": t["artist"],
                "bpm": t["bpm"],
                "key": t["key"],
                "camelot": t["camelot"],
                "duration_sec": t["duration_sec"],
            }
            for t in analysis.get("tracks", [])
        ],
    }

    if reconstruct:
        if arranger_mode == "dsp":
            recon = reconstruct_from_rave_ref(clean_slug, meta["url"], analysis=analysis)
            arr_path = Path(recon["arrangement_path"])
            out_name = "rave_ref_v1"
        else:
            brief_path = build_prompt_packet(
                slug=clean_slug,
                version=1,
                provider_label="chatgpt",
                creative_notes=(
                    "Build a clean, cohesive 18-36 clip club/radio mashup with continuous "
                    "staggered 2-8 bar overlapping blends. Never chop into 2-bar micro-samples."
                ),
                compact_playbook=True,
            )
            print(f"[reconstruct] Running Astra ({DEFAULT_CODEX_MODEL}, effort={reasoning_effort}) on '{clean_slug}'...")
            astra_res = run_chatgpt_codex(
                slug=clean_slug,
                brief_path=brief_path,
                version=1,
                model=DEFAULT_CODEX_MODEL,
                reasoning_effort=reasoning_effort,
            )
            if not astra_res.get("ok"):
                raise RuntimeError(
                    f"Astra arrangement failed for '{clean_slug}': {astra_res.get('error')}"
                )
            arr_path = Path(astra_res["arrangement_path"])
            recon = {
                "arranger": "astra",
                "model": DEFAULT_CODEX_MODEL,
                "reasoning_effort": reasoning_effort,
                "arrangement_path": str(arr_path),
                "brief_path": str(brief_path),
            }
            out_name = "chatgpt_v1"

        validation = validate_arrangement(arr_path)
        print(
            f"[reconstruct] Validation: valid={validation['valid']} "
            f"errors={len(validation['errors'])} warnings={len(validation['warnings'])}"
        )
        for err in validation["errors"]:
            print(f"  ERROR: {err}")
        for warn in validation["warnings"][:10]:
            print(f"  WARN:  {warn}")

        render_res = render_arrangement(
            slug=clean_slug,
            arrangement_path=arr_path,
            out_name=out_name,
            export_mp3=True,
            auto_bass_hpf=True,
            validate=True,
        )
        mp3_path = Path(render_res["mp3_path"]) if render_res.get("mp3_path") else None
        wav_path = Path(render_res["wav_path"])
        loudness = measure_loudness(wav_path)
        warmed = _prewarm_web_cache(root, track_ids)
        print(
            f"[reconstruct] Rendered {mp3_path} ({mp3_path.stat().st_size if mp3_path and mp3_path.exists() else 0} bytes), "
            f"LUFS={loudness['lufs_integrated']}, TP={loudness['true_peak_dbtp']} dBTP, "
            f"web_cache_warmed={warmed}"
        )

        summary["reconstruct"] = recon
        summary["validation"] = validation
        summary["render"] = {
            "wav_path": str(wav_path),
            "mp3_path": str(mp3_path) if mp3_path else None,
            "mp3_size_bytes": mp3_path.stat().st_size if (mp3_path and mp3_path.exists()) else None,
            "duration_sec": render_res.get("duration_sec"),
            "peak_dbfs": render_res.get("peak_dbfs"),
            "rms_dbfs": render_res.get("rms_dbfs"),
            "clips_rendered": render_res.get("clips_rendered"),
            "continuity": render_res.get("continuity"),
            **loudness,
            "web_cache_warmed": warmed,
        }

    return summary


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Music Fyujon Rave.dj extractor & stem-level DSP reconstructor"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect public Rave.dj HTML and print clean JSON metadata")
    p_ins.add_argument("rave_url", help="Rave.dj mashup URL or ID")

    p_imp = sub.add_parser(
        "import",
        help="Import a Rave.dj mashup (or direct media file/URL), separate stems, analyze, and optionally reconstruct",
    )
    p_imp.add_argument("rave_url", help="Rave.dj mashup URL, direct .mp3/.mp4 URL, or local file path")
    p_imp.add_argument("--slug", help="Target project slug inside projects/")
    p_imp.add_argument("--reconstruct", action="store_true", help="Arrange and render a mashup after import (default arranger: astra)")
    p_imp.add_argument("--arranger", default="astra", choices=["astra", "dsp"], help="Arranger backend (default: astra; dsp is legacy reference slicer)")
    p_imp.add_argument("--reasoning-effort", default="medium", choices=["low", "medium", "high", "xhigh"], help="Astra reasoning effort (default: medium)")
    p_imp.add_argument("--download-video", action="store_true", help="Also download media/rave_ref.mp4")
    p_imp.add_argument("--device", default="cuda", choices=["auto", "cuda", "cpu"], help="Demucs device (default: cuda)")

    args = parser.parse_args(argv)

    if args.command == "inspect":
        data = inspect_rave(args.rave_url)
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    if args.command == "import":
        res = import_rave(
            target=args.rave_url,
            slug=args.slug,
            reconstruct=args.reconstruct,
            download_video=args.download_video,
            device=args.device,
            arranger=args.arranger,
            reasoning_effort=args.reasoning_effort,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
