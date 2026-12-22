"""Persistent, human-managed YouTube source priority list.

Only metadata is accepted here; permissions for acquiring/republishing each
source are still checked independently by the existing rights index.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlparse

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                  "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"}


def parse_youtube_url(raw: str) -> tuple[str, str]:
    """Accept a single public YouTube video URL, not a channel/playlist/search page."""
    if not isinstance(raw, str) or len(raw) > 2048 or not raw.strip():
        raise ValueError("Provide one YouTube video URL")
    parsed = urlparse(raw.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in _ALLOWED_HOSTS or parsed.username or parsed.password or parsed.port:
        raise ValueError("Use an HTTPS youtube.com/watch, /shorts/, /live/, /embed/, or youtu.be video URL")
    segments = [s for s in parsed.path.split("/") if s]
    if host in {"youtu.be", "www.youtu.be"}:
        video_id = segments[0] if len(segments) == 1 else ""
    elif segments == ["watch"]:
        values = parse_qs(parsed.query).get("v", [])
        video_id = values[0] if len(values) == 1 else ""
    elif len(segments) == 2 and segments[0] in {"shorts", "live", "embed"}:
        video_id = segments[1]
    else:
        video_id = ""
    if not _VIDEO_ID.fullmatch(video_id):
        raise ValueError("Unsupported YouTube link or invalid video ID (11 characters expected)")
    return video_id, f"https://www.youtube.com/watch?v={video_id}"


def load_links(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("urls"), list):
        raise ValueError(f"{path} must contain a JSON object with a 'urls' array")
    entries, seen = [], set()
    for item in data["urls"]:
        url = item if isinstance(item, str) else item.get("url") if isinstance(item, dict) else None
        video_id, canonical = parse_youtube_url(url)
        if video_id in seen:
            continue
        seen.add(video_id)
        entries.append({"video_id": video_id, "url": canonical,
                        "added_at": item.get("added_at") if isinstance(item, dict) else None})
    if len(entries) > 500:
        raise ValueError("Custom link queue is limited to 500 videos")
    return entries


def _write_links(path: Path, entries: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps({"urls": entries}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def add_links(path: Path, urls: list[str]) -> tuple[list[dict], int]:
    """Validate the whole batch before committing an atomic queue update."""
    parsed = [parse_youtube_url(url) for url in urls]
    entries = load_links(path)
    seen = {x["video_id"] for x in entries}
    count = 0
    for vid, url in parsed:
        if vid not in seen:
            if len(entries) >= 500:
                raise ValueError("Custom link queue is limited to 500 videos")
            entries.append({"video_id": vid, "url": url,
                            "added_at": datetime.now(timezone.utc).isoformat()})
            seen.add(vid)
            count += 1
    _write_links(path, entries)
    return entries, count


def remove_link(path: Path, url_or_id: str) -> bool:
    if _VIDEO_ID.fullmatch(url_or_id):
        video_id = url_or_id
    else:
        video_id, _ = parse_youtube_url(url_or_id)
    entries = load_links(path)
    kept = [entry for entry in entries if entry["video_id"] != video_id]
    if len(kept) == len(entries):
        return False
    _write_links(path, kept)
    return True


def custom_queue_path(config: dict) -> Path:
    from clipforge.autopilot import workspace_path
    root = Path(config["_root"])
    return workspace_path(root, config.get("custom_links", {}).get("file", "custom_video_links.json"))
