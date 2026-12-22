"""Search public YouTube metadata using the official YouTube Data API v3.

This module NEVER downloads YouTube audiovisual content.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

DURATION = re.compile(r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$")


@dataclass(frozen=True)
class Candidate:
    video_id: str
    title: str
    channel_id: str
    channel_title: str
    published_at: str
    duration_seconds: float
    views: int
    license: str

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


def duration_from_iso(value: str) -> float:
    match = DURATION.fullmatch(value)
    if not match:
        raise ValueError(f"Unrecognized ISO 8601 duration: {value}")
    groups = match.groupdict(default="0")
    return (86400 * int(groups["days"]) + 3600 * int(groups["hours"]) +
            60 * int(groups["minutes"]) + float(groups["seconds"]))


class YouTubeDiscovery:
    def __init__(self, api_key: str, *, timeout: int = 25):
        if not api_key:
            raise RuntimeError("YOUTUBE_API_KEY is required for discovery (not an OAuth token)")
        self.api_key = api_key
        self.timeout = timeout

    def _request(self, endpoint: str, **params) -> dict:
        query = urlencode({**params, "key": self.api_key}, doseq=True)
        url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{query}"
        try:
            with urlopen(url, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            raise RuntimeError(f"YouTube Data API {endpoint} returned {exc.code}: {detail}") from exc

    def lookup(self, video_ids: list[str]) -> list[Candidate]:
        """Look up explicitly requested videos without search ranking or search-age filters.

        Uses the cheaper YouTube videos.list metadata endpoint in batches of 50.
        Return results in the user's original URL order; missing/private videos
        are absent instead of being guessed from the URL.
        """
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in video_ids):
            raise ValueError("Invalid YouTube video ID")
        by_id = {}
        for offset in range(0, len(video_ids), 50):
            ids = video_ids[offset:offset + 50]
            if not ids:
                continue
            response = self._request("videos", part="snippet,contentDetails,statistics,status", id=",".join(ids))
            for item in response.get("items", []):
                snippet = item.get("snippet", {})
                try:
                    duration = duration_from_iso(item.get("contentDetails", {}).get("duration", ""))
                except ValueError:
                    continue
                by_id[item["id"]] = Candidate(
                    video_id=item["id"], title=snippet.get("title", "Untitled"),
                    channel_id=snippet.get("channelId", ""), channel_title=snippet.get("channelTitle", ""),
                    published_at=snippet.get("publishedAt", ""), duration_seconds=duration,
                    views=int(item.get("statistics", {}).get("viewCount", 0)),
                    license=item.get("status", {}).get("license") or "unknown",
                )
        return [by_id[video_id] for video_id in dict.fromkeys(video_ids) if video_id in by_id]

    def discover(self, settings: dict) -> list[Candidate]:
        queries = settings.get("queries") or [""]
        channel_ids = settings.get("channel_ids") or [""]
        max_per_query = max(1, min(50, int(settings.get("max_results_per_query", 15))))
        days = max(1, int(settings.get("published_within_days", 30)))
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")
        found: dict[str, None] = {}
        max_requests = max(1, min(100, int(settings.get('max_search_requests_per_cycle', 8))))
        requests_made = 0
        # Interleave channel queries: otherwise a modest API budget can be
        # exhausted on channel #1 before any other approved channel is checked.
        # When channel_ids is empty, the default is one unrestricted search per
        # query; authorized-source checks still happen downstream.
        for query in queries:
            if requests_made >= max_requests:
                break
            for channel in channel_ids:
                if requests_made >= max_requests:
                    break
                payload = {"part": "snippet", "type": "video", "maxResults": max_per_query,
                           "order": settings.get("order", "date"), "publishedAfter": since,
                           "safeSearch": "moderate"}
                if channel:
                    payload["channelId"] = channel
                if query:
                    payload["q"] = query
                if settings.get("license_filter") == "creativeCommon":
                    payload["videoLicense"] = "creativeCommon"
                requests_made += 1
                for item in self._request("search", **payload).get("items", []):
                    video_id = item.get("id", {}).get("videoId", "")
                    if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                        found[video_id] = None
        candidates = []
        ids = list(found)
        for offset in range(0, len(ids), 50):
            response = self._request("videos", part="snippet,contentDetails,statistics,status", id=",".join(ids[offset:offset+50]))
            for item in response.get("items", []):
                snippet = item.get("snippet", {})
                try:
                    duration = duration_from_iso(item.get("contentDetails", {}).get("duration", ""))
                except ValueError:
                    continue
                license_name = item.get("status", {}).get("license", "")
                if not license_name:
                    # video license comes from status; request it separately in videos.list
                    license_name = "unknown"
                candidate = Candidate(
                    video_id=item["id"], title=snippet.get("title", "Untitled"),
                    channel_id=snippet.get("channelId", ""), channel_title=snippet.get("channelTitle", ""),
                    published_at=snippet.get("publishedAt", ""), duration_seconds=duration,
                    views=int(item.get("statistics", {}).get("viewCount", 0)), license=license_name,
                )
                if (float(settings.get("min_duration_seconds", 180)) <= duration <=
                        float(settings.get("max_duration_seconds", 10800)) and
                        candidate.views >= int(settings.get("min_views", 0))):
                    candidates.append(candidate)
        # Slightly favor popular videos without always repeating the oldest viral ones.
        return sorted(candidates, key=lambda x: (x.views, x.published_at), reverse=True)
