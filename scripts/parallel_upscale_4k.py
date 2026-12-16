#!/usr/bin/env python3
"""Parallel transit V2V -> native Flow 4K/1080p upscaler for long MP4 videos.

Pipeline:
1. Inspect source video & audio streams separately via ffprobe (guards against truncated video tracks).
2. Split source into 3..10s chunks (CFR 24 fps, merging <3s tail into previous chunk).
3. Run Flow2API V2V ("keep unchanged") in parallel (--v2v-workers) to mint Flow media_ids,
   then stream finished chunks directly into Flow2API native 4K/1080p upscale (--upscale-workers).
4. Losslessly concat (-c:v copy) all upscaled video chunks and mux original audio from source.

Requires: ffmpeg/ffprobe in PATH, .env with FLOW2API_URL / FLOW2API_API_KEY, and Flow2API with V2V support.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import video_cli  # noqa: E402


DEFAULT_PRESERVE_PROMPT = (
    "Keep the source video completely unchanged: preserve the exact character, "
    "person, face, clothing, background, lighting, colors, camera motion, "
    "framing, and timing with no modifications, no added objects, and no style change."
)


def probe_streams(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration,size:stream=index,codec_type,codec_name,width,height,r_frame_rate,nb_frames,duration",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise RuntimeError(f"No video stream found in {path}")
    fmt_dur = float((data.get("format") or {}).get("duration") or 0.0)
    v_dur = float(v_stream.get("duration") or fmt_dur)
    return {
        "width": int(v_stream["width"]),
        "height": int(v_stream["height"]),
        "video_duration": v_dur,
        "format_duration": fmt_dur,
        "has_audio": a_stream is not None,
    }


def plan_chunks(duration_s: float, chunk_seconds: int = 10) -> list[tuple[float, float]]:
    if duration_s < 3.0:
        raise ValueError(f"Video duration {duration_s:.2f}s is shorter than Flow minimum (3s)")
    step = max(3, min(10, int(chunk_seconds)))
    chunks: list[tuple[float, float]] = []
    pos = 0.0
    while pos < duration_s - 1e-3:
        rem = duration_s - pos
        if rem <= step + 0.5:
            chunks.append((round(pos, 3), round(rem, 3)))
            break
        if rem <= step + 2.99 and rem > step:
            # Split tail evenly so every chunk stays within 3..10s if possible.
            half = round(rem / 2.0, 3)
            chunks.append((round(pos, 3), half))
            chunks.append((round(pos + half, 3), round(rem - half, 3)))
            break
        dur = min(float(step), round(rem, 3))
        if dur < 3.0 and chunks:
            prev_start, prev_dur = chunks.pop()
            total = round(prev_dur + dur, 3)
            if total <= 10.5:
                chunks.append((prev_start, total))
            else:
                half = round(total / 2.0, 3)
                chunks.append((prev_start, half))
                chunks.append((round(prev_start + half, 3), round(total - half, 3)))
            break
        chunks.append((round(pos, 3), dur))
        pos += dur
    return chunks


def split_chunks(
    src: Path,
    work_dir: Path,
    ranges: list[tuple[float, float]],
    target_w: int,
    target_h: int,
) -> list[Path]:
    chunks_dir = work_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for idx, (start, dur) in enumerate(ranges):
        out = chunks_dir / f"chunk_{idx:02d}.mp4"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-ss",
            str(start),
            "-t",
            str(dur),
            "-i",
            str(src),
            "-vf",
            f"fps=24,scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p",
            "-g",
            "24",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "128k",
            str(out),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        paths.append(out)
    return paths


def run_chunk(
    idx: int,
    chunk_path: Path,
    dur_s: float,
    orientation: str,
    resolution: str,
    prompt: str,
    out_dir: Path,
    upscale_sem: threading.Semaphore,
    stagger_s: float,
    timeout: int,
) -> Path:
    if idx > 0 and stagger_s > 0:
        time.sleep(idx * stagger_s)
    sec_int = max(3, min(15, int(round(dur_s))))
    v2v_model = f"omni-1.2-flash-{sec_int}s-{orientation}"
    upscale_model = f"omni-1.2-flash-upscale-{resolution}-{orientation}"

    t0 = time.monotonic()
    print(f"[chunk {idx}] V2V start ({v2v_model})", flush=True)
    v2v_url, media_id = video_cli._flow_call(
        v2v_model, prompt, [], "", timeout, video_path=str(chunk_path)
    )
    if not media_id:
        raise RuntimeError(f"chunk {idx}: Flow2API did not return MEDIA_ID for V2V")
    v2v_bytes = video_cli.download_bytes(v2v_url, timeout=timeout)
    (out_dir / f"v2v_{idx:02d}.mp4").write_bytes(v2v_bytes)
    print(f"[chunk {idx}] V2V done in {time.monotonic() - t0:.1f}s -> {media_id}", flush=True)

    with upscale_sem:
        t1 = time.monotonic()
        print(f"[chunk {idx}] {resolution.upper()} upscale start", flush=True)
        up_url, _ = video_cli._flow_call(
            upscale_model, "upscale", [], "", timeout, upsample_id=media_id
        )
        up_bytes = video_cli.download_bytes(up_url, timeout=timeout)
        up_path = out_dir / f"upscaled_{idx:02d}.mp4"
        up_path.write_bytes(up_bytes)
        print(f"[chunk {idx}] {resolution.upper()} done in {time.monotonic() - t1:.1f}s -> {up_path.name}", flush=True)
        return up_path


def concat_with_audio(upscaled: list[Path], source: Path, has_audio: bool, out_path: Path, work_dir: Path) -> None:
    concat_file = work_dir / "concat.txt"
    concat_file.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in upscaled) + "\n",
        encoding="utf-8",
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file)]
    if has_audio:
        cmd.extend(["-i", str(source), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "copy", "-shortest"])
    else:
        cmd.extend(["-map", "0:v:0", "-c:v", "copy"])
    cmd.extend(["-movflags", "+faststart", str(out_path)])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Parallel transit V2V -> native Flow 4K/1080p upscaler")
    parser.add_argument("--input", required=True, type=Path, help="Input MP4 path")
    parser.add_argument("--out", required=True, type=Path, help="Final output MP4 path")
    parser.add_argument("--env", type=Path, default=None, help="Path to .env file")
    parser.add_argument("--resolution", default="4k", choices=["1080p", "4k"])
    parser.add_argument("--chunk-seconds", type=int, default=10)
    parser.add_argument("--v2v-workers", type=int, default=6)
    parser.add_argument("--upscale-workers", type=int, default=3)
    parser.add_argument("--stagger", type=float, default=1.0, help="Seconds between initial V2V starts")
    parser.add_argument("--prompt", default=DEFAULT_PRESERVE_PROMPT)
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--dry-run", action="store_true", help="Inspect streams, plan chunks, and estimate credits without API calls")
    args = parser.parse_args()

    video_cli.load_env(args.env)
    src = args.input.expanduser().resolve()
    info = probe_streams(src)
    v_dur = info["video_duration"]
    fmt_dur = info["format_duration"]
    if fmt_dur - v_dur > 1.0:
        print(
            f"Warning: container duration is {fmt_dur:.2f}s, but video stream ends at {v_dur:.2f}s. Using video duration.",
            file=sys.stderr,
        )

    orientation = "portrait" if info["height"] > info["width"] else "landscape"
    norm_w, norm_h = (720, 1280) if orientation == "portrait" else (1280, 720)
    ranges = plan_chunks(v_dur, args.chunk_seconds)

    v2v_credits = sum(max(3, int(round(d))) * 3 for _, d in ranges)
    up_credits = sum((50 if args.resolution == "4k" else 0) for _ in ranges)
    print(
        f"Source: {info['width']}x{info['height']} ({orientation}), video={v_dur:.2f}s, audio={info['has_audio']}\n"
        f"Chunks ({len(ranges)}): {[d for _, d in ranges]}\n"
        f"Estimated Flow credits: ~{v2v_credits + up_credits} ({v2v_credits} V2V + {up_credits} {args.resolution})"
    )
    if args.dry_run:
        return 0

    work_dir = (args.work_dir or args.out.parent / f".work_{args.out.stem}").expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    chunk_paths = split_chunks(src, work_dir, ranges, norm_w, norm_h)

    upscale_sem = threading.Semaphore(max(1, args.upscale_workers))
    results: dict[int, Path] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.v2v_workers)) as pool:
        futs = {
            pool.submit(
                run_chunk,
                i,
                chunk_paths[i],
                ranges[i][1],
                orientation,
                args.resolution,
                args.prompt,
                work_dir,
                upscale_sem,
                args.stagger,
                args.timeout,
            ): i
            for i in range(len(chunk_paths))
        }
        for fut in concurrent.futures.as_completed(futs):
            idx = futs[fut]
            results[idx] = fut.result()

    ordered = [results[i] for i in range(len(chunk_paths))]
    out_path = args.out.expanduser().resolve()
    concat_with_audio(ordered, src, info["has_audio"], out_path, work_dir)
    final_info = probe_streams(out_path)
    print(f"DONE -> {out_path} ({final_info['width']}x{final_info['height']}, {final_info['video_duration']:.2f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
