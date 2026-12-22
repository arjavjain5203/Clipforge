# Architecture

## Pipeline

```
Authorized MP4/video URL
    | (yt-dlp optional; no credential bypass)
    v
Local input/ folder (manual process or watch loop)
    |
    v
FFprobe validation --> faster-whisper CPU/int8 transcription + word times
    |                                     |
    |                                     v
    |                            Transcript-driven highlight ranking
    |                            (hooks, density, opening, novelty, emphasis)
    |                                     |
    |                                     v
    +---------------------------> Rank + non-overlap selection
                                          |
                                          v
                                  FFmpeg 9:16 render + ASS captions
                                          |
                                          v
                          MP4 + manifest.json + transcript.json
                                          |
                                          v
                      Gemini API -> Shorts title + descriptions
                         (selected clip transcript only)
                                          |
                                          v
                   Add original source / creator attribution
                                          |
                                          v
                           Auto-publish (when enabled)
                                      /          \
                                     v            v
                               YouTube OAuth   Instagram Login
                              upload API v3    Meta media container
                                               public S3/HTTPS URL
```

## Core modules

- `cli.py`: argparse commands for processing, folder watching, downloading and explicit publishing.
- `transcribe.py`: faster-whisper word timestamps and VAD.
- `selection.py`: heuristically rank candidate segment-aligned intervals and suppress overlaps.
- `subtitles.py`: render burned-in subtitle events via ASS text.
- `render.py`: FFmpeg vertical video, blurred background or central crop; avoids shell injection via argument arrays.
- `core.py`: pipeline orchestration and manifest.
- `watch.py`: source deduplication and repeated polling.
- `publishers.py`: YouTube OAuth resumable videos.insert and Instagram Graph container/publish, optional S3 hosting.
- `metadata.py`: Google GenAI caption generation from the selected clip transcript (not the raw video). Source attribution is always appended from trusted acquisition metadata.
- `autopilot.py`: authorized-source discovery, prioritized custom links, replay-based ranking, Gemini enrichment, opt-in upload orchestration.

## Design choices

- **Local-first processing:** raw source videos and rendering stay on your computer. When `metadata.enabled=true`, the selected clip transcript plus source title/creator are sent to Google's Gemini API for caption generation. The API key stays in the local `.env`. Internet access is also required to fetch Whisper weights initially, discover/download authorized sources, or publish.
- **Review gate:** `process`/`watch` never upload; manual `publish` requires `--confirm`. The `auto` worker only uploads when `publishing.auto_publish=true` and account/source checks pass. Gemini `on_error=fallback` (default) uses attributed transcript-based copy on AI errors; `stop` blocks auto-posting instead.
- **Transparent scoring:** no misleading claim of AI-predicted virality. Can replace scoring with a model-based semantic scorer in v2.
- **Platform-neutral encoding:** default 720x1280 H.264/AAC, with IG and YouTube captions separately in the manifest.

## Production changes needed

1. Move from flat JSON state to Postgres/SQLite with transactional upload state / durable queuing.
2. Make long transcriptions resumable; use job IDs and worker queue rather than a single watch process.
3. Add human approval UI and audit trail before public posting.
4. Add robust secret management, OAuth refresh, tenancy and Meta app-review setup.
5. Add retries with backoff, webhook callbacks, error classification, and duplicate prevention across crashes.
6. Add quality control: scene boundaries, active-speaker cropping, face detection, caption layout checking.
