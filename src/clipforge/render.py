from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess
from clipforge.models import Clip, Word
from clipforge.subtitles import ass_for_clip


def require_ffmpeg():
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise RuntimeError(f"{binary} not on PATH. Install ffmpeg first.")


def duration_seconds(input_file: Path) -> float:
    require_ffmpeg()
    proc = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(input_file),
    ], text=True, capture_output=True, check=True)
    return float(json.loads(proc.stdout)["format"]["duration"])


def render_clip(input_file: Path, output_file: Path, clip: Clip, words: list[Word],
                *, style: str = "blur", width: int = 720, height: int = 1280) -> None:
    require_ffmpeg()
    if style not in ("blur", "crop"):
        raise ValueError("style must be 'blur' or 'crop'")
    if width <= 0 or height <= 0 or width % 2 or height % 2:
        raise ValueError("width and height must be positive even numbers")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    ass = output_file.with_suffix(".ass")
    ass_for_clip(words, clip.start, clip.end, ass, width=width, height=height)
    # The filename is an argument inside an ffmpeg filtergraph, not a shell path.
    # Escape ffmpeg metacharacters; no shell=True.
    escaped = str(ass.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,").replace("[", "\\[").replace("]", "\\]")
    sub_filter = f"ass=filename='{escaped}':original_size={width}x{height}"
    if style == "blur":
        graph = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=20:2[back];"
            f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
            f"[back][front]overlay=(W-w)/2:(H-h)/2,{sub_filter}[v]"
        )
    else:
        graph = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},{sub_filter}[v]"
        )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{clip.start:.3f}", "-i", str(input_file),
        "-t", f"{clip.end-clip.start:.3f}",
        "-filter_complex", graph, "-map", "[v]", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(output_file),
    ]
    process = subprocess.run(command, text=True, capture_output=True)
    if process.returncode:
        raise RuntimeError(f"FFmpeg could not render {output_file}:\n{process.stderr[-3000:]}")
