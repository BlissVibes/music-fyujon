"""Music Fyujon — Deterministic Audio Renderer & Multimodal Audition Exporter.

Renders `projects/<slug>/arrangements/<file>.json` + separated/external stems into
broadcast-clean 44.1 kHz stereo WAV + MP3 under `projects/<slug>/renders/`.

Features:
- Bar-to-second mapping supporting `master.bpm`, `time_signature`, and optional
  `master.tempo_automation` ramps.
- Tiered time-stretching & pitch-shifting: `pyrubberband` -> FFmpeg `rubberband`
  filter (with formant preservation on vocals) -> `librosa` fallback.
- Seamless looping (`loop: true`), equal-power/cosine fades, gain, HPF/LPF.
- Epistemic-style automatic bass-clash protection (140 Hz HPF on secondary
  overlapping low-end stems across tracks).
- Peak normalization + soft-knee tanh limiter with -1.0 dBFS brickwall ceiling.
- `render_audition_slice(...)` exporting tight bar-range audio previews + stacked
  waveform/spectrogram PNG diagnostics via FFmpeg (`showwavespic` + `showspectrumpic`).
"""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

import librosa
import numpy as np
import soundfile as sf
from scipy import signal
from scipy.interpolate import PchipInterpolator

from src import (
    DEFAULT_SR,
    SCHEMAS_DIR,
    ci_equals,
    ensure_project_dirs,
    ffmpeg_has_filter,
    find_ffmpeg,
    find_file_ci,
    load_json,
    resolve_project_slug,
    slugify,
)

LOW_END_STEMS = {"bass", "other", "instrumental", "full"}
VOCAL_STEMS = {"vocals"}
DRUM_STEMS = {"drums"}


class TimelineClock:
    """Converts bar positions to exact seconds, supporting optional `tempo_automation`."""

    def __init__(self, master: dict[str, Any]):
        self.base_bpm = float(master.get("bpm", 120.0))
        ts = str(master.get("time_signature", "4/4")).strip()
        try:
            num_str, den_str = ts.split("/", 1)
            self.beats_per_bar = float(num_str) * (4.0 / float(den_str))
        except Exception:
            self.beats_per_bar = 4.0

        # Normalize optional master.tempo_automation into sorted (bar, bpm, curve) knots
        raw_auto = master.get("tempo_automation") or []
        knots: list[tuple[float, float, str]] = []
        for item in raw_auto:
            if not isinstance(item, dict):
                continue
            curve = str(item.get("curve", "linear")).strip().lower()
            if "bar" in item and "bpm" in item:
                knots.append((max(0.0, float(item["bar"])), max(40.0, float(item["bpm"])), curve))
            elif "start_bar" in item and "end_bar" in item:
                sb = max(0.0, float(item["start_bar"]))
                eb = max(sb, float(item["end_bar"]))
                s_bpm = max(40.0, float(item.get("start_bpm", self.base_bpm)))
                e_bpm = max(40.0, float(item.get("end_bpm", s_bpm)))
                knots.append((sb, s_bpm, "step"))
                knots.append((eb, e_bpm, curve))

        knots.sort(key=lambda x: x[0])
        self.knots = knots

    def bpm_at_bar(self, bar: float) -> float:
        if not self.knots:
            return self.base_bpm
        if bar < self.knots[0][0]:
            return self.base_bpm if self.knots[0][2] == "step" else self.base_bpm + (
                (bar / max(self.knots[0][0], 1e-9)) * (self.knots[0][1] - self.base_bpm)
            )
        for i in range(len(self.knots) - 1):
            b0, bpm0, _ = self.knots[i]
            b1, bpm1, c1 = self.knots[i + 1]
            if b0 <= bar < b1:
                if c1 == "step" or b1 <= b0:
                    return bpm0
                alpha = (bar - b0) / (b1 - b0)
                return bpm0 + alpha * (bpm1 - bpm0)
        return self.knots[-1][1]

    def _integrate_linear_bpm(self, b0: float, b1: float, bpm0: float, bpm1: float) -> float:
        """Exact integral of (60 * beats_per_bar) / bpm(b) db over [b0, b1]."""
        db = b1 - b0
        if db <= 0.0:
            return 0.0
        if abs(bpm1 - bpm0) < 1e-6:
            return db * self.beats_per_bar * (60.0 / bpm0)
        return db * self.beats_per_bar * 60.0 * math.log(bpm1 / bpm0) / (bpm1 - bpm0)

    def bar_to_sec(self, bar: float) -> float:
        if bar <= 0.0:
            return 0.0
        if not self.knots:
            return bar * self.beats_per_bar * (60.0 / self.base_bpm)

        # Build piecewise intervals from 0 -> bar respecting step vs linear curves
        segs: list[tuple[float, float, float, float]] = []
        cur_b = 0.0
        cur_bpm = self.base_bpm
        for kb, kbpm, kcurve in self.knots:
            if kb <= 0.0:
                cur_bpm = kbpm
                continue
            if kb >= bar:
                end_bpm = cur_bpm if kcurve == "step" else (
                    cur_bpm + ((bar - cur_b) / max(kb - cur_b, 1e-9)) * (kbpm - cur_bpm)
                )
                segs.append((cur_b, bar, cur_bpm, end_bpm))
                cur_b = bar
                break
            seg_end_bpm = cur_bpm if kcurve == "step" else kbpm
            segs.append((cur_b, kb, cur_bpm, seg_end_bpm))
            cur_b = kb
            cur_bpm = kbpm

        if cur_b < bar:
            segs.append((cur_b, bar, cur_bpm, cur_bpm))

        return sum(self._integrate_linear_bpm(b0, b1, r0, r1) for b0, b1, r0, r1 in segs)

    def beats_to_sec(self, beats: float, at_bar: float = 0.0) -> float:
        bpm = self.bpm_at_bar(at_bar)
        return max(0.0, float(beats)) * (60.0 / max(bpm, 40.0))


def _ensure_stereo(audio: np.ndarray) -> np.ndarray:
    if audio.ndim == 1:
        return np.stack([audio, audio], axis=1)
    if audio.shape[1] == 1:
        return np.repeat(audio, 2, axis=1)
    return audio[:, :2]


def _resample_stereo(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    audio = _ensure_stereo(audio)
    if orig_sr == target_sr or audio.shape[0] == 0:
        return audio.astype(np.float32)
    left = librosa.resample(audio[:, 0].astype(np.float32), orig_sr=orig_sr, target_sr=target_sr)
    right = librosa.resample(audio[:, 1].astype(np.float32), orig_sr=orig_sr, target_sr=target_sr)
    min_len = min(len(left), len(right))
    return np.stack([left[:min_len], right[:min_len]], axis=1).astype(np.float32)


def _load_stem_audio(
    project_root: Path,
    track_id: str,
    stem: str,
    stem_source: str = "separated",
    sr: int = DEFAULT_SR,
) -> np.ndarray:
    """Resolve and load stereo stem audio at `sr` (case-insensitive)."""
    tid = slugify(track_id)
    stem_l = (stem or "full").strip().lower()
    src_l = (stem_source or "separated").strip().lower()
    stem_dir = project_root / "stems" / tid
    media_dir = project_root / "media"

    # Helper to load & standardize a file
    def _read(path: Path) -> np.ndarray:
        data, file_sr = sf.read(str(path), always_2d=True, dtype="float32")
        return _resample_stereo(data, file_sr, sr)

    if stem_l == "full":
        p = find_file_ci(media_dir, f"{tid}.wav")
        if p is None:
            raise FileNotFoundError(f"Full mix audio not found for '{tid}' in {media_dir}")
        return _read(p)

    # Prefer external_found aligned stem when requested (checks stems/<tid>/external/<stem>.wav first)
    if src_l == "external_found" and stem_dir.exists():
        ext_subdir = stem_dir / "external"
        if ext_subdir.exists():
            ext_sub_p = find_file_ci(ext_subdir, f"{stem_l}.wav")
            if ext_sub_p is not None:
                return _read(ext_sub_p)
        ext_p = find_file_ci(stem_dir, f"external_{stem_l}.wav")
        if ext_p is not None:
            return _read(ext_p)

    # Direct separated stem file
    if stem_dir.exists():
        p = find_file_ci(stem_dir, f"{stem_l}.wav")
        if p is not None:
            return _read(p)

        # Synthesize `instrumental` from non-vocal stems on the fly if missing
        if stem_l == "instrumental":
            parts: list[np.ndarray] = []
            for part_name in ("drums", "bass", "other", "guitar", "piano"):
                pp = find_file_ci(stem_dir, f"{part_name}.wav")
                if pp is not None:
                    parts.append(_read(pp))
            if parts:
                max_len = max(a.shape[0] for a in parts)
                acc = np.zeros((max_len, 2), dtype=np.float64)
                for a in parts:
                    acc[: a.shape[0]] += a
                return acc.astype(np.float32)

    # Graceful fallback to full mix if stems haven't been separated yet
    full_p = find_file_ci(media_dir, f"{tid}.wav")
    if full_p is not None:
        return _read(full_p)

    raise FileNotFoundError(
        f"Stem '{stem_l}' not found for track '{tid}' in {stem_dir} or {media_dir}"
    )


def _has_pyrubberband_cli() -> bool:
    try:
        import pyrubberband  # noqa: F401

        return shutil.which("rubberband") is not None
    except Exception:
        return False


def time_pitch_process(
    audio: np.ndarray,
    sr: int,
    tempo_ratio: float,
    pitch_shift_semitones: float,
    stem_type: str = "other",
) -> tuple[np.ndarray, str]:
    """Time-stretch (`tempo_ratio` > 1 = faster) and pitch-shift stereo audio.

    Backend priority:
      1. `pyrubberband` (if installed + `rubberband` CLI on PATH)
      2. FFmpeg `rubberband` filter (with formant preservation for vocals!)
      3. `librosa.effects.time_stretch` + `pitch_shift` fallback
    """
    audio = _ensure_stereo(audio).astype(np.float32)
    tempo_ratio = float(max(0.25, min(4.0, tempo_ratio)))
    pitch_st = float(pitch_shift_semitones)

    if abs(tempo_ratio - 1.0) < 1e-4 and abs(pitch_st) < 1e-4:
        return audio, "passthrough"
    if audio.shape[0] < 64:
        return audio, "short_passthrough"

    stem_l = (stem_type or "other").lower()
    is_vocal = stem_l in VOCAL_STEMS
    is_perc = stem_l in DRUM_STEMS

    # 1) pyrubberband if available
    if _has_pyrubberband_cli():
        try:
            import pyrubberband as pyrb  # type: ignore

            out = audio
            if abs(tempo_ratio - 1.0) >= 1e-4:
                out = pyrb.time_stretch(out, sr, tempo_ratio)
            if abs(pitch_st) >= 1e-4:
                rbargs = ["--formant"] if is_vocal else []
                out = pyrb.pitch_shift(out, sr, pitch_st, rbargs=rbargs)
            return _ensure_stereo(out).astype(np.float32), "pyrubberband"
        except Exception:
            pass

    # 2) FFmpeg rubberband filter (formant-preserving, crisp transients, high quality)
    if ffmpeg_has_filter("rubberband"):
        try:
            ffmpeg = find_ffmpeg()
            pitch_scale = 2.0 ** (pitch_st / 12.0)
            formant_mode = "preserved" if is_vocal else "shifted"
            transients_mode = "crisp" if is_perc else ("smooth" if is_vocal else "mixed")
            rb_filter = (
                f"rubberband=tempo={tempo_ratio:.6f}:pitch={pitch_scale:.6f}:"
                f"formant={formant_mode}:transients={transients_mode}:"
                f"pitchq=quality:channels=together"
            )
            with tempfile.TemporaryDirectory(prefix="fyujon_rb_") as tmp:
                in_wav = Path(tmp) / "in.wav"
                out_wav = Path(tmp) / "out.wav"
                sf.write(str(in_wav), audio, sr, subtype="FLOAT")
                proc = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(in_wav),
                        "-af",
                        rb_filter,
                        "-ar",
                        str(sr),
                        "-ac",
                        "2",
                        "-c:a",
                        "pcm_f32le",
                        str(out_wav),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode == 0 and out_wav.exists():
                    processed, _ = sf.read(str(out_wav), always_2d=True, dtype="float32")
                    if processed.shape[0] > 0:
                        return _ensure_stereo(processed), "ffmpeg_rubberband"
        except Exception:
            pass

    # 3) Built-in librosa fallback
    chans: list[np.ndarray] = []
    for ch in range(2):
        y = audio[:, ch].astype(np.float32)
        if abs(tempo_ratio - 1.0) >= 1e-4:
            y = librosa.effects.time_stretch(y, rate=tempo_ratio)
        if abs(pitch_st) >= 1e-4:
            y = librosa.effects.pitch_shift(y, sr=sr, n_steps=pitch_st)
        chans.append(y)
    min_len = min(len(chans[0]), len(chans[1]))
    return np.stack([chans[0][:min_len], chans[1][:min_len]], axis=1).astype(np.float32), "librosa"


def _apply_butter_filter(
    audio: np.ndarray,
    sr: int,
    highpass_hz: Optional[float] = None,
    lowpass_hz: Optional[float] = None,
) -> np.ndarray:
    """Apply 4th-order Butterworth high-pass and/or low-pass SOS filters."""
    out = audio.astype(np.float64, copy=True)
    nyq = sr * 0.5
    if highpass_hz is not None and 10.0 < float(highpass_hz) < nyq * 0.95:
        sos = signal.butter(4, float(highpass_hz), btype="highpass", fs=sr, output="sos")
        out = signal.sosfilt(sos, out, axis=0)
    if lowpass_hz is not None and 20.0 < float(lowpass_hz) < nyq * 0.95:
        sos = signal.butter(4, float(lowpass_hz), btype="lowpass", fs=sr, output="sos")
        out = signal.sosfilt(sos, out, axis=0)
    return out.astype(np.float32)


def _apply_windowed_hpf(
    audio: np.ndarray,
    sr: int,
    start_idx: int,
    end_idx: int,
    cutoff_hz: float = 140.0,
    xfade_ms: float = 25.0,
) -> np.ndarray:
    """Smoothly engage a 140 Hz high-pass filter over `[start_idx, end_idx]` to prevent bass clash."""
    n = audio.shape[0]
    s = max(0, min(n, start_idx))
    e = max(s, min(n, end_idx))
    if e <= s:
        return audio

    filtered = _apply_butter_filter(audio, sr, highpass_hz=cutoff_hz)
    mask = np.zeros(n, dtype=np.float32)
    mask[s:e] = 1.0

    xfade = max(1, min(int(round(sr * xfade_ms / 1000.0)), (e - s) // 2))
    if xfade > 1:
        ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, xfade, dtype=np.float32)))
        mask[s : s + xfade] = ramp
        mask[e - xfade : e] = ramp[::-1]

    mask_2d = mask[:, None]
    return (audio * (1.0 - mask_2d) + filtered * mask_2d).astype(np.float32)


def _loop_or_fit_segment(seg: np.ndarray, target_samples: int, loop: bool, sr: int) -> np.ndarray:
    """Loop seamlessly (with 5ms seam crossfade) or pad/trim segment to exact `target_samples`."""
    seg = _ensure_stereo(seg).astype(np.float32)
    if target_samples <= 0:
        return np.zeros((0, 2), dtype=np.float32)
    if seg.shape[0] == 0:
        return np.zeros((target_samples, 2), dtype=np.float32)

    if not loop:
        if seg.shape[0] >= target_samples:
            return seg[:target_samples]
        out = np.zeros((target_samples, 2), dtype=np.float32)
        out[: seg.shape[0]] = seg
        return out

    # Seamless loop with tiny 5ms crossfade at seam
    xfade = min(int(round(sr * 0.005)), seg.shape[0] // 4)
    if xfade < 2 or seg.shape[0] <= xfade * 2:
        reps = int(math.ceil(target_samples / float(seg.shape[0])))
        return np.tile(seg, (reps, 1))[:target_samples]

    step = seg.shape[0] - xfade
    n_tiles = int(math.ceil(max(1, target_samples - xfade) / float(step))) + 1
    buf_len = n_tiles * step + xfade
    buf = np.zeros((buf_len, 2), dtype=np.float32)
    fade_in = np.linspace(0.0, 1.0, xfade, dtype=np.float32)[:, None]
    fade_out = 1.0 - fade_in

    for i in range(n_tiles):
        pos = i * step
        chunk = seg.copy()
        if i > 0:
            chunk[:xfade] *= fade_in
            buf[pos : pos + xfade] *= fade_out
        buf[pos : pos + seg.shape[0]] += chunk

    return buf[:target_samples]


def _apply_fades(audio: np.ndarray, fade_in_samples: int, fade_out_samples: int) -> np.ndarray:
    """Apply smooth equal-power (sin/cos) fade-in and fade-out curves (no -3 dB midpoint dip)."""
    n = audio.shape[0]
    if n == 0:
        return audio
    out = audio.copy()
    fi = max(0, min(n, fade_in_samples))
    fo = max(0, min(n, fade_out_samples))
    if fi > 1:
        curve = np.sin(np.linspace(0.0, 0.5 * math.pi, fi, dtype=np.float32))[:, None]
        out[:fi] *= curve
    if fo > 1:
        curve = np.cos(np.linspace(0.0, 0.5 * math.pi, fo, dtype=np.float32))[:, None]
        out[n - fo :] *= curve
    return out


def _apply_gain_curve(
    audio: np.ndarray,
    gain_curve: Optional[list[dict[str, Any]]],
    clip_duration_bars: float,
) -> np.ndarray:
    """Apply smooth monotone-cubic (PCHIP) gain automation keyframes across a clip."""
    if not gain_curve or audio.shape[0] < 2 or clip_duration_bars <= 0:
        return audio

    points: dict[float, float] = {}
    for pt in gain_curve:
        if not isinstance(pt, dict):
            continue
        b_off = max(0.0, min(float(clip_duration_bars), float(pt.get("bar_offset", 0.0))))
        g_db = max(-60.0, min(12.0, float(pt.get("gain_db", 0.0))))
        points[round(b_off, 6)] = g_db

    if not points:
        return audio

    xs = sorted(points.keys())
    if xs[0] > 1e-6:
        points[0.0] = 0.0 if len(xs) > 1 else points[xs[0]]
    if xs[-1] < float(clip_duration_bars) - 1e-6:
        points[float(clip_duration_bars)] = points[xs[-1]] if len(xs) == 1 else 0.0

    xs = sorted(points.keys())
    ys = [points[x] for x in xs]
    if len(xs) == 1:
        return (audio * float(10.0 ** (ys[0] / 20.0))).astype(np.float32)

    n = audio.shape[0]
    x_samples = np.array([(x / float(clip_duration_bars)) * (n - 1) for x in xs], dtype=np.float64)
    # Guarantee strictly increasing sample positions
    for i in range(1, len(x_samples)):
        if x_samples[i] <= x_samples[i - 1]:
            x_samples[i] = x_samples[i - 1] + 1e-3

    interp = PchipInterpolator(x_samples, np.array(ys, dtype=np.float64), extrapolate=True)
    db_env = interp(np.arange(n, dtype=np.float64))
    db_env = np.clip(db_env, -60.0, 12.0)
    lin_env = (10.0 ** (db_env / 20.0)).astype(np.float32)[:, None]
    return (audio * lin_env).astype(np.float32)


def _render_echo_tail(
    seg: np.ndarray,
    echo_out_beats: float,
    reverb_send: float,
    bpm: float,
    sr: int,
) -> Optional[np.ndarray]:
    """Synthesize a beat-synced darkened stereo echo-out & reverb wash tail after a clip ends."""
    echo_beats = max(0.0, float(echo_out_beats or 0.0))
    rev = max(0.0, min(1.0, float(reverb_send or 0.0)))
    if (echo_beats <= 0.05 and rev <= 0.05) or seg.shape[0] < 64:
        return None

    sec_per_beat = 60.0 / max(40.0, min(240.0, float(bpm)))
    total_tail_beats = max(echo_beats, 2.5 * rev if rev > 0.05 else 0.0)
    tail_samples = max(int(0.25 * sr), int(round(total_tail_beats * sec_per_beat * sr)))
    src_len = min(seg.shape[0], max(int(0.15 * sr), int(round(1.5 * sec_per_beat * sr))))
    src_slice = seg[seg.shape[0] - src_len :].copy()

    # Smoothly window the captured end-of-phrase slice to avoid clicks
    win_fade = min(int(0.025 * sr), src_slice.shape[0] // 4)
    if win_fade > 1:
        ramp = np.linspace(0.0, 1.0, win_fade, dtype=np.float32)[:, None]
        src_slice[:win_fade] *= ramp
        src_slice[-win_fade:] *= (1.0 - ramp)

    # Extra buffer to hold echo taps cleanly
    out_len = tail_samples + src_len
    tail = np.zeros((out_len, 2), dtype=np.float32)

    if echo_beats > 0.05:
        tap_interval = max(int(0.08 * sr), int(round(0.75 * sec_per_beat * sr)))  # dotted 8th
        feedback = 0.54
        tap_gain = 0.48
        cur = src_slice.copy()
        pos = 0
        while pos < tail_samples and tap_gain > 0.02:
            # Progressive low-pass darkening per repeat
            sos = signal.butter(2, max(900.0, 4800.0 * (0.76 ** (pos / max(1, tap_interval)))), btype="lowpass", fs=sr, output="sos")
            cur = signal.sosfilt(sos, cur, axis=0).astype(np.float32)
            # Subtle ping-pong stereo offset
            pan_l = 1.0 if ((pos // max(1, tap_interval)) % 2 == 0) else 0.72
            pan_r = 0.72 if ((pos // max(1, tap_interval)) % 2 == 0) else 1.0
            end_p = min(out_len, pos + cur.shape[0])
            take = end_p - pos
            if take > 0:
                tail[pos:end_p, 0] += cur[:take, 0] * tap_gain * pan_l
                tail[pos:end_p, 1] += cur[:take, 1] * tap_gain * pan_r
            pos += tap_interval
            tap_gain *= feedback

    if rev > 0.05:
        # Multi-tap diffused stereo shimmer wash
        wash_taps_ms = [37, 61, 89, 127, 179, 241, 317]
        sos_rev = signal.butter(2, 3600.0, btype="lowpass", fs=sr, output="sos")
        diffused = signal.sosfilt(sos_rev, src_slice, axis=0).astype(np.float32)
        for idx, ms in enumerate(wash_taps_ms):
            offset = int(round((ms / 1000.0) * sr))
            g = rev * 0.22 * (0.78 ** idx)
            end_p = min(out_len, offset + diffused.shape[0])
            take = end_p - offset
            if take > 0:
                ch0, ch1 = (0, 1) if idx % 2 == 0 else (1, 0)
                tail[offset:end_p, 0] += diffused[:take, ch0] * g
                tail[offset:end_p, 1] += diffused[:take, ch1] * g

    # Gentle decay envelope at very end of tail
    fade_end = min(out_len // 3, int(0.35 * sr))
    if fade_end > 1:
        tail[-fade_end:] *= np.linspace(1.0, 0.0, fade_end, dtype=np.float32)[:, None]
    return tail


def _master_limit(mix: np.ndarray, target_ceiling_db: float = -1.0) -> tuple[np.ndarray, float]:
    """Peak-normalize and apply smooth tanh soft-limiter with -1.0 dBFS ceiling."""
    if mix.size == 0:
        return mix.astype(np.float32), -96.0

    ceiling = 10.0 ** (target_ceiling_db / 20.0)  # ~0.89125 for -1.0 dBFS
    peak = float(np.max(np.abs(mix)))
    if peak < 1e-7:
        return mix.astype(np.float32), -96.0

    # Gentle normalize up if quiet, or tame into soft-limiter knee if hot
    if peak < ceiling * 0.85:
        mix = mix * (ceiling * 0.92 / peak)
    elif peak > ceiling:
        # Soft-knee tanh limiting above threshold
        thresh = ceiling * 0.75
        headroom = ceiling - thresh
        mag = np.abs(mix)
        sign = np.sign(mix)
        over = np.maximum(0.0, mag - thresh)
        limited_mag = np.where(
            mag > thresh,
            thresh + headroom * np.tanh(over / max(headroom, 1e-6)),
            mag,
        )
        mix = sign * limited_mag

    # Final strict brickwall safety clamp at -1.0 dBFS
    final_peak = float(np.max(np.abs(mix)))
    if final_peak > ceiling:
        mix = mix * (ceiling / final_peak)
        final_peak = ceiling

    peak_dbfs = 20.0 * math.log10(max(final_peak, 1e-9))
    return mix.astype(np.float32), round(peak_dbfs, 2)


def _export_mp3(wav_path: Path, mp3_path: Path, bitrate: str = "320k") -> Optional[Path]:
    """Encode WAV to 320 kbps MP3 using ffmpeg (with pydub fallback)."""
    try:
        ffmpeg = find_ffmpeg()
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(wav_path),
                "-codec:a",
                "libmp3lame",
                "-b:a",
                bitrate,
                str(mp3_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and mp3_path.exists():
            return mp3_path
    except Exception:
        pass

    try:
        from pydub import AudioSegment

        seg = AudioSegment.from_wav(str(wav_path))
        seg.export(str(mp3_path), format="mp3", bitrate=bitrate)
        if mp3_path.exists():
            return mp3_path
    except Exception:
        pass

    return None


def _compute_bass_clash_windows(
    placed_clips: list[dict[str, Any]],
) -> dict[int, list[tuple[int, int, str]]]:
    """Detect cross-track overlapping low-end clips and decide which clips receive 140 Hz auto-HPF.

    Returns `{clip_index: [(overlap_start_sample, overlap_end_sample, primary_track_id), ...]}`.
    """
    low_indices = [
        idx
        for idx, c in enumerate(placed_clips)
        if c["stem"] in LOW_END_STEMS and not c["has_explicit_hpf_above_120"]
    ]
    if len(low_indices) < 2:
        return {}

    def _low_end_rank(c: dict[str, Any]) -> tuple[int, float, int]:
        # Higher wins ownership of sub-bass
        stem_prio = 3 if c["stem"] == "bass" else (2 if c["stem"] in ("instrumental", "full") else 1)
        return (stem_prio, float(c["gain_db"]), -int(c["index"]))

    hpf_map: dict[int, list[tuple[int, int, str]]] = {}
    for i_pos in range(len(low_indices)):
        for j_pos in range(i_pos + 1, len(low_indices)):
            idx_a = low_indices[i_pos]
            idx_b = low_indices[j_pos]
            ca = placed_clips[idx_a]
            cb = placed_clips[idx_b]
            # Same track stems (e.g. Track A bass + Track A other) don't clash with each other
            if ci_equals(ca["track_id"], cb["track_id"]):
                continue
            ov_start = max(ca["start_sample"], cb["start_sample"])
            ov_end = min(ca["end_sample"], cb["end_sample"])
            if ov_end <= ov_start:
                continue

            if _low_end_rank(ca) >= _low_end_rank(cb):
                hpf_map.setdefault(idx_b, []).append((ov_start, ov_end, ca["track_id"]))
            else:
                hpf_map.setdefault(idx_a, []).append((ov_start, ov_end, cb["track_id"]))

    return hpf_map


def _infer_slug_from_arrangement_path(arrangement_path: Path) -> str:
    """Infer `<slug>` from `.../projects/<slug>/arrangements/<file>.json`."""
    resolved = arrangement_path.resolve()
    parts = resolved.parts
    for i, part in enumerate(parts):
        if part.lower() == "projects" and i + 1 < len(parts):
            return parts[i + 1]
    # Fallback: parent of arrangements/
    if resolved.parent.name.lower() == "arrangements":
        return resolved.parent.parent.name
    return slugify(resolved.stem)


def _render_core(
    slug: str,
    arrangement: dict[str, Any],
    sr: int = DEFAULT_SR,
    auto_bass_hpf: bool = True,
    window_start_bar: Optional[float] = None,
    window_end_bar: Optional[float] = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Core deterministic stem mixer returning `(stereo_float32, metadata)`."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    root = dirs["root"]

    master = arrangement["master"]
    clock = TimelineClock(master)

    # Index source tracks case-insensitively
    tracks_by_id: dict[str, dict[str, Any]] = {}
    for tr in arrangement.get("tracks", []):
        tid = slugify(tr["track_id"])
        tracks_by_id[tid.lower()] = tr

    clips = arrangement.get("clips", [])
    if not clips:
        raise ValueError("Arrangement contains zero clips.")

    max_end_bar = max(
        float(c["timeline_start_bar"]) + float(c["timeline_duration_bars"]) for c in clips
    )
    total_bars = max(float(master.get("total_bars") or 0.0), max_end_bar)

    win_s_bar = 0.0 if window_start_bar is None else max(0.0, float(window_start_bar))
    win_e_bar = total_bars if window_end_bar is None else max(win_s_bar + 0.25, float(window_end_bar))
    win_s_sec = clock.bar_to_sec(win_s_bar)
    win_e_sec = clock.bar_to_sec(win_e_bar)
    win_s_sample = int(round(win_s_sec * sr))
    win_e_sample = int(round(win_e_sec * sr))
    buf_len = max(1, win_e_sample - win_s_sample)

    # Pre-plan clip placements (only clips intersecting window)
    placed: list[dict[str, Any]] = []
    for idx, clip in enumerate(clips):
        if bool(clip.get("disabled", False)):
            continue
        c_start_bar = float(clip["timeline_start_bar"])
        c_dur_bars = float(clip["timeline_duration_bars"])
        c_end_bar = c_start_bar + c_dur_bars
        if c_end_bar <= win_s_bar or c_start_bar >= win_e_bar:
            continue

        c_start_sec = clock.bar_to_sec(c_start_bar)
        c_end_sec = clock.bar_to_sec(c_end_bar)
        c_start_samp = int(round(c_start_sec * sr))
        c_end_samp = int(round(c_end_sec * sr))
        filt = clip.get("filter") or {}
        eq = clip.get("eq") or {}
        hp_hz = eq.get("highpass_hz") if eq.get("highpass_hz") is not None else filt.get("highpass_hz")
        placed.append(
            {
                "index": idx,
                "clip": clip,
                "clip_id": clip.get("clip_id", f"clip_{idx}"),
                "track_id": slugify(clip["track_id"]),
                "stem": str(clip["stem"]).strip().lower(),
                "stem_source": str(clip.get("stem_source", "separated")).strip().lower(),
                "start_bar": c_start_bar,
                "end_bar": c_end_bar,
                "start_sample": c_start_samp,
                "end_sample": c_end_samp,
                "gain_db": float(clip.get("gain_db", 0.0)),
                "has_explicit_hpf_above_120": hp_hz is not None and float(hp_hz) >= 120.0,
            }
        )

    # Compute Epistemic-style automatic bass-clash protection windows
    hpf_schedule = _compute_bass_clash_windows(placed) if auto_bass_hpf else {}
    auto_hpf_events: list[dict[str, Any]] = []

    # Cache loaded raw stems by (track_id, stem, stem_source)
    stem_cache: dict[tuple[str, str, str], np.ndarray] = {}
    backends_used: set[str] = set()
    mix = np.zeros((buf_len, 2), dtype=np.float64)

    for p_idx, item in enumerate(placed):
        clip = item["clip"]
        tid = item["track_id"]
        stem_name = item["stem"]
        stem_source = item["stem_source"]
        tr_meta = tracks_by_id.get(tid.lower(), {})

        cache_key = (tid.lower(), stem_name, stem_source)
        if cache_key not in stem_cache:
            stem_cache[cache_key] = _load_stem_audio(root, tid, stem_name, stem_source=stem_source, sr=sr)
        full_stem = stem_cache[cache_key]

        # Extract source slice [source_start_sec, source_end_sec]
        src_s = max(0.0, float(clip["source_start_sec"]))
        src_e = max(src_s + 0.05, float(clip["source_end_sec"]))
        s_i = min(full_stem.shape[0], int(round(src_s * sr)))
        e_i = min(full_stem.shape[0], int(round(src_e * sr)))
        if e_i <= s_i:
            continue
        seg = full_stem[s_i:e_i].copy()

        # Compute stretch ratio & pitch shift (supporting per-clip fit_to_clip / metric_4_3 chunk stretching)
        source_bpm = float(tr_meta.get("source_bpm", clock.base_bpm))
        stretch_mode = str(clip.get("stretch_mode") or tr_meta.get("stretch_mode", "normal")).strip().lower()
        mid_bar = 0.5 * (item["start_bar"] + item["end_bar"])
        target_bpm = clock.bpm_at_bar(mid_bar)
        clip_target_sec = max(0.05, (item["end_sample"] - item["start_sample"]) / float(sr))
        src_dur_sec = max(0.05, src_e - src_s)
        is_looped = bool(clip.get("loop", False))

        if stretch_mode == "fit_to_clip" and not is_looped:
            tempo_ratio = float(max(0.50, min(2.00, src_dur_sec / clip_target_sec)))
        elif stretch_mode == "metric_4_3":
            eff_source_bpm = max(20.0, source_bpm * (4.0 / 3.0))
            tempo_ratio = target_bpm / eff_source_bpm
        else:
            mode_mult = 0.5 if stretch_mode == "half_time" else (2.0 if stretch_mode == "double_time" else 1.0)
            eff_source_bpm = max(20.0, source_bpm * mode_mult)
            tempo_ratio = target_bpm / eff_source_bpm
            # For non-looped normal chunks whose explicit [source_start_sec, source_end_sec] maps cleanly
            # onto timeline_duration_bars, warp chunk duration directly so there's zero trailing gap/cutoff.
            if not is_looped and stretch_mode == "normal":
                direct_ratio = src_dur_sec / clip_target_sec
                if 0.50 <= direct_ratio <= 2.00 and abs(direct_ratio - tempo_ratio) > 0.015:
                    tempo_ratio = float(direct_ratio)
        pitch_st = float(clip.get("pitch_shift_semitones", tr_meta.get("pitch_shift_semitones", 0.0)))

        # Drums don't get harmonic pitch-shift unless explicitly overridden on the clip
        if stem_name in DRUM_STEMS and "pitch_shift_semitones" not in clip:
            pitch_st = 0.0

        seg, backend = time_pitch_process(
            seg,
            sr=sr,
            tempo_ratio=tempo_ratio,
            pitch_shift_semitones=pitch_st,
            stem_type=stem_name,
        )
        backends_used.add(backend)

        # Fit or loop to exact clip timeline length
        clip_len_samples = max(1, item["end_sample"] - item["start_sample"])
        seg = _loop_or_fit_segment(seg, clip_len_samples, loop=bool(clip.get("loop", False)), sr=sr)

        # Apply explicit v0.2.0 `eq` (taking precedence over legacy `filter`)
        filt = clip.get("filter") or {}
        eq = clip.get("eq") or {}
        hp_hz = eq.get("highpass_hz") if eq.get("highpass_hz") is not None else filt.get("highpass_hz")
        lp_hz = eq.get("lowpass_hz") if eq.get("lowpass_hz") is not None else filt.get("lowpass_hz")
        if hp_hz is not None or lp_hz is not None:
            seg = _apply_butter_filter(seg, sr=sr, highpass_hz=hp_hz, lowpass_hz=lp_hz)

        # Optional 3-band EQ (low < 250Hz, mid 250-3500Hz, high > 3500Hz)
        low_db = float(eq.get("low_db", 0.0))
        mid_db = float(eq.get("mid_db", 0.0))
        high_db = float(eq.get("high_db", 0.0))
        if abs(low_db) > 0.05 or abs(mid_db) > 0.05 or abs(high_db) > 0.05:
            low_b = _apply_butter_filter(seg, sr=sr, lowpass_hz=250.0)
            high_b = _apply_butter_filter(seg, sr=sr, highpass_hz=3500.0)
            mid_b = seg - low_b - high_b
            seg = (
                low_b * (10.0 ** (low_db / 20.0))
                + mid_b * (10.0 ** (mid_db / 20.0))
                + high_b * (10.0 ** (high_db / 20.0))
            ).astype(np.float32)

        # Apply automatic 140 Hz bass-clash protection on secondary overlapping low-end spans
        for ov_s, ov_e, primary_tid in hpf_schedule.get(p_idx, []):
            rel_s = ov_s - item["start_sample"]
            rel_e = ov_e - item["start_sample"]
            seg = _apply_windowed_hpf(seg, sr=sr, start_idx=rel_s, end_idx=rel_e, cutoff_hz=140.0)
            auto_hpf_events.append(
                {
                    "clip_id": item["clip_id"],
                    "track_id": tid,
                    "stem": stem_name,
                    "primary_bass_track": primary_tid,
                    "start_sec": round(ov_s / float(sr), 3),
                    "end_sec": round(ov_e / float(sr), 3),
                    "cutoff_hz": 140.0,
                }
            )

        # Apply smooth PCHIP gain_curve automation (before echo capture & fades)
        seg = _apply_gain_curve(
            seg,
            clip.get("gain_curve"),
            clip_duration_bars=float(clip["timeline_duration_bars"]),
        )

        # Capture raw clip gain before fade-out so echo_out / reverb tail rings naturally
        gain_lin = 10.0 ** (item["gain_db"] / 20.0)
        fx = clip.get("fx") or {}
        echo_beats = float(fx.get("echo_out_beats") or 0.0)
        reverb_send = float(fx.get("reverb_send") or 0.0)
        echo_tail: Optional[np.ndarray] = None
        if echo_beats > 0.05 or reverb_send > 0.05:
            end_bpm = clock.bpm_at_bar(item["end_bar"])
            echo_tail = _render_echo_tail(seg * float(gain_lin), echo_beats, reverb_send, end_bpm, sr)

        # Apply smooth fades with Zero-Cliff anti-dropoff guardrail
        req_fi_beats = float(clip.get("fade_in_beats", 0.0))
        req_fo_beats = float(clip.get("fade_out_beats", 0.0))
        fi_sec = clock.beats_to_sec(req_fi_beats, at_bar=item["start_bar"])
        if req_fo_beats <= 0.0 and not bool(clip.get("hard_cut", False)):
            default_fo_beats = 0.15 if stem_name in (DRUM_STEMS | {"bass"}) else 0.5
            fo_sec = clock.beats_to_sec(default_fo_beats, at_bar=item["end_bar"])
        else:
            fo_sec = clock.beats_to_sec(req_fo_beats, at_bar=item["end_bar"])

        fi_samples = max(int(round(0.015 * sr)), int(round(fi_sec * sr)))
        fo_samples = int(round(fo_sec * sr))
        seg = _apply_fades(seg, fi_samples, fo_samples)
        seg = seg * float(gain_lin)

        # Mix clip into window buffer
        dst_s = item["start_sample"] - win_s_sample
        dst_e = item["end_sample"] - win_s_sample
        src_offset = max(0, -dst_s)
        buf_s = max(0, dst_s)
        buf_e = min(buf_len, dst_e)
        copy_len = min(buf_e - buf_s, seg.shape[0] - src_offset)
        if copy_len > 0:
            mix[buf_s : buf_s + copy_len] += seg[src_offset : src_offset + copy_len]

        # Mix echo/reverb tail extending seamlessly past clip out-point
        if echo_tail is not None and echo_tail.shape[0] > 0:
            t_start = item["end_sample"] - win_s_sample
            t_src_off = max(0, -t_start)
            t_buf_s = max(0, t_start)
            t_buf_e = min(buf_len, t_start + echo_tail.shape[0])
            t_len = min(t_buf_e - t_buf_s, echo_tail.shape[0] - t_src_off)
            if t_len > 0:
                mix[t_buf_s : t_buf_s + t_len] += echo_tail[t_src_off : t_src_off + t_len]

    mastered, peak_dbfs = _master_limit(mix, target_ceiling_db=-1.0)
    rms_val = float(np.sqrt(np.mean(mastered.astype(np.float64) ** 2))) if mastered.size else 0.0
    rms_dbfs = round(20.0 * math.log10(max(rms_val, 1e-9)), 2)

    # Continuity & overlap audit
    dur_s = mastered.shape[0] / float(sr)
    audit_start_s = min(4.0, dur_s * 0.15)
    audit_end_s = max(audit_start_s + 0.5, dur_s - 6.0, dur_s * 0.85)
    win_samp = max(1, int(0.5 * sr))
    dropout_windows = 0
    pos_s = int(audit_start_s * sr)
    end_s = min(mastered.shape[0], int(audit_end_s * sr))
    while pos_s + win_samp <= end_s:
        chunk_rms = float(np.sqrt(np.mean(mastered[pos_s : pos_s + win_samp].astype(np.float64) ** 2)))
        chunk_db = 20.0 * math.log10(max(chunk_rms, 1e-9))
        if chunk_db < -38.0:
            dropout_windows += 1
        pos_s += win_samp

    n_bars_int = max(1, int(round(win_e_bar - win_s_bar)))
    overlap_bars = 0
    for b_idx in range(n_bars_int):
        b_mid = win_s_bar + b_idx + 0.5
        active_tids = {it["track_id"].lower() for it in placed if it["start_bar"] <= b_mid <= it["end_bar"]}
        if len(active_tids) >= 2:
            overlap_bars += 1
    overlap_bars_pct = round(100.0 * overlap_bars / float(n_bars_int), 1)

    hard_seams = 0
    all_spans = [(float(c["timeline_start_bar"]), float(c["timeline_start_bar"]) + float(c["timeline_duration_bars"])) for c in clips]
    for sec in arrangement.get("sections", []) or []:
        b = float(sec.get("start_bar", 0.0))
        if b <= win_s_bar or b >= win_e_bar:
            continue
        spanning = any(s0 < b - 0.05 and s1 > b + 0.05 for s0, s1 in all_spans)
        ending_at_b = any(abs(s1 - b) <= 0.05 for _, s1 in all_spans)
        starting_at_b = any(abs(s0 - b) <= 0.05 for s0, _ in all_spans)
        if not spanning and ending_at_b and starting_at_b:
            hard_seams += 1

    meta = {
        "slug": clean_slug,
        "sample_rate": sr,
        "start_bar": win_s_bar,
        "end_bar": win_e_bar,
        "start_sec": round(win_s_sec, 3),
        "end_sec": round(win_e_sec, 3),
        "duration_sec": round(dur_s, 3),
        "peak_dbfs": peak_dbfs,
        "rms_dbfs": rms_dbfs,
        "clips_rendered": len(placed),
        "stretch_backends": sorted(backends_used),
        "auto_hpf_events": auto_hpf_events,
        "continuity": {
            "dropout_windows": dropout_windows,
            "overlap_bars_pct": overlap_bars_pct,
            "hard_seams": hard_seams,
        },
    }
    return mastered, meta


def render_arrangement(
    slug: str,
    arrangement_path: Path | str,
    out_name: Optional[str] = None,
    export_mp3: bool = True,
    auto_bass_hpf: bool = True,
    validate: bool = True,
    sr: int = DEFAULT_SR,
) -> dict[str, Any]:
    """Render a full arrangement JSON to stereo WAV (+ optional MP3) in `projects/<slug>/renders/`."""
    arr_path = Path(arrangement_path)
    if not arr_path.exists():
        raise FileNotFoundError(f"Arrangement JSON not found: {arr_path}")

    arrangement = load_json(arr_path)
    if validate:
        schema_path = SCHEMAS_DIR / "arrangement.schema.json"
        if schema_path.exists():
            import jsonschema

            schema = load_json(schema_path)
            jsonschema.validate(instance=arrangement, schema=schema)

    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    mastered, meta = _render_core(
        slug=clean_slug,
        arrangement=arrangement,
        sr=sr,
        auto_bass_hpf=auto_bass_hpf,
    )

    stem_name = slugify(out_name or arr_path.stem)
    wav_out = dirs["renders"] / f"{stem_name}.wav"
    sf.write(str(wav_out), mastered, sr, subtype="PCM_16")

    mp3_out: Optional[Path] = None
    if export_mp3:
        mp3_out = _export_mp3(wav_out, dirs["renders"] / f"{stem_name}.mp3")

    try:
        from src.logger import log_event

        log_event(
            "pipeline",
            "render",
            {
                "slug": clean_slug,
                "out_name": stem_name,
                "arrangement_path": str(arr_path),
                "duration_sec": meta.get("duration_sec"),
                "clips_rendered": meta.get("clips_rendered"),
                "peak_dbfs": meta.get("peak_dbfs"),
                "rms_dbfs": meta.get("rms_dbfs"),
                "continuity": meta.get("continuity"),
            },
            project_dir=dirs["root"],
        )
    except Exception:
        pass

    return {
        **meta,
        "arrangement_path": str(arr_path),
        "wav_path": str(wav_out),
        "mp3_path": str(mp3_out) if mp3_out else None,
    }


def _generate_waveform_spectrogram_png(audio_wav: Path, out_png: Path) -> Optional[Path]:
    """Generate a stacked waveform + spectrogram diagnostic PNG via FFmpeg (no matplotlib needed)."""
    try:
        ffmpeg = find_ffmpeg()
        out_png.parent.mkdir(parents=True, exist_ok=True)
        # Split audio stream cleanly, scale spectrogram to match 1280px width (legend adds padding), then vstack
        filter_complex = (
            "[0:a]asplit=2[a1][a2];"
            "[a1]showwavespic=s=1280x260:split_channels=1:colors=0x38bdf8|0xa855f7[w];"
            "[a2]showspectrumpic=s=1280x380:mode=combined:color=magma:legend=1,scale=1280:-2[s];"
            "[w][s]vstack=inputs=2[out]"
        )
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(audio_wav),
                "-filter_complex",
                filter_complex,
                "-map",
                "[out]",
                "-frames:v",
                "1",
                str(out_png),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and out_png.exists():
            return out_png

        # Simpler fallback without legend/colors
        proc2 = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(audio_wav),
                "-filter_complex",
                "[0:a]asplit=2[a1][a2];[a1]showwavespic=s=1280x260[w];[a2]showspectrumpic=s=1280x360:legend=0,scale=1280:-2[s];[w][s]vstack=inputs=2[out]",
                "-map",
                "[out]",
                "-frames:v",
                "1",
                str(out_png),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc2.returncode == 0 and out_png.exists():
            return out_png
    except Exception:
        pass
    return None


def render_audition_slice(
    arrangement_path: Path | str,
    start_bar: float,
    end_bar: float,
    out_dir: Optional[Path | str] = None,
    slug: Optional[str] = None,
    auto_bass_hpf: bool = True,
    export_mp3: bool = True,
    sr: int = DEFAULT_SR,
) -> dict[str, Any]:
    """Export a tight bar-range audition preview (WAV/MP3) + waveform/spectrogram PNG.

    Designed for multimodal AI feedback loops (Gemini & Codex/Astra 6.3) so models
    can listen to transitions/loops and visually inspect spectral clashes before
    applying surgical bar-level edits.
    """
    arr_path = Path(arrangement_path)
    if not arr_path.exists():
        raise FileNotFoundError(f"Arrangement JSON not found: {arr_path}")

    resolved_slug = resolve_project_slug(slug or _infer_slug_from_arrangement_path(arr_path))
    dirs = ensure_project_dirs(resolved_slug)
    arrangement = load_json(arr_path)

    s_bar = max(0.0, float(start_bar))
    e_bar = max(s_bar + 0.5, float(end_bar))

    mastered, meta = _render_core(
        slug=resolved_slug,
        arrangement=arrangement,
        sr=sr,
        auto_bass_hpf=auto_bass_hpf,
        window_start_bar=s_bar,
        window_end_bar=e_bar,
    )

    target_dir = Path(out_dir) if out_dir is not None else (dirs["renders"] / "auditions")
    target_dir.mkdir(parents=True, exist_ok=True)

    def _fmt_bar(b: float) -> str:
        return str(int(b)) if float(b).is_integer() else str(b).replace(".", "p")

    base_name = f"preview_bars_{_fmt_bar(s_bar)}_{_fmt_bar(e_bar)}"
    wav_path = target_dir / f"{base_name}.wav"
    sf.write(str(wav_path), mastered, sr, subtype="PCM_16")

    mp3_path = _export_mp3(wav_path, target_dir / f"{base_name}.mp3") if export_mp3 else None
    png_path = _generate_waveform_spectrogram_png(wav_path, target_dir / f"{base_name}.png")

    return {
        **meta,
        "arrangement_path": str(arr_path),
        "wav_path": str(wav_path),
        "mp3_path": str(mp3_path) if mp3_path else None,
        "png_path": str(png_path) if png_path else None,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon deterministic audio renderer & audition slicer")
    parser.add_argument("slug", help="Project slug inside projects/")
    parser.add_argument("arrangement", help="Path to arrangement JSON file")
    parser.add_argument("--out-name", help="Output filename stem (default: arrangement filename stem)")
    parser.add_argument("--no-mp3", action="store_true", help="Skip MP3 export")
    parser.add_argument("--no-auto-hpf", action="store_true", help="Disable 140 Hz bass-clash auto-HPF")
    parser.add_argument("--no-validate", action="store_true", help="Skip JSON schema validation")
    parser.add_argument("--audition-start", type=float, help="Render an audition slice starting at this bar")
    parser.add_argument("--audition-end", type=float, help="Render an audition slice ending at this bar")
    parser.add_argument("--out-dir", help="Optional output directory for audition slices")
    args = parser.parse_args(argv)

    if args.audition_start is not None and args.audition_end is not None:
        res = render_audition_slice(
            arrangement_path=args.arrangement,
            start_bar=args.audition_start,
            end_bar=args.audition_end,
            out_dir=args.out_dir,
            slug=args.slug,
            auto_bass_hpf=not args.no_auto_hpf,
            export_mp3=not args.no_mp3,
        )
        print(
            f"Audition slice bars {res['start_bar']}-{res['end_bar']} ({res['duration_sec']}s, "
            f"peak {res['peak_dbfs']} dBFS, backends={res['stretch_backends']}):\n"
            f"  WAV: {res['wav_path']}\n  MP3: {res['mp3_path']}\n  PNG: {res['png_path']}"
        )
        return 0

    res = render_arrangement(
        slug=args.slug,
        arrangement_path=args.arrangement,
        out_name=args.out_name,
        export_mp3=not args.no_mp3,
        auto_bass_hpf=not args.no_auto_hpf,
        validate=not args.no_validate,
    )
    cont = res.get("continuity") or {}
    print(
        f"Rendered '{res['wav_path']}' ({res['duration_sec']}s, peak={res['peak_dbfs']} dBFS, "
        f"rms={res['rms_dbfs']} dBFS, clips={res['clips_rendered']}, "
        f"auto_hpf={len(res['auto_hpf_events'])}, backends={res['stretch_backends']}, "
        f"continuity=(dropouts={cont.get('dropout_windows', 0)}, overlap={cont.get('overlap_bars_pct', 0)}%, hard_seams={cont.get('hard_seams', 0)}))"
    )
    if res["mp3_path"]:
        print(f"MP3: {res['mp3_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
