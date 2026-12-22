from __future__ import annotations
import subprocess
import sys
from pathlib import Path


def download_authorized_url(url: str, output_dir: Path) -> list[Path]:
    """Download content only when the user has rights and the platform permits."""
    if not (url.startswith("https://") or url.startswith("http://")):
        raise ValueError("Expected an HTTP(S) URL")
    output_dir.mkdir(parents=True, exist_ok=True)
    before = set(output_dir.glob("*"))
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "-f", "bv*+ba/b",
           "--merge-output-format", "mp4", "-o", str(output_dir / "%(title).120B [%(id)s].%(ext)s"), url]
    result = subprocess.run(cmd, text=True)
    if result.returncode:
        raise RuntimeError("yt-dlp failed. Check URL access, cookies (if lawful), and installed version.")
    return [x for x in output_dir.glob("*") if x not in before and x.suffix.lower() in (".mp4", ".mkv", ".webm")]
