"""Acquire only source files for which explicit rights and an allowed acquisition route are configured.

A Creative Commons YouTube tag alone is NOT authorization to download using YouTube.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from clipforge.discovery import Candidate

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def load_rights_index(file_path: Path) -> dict:
    if not file_path.is_file():
        raise FileNotFoundError(f"Rights index not found: {file_path}")
    doc = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(doc.get("videos", {}), dict) or not isinstance(doc.get("channels", {}), dict):
        raise ValueError("Rights index must have objects called videos and channels")
    return doc


def permission_for(video: Candidate, rights_index: dict) -> dict | None:
    # A video override may permit or forbid reuse independently of its channel.
    videos = rights_index.get("videos", {})
    grant = videos[video.video_id] if video.video_id in videos else rights_index.get("channels", {}).get(video.channel_id)
    if not isinstance(grant, dict) or not grant.get("permission_confirmed") or not str(grant.get("rights_basis", "")).strip():
        return None
    if grant.get("disabled", False):
        return None
    return grant


def _download_https(url: str, output_file: Path, *, max_bytes: int = 2_000_000_000) -> Path:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Source download_url must be an HTTPS address without embedded credentials")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_file.with_name(output_file.name + ".part")
    tmp.unlink(missing_ok=True)
    try:
        with urlopen(Request(url, headers={"User-Agent": "ClipForge/0.2"}), timeout=60) as response:
            if urlparse(response.geturl()).scheme != "https":
                raise ValueError("Source URL redirected away from HTTPS")
            total = 0
            with tmp.open("wb") as dest:
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > max_bytes:
                        raise RuntimeError("Source exceeds maximum download size")
                    dest.write(chunk)
        if not total:
            raise RuntimeError("Source download returned an empty file")
        tmp.replace(output_file)
    finally:
        tmp.unlink(missing_ok=True)
    return output_file


def acquire_authorized(video: Candidate, grant: dict, workspace: Path, downloads: Path) -> Path:
    """Use local masters/creator-hosted source by default.

    A direct yt-dlp download is opt-in only with recorded YouTube authorization
    (in addition to permission from the rightsholder). No DRM/access bypass.
    """
    if not VIDEO_ID.fullmatch(video.video_id):
        raise ValueError("Invalid YouTube video ID")
    downloads.mkdir(parents=True, exist_ok=True)
    local = grant.get("local_file")
    if local:
        source = Path(local)
        if not source.is_absolute():
            source = workspace / source
        if not source.is_file():
            raise FileNotFoundError(f"Authorized source master not found: {source}")
        return source.resolve()
    url = grant.get("download_url") or grant.get("mirror_url_template")
    if url:
        url = url.replace("{video_id}", video.video_id)
        dest = downloads / f"{video.video_id}.mp4"
        if dest.is_file() and dest.stat().st_size:
            return dest
        return _download_https(url, dest)
    if grant.get("youtube_download_with_permission"):
        return download_youtube_with_permission(video, grant, downloads)
    raise PermissionError(
        f"No authorized downloadable master configured for {video.video_id}. "
        "Provide local_file or HTTPS download_url/mirror_url_template."
    )


def download_youtube_with_permission(video: Candidate, grant: dict, downloads: Path) -> Path:
    """Use yt-dlp's public Python API for an explicitly authorized video.

    This performs discovery->URL->download without copy/paste or manual steps.
    It does not bypass login, cookies, DRM, geography restrictions, or paywalls.
    """
    if not VIDEO_ID.fullmatch(video.video_id):
        raise ValueError("Invalid YouTube video ID")
    if not grant.get("permission_confirmed") or not str(grant.get("rights_basis", "")).strip():
        raise PermissionError("Rights-holder permission is required")
    if (os.getenv("CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED") != "yes" or
            not str(grant.get("youtube_permission_reference", "")).strip()):
        raise PermissionError(
            "For yt-dlp acquisition, document the YouTube Terms permission/exception "
            "reference under youtube_permission_reference and set "
            "CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED=yes."
        )
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("yt-dlp is missing. Install with pip install -e '.[all]' ") from exc
    downloads.mkdir(parents=True, exist_ok=True)
    # We download by the exact verified 11-character ID returned by YouTube's API.
    # Reusing the same output supports crash recovery without redownloading.
    existing = [p for p in downloads.glob(video.video_id + ".*")
                if p.suffix.lower() in (".mp4", ".mkv", ".webm") and p.stat().st_size > 0]
    if existing:
        return sorted(existing)[0].resolve()
    settings = {
        "noplaylist": True,
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": False,
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(downloads / f"{video.video_id}.%(ext)s"),
        "restrictfilenames": True,
        "retries": 3,
        "fragment_retries": 3,
        "nooverwrites": True,
    }
    try:
        with yt_dlp.YoutubeDL(settings) as downloader:
            downloader.download([video.url])
    except Exception as exc:
        raise RuntimeError(f"yt-dlp could not acquire authorized video {video.video_id}: {exc}") from exc
    result = [p for p in downloads.glob(video.video_id + ".*")
              if p.suffix.lower() in (".mp4", ".mkv", ".webm") and p.stat().st_size > 0]
    if not result:
        raise RuntimeError("yt-dlp reported success but no completed video file exists")
    return sorted(result)[0].resolve()
