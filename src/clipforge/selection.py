"""Transparent, lightweight highlight ranking (not a learned viral predictor)."""
from __future__ import annotations
import re
from clipforge.models import Clip, Segment

HOOK = re.compile(r"\b(why|how|secret|mistake|problem|never|best|actually|important|imagine|instead|don't|nobody|biggest|because|reason|truth|surprising|what if|here's|watch|avoid|learned|however)\b", re.I)
TOKEN = re.compile(r"[A-Za-z0-9']+")


def rank_window(segments: list[Segment], start: float, end: float) -> Clip:
    text = " ".join(s.text.strip() for s in segments if s.start < end and s.end > start)
    tokens = TOKEN.findall(text.lower())
    if not tokens:
        return Clip(start, end, 0.0, ("no speech",), "")
    duration = end - start
    hooks = HOOK.findall(text)
    density = min(1, len(tokens) / max(1, duration * 2.25))
    novelty = min(1, len(set(tokens)) / len(tokens) / 0.80)
    hook_score = min(1, len(hooks) / 3)
    question = 1.0 if ("?" in text or "!" in text) else 0.0
    opening = 1.0 if HOOK.search(" ".join(tokens[:15])) else 0.0
    duration_score = max(0.0, 1 - abs(duration - 35) / 35)
    score = round(100 * (
        0.30 * density + 0.25 * hook_score + 0.14 * novelty +
        0.10 * question + 0.11 * opening + 0.10 * duration_score
    ), 1)
    reasons = ["speech-dense" if density > 0.7 else "conversation segment"]
    if hooks:
        reasons.append("interesting phrasing")
    if question:
        reasons.append("question / emphasis")
    if opening:
        reasons.append("strong opening")
    return Clip(round(start, 2), round(end, 2), score, tuple(reasons), text[:240])


def select_clips(
    segments: list[Segment], count: int = 3, min_seconds: float = 20,
    max_seconds: float = 45, *, max_overlap_fraction: float = 0.15,
) -> list[Clip]:
    if count < 1 or min_seconds <= 0 or max_seconds < min_seconds:
        raise ValueError("Expected count >= 1 and 0 < min_seconds <= max_seconds")
    valid = sorted((s for s in segments if s.text.strip() and s.end > s.start), key=lambda x: x.start)
    if not valid:
        return []
    starts = sorted(set(round(s.start, 2) for s in valid))
    ends = sorted(set(round(s.end, 2) for s in valid))
    candidates: list[Clip] = []
    targets = (min_seconds, (min_seconds + max_seconds) / 2, max_seconds)
    for start in starts:
        feasible = [e for e in ends if min_seconds - 0.2 <= e - start <= max_seconds + 0.2]
        if not feasible:
            continue
        for target in targets:
            end = min(feasible, key=lambda e: abs((e - start) - target))
            candidate = rank_window(valid, start, end)
            if candidate.score > 0:
                candidates.append(candidate)
    candidates.sort(key=lambda c: (-c.score, c.start))
    picked: list[Clip] = []
    for candidate in candidates:
        if all(
            max(0, min(candidate.end, prev.end) - max(candidate.start, prev.start)) /
            min(candidate.end - candidate.start, prev.end - prev.start) <= max_overlap_fraction
            for prev in picked
        ):
            picked.append(candidate)
            if len(picked) >= count:
                break
    return sorted(picked, key=lambda c: c.start)
