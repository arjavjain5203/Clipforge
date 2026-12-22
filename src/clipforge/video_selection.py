"""Rank authorized YouTube source videos *before* downloading the media.

Replay values are relative within each video. A per-video maximum of 1.0 is
therefore insufficient evidence that one video is more clip-worthy than another.
We compare peak prominence, nearby replay coverage, and simple freshness signals.
These are heuristics, not predictions of virality or a guarantee of rights.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
from typing import Callable

from clipforge.discovery import Candidate
from clipforge.replay import ReplayPoint, normalize_heatmap


@dataclass(frozen=True)
class RankedSource:
    video: Candidate
    grant: dict
    heatmap: list[dict]
    score: float
    peak_time: float
    peak_intensity: float
    peak_prominence: float
    replay_coverage: float
    views_per_day: float
    reason: str

    def report(self) -> dict:
        return {
            "video_id": self.video.video_id, "title": self.video.title,
            "channel": self.video.channel_title, "channel_id": self.video.channel_id,
            "url": self.video.url, "views": self.video.views,
            "score": self.score, "most_replayed_at_seconds": self.peak_time,
            "peak_intensity": self.peak_intensity, "peak_prominence": self.peak_prominence,
            "replay_coverage": self.replay_coverage,
            "views_per_day": round(self.views_per_day, 1), "reason": self.reason,
        }


def _freshness(video: Candidate, now: datetime) -> tuple[float, float]:
    """Return bounded velocity score [0,1] and observed views/day."""
    try:
        created = datetime.fromisoformat(video.published_at.replace('Z', '+00:00'))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        days = max(1., (now - created.astimezone(timezone.utc)).total_seconds() / 86400.)
    except (ValueError, AttributeError, TypeError):
        days = 365.
    views_per_day = max(0, video.views) / days
    velocity = min(1.0, math.log1p(views_per_day) / math.log1p(100000.))
    return velocity, views_per_day


def score_source(video: Candidate, grant: dict, heatmap: list[dict], *,
                 now: datetime | None = None) -> RankedSource | None:
    bins = normalize_heatmap(heatmap, video_duration=video.duration_seconds)
    if not bins or not any(p.value > 0 for p in bins):
        return None
    now = now or datetime.now(timezone.utc)
    peak = max(bins, key=lambda p: (p.value, -p.middle))
    # A tall spike against a mostly flat graph is more useful than a flat line.
    ordered_values = sorted(p.value for p in bins)
    baseline = ordered_values[len(ordered_values) // 2]
    prominence = max(0., peak.value - baseline)
    # Evaluate a plausible short-form window around the peak; reward sustained
    # interesting moments instead of only one anomalous five-second bin.
    start = max(0., peak.middle - 17.5)
    end = min(video.duration_seconds, peak.middle + 17.5)
    weight = coverage = 0.
    for p in bins:
        overlap = max(0., min(end, p.end) - max(start, p.start))
        weight += overlap * p.value
        coverage += overlap
    local_mean = weight / coverage if coverage else 0.
    # Coverage measures the number of observed heatmap seconds. Missing data
    # must not be scored as high-interest replay activity.
    span = max(1., end - start)
    coverage_ratio = min(1., coverage / span)
    replay_coverage = local_mean * coverage_ratio
    velocity, per_day = _freshness(video, now)
    score = 100 * (.45 * prominence + .35 * replay_coverage +
                   .15 * velocity + .05 * peak.value)
    reason = (f"Peak at {peak.middle:.0f}s; prominence {prominence:.2f}; "
              f"35s replay coverage {replay_coverage:.2f}; "
              f"~{per_day:,.0f} views/day")
    return RankedSource(video, grant, heatmap, round(score, 2),
                        round(peak.middle, 2), round(peak.value, 3),
                        round(prominence, 3), round(replay_coverage, 3), per_day, reason)


def passes_metadata(video: Candidate, settings: dict) -> bool:
    patterns = settings.get('exclude_title_patterns', [])
    if not isinstance(patterns, list):
        raise ValueError('exclude_title_patterns must be a list of regex strings')
    if any(re.search(pattern, video.title, flags=re.IGNORECASE) for pattern in patterns):
        return False
    excluded = set(settings.get('exclude_channel_ids', []))
    if video.channel_id in excluded:
        return False
    return True


def rank_sources(candidates: list[tuple[Candidate, dict]], *,
                 settings: dict, fetcher: Callable[[str], list[dict]],
                 now: datetime | None = None,
                 on_reject: Callable[[Candidate, str], None] | None = None,
                 max_checks: int = 8) -> tuple[list[RankedSource], dict]:
    """Inspect metadata-only heatmaps, rank source candidates and report skips."""
    now = now or datetime.now(timezone.utc)
    min_peak = float(settings.get('min_peak_intensity', .5))
    min_prominence = float(settings.get('min_peak_prominence', .12))
    min_score = float(settings.get('minimum_source_score', 0))
    if not all(0 <= n <= 1 for n in (min_peak, min_prominence)):
        raise ValueError('min_peak_intensity/prominence must be in [0,1]')
    stats = {"heatmaps_checked": 0, "rejected_metadata": 0,
             "rejected_no_heatmap": 0, "rejected_low_replay": 0,
             "heatmap_errors": 0}
    ranked: list[RankedSource] = []
    for video, grant in candidates:
        if not passes_metadata(video, settings):
            stats['rejected_metadata'] += 1
            continue
        if stats['heatmaps_checked'] >= max_checks:
            break
        stats['heatmaps_checked'] += 1
        try:
            raw = fetcher(video.url)
        except Exception as exc:
            stats['heatmap_errors'] += 1
            if on_reject:
                on_reject(video, f'Heatmap error: {type(exc).__name__}: {exc}')
            continue
        candidate = score_source(video, grant, raw, now=now)
        if candidate is None:
            stats['rejected_no_heatmap'] += 1
            if on_reject:
                on_reject(video, 'No YouTube Most Replayed heatmap')
            continue
        if candidate.peak_intensity < min_peak or candidate.peak_prominence < min_prominence or candidate.score < min_score:
            stats['rejected_low_replay'] += 1
            if on_reject:
                on_reject(video, f'Replay quality below threshold: {candidate.reason}')
            continue
        ranked.append(candidate)
    ranked.sort(key=lambda candidate: (-candidate.score, -candidate.views_per_day, candidate.video.video_id))
    return ranked, stats


def diversify(ranked: list[RankedSource], *,
              channel_penalty: float = 12.) -> list[RankedSource]:
    """A greedy ordering discourages consecutively choosing the same creator."""
    pool = ranked.copy()
    result: list[RankedSource] = []
    used: dict[str, int] = {}
    while pool:
        chosen = max(pool, key=lambda x: (x.score - channel_penalty * used.get(x.video.channel_id, 0),
                                          x.views_per_day, x.video.video_id))
        pool.remove(chosen)
        result.append(chosen)
        used[chosen.video.channel_id] = used.get(chosen.video.channel_id, 0) + 1
    return result
