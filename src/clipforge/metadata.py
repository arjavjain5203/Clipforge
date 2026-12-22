"""Gemini post-copy generation for ClipForge.

Only sends the *selected speech transcript* and video title/creator to Gemini.
It does not send MP4 files or credentials to the model. The caller always
appends factual source attribution from its rights/config metadata.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PostCopy:
    youtube_title: str
    youtube_description: str
    instagram_caption: str
    youtube_hashtags: tuple[str, ...]
    instagram_hashtags: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            'youtube_title': self.youtube_title,
            'youtube_description': self.youtube_description,
            'instagram_caption': self.instagram_caption,
            'youtube_hashtags': list(self.youtube_hashtags),
            'instagram_hashtags': list(self.instagram_hashtags),
        }


def _one_line(value: Any, limit: int) -> str:
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    return text[:limit].rstrip(' .,;:-')


def _body(value: Any, limit: int) -> str:
    text = str(value or '').replace('\r', '').strip()
    # Remove unexpected control characters without flattening useful newlines.
    text = ''.join(c for c in text if c in '\n\t' or ord(c) >= 32)
    return text[:limit].rstrip()


def _hashtags(values: Any) -> tuple[str, ...]:
    if not isinstance(values, list):
        raise ValueError('Gemini hashtags must be arrays')
    seen: set[str] = set()
    output = []
    for value in values:
        if not isinstance(value, str):
            continue
        tag = re.sub(r'[^\w]', '', value.lstrip('#'), flags=re.UNICODE)
        if len(tag) < 2 or len(tag) > 35:
            continue
        lowered = tag.casefold()
        if lowered not in seen:
            seen.add(lowered)
            output.append('#' + tag)
        if len(output) == 6:
            break
    return tuple(output)


def _parse_copy(payload: dict) -> PostCopy:
    if not isinstance(payload, dict):
        raise ValueError('Gemini returned invalid structured metadata')
    title = _one_line(payload.get('youtube_title'), 100)
    yt_desc = _body(payload.get('youtube_description'), 3500)
    ig_caption = _body(payload.get('instagram_caption'), 1300)
    if not title or not yt_desc or not ig_caption:
        raise ValueError('Gemini returned missing/empty title or caption fields')
    return PostCopy(
        youtube_title=title,
        youtube_description=yt_desc,
        instagram_caption=ig_caption,
        youtube_hashtags=_hashtags(payload.get('youtube_hashtags')),
        instagram_hashtags=_hashtags(payload.get('instagram_hashtags')),
    )


def _gemini_payload(prompt: str, *, api_key: str, model: str, temperature: float) -> dict:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("Gemini SDK not installed: pip install -e '.[gemini]'") from exc

    # The official google-genai SDK supports this JSON response configuration.
    # Keeping the raw schema small avoids SDK-specific Pydantic validation quirks.
    schema = {
        'type': 'object',
        'properties': {
            'youtube_title': {'type': 'string'},
            'youtube_description': {'type': 'string'},
            'instagram_caption': {'type': 'string'},
            'youtube_hashtags': {'type': 'array', 'items': {'type': 'string'}},
            'instagram_hashtags': {'type': 'array', 'items': {'type': 'string'}},
        },
        'required': ['youtube_title', 'youtube_description', 'instagram_caption',
                     'youtube_hashtags', 'instagram_hashtags'],
    }
    import json
    with genai.Client(api_key=api_key) as client:
        response = client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(
                temperature=temperature,
                response_mime_type='application/json',
                response_json_schema=schema,
            ),
        )
    if not getattr(response, 'text', None):
        raise RuntimeError('Gemini returned an empty response')
    return json.loads(response.text)


def generate_post_copy(*, excerpt: str, source_title: str, creator: str,
                       model: str | None = None, temperature: float = 0.7) -> PostCopy:
    """Create platform-specific stand-up/entertainment captions from selected words.

    Raises on missing key/API failure; the caller chooses fallback vs stop.
    """
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not key:
        raise RuntimeError('GEMINI_API_KEY is missing. Add it to .env (from Google AI Studio).')
    model = model or os.environ.get('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip()
    if not model:
        raise ValueError('Gemini model cannot be blank')
    excerpt = excerpt.strip()
    if not excerpt:
        raise ValueError('No selected clip transcript available for Gemini caption generation')
    if not 0 <= temperature <= 2:
        raise ValueError('Gemini temperature must be between 0 and 2')
    prompt = (
        'You are an accurate social-media editor for an entertainment and stand-up comedy clipper account.\n'
        'Write engaging, distinct YouTube Shorts and Instagram Reels copy based ONLY on the selected clip transcript.\n'
        'These are speech-to-text words, so small transcription errors may exist.\n'
        'Do not invent a joke, speaker, event, quote, allegation, identity, or fact not present in the transcript.\n'
        'Do not claim the speaker said an exact quote unless it appears verbatim in the excerpt.\n'
        'Keep the original speech language and code-switching (English, Hindi, Hinglish) natural.\n'
        'Do not include attribution, copyright claims, original-video URLs, or sponsorship claims; our software adds accurate attribution.\n'
        'Do not include hashtags inside the copy fields; return them in the hashtag arrays.\n'
        'YouTube title: clear hook, maximum 100 characters; YouTube description: 1-3 short lines.\n'
        'Instagram caption: engaging and natural, 1-3 short lines, no forced engagement bait.\n'
        'Return 3 to 6 relevant and specific hashtags for each platform, including #Shorts or #Reels respectively.\n'
        f'Source video title (context only): {source_title[:200]}\n'
        f'Source channel/creator (context only): {creator[:100]}\n'
        f'Selected clip transcript:\n{excerpt[:9000]}\n'
    )
    payload = _gemini_payload(prompt, api_key=key, model=model, temperature=temperature)
    return _parse_copy(payload)


def with_tags(copy: str, tags: tuple[str, ...]) -> str:
    return copy.strip() + ('\n\n' + ' '.join(tags) if tags else '')


def with_attribution(text: str, credit: str, *, max_chars: int) -> str:
    """Reserve caption space for creator + source link; never silently truncate it."""
    credit = credit.strip()
    if len(credit) + 2 > max_chars:
        raise ValueError('Source attribution longer than platform caption limit')
    body = text.strip()
    allowance = max_chars - len(credit) - 2
    if len(body) > allowance:
        # Prefer a tidy cutoff but preserve all factual source credit.
        body = body[:allowance].rsplit(' ', 1)[0].rstrip() or body[:allowance]
    return f'{body}\n\n{credit}' if body else credit
