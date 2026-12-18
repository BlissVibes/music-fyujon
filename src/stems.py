"""Music Fyujon — GPU Stem Separation (Demucs) & External Stem Alignment.

Runs Demucs (`htdemucs_ft` or `htdemucs_6s`) on CUDA (falling back to CPU)
into `projects/<slug>/stems/<track_id>/` and provides FFT cross-correlation
sample-accurate alignment for externally hunted acapellas/stems.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

import numpy as np
import soundfile as sf
from scipy import signal

from src import (
    DEFAULT_SR,
    ci_equals,
    ensure_project_dirs,
    find_file_ci,
    load_json,
    resolve_project_slug,
    save_json,
    slugify,
)
from src.ingest import load_project_manifest, standardize_audio_to_wav

STANDARD_STEMS_4 = ("vocals", "drums", "bass", "other")
STANDARD_STEMS_6 = ("vocals", "drums", "bass", "other", "guitar", "piano")


def resolve_device(requested: str = "auto") -> str:
    """Resolve compute device ('cuda' if available else 'cpu')."""
    req = (requested or "auto").strip().lower()
    if req in ("cpu", "cuda"):
        if req == "cuda":
            try:
                import torch

                if not torch.cuda.is_available():
                    return "cpu"
            except Exception:
                return "cpu"
        return req
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _expected_stems_for_model(model: str) -> tuple[str, ...]:
    if "6s" in (model or "").lower():
        return STANDARD_STEMS_6
    return STANDARD_STEMS_4


def _build_instrumental_stem(stem_dir: Path, stem_names: tuple[str, ...]) -> Optional[Path]:
    """Sum non-vocal stems into a clean peak-safe `instrumental.wav`."""
    non_vocals = [s for s in stem_names if s.lower() != "vocals"]
    mix: Optional[np.ndarray] = None
    sr_out = DEFAULT_SR
    max_len = 0
    arrays: list[np.ndarray] = []

    for name in non_vocals:
        p = find_file_ci(stem_dir, f"{name}.wav")
        if p is None:
            continue
        data, sr = sf.read(str(p), always_2d=True, dtype="float32")
        sr_out = sr
        arrays.append(data)
        max_len = max(max_len, data.shape[0])

    if not arrays:
        return None

    mix = np.zeros((max_len, 2), dtype=np.float64)
    for arr in arrays:
        if arr.shape[1] == 1:
            arr = np.repeat(arr, 2, axis=1)
        elif arr.shape[1] > 2:
            arr = arr[:, :2]
        mix[: arr.shape[0]] += arr

    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.98:
        mix = mix * (0.98 / peak)

    inst_path = stem_dir / "instrumental.wav"
    sf.write(str(inst_path), mix.astype(np.float32), sr_out, subtype="PCM_16")
    return inst_path


def separate_track(
    slug: str,
    track_id: str,
    audio_path: Optional[Path] = None,
    model: str = "htdemucs_ft",
    device: str = "auto",
    force: bool = False,
    create_instrumental: bool = True,
) -> dict[str, Any]:
    """Separate a single track into standardized stems under `projects/<slug>/stems/<track_id>/`."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    tid = slugify(track_id)
    stem_dir = dirs["stems"] / tid
    stem_dir.mkdir(parents=True, exist_ok=True)

    expected_stems = _expected_stems_for_model(model)
    existing_all = all(find_file_ci(stem_dir, f"{s}.wav") is not None for s in expected_stems)
    if existing_all and not force:
        stems_map = {s: str(find_file_ci(stem_dir, f"{s}.wav")) for s in expected_stems}
        inst = find_file_ci(stem_dir, "instrumental.wav")
        if inst is None and create_instrumental:
            inst = _build_instrumental_stem(stem_dir, expected_stems)
        if inst is not None:
            stems_map["instrumental"] = str(inst)
        return {
            "track_id": tid,
            "model": model,
            "device": "cached",
            "skipped": True,
            "stems": stems_map,
        }

    # Resolve source audio file
    if audio_path is None:
        manifest = load_project_manifest(clean_slug)
        for tr in manifest.get("tracks", []):
            if ci_equals(tr.get("track_id"), tid) and tr.get("audio_path"):
                candidate = dirs["root"] / tr["audio_path"]
                if candidate.exists():
                    audio_path = candidate
                    break
    if audio_path is None:
        audio_path = find_file_ci(dirs["media"], f"{tid}.wav")
    if audio_path is None or not Path(audio_path).exists():
        raise FileNotFoundError(f"Could not find audio file for track '{tid}' in {dirs['media']}")

    resolved_dev = resolve_device(device)

    with tempfile.TemporaryDirectory(prefix="fyujon_demucs_") as tmp_str:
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
            str(audio_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Demucs failed for '{tid}' (exit {proc.returncode}):\n"
                f"STDOUT: {proc.stdout[-1000:]}\nSTDERR: {proc.stderr[-1000:]}"
            )

        # Locate Demucs output folder: <tmp_dir>/<model>/<audio_stem>/*.wav
        produced_wavs: dict[str, Path] = {}
        for wav in tmp_dir.rglob("*"):
            if wav.is_file() and wav.suffix.lower() == ".wav":
                produced_wavs[wav.stem.lower()] = wav

        if not produced_wavs:
            raise RuntimeError(f"Demucs produced no WAV files for '{tid}'.")

        stems_map: dict[str, str] = {}
        for stem_name, src_wav in produced_wavs.items():
            dst_wav = stem_dir / f"{stem_name}.wav"
            # Verify 44.1kHz stereo; re-standardize if needed
            info = sf.info(str(src_wav))
            if info.samplerate == DEFAULT_SR and info.channels == 2:
                shutil.copy2(src_wav, dst_wav)
            else:
                standardize_audio_to_wav(src_wav, dst_wav, sample_rate=DEFAULT_SR, channels=2)
            stems_map[stem_name] = str(dst_wav)

    if create_instrumental:
        inst = _build_instrumental_stem(stem_dir, expected_stems)
        if inst is not None:
            stems_map["instrumental"] = str(inst)

    meta = {
        "track_id": tid,
        "model": model,
        "device": resolved_dev,
        "skipped": False,
        "stems": stems_map,
    }
    save_json(stem_dir / "stems_manifest.json", meta)
    return meta


def separate_project(
    slug: str,
    model: str = "htdemucs_ft",
    device: str = "auto",
    force: bool = False,
) -> list[dict[str, Any]]:
    """Run stem separation on all tracks in a project."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    manifest = load_project_manifest(clean_slug)

    track_specs: list[tuple[str, Optional[Path]]] = []
    for tr in manifest.get("tracks", []):
        tid = tr.get("track_id")
        ap = (dirs["root"] / tr["audio_path"]) if tr.get("audio_path") else None
        if tid:
            track_specs.append((tid, ap))

    if not track_specs:
        for f in sorted(dirs["media"].iterdir()):
            if f.is_file() and f.suffix.lower() == ".wav":
                track_specs.append((slugify(f.stem), f))

    results: list[dict[str, Any]] = []
    for tid, ap in track_specs:
        results.append(
            separate_track(
                slug=clean_slug,
                track_id=tid,
                audio_path=ap,
                model=model,
                device=device,
                force=force,
            )
        )
    return results


def _to_mono(audio: np.ndarray) -> np.ndarray:
    if audio.ndim == 1:
        return audio.astype(np.float64)
    return np.mean(audio, axis=1, dtype=np.float64)


def _resample_1d(y: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if orig_sr == target_sr or y.size == 0:
        return y
    gcd = np.gcd(orig_sr, target_sr)
    up = target_sr // gcd
    down = orig_sr // gcd
    return signal.resample_poly(y, up, down)


def _resample_stereo(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if orig_sr == target_sr or audio.size == 0:
        return audio
    if audio.ndim == 1:
        audio = audio[:, None]
    cols = [_resample_1d(audio[:, ch], orig_sr, target_sr) for ch in range(audio.shape[1])]
    return np.stack(cols, axis=1)


def align_external_stem(
    master_wav: Path | str,
    ext_stem_wav: Path | str,
    output_wav: Optional[Path | str] = None,
    analysis_sr: int = 16000,
    max_offset_sec: float = 30.0,
) -> dict[str, Any]:
    """Sample-align an externally downloaded stem/acapella to a master reference WAV.

    Uses coarse FFT cross-correlation (`scipy.signal.correlate`) at `analysis_sr`
    followed by full-sample-rate local refinement so the external stem aligns
    sample-accurately to the master track and its synced music video.

    Positive `offset_sec` means the external stem starts AFTER master t=0 (so
    leading silence is prepended to align it); negative means the external stem
    has extra leading audio that gets trimmed.
    """
    master_path = Path(master_wav)
    ext_path = Path(ext_stem_wav)
    if not master_path.exists():
        raise FileNotFoundError(f"Master WAV not found: {master_path}")
    if not ext_path.exists():
        raise FileNotFoundError(f"External stem WAV not found: {ext_path}")

    master_data, master_sr = sf.read(str(master_path), always_2d=True, dtype="float32")
    ext_data, ext_sr = sf.read(str(ext_path), always_2d=True, dtype="float32")

    if ext_sr != master_sr:
        ext_data = _resample_stereo(ext_data, ext_sr, master_sr).astype(np.float32)

    if ext_data.shape[1] == 1 and master_data.shape[1] == 2:
        ext_data = np.repeat(ext_data, 2, axis=1)
    elif ext_data.shape[1] > master_data.shape[1]:
        ext_data = ext_data[:, : master_data.shape[1]]

    ref_mono_full = _to_mono(master_data)
    ext_mono_full = _to_mono(ext_data)

    # 1) Coarse FFT cross-correlation at analysis_sr
    ref_ds = _resample_1d(ref_mono_full, master_sr, analysis_sr)
    ext_ds = _resample_1d(ext_mono_full, master_sr, analysis_sr)

    ref_ds = ref_ds - np.mean(ref_ds)
    ext_ds = ext_ds - np.mean(ext_ds)

    corr = signal.correlate(ref_ds, ext_ds, mode="full", method="fft")
    lags = signal.correlation_lags(len(ref_ds), len(ext_ds), mode="full")

    max_lag_ds = int(round(max_offset_sec * analysis_sr))
    valid_mask = (lags >= -max_lag_ds) & (lags <= max_lag_ds)
    if not np.any(valid_mask):
        valid_mask = np.ones_like(lags, dtype=bool)

    valid_corr = corr[valid_mask]
    valid_lags = lags[valid_mask]
    best_idx = int(np.argmax(valid_corr))
    coarse_lag_ds = int(valid_lags[best_idx])
    coarse_lag_full = int(round(coarse_lag_ds * (master_sr / float(analysis_sr))))

    # 2) Fine sample-accurate refinement around coarse_lag_full (+/- 50 ms)
    refine_radius = max(16, int(round(0.05 * master_sr)))
    best_lag_full = coarse_lag_full
    best_norm_corr = 0.0

    n_ref = len(ref_mono_full)
    n_ext = len(ext_mono_full)
    coarse_ov_ref = max(0, coarse_lag_full)
    coarse_ov_ext = max(0, -coarse_lag_full)
    coarse_ov_len = min(n_ref - coarse_ov_ref, n_ext - coarse_ov_ext)

    # Leave refine_radius headroom on both ends of ref_mono_full so fine correlation runs cleanly
    inner_margin = refine_radius
    usable_ov = coarse_ov_len - 2 * inner_margin
    if usable_ov > refine_radius * 2:
        window_len = min(usable_ov, int(60 * master_sr))
        ext_search_start = coarse_ov_ext + inner_margin
        ext_search_end = coarse_ov_ext + coarse_ov_len - inner_margin
        if ext_search_end - ext_search_start > window_len:
            hop = master_sr
            starts = list(range(ext_search_start, ext_search_end - window_len + 1, hop))
            energies = [
                float(np.dot(ext_mono_full[s : s + window_len], ext_mono_full[s : s + window_len]))
                for s in starts
            ]
            ext_win_start = starts[int(np.argmax(energies))]
        else:
            ext_win_start = ext_search_start

        ext_seg = ext_mono_full[ext_win_start : ext_win_start + window_len]
        ref_center_start = ext_win_start + coarse_lag_full
        ref_slice_start = max(0, ref_center_start - refine_radius)
        ref_slice_end = min(n_ref, ref_center_start + window_len + refine_radius)
        ref_seg = ref_mono_full[ref_slice_start:ref_slice_end]

        if len(ref_seg) >= len(ext_seg) and len(ext_seg) > 0:
            fine_corr = signal.correlate(
                ref_seg - np.mean(ref_seg),
                ext_seg - np.mean(ext_seg),
                mode="valid",
                method="fft",
            )
            fine_idx = int(np.argmax(fine_corr))
            best_lag_full = (ref_slice_start + fine_idx) - ext_win_start

    # Compute Pearson correlation confidence unconditionally on the final aligned overlap
    ov_ref_start = max(0, best_lag_full)
    ov_ext_start = max(0, -best_lag_full)
    ov_len = min(n_ref - ov_ref_start, n_ext - ov_ext_start)
    if ov_len > 0:
        a = ref_mono_full[ov_ref_start : ov_ref_start + ov_len]
        b = ext_mono_full[ov_ext_start : ov_ext_start + ov_len]
        a_z = a - np.mean(a)
        b_z = b - np.mean(b)
        denom = float(np.linalg.norm(a_z) * np.linalg.norm(b_z))
        if denom > 1e-12:
            best_norm_corr = float(np.dot(a_z, b_z) / denom)

    # 3) Build sample-aligned stereo buffer matching exact master length
    aligned = np.zeros_like(master_data, dtype=np.float32)
    dst_start = max(0, best_lag_full)
    src_start = max(0, -best_lag_full)
    copy_len = min(master_data.shape[0] - dst_start, ext_data.shape[0] - src_start)
    if copy_len > 0:
        aligned[dst_start : dst_start + copy_len] = ext_data[src_start : src_start + copy_len]

    out_path_str: Optional[str] = None
    if output_wav is not None:
        out_p = Path(output_wav)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out_p), aligned, master_sr, subtype="PCM_16")
        out_path_str = str(out_p)

    return {
        "offset_samples": int(best_lag_full),
        "offset_sec": round(best_lag_full / float(master_sr), 6),
        "confidence": round(max(0.0, min(1.0, abs(best_norm_corr))), 4),
        "sample_rate": int(master_sr),
        "master_samples": int(master_data.shape[0]),
        "output_wav": out_path_str,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon GPU stem separation & alignment")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sep = sub.add_parser("separate", help="Run Demucs stem separation on a project or single track")
    p_sep.add_argument("slug", help="Project slug")
    p_sep.add_argument("--track-id", help="Optional single track_id (default: all project tracks)")
    p_sep.add_argument("--model", default="htdemucs_ft", help="Demucs model (htdemucs_ft, htdemucs_6s, htdemucs)")
    p_sep.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"], help="Inference device")
    p_sep.add_argument("--force", action="store_true", help="Re-separate even if stems already exist")

    p_align = sub.add_parser("align", help="Cross-correlation align an external stem to a master WAV")
    p_align.add_argument("--master", required=True, help="Path to master (or separated reference) WAV")
    p_align.add_argument("--external", required=True, help="Path to unaligned external stem WAV")
    p_align.add_argument("--output", required=True, help="Output path for sample-aligned WAV")
    p_align.add_argument("--max-offset", type=float, default=30.0, help="Max search offset in seconds")

    args = parser.parse_args(argv)

    if args.command == "separate":
        if args.track_id:
            res = separate_track(args.slug, args.track_id, model=args.model, device=args.device, force=args.force)
            print(f"[{res['track_id']}] device={res['device']} skipped={res['skipped']} stems={list(res['stems'].keys())}")
        else:
            results = separate_project(args.slug, model=args.model, device=args.device, force=args.force)
            for res in results:
                print(f"[{res['track_id']}] device={res['device']} skipped={res['skipped']} stems={list(res['stems'].keys())}")
        return 0

    if args.command == "align":
        res = align_external_stem(
            master_wav=args.master,
            ext_stem_wav=args.external,
            output_wav=args.output,
            max_offset_sec=args.max_offset,
        )
        print(
            f"Aligned external stem: offset={res['offset_sec']:+.4f}s "
            f"({res['offset_samples']} samples), confidence={res['confidence']:.3f} -> {res['output_wav']}"
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
