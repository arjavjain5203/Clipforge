from __future__ import annotations
from pathlib import Path
from clipforge.models import Word


def ass_time(seconds: float) -> str:
    centiseconds = max(0, round(seconds * 100))
    h, r = divmod(centiseconds, 360000)
    m, r = divmod(r, 6000)
    s, cs = divmod(r, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def ass_for_clip(
    words: list[Word], clip_start: float, clip_end: float,
    path: Path, *, width: int = 720, height: int = 1280,
) -> None:
    """Generate per-phrase subtitle events. ASS uses clip-relative times."""
    usable = [
        Word(max(0, w.start - clip_start), min(clip_end - clip_start, w.end - clip_start), w.text)
        for w in words if w.start < clip_end and w.end > clip_start and w.text
    ]
    font_size = round(width * 0.066)
    margin_v = round(height * 0.28)  # keep captions clear of platform bottom UI
    header = f"""[Script Info]
Title: ClipForge captions
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H70000000,-1,0,0,0,100,100,0,0,1,3,1,2,55,55,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    group: list[Word] = []

    def flush():
        if not group:
            return
        text = " ".join(w.text for w in group)
        events.append(f"Dialogue: 0,{ass_time(group[0].start)},{ass_time(max(group[-1].end, group[0].start+0.08))},Main,,0,0,0,,{_escape(text)}")
        group.clear()

    for word in usable:
        if word.end <= word.start:
            continue
        if group and (len(group) >= 4 or word.start - group[0].start >= 1.6 or
                      word.start - group[-1].end > 0.45 or
                      len(" ".join(w.text for w in group)) + len(word.text) > 31):
            flush()
        group.append(word)
        if word.text.endswith((".", "!", "?")):
            flush()
    flush()
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
