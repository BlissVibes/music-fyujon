"""Music Fyujon — Clean-Room Frame-Locked FFmpeg Music Video Compiler.

Reads `arrangement.json` + `analysis.json` (and `project.json`), quantizes every
cut boundary to exact integer frame numbers at `fps` (default 30 fps) to prevent
drift or flash frames, picks active video tracks by `visual_priority` (preferring
active vocals), supports side-by-side `split_screen` (`hstack`) when two vocal
clips overlap (or when explicitly requested), speed-ramps video footage (`setpts`)
to match BPM-stretched vocals, and encodes using `h264_nvenc` (auto-falling back
to `libx264`).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from src import (
    ci_equals,
    ensure_project_dirs,
    ffmpeg_has_encoder,
    find_ffmpeg,
    find_file_ci,
    load_json,
    probe_media_duration,
    resolve_project_slug,
    save_json,
    slugify,
)
from src.render import TimelineClock


def _resolve_track_video_paths(
    project_root: Path,
    arrangement: dict[str, Any],
    analysis: Optional[dict[str, Any]] = None,
) -> dict[str, dict[str, Any]]:
    """Map lowercase track_id -> `{video_path, source_bpm, stretch_mode, video_audio_offset_sec, video_duration}`."""
    analysis_tracks: dict[str, dict[str, Any]] = {}
    if analysis:
        for t in analysis.get("tracks", []):
            analysis_tracks[slugify(t["track_id"]).lower()] = t

    proj_manifest_path = project_root / "project.json"
    proj_tracks: dict[str, dict[str, Any]] = {}
    if proj_manifest_path.exists():
        pm = load_json(proj_manifest_path)
        for t in pm.get("tracks", []):
            proj_tracks[slugify(t["track_id"]).lower()] = t

    result: dict[str, dict[str, Any]] = {}
    for tr in arrangement.get("tracks", []):
        tid = slugify(tr["track_id"])
        key = tid.lower()
        a_tr = analysis_tracks.get(key, {})
        p_tr = proj_tracks.get(key, {})

        # Resolve video path from arrangement -> analysis -> project.json -> media/<tid>.mp4
        vid_path: Optional[Path] = None
        for rel in (tr.get("video_source"), a_tr.get("video_path"), p_tr.get("video_path")):
            if rel:
                cand = Path(rel)
                if not cand.is_absolute():
                    cand = project_root / rel
                if cand.exists():
                    vid_path = cand
                    break
        if vid_path is None:
            for ext in (".mp4", ".mkv", ".webm", ".mov"):
                cand = find_file_ci(project_root / "media", f"{tid}{ext}")
                if cand is not None:
                    vid_path = cand
                    break

        vid_dur = probe_media_duration(vid_path) if vid_path else None
        result[key] = {
            "track_id": tid,
            "video_path": vid_path,
            "video_duration": vid_dur,
            "source_bpm": float(tr.get("source_bpm", a_tr.get("bpm", arrangement["master"]["bpm"]))),
            "stretch_mode": str(tr.get("stretch_mode", "normal")).strip().lower(),
            "video_audio_offset_sec": float(
                tr.get("video_audio_offset_sec", p_tr.get("video_audio_offset_sec", 0.0))
            ),
        }
    return result


def _clip_speed_ratio(
    clock: TimelineClock,
    track_meta: dict[str, Any],
    at_bar: float,
) -> float:
    """Compute video playback speed multiplier (`target_bpm / effective_source_bpm`)."""
    src_bpm = float(track_meta.get("source_bpm", clock.base_bpm))
    mode = str(track_meta.get("stretch_mode", "normal")).lower()
    mult = 0.5 if mode == "half_time" else (2.0 if mode == "double_time" else 1.0)
    eff_src = max(20.0, src_bpm * mult)
    ratio = clock.bpm_at_bar(at_bar) / eff_src
    return max(0.35, min(3.0, float(ratio)))


def _clip_source_sec_at_timeline_sec(
    clip: dict[str, Any],
    clip_start_sec: float,
    timeline_sec: float,
    speed_ratio: float,
    track_meta: dict[str, Any],
) -> float:
    """Map a timeline timestamp back to exact synced source music video timestamp."""
    src_s = float(clip["source_start_sec"])
    src_e = max(src_s + 0.05, float(clip["source_end_sec"]))
    span = src_e - src_s
    elapsed_src = max(0.0, (timeline_sec - clip_start_sec) * speed_ratio)
    if bool(clip.get("loop", False)) and span > 0.05:
        elapsed_src = elapsed_src % span
    else:
        elapsed_src = min(elapsed_src, max(0.0, span - 0.02))

    raw_ts = src_s + elapsed_src + float(track_meta.get("video_audio_offset_sec", 0.0))
    vid_dur = track_meta.get("video_duration")
    if vid_dur and vid_dur > 0.5:
        raw_ts = raw_ts % max(0.25, vid_dur - 0.1)
    return max(0.0, raw_ts)


def build_frame_locked_edl(
    project_root: Path,
    arrangement: dict[str, Any],
    analysis: Optional[dict[str, Any]] = None,
    fps: int = 30,
    min_shot_frames: int = 6,
) -> list[dict[str, Any]]:
    """Build a frame-quantized Cut Decision List (EDL) spanning the entire arrangement."""
    clock = TimelineClock(arrangement["master"])
    track_videos = _resolve_track_video_paths(project_root, arrangement, analysis=analysis)
    clips = arrangement.get("clips", [])
    if not clips:
        return []

    max_end_bar = max(float(c["timeline_start_bar"]) + float(c["timeline_duration_bars"]) for c in clips)
    total_bars = max(float(arrangement["master"].get("total_bars") or 0.0), max_end_bar)
    total_frames = max(1, int(round(clock.bar_to_sec(total_bars) * fps)))

    # Collect frame-quantized cut boundaries from all clip starts/ends and section boundaries
    boundary_frames: set[int] = {0, total_frames}
    clip_records: list[dict[str, Any]] = []
    for idx, c in enumerate(clips):
        mode = str(c.get("visual_mode", "auto")).strip().lower()
        if mode == "none":
            continue
        sb = float(c["timeline_start_bar"])
        eb = sb + float(c["timeline_duration_bars"])
        s_sec = clock.bar_to_sec(sb)
        e_sec = clock.bar_to_sec(eb)
        sf = max(0, min(total_frames, int(round(s_sec * fps))))
        ef = max(sf, min(total_frames, int(round(e_sec * fps))))
        if ef <= sf:
            continue
        boundary_frames.add(sf)
        boundary_frames.add(ef)
        clip_records.append(
            {
                "idx": idx,
                "clip": c,
                "track_key": slugify(c["track_id"]).lower(),
                "stem": str(c.get("stem", "other")).strip().lower(),
                "visual_priority": int(c.get("visual_priority", 5)),
                "visual_mode": mode,
                "gain_db": float(c.get("gain_db", 0.0)),
                "start_bar": sb,
                "end_bar": eb,
                "start_sec": s_sec,
                "start_frame": sf,
                "end_frame": ef,
            }
        )

    for sec in arrangement.get("sections", []):
        for b_key in ("start_bar", "end_bar"):
            if b_key in sec:
                f = max(0, min(total_frames, int(round(clock.bar_to_sec(float(sec[b_key])) * fps))))
                boundary_frames.add(f)

    sorted_bounds = sorted(boundary_frames)

    # Decide visual layout on every atomic frame span [f0, f1)
    raw_shots: list[dict[str, Any]] = []
    for i in range(len(sorted_bounds) - 1):
        f0, f1 = sorted_bounds[i], sorted_bounds[i + 1]
        if f1 <= f0:
            continue
        t0 = f0 / float(fps)
        t1 = f1 / float(fps)
        mid_f = 0.5 * (f0 + f1)

        # Active clips with available video sources
        active = [
            cr
            for cr in clip_records
            if cr["start_frame"] <= mid_f < cr["end_frame"]
            and track_videos.get(cr["track_key"], {}).get("video_path") is not None
        ]

        if not active:
            raw_shots.append(
                {
                    "start_frame": f0,
                    "end_frame": f1,
                    "start_sec": round(t0, 6),
                    "end_sec": round(t1, 6),
                    "duration_frames": f1 - f0,
                    "layout": "black",
                    "layers": [],
                }
            )
            continue

        # Deduplicate per track_id keeping highest-priority clip for each track
        def _rank(cr: dict[str, Any]) -> tuple[int, int, float, int]:
            vocal_boost = 1 if cr["stem"] == "vocals" else 0
            return (cr["visual_priority"], vocal_boost, cr["gain_db"], -cr["idx"])

        best_per_track: dict[str, dict[str, Any]] = {}
        for cr in active:
            tk = cr["track_key"]
            if tk not in best_per_track or _rank(cr) > _rank(best_per_track[tk]):
                best_per_track[tk] = cr

        ranked = sorted(best_per_track.values(), key=_rank, reverse=True)
        top = ranked[0]

        # Decide layout: split_screen if requested or if 2 different tracks have active vocals
        split_on_dual = bool((arrangement.get("video_plan") or {}).get("split_screen_on_dual_vocals", True))
        layout = "fullscreen"
        chosen = [top]
        if len(ranked) >= 2:
            second = ranked[1]
            wants_split = (
                top["visual_mode"] == "split_screen"
                or second["visual_mode"] == "split_screen"
                or (split_on_dual and top["stem"] == "vocals" and second["stem"] == "vocals")
            )
            wants_pip = top["visual_mode"] == "pip" or second["visual_mode"] == "pip"
            if wants_split:
                layout = "split_screen"
                chosen = [top, second]
            elif wants_pip:
                layout = "pip"
                chosen = [top, second]

        layers: list[dict[str, Any]] = []
        for cr in chosen:
            tmeta = track_videos[cr["track_key"]]
            mid_bar = 0.5 * (cr["start_bar"] + cr["end_bar"])
            speed = _clip_speed_ratio(clock, tmeta, at_bar=mid_bar)
            src_start = _clip_source_sec_at_timeline_sec(
                clip=cr["clip"],
                clip_start_sec=cr["start_sec"],
                timeline_sec=t0,
                speed_ratio=speed,
                track_meta=tmeta,
            )
            layers.append(
                {
                    "track_id": tmeta["track_id"],
                    "clip_id": cr["clip"].get("clip_id"),
                    "stem": cr["stem"],
                    "video_path": str(tmeta["video_path"]),
                    "source_start_sec": round(src_start, 4),
                    "speed_ratio": round(speed, 4),
                    "visual_priority": cr["visual_priority"],
                }
            )

        raw_shots.append(
            {
                "start_frame": f0,
                "end_frame": f1,
                "start_sec": round(t0, 6),
                "end_sec": round(t1, 6),
                "duration_frames": f1 - f0,
                "layout": layout,
                "layers": layers,
            }
        )

    # Coalesce consecutive shots that have identical layout & continuous layer tracks/clips
    merged: list[dict[str, Any]] = []
    for shot in raw_shots:
        if merged:
            prev = merged[-1]
            same_layout = prev["layout"] == shot["layout"]
            same_clips = len(prev["layers"]) == len(shot["layers"]) and all(
                ci_equals(a["track_id"], b["track_id"])
                and ci_equals(a.get("clip_id"), b.get("clip_id"))
                and abs(a["speed_ratio"] - b["speed_ratio"]) < 1e-3
                for a, b in zip(prev["layers"], shot["layers"])
            )
            if same_layout and same_clips:
                prev["end_frame"] = shot["end_frame"]
                prev["end_sec"] = shot["end_sec"]
                prev["duration_frames"] = prev["end_frame"] - prev["start_frame"]
                continue
        merged.append(shot)

    # Absorb ultra-short accidental micro-slivers (< min_shot_frames) into neighbor
    if len(merged) > 1 and min_shot_frames > 1:
        cleaned: list[dict[str, Any]] = []
        for shot in merged:
            if cleaned and shot["duration_frames"] < min_shot_frames:
                cleaned[-1]["end_frame"] = shot["end_frame"]
                cleaned[-1]["end_sec"] = shot["end_sec"]
                cleaned[-1]["duration_frames"] = cleaned[-1]["end_frame"] - cleaned[-1]["start_frame"]
            else:
                cleaned.append(shot)
        merged = cleaned

    return merged


def _select_video_encoder(preference: str = "auto") -> str:
    pref = (preference or "auto").strip().lower()
    if pref in ("x264", "libx264"):
        return "libx264"
    if pref in ("nvenc", "h264_nvenc"):
        return "h264_nvenc" if ffmpeg_has_encoder("h264_nvenc") else "libx264"
    return "h264_nvenc" if ffmpeg_has_encoder("h264_nvenc") else "libx264"


def _encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p"]


def _render_shot_segment(
    ffmpeg: str,
    shot: dict[str, Any],
    out_seg: Path,
    fps: int,
    width: int,
    height: int,
    encoder: str,
) -> bool:
    """Render one frame-exact shot segment (`duration_frames` frames) via FFmpeg."""
    dur_frames = int(shot["duration_frames"])
    dur_sec = dur_frames / float(fps)
    layout = shot["layout"]
    layers = shot["layers"]

    if layout == "black" or not layers:
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x0b0f19:s={width}x{height}:r={fps}:d={dur_sec:.6f}",
            "-frames:v",
            str(dur_frames),
            "-an",
            *_encoder_args(encoder),
            str(out_seg),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return proc.returncode == 0 and out_seg.exists()

    if layout == "fullscreen" or len(layers) == 1:
        lay = layers[0]
        speed = float(lay["speed_ratio"])
        src_start = float(lay["source_start_sec"])
        src_read_dur = dur_sec * speed + 0.5
        vf = (
            f"setpts=(PTS-STARTPTS)/{speed:.6f},"
            f"fps={fps},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"setsar=1"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-ss",
            f"{src_start:.4f}",
            "-t",
            f"{src_read_dur:.4f}",
            "-i",
            lay["video_path"],
            "-vf",
            vf,
            "-frames:v",
            str(dur_frames),
            "-an",
            *_encoder_args(encoder),
            str(out_seg),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return proc.returncode == 0 and out_seg.exists()

    # 2-layer layouts: split_screen (hstack) or pip (overlay)
    l0, l1 = layers[0], layers[1]
    s0, s1 = float(l0["speed_ratio"]), float(l1["speed_ratio"])
    t0_read, t1_read = dur_sec * s0 + 0.5, dur_sec * s1 + 0.5

    if layout == "split_screen":
        half_w = width // 2
        fc = (
            f"[0:v]setpts=(PTS-STARTPTS)/{s0:.6f},fps={fps},"
            f"scale={half_w}:{height}:force_original_aspect_ratio=increase,crop={half_w}:{height},setsar=1[v0];"
            f"[1:v]setpts=(PTS-STARTPTS)/{s1:.6f},fps={fps},"
            f"scale={width - half_w}:{height}:force_original_aspect_ratio=increase,crop={width - half_w}:{height},setsar=1[v1];"
            f"[v0][v1]hstack=inputs=2[out]"
        )
    else:
        # Picture-in-picture: l0 fullscreen, l1 inset bottom-right (32% width)
        pip_w = (width // 3) // 2 * 2
        pip_h = (height // 3) // 2 * 2
        fc = (
            f"[0:v]setpts=(PTS-STARTPTS)/{s0:.6f},fps={fps},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1[v0];"
            f"[1:v]setpts=(PTS-STARTPTS)/{s1:.6f},fps={fps},"
            f"scale={pip_w}:{pip_h}:force_original_aspect_ratio=increase,crop={pip_w}:{pip_h},setsar=1[v1];"
            f"[v0][v1]overlay=W-w-36:H-h-36[out]"
        )

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stream_loop",
        "-1",
        "-ss",
        f"{float(l0['source_start_sec']):.4f}",
        "-t",
        f"{t0_read:.4f}",
        "-i",
        l0["video_path"],
        "-stream_loop",
        "-1",
        "-ss",
        f"{float(l1['source_start_sec']):.4f}",
        "-t",
        f"{t1_read:.4f}",
        "-i",
        l1["video_path"],
        "-filter_complex",
        fc,
        "-map",
        "[out]",
        "-frames:v",
        str(dur_frames),
        "-an",
        *_encoder_args(encoder),
        str(out_seg),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode == 0 and out_seg.exists()


def compile_music_video(
    slug: str,
    arrangement_path: Path | str,
    audio_path: Optional[Path | str] = None,
    out_name: Optional[str] = None,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
    encoder: str = "auto",
) -> dict[str, Any]:
    """Compile a frame-locked beat-synced music video MP4 from source music videos + rendered audio."""
    clean_slug = resolve_project_slug(slug)
    dirs = ensure_project_dirs(clean_slug)
    root = dirs["root"]

    arr_p = Path(arrangement_path)
    if not arr_p.exists():
        raise FileNotFoundError(f"Arrangement JSON not found: {arr_p}")
    arrangement = load_json(arr_p)

    analysis_p = root / "analysis.json"
    analysis = load_json(analysis_p) if analysis_p.exists() else None

    # Locate rendered master audio if not explicitly passed
    stem_name = slugify(out_name or arr_p.stem)
    if audio_path is not None:
        master_audio = Path(audio_path)
    else:
        master_audio = (
            find_file_ci(dirs["renders"], f"{stem_name}.wav")
            or find_file_ci(dirs["renders"], f"{stem_name}.mp3")
        )
    if master_audio is None or not master_audio.exists():
        raise FileNotFoundError(
            f"Rendered audio not found for '{stem_name}'. Run `python -m src.render {clean_slug} {arr_p}` first."
        )

    edl = build_frame_locked_edl(root, arrangement, analysis=analysis, fps=fps)
    if not edl:
        raise ValueError("Empty video EDL; arrangement has no playable timeline.")

    edl_path = dirs["renders"] / f"{stem_name}_edl.json"
    save_json(edl_path, {"fps": fps, "width": width, "height": height, "shots": edl})

    ffmpeg = find_ffmpeg()
    chosen_enc = _select_video_encoder(encoder)
    out_mp4 = dirs["renders"] / f"{stem_name}.mp4"

    with tempfile.TemporaryDirectory(prefix="fyujon_vid_") as tmp_str:
        tmp_dir = Path(tmp_str)
        seg_files: list[Path] = []
        active_enc = chosen_enc

        for idx, shot in enumerate(edl):
            seg_path = tmp_dir / f"seg_{idx:05d}.mp4"
            ok = _render_shot_segment(ffmpeg, shot, seg_path, fps, width, height, active_enc)
            if not ok and active_enc == "h264_nvenc":
                # Graceful automatic fallback from NVENC to libx264
                active_enc = "libx264"
                ok = _render_shot_segment(ffmpeg, shot, seg_path, fps, width, height, active_enc)
            if not ok:
                raise RuntimeError(f"FFmpeg failed rendering video shot {idx} ({shot['layout']}).")
            seg_files.append(seg_path)

        concat_list = tmp_dir / "concat.txt"
        lines = [f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in seg_files]
        concat_list.write_text("\n".join(lines), encoding="utf-8")

        # Concatenate frame-exact video segments and mux with mastered audio
        mux_cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-i",
            str(master_audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "320k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out_mp4),
        ]
        proc = subprocess.run(mux_cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            # Re-encode video stream cleanly if stream-copy concat hits param mismatch
            mux_cmd_re = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-i",
                str(master_audio),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                *_encoder_args(active_enc),
                "-c:a",
                "aac",
                "-b:a",
                "320k",
                "-movflags",
                "+faststart",
                "-shortest",
                str(out_mp4),
            ]
            proc2 = subprocess.run(mux_cmd_re, capture_output=True, text=True, check=False)
            if proc2.returncode != 0:
                raise RuntimeError(f"FFmpeg final video mux failed: {proc2.stderr.strip()}")

    return {
        "slug": clean_slug,
        "mp4_path": str(out_mp4),
        "edl_path": str(edl_path),
        "audio_path": str(master_audio),
        "fps": fps,
        "resolution": f"{width}x{height}",
        "encoder_used": active_enc,
        "shots_count": len(edl),
        "total_frames": sum(int(s["duration_frames"]) for s in edl),
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Music Fyujon frame-locked FFmpeg music video compiler")
    parser.add_argument("slug", help="Project slug inside projects/")
    parser.add_argument("arrangement", help="Path to arrangement JSON file")
    parser.add_argument("--audio", help="Optional path to rendered master WAV/MP3")
    parser.add_argument("--out-name", help="Output filename stem (default: arrangement filename stem)")
    parser.add_argument("--fps", type=int, default=30, help="Frame rate (default: 30)")
    parser.add_argument("--width", type=int, default=1920, help="Output width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Output height (default: 1080)")
    parser.add_argument(
        "--encoder",
        choices=["auto", "nvenc", "x264"],
        default="auto",
        help="H.264 encoder preference (default: auto -> h264_nvenc with libx264 fallback)",
    )
    args = parser.parse_args(argv)

    res = compile_music_video(
        slug=args.slug,
        arrangement_path=args.arrangement,
        audio_path=args.audio,
        out_name=args.out_name,
        fps=args.fps,
        width=args.width,
        height=args.height,
        encoder=args.encoder,
    )
    print(
        f"Compiled music video: {res['mp4_path']} ({res['resolution']} @ {res['fps']}fps, "
        f"{res['shots_count']} frame-locked shots, {res['total_frames']} frames, encoder={res['encoder_used']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
