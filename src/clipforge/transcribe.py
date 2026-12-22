from __future__ import annotations
from clipforge.models import Segment, Word


def transcribe_video(path: str, model_size: str = "small", language: str | None = None) -> tuple[list[Segment], list[Word]]:
    """Whisper word timestamps are estimates; alignments may need manual review."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Install dependencies with: pip install -e .") from exc
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    output, _ = model.transcribe(
        path, word_timestamps=True, vad_filter=True, beam_size=5,
        language=language, condition_on_previous_text=False,
    )
    segments: list[Segment] = []
    words: list[Word] = []
    for item in output:
        segments.append(Segment(float(item.start), float(item.end), item.text.strip()))
        if item.words:
            words.extend(
                Word(float(w.start), float(w.end), w.word.strip())
                for w in item.words if w.word.strip() and w.start is not None and w.end is not None
            )
    return segments, words
