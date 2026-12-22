from __future__ import annotations
import json
from pathlib import Path
from datetime import datetime, timezone
from clipforge.models import Clip
from clipforge.render import duration_seconds, render_clip
from clipforge.selection import select_clips
from clipforge.replay import select_most_replayed, normalize_heatmap
from clipforge.transcribe import transcribe_video


def make_caption(clip: Clip) -> str:
    text = clip.excerpt.strip().replace("\n", " ")
    if len(text) > 120:
        text = text[:117].rsplit(" ", 1)[0] + "..."
    return text or "A highlight from the original video."


def process_video(source: Path, destination: Path, *, count: int = 3,
                  min_seconds: float = 20, max_seconds: float = 45,
                  model: str = "small", language: str | None = None,
                  style: str = "blur", width: int = 720, height: int = 1280,
                  selection_mode: str = "transcript", heatmap: object = None,
                  missing_heatmap: str = "skip") -> Path:
    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    length = duration_seconds(source)
    if length < min_seconds:
        raise ValueError(f"Source video is only {length:.1f}s; minimum clip length is {min_seconds}s")
    out_dir = destination.resolve() / source.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Transcribing {source.name} (model={model}, language={language or 'auto'})...")
    segments, words = transcribe_video(str(source), model_size=model, language=language)
    replay_points = normalize_heatmap(heatmap, video_duration=length)
    if selection_mode == "most_replayed":
        if any(p.value > 0 for p in replay_points):
            selections = select_most_replayed(segments, heatmap, duration=length,
                                              count=count, min_seconds=min_seconds,
                                              max_seconds=max_seconds)
        elif missing_heatmap == "transcript":
            print("No replay heatmap found; falling back to transcript ranking (configured).")
            selections = select_clips(segments, count=count, min_seconds=min_seconds,
                                      max_seconds=max_seconds)
        else:
            raise RuntimeError("Most Replayed data unavailable; refusing to create arbitrary clips")
    elif selection_mode == "transcript":
        selections = select_clips(segments, count=count, min_seconds=min_seconds,
                                  max_seconds=max_seconds)
    else:
        raise ValueError(f"Unsupported clip selection_mode: {selection_mode}")
    if not selections:
        raise RuntimeError("No qualifying spoken segments found. Try a smaller --min-seconds or a more speech-heavy video.")
    manifest = {
        "source": str(source),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "review_required", "clip_selection": ("most_replayed_heatmap" if selection_mode == "most_replayed" and replay_points else "heuristic_transcript_scoring"),
        "replay_heatmap_available": bool(replay_points),
        "original_duration_seconds": round(length, 2),
        "render_style": style,
        "video_size": [width, height],
        "clips": [],
    }
    (out_dir / "transcript.json").write_text(json.dumps({
        "segments": [s.to_dict() for s in segments],
        "words": [w.to_dict() for w in words],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    for i, clip in enumerate(selections, 1):
        outfile = out_dir / f"clip_{i:02d}.mp4"
        print(f"Rendering clip {i}/{len(selections)}: {clip.start:.1f}s–{clip.end:.1f}s (score={clip.score})")
        render_clip(source, outfile, clip, words, style=style, width=width, height=height)
        peaks_in_clip = [p for p in replay_points if p.start < clip.end and p.end > clip.start]
        peak = max(peaks_in_clip, key=lambda p: p.value, default=None)
        item = {
            "replay_peak_time": round(peak.middle, 2) if peak else None,
            "replay_peak_intensity": round(peak.value, 4) if peak else None,
            **clip.to_dict(), "index": i, "file": str(outfile),
            "title": (make_caption(clip).split(".", 1)[0][:85] or f"Highlight {i}"),
            "youtube_description": make_caption(clip) + "\n\n#Shorts",
            "instagram_caption": make_caption(clip) + "\n\n#Reels",
            "approved": False, "published": {},
        }
        manifest["clips"].append(item)
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Created {len(selections)} clip(s). Review in {out_dir}")
    return path
