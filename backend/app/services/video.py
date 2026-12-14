"""FFmpeg video production and ffprobe-based quality checks.

The still image is looped by FFmpeg itself (`-loop 1`), so no intermediate frames are
written to disk. With `-tune stillimage` the encoder emits tiny P-frames, keeping files small.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings

log = logging.getLogger(__name__)

# Facebook Reels accept 3-90 s vertical video; outside this we warn rather than fail.
REELS_MIN_SECONDS = 3
REELS_MAX_SECONDS = 90


class VideoError(RuntimeError):
    pass


@dataclass
class AudioSpec:
    path: Path
    volume: float = 0.8
    fade_in: float = 1.0
    fade_out: float = 1.5
    start_offset: float = 0.0
    source_duration: float | None = None


def tool_available(name: str) -> bool:
    return shutil.which(name) is not None


def build_ffmpeg_command(
    image: Path,
    output: Path,
    duration: float,
    audio: AudioSpec | None,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
) -> list[str]:
    s = get_settings()
    if duration <= 0:
        raise VideoError("Duration must be positive")
    cmd = [s.ffmpeg_path, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
           "-progress", "pipe:1", "-nostats",
           "-loop", "1", "-framerate", str(fps), "-i", str(image)]
    if audio:
        # Loop the track if it is shorter than the video.
        if audio.source_duration is None or audio.source_duration - audio.start_offset < duration:
            cmd += ["-stream_loop", "-1"]
        if audio.start_offset > 0:
            cmd += ["-ss", f"{audio.start_offset:.3f}"]
        cmd += ["-i", str(audio.path)]
        filters = [f"volume={max(0.0, audio.volume):.3f}"]
        fi = min(max(0.0, audio.fade_in), duration / 2)
        fo = min(max(0.0, audio.fade_out), duration / 2)
        if fi > 0:
            filters.append(f"afade=t=in:st=0:d={fi:.3f}")
        if fo > 0:
            filters.append(f"afade=t=out:st={duration - fo:.3f}:d={fo:.3f}")
        afilter = ",".join(filters)
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        afilter = "anull"
    cmd += [
        "-filter_complex",
        f"[0:v]scale={width}:{height}:flags=lanczos,format=yuv420p,setsar=1[v];[1:a]{afilter},"
        "aresample=44100,aformat=channel_layouts=stereo[a]",
        "-map", "[v]", "-map", "[a]",
        "-t", f"{duration:.3f}",
        "-r", str(fps),
        "-c:v", "libx264", "-preset", "medium", "-tune", "stillimage", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-g", str(fps * 2),
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(output),
    ]
    return cmd


def encode(
    cmd: list[str],
    duration: float,
    on_progress: Callable[[int], None] | None = None,
    timeout: int | None = None,
) -> None:
    timeout = timeout or get_settings().render_timeout_seconds
    log.debug("ffmpeg: %s", " ".join(cmd))
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError as exc:
        raise VideoError("FFmpeg not found. Install ffmpeg or set FFMPEG_PATH.") from exc
    assert proc.stdout is not None
    last = -1
    try:
        for line in proc.stdout:
            if line.startswith("out_time_us=") and on_progress:
                try:
                    pct = int(min(100, int(line.split("=", 1)[1]) / 1e6 / duration * 100))
                except ValueError:
                    continue
                if pct != last:
                    last = pct
                    on_progress(pct)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        raise VideoError("FFmpeg timed out") from exc
    stderr = proc.stderr.read() if proc.stderr else ""
    if proc.returncode != 0:
        raise VideoError(f"FFmpeg failed: {stderr.strip()[-800:]}")


def probe(path: Path) -> dict:
    s = get_settings()
    try:
        out = subprocess.run(
            [s.ffprobe_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60, check=True,
        )
    except FileNotFoundError as exc:
        raise VideoError("ffprobe not found. Install ffmpeg or set FFPROBE_PATH.") from exc
    except subprocess.CalledProcessError as exc:
        raise VideoError(f"ffprobe could not read file: {exc.stderr.strip()[-300:]}") from exc
    return json.loads(out.stdout)


def audio_duration(path: Path) -> float:
    info = probe(path)
    streams = [st for st in info.get("streams", []) if st.get("codec_type") == "audio"]
    if not streams:
        raise VideoError("File contains no audio stream")
    return float(info.get("format", {}).get("duration") or streams[0].get("duration") or 0)


def quality_check(path: Path, expected_duration: float, width: int, height: int, fps: int,
                  text_overflow: bool) -> dict:
    """Validate the rendered MP4. Returns a report with `passed`, `checks` and `warnings`."""
    checks: list[dict] = []
    warnings: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    check("file_exists", path.exists() and path.stat().st_size > 0,
          f"{path.stat().st_size if path.exists() else 0} bytes")
    if not path.exists():
        return {"passed": False, "checks": checks, "warnings": warnings}
    info = probe(path)
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
    check("video_stream_h264", bool(v) and v.get("codec_name") == "h264", v.get("codec_name", "none") if v else "missing")
    check("audio_stream_aac", bool(a) and a.get("codec_name") == "aac", a.get("codec_name", "none") if a else "missing")
    if v:
        check("resolution", v.get("width") == width and v.get("height") == height,
              f"{v.get('width')}x{v.get('height')}")
        check("pixel_format", v.get("pix_fmt") == "yuv420p", v.get("pix_fmt", ""))
        num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
        rate = float(num) / float(den or 1) if float(den or 1) else 0
        check("frame_rate", abs(rate - fps) < 0.5, f"{rate:.2f} fps")
    dur = float(info.get("format", {}).get("duration") or 0)
    check("duration", abs(dur - expected_duration) <= 0.25, f"{dur:.2f}s (expected {expected_duration:.2f}s)")
    check("container_mp4", "mp4" in info.get("format", {}).get("format_name", ""),
          info.get("format", {}).get("format_name", ""))
    check("text_fits", not text_overflow, "text overflowed at minimum font size" if text_overflow else "ok")
    if abs(width / height - 9 / 16) > 0.01:
        warnings.append("Aspect ratio is not 9:16; Facebook may not treat this as a Reel.")
    if not (REELS_MIN_SECONDS <= expected_duration <= REELS_MAX_SECONDS):
        warnings.append(f"Facebook Reels must be {REELS_MIN_SECONDS}-{REELS_MAX_SECONDS}s long.")
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "warnings": warnings,
            "duration": dur, "size_bytes": path.stat().st_size}
