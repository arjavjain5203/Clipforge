"""Replay-first selection using yt-dlp's optional YouTube Most Replayed heatmap.

Heatmap values indicate *relative* replay intensity within a source video, not
an engagement probability. When missing, the caller must explicitly choose a
fallback; the unattended example skips the video by default.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from clipforge.models import Clip, Segment
from clipforge.selection import rank_window, select_clips


@dataclass(frozen=True)
class ReplayPoint:
    start: float
    end: float
    value: float

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2


def normalize_heatmap(raw: object, *, video_duration: float | None = None) -> list[ReplayPoint]:
    """Discard malformed bins; cap values to normalized [0, 1]."""
    if not isinstance(raw, (tuple, list)):
        return []
    items = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            start = float(entry['start_time'])
            end = float(entry['end_time'])
            value = float(entry['value'])
        except (KeyError, TypeError, ValueError):
            continue
        if not all(map(math.isfinite, (start, end, value))) or end <= start or end <= 0:
            continue
        start = max(0., start)
        if video_duration is not None:
            end = min(end, video_duration)
        if end <= start:
            continue
        items.append(ReplayPoint(start, end, max(0., min(1., value))))
    return sorted(items, key=lambda p: (p.start, p.end))


def fetch_youtube_heatmap(url: str) -> list[dict]:
    """Metadata only: no download, no login/DRM bypass.

    Raise when retrieval fails. The unattended worker catches failures and
    skips sources when its no-heatmap policy is 'skip'.
    """
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("Install yt-dlp: pip install -e '.[all]'") from exc
    options = {
        'skip_download': True, 'quiet': True, 'no_warnings': True,
        'ignoreerrors': False, 'noplaylist': True,
        'extract_flat': False, 'socket_timeout': 25,
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
    if not isinstance(info, dict):
        return []
    # yt-dlp's documented extractor-info field is `heatmap`.
    return [
        {'start_time': p.start, 'end_time': p.end, 'value': p.value}
        for p in normalize_heatmap(info.get('heatmap'), video_duration=info.get('duration'))
    ]


def _average_intensity(points: list[ReplayPoint], start: float, end: float) -> float:
    weighted = total = 0.
    for p in points:
        shared = max(0., min(end, p.end) - max(start, p.start))
        if shared:
            weighted += shared * p.value
            total += shared
    return weighted / total if total else 0.


def _candidate_windows(segments: list[Segment], center: float, duration: float,
                       min_seconds: float, max_seconds: float) -> list[tuple[float, float]]:
    """Prefer speech boundaries while always including the replay peak."""
    target = min(max_seconds, max(min_seconds, 35.))
    window_min = max(0., center - max_seconds)
    window_max = min(duration, center + max_seconds)
    starts = sorted({round(s.start, 3) for s in segments
                     if s.text.strip() and window_min <= s.start <= center},
                    key=lambda s: abs(s - max(0, center - target / 2)))[:20]
    ends = sorted({round(s.end, 3) for s in segments
                   if s.text.strip() and center <= s.end <= window_max},
                  key=lambda e: abs(e - min(duration, center + target / 2)))[:20]
    windows = [(s, e) for s in starts for e in ends
               if min_seconds - .2 <= e - s <= max_seconds + .2 and s <= center <= e]
    # Video may be music, gaming, or just silence. Keep a valid peak-centered cut.
    for length in (target, min_seconds, max_seconds):
        if duration < length:
            continue
        start = max(0., min(center - length / 2, duration - length))
        windows.append((round(start, 3), round(start + length, 3)))
    return list(dict.fromkeys(windows))


def select_most_replayed(
    segments: list[Segment], raw_heatmap: object, *,
    duration: float, count: int = 2, min_seconds: float = 20.,
    max_seconds: float = 45., max_overlap_fraction: float = .15,
) -> list[Clip]:
    """Anchor clips on hottest separate replay peaks; contextualize with speech.

    Peak order takes precedence over transcript heuristics. Within the same peak,
    prefer intense replay coverage and a coherent transcript window. No claims
    are made about the statistical reliability of replay intensities.
    """
    if count < 1 or min_seconds <= 0 or max_seconds < min_seconds:
        raise ValueError('Expected count >= 1 and 0 < min_seconds <= max_seconds')
    points = normalize_heatmap(raw_heatmap, video_duration=duration)
    if not points or duration < min_seconds:
        return []
    # Strongest bins first. Distant peaks yield different highlights; adjacent
    # high-value bins of the same popular scene do not create duplicates.
    peaks = sorted((p for p in points if p.value > 0), key=lambda p: (-p.value, p.middle))
    local_segments = sorted((s for s in segments if s.end > s.start), key=lambda s: s.start)
    selected: list[Clip] = []
    for peak in peaks:
        if len(selected) >= count:
            break
        center = peak.middle
        if any(abs(center - (c.start + c.end)/2) < min_seconds * .3 for c in selected):
            continue
        best: Clip | None = None
        best_score = -1.
        nearby = [s for s in local_segments if s.start <= center + max_seconds and s.end >= center - max_seconds]
        for start, end in _candidate_windows(nearby, center, duration, min_seconds, max_seconds):
            if any(max(0., min(end, c.end) - max(start, c.start)) /
                   min(end - start, c.end - c.start) > max_overlap_fraction for c in selected):
                continue
            transcript = rank_window(nearby, start, end)
            average = _average_intensity(points, start, end)
            # High replay values are the deciding factor. Transcript helps
            # locate natural boundaries but cannot override the strongest peak.
            score = 100 * (.75 * peak.value + .18 * average + .07 * transcript.score / 100)
            if score > best_score:
                best_score = score
                best = Clip(
                    round(start, 2), round(end, 2), round(score, 1),
                    (f'most replayed peak {center:.1f}s (intensity {peak.value:.3f})',
                     f'average replay intensity {average:.3f}', *transcript.reasons),
                    transcript.excerpt,
                )
        if best is not None:
            selected.append(best)
    return sorted(selected, key=lambda c: c.start)


def strongest_peak(raw_heatmap: object) -> ReplayPoint | None:
    points = normalize_heatmap(raw_heatmap)
    return max(points, key=lambda p: p.value, default=None)
