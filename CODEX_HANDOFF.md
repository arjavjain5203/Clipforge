## v0.9.1 addendum — manual intervention email alerts

- `src/clipforge/email_alerts.py`: opt-in TLS-only SMTP (SSL 465 or STARTTLS 587), safe alert bodies, durable per-incident cooldowns, Gmail compatible.
- `clipforge email-test`: sends an explicit test message without calling publishing APIs.
- `src/clipforge/state.py`: new SQLite `alert_deliveries` table (non-destructive migration), detects `uncertain`, expired `inflight`, `retry_exhausted` posts and repeated source processing failures.
- `src/clipforge/autopilot.py`: calls manual alert dispatcher after each non-dry cycle and on blocking authentication/configuration errors.
- `.env.example`, `docs/EMAIL_ALERTS.md`, `tests/test_email_alerts.py`: configuration, instructions, and offline tests.
- Email is disabled until `CLIPFORGE_EMAIL_ALERTS_ENABLED=yes`. Never write secrets to logs, email bodies or git commits.
- Do not remove existing webhook support. Do not auto-retry ambiguous publishing outcomes.

# ClipForge v0.5 Codex handoff

Goal: run an unattended authorized YouTube → replay-peak highlight → 9:16 clips → YouTube Shorts + Instagram Reels pipeline.

New in v0.5:
- `src/clipforge/replay.py`: metadata-only yt-dlp heatmap extraction, normalization, replay-first selection, peak deduplication and optional transcript-boundary alignment.
- `src/clipforge/autopilot.py`: fetch before download, skip missing heatmaps, try next eligible video, persist skip for cooldown.
- `src/clipforge/core.py`: run replay selector and store peak timestamps/intensity in manifest.
- `src/clipforge/publishers.py`: check intended YouTube channel and Instagram Creator account before posting.
- `clipforge replay-peaks URL` and `clipforge youtube-check`.
- Offline tests `tests/test_replay.py`.

Never assume public video = permission to download/reupload. Respect authorized_sources.json and only approved acquisition routes. Do not disable the rights checks.

Don't enable automatic publishing until `.env` has valid YouTube/Instagram credentials and both target account IDs, plus a valid S3/R2 public HTTPS URL. Review with private/limited test posts first.

Possible follow-ups:
1. Live e2e authorized media test, including YouTube heatmap variability.
2. Sane per-account rate limits and queue metrics/alerts.
3. Persistent Instagram containers and recovery for ambiguous network outcomes.
4. Thumbnail/scene-based framing and audio highlight quality checks.

# Codex handoff — ClipForge

You are continuing the ClipForge short-form content clipping automation.

## Project goals

A local-first Python pipeline for turning owned/authorized long-form videos into platform-ready portrait videos with transcripts, captions, and review-before-publish. YouTube Shorts and Instagram Reels are the destinations. Prioritize correctness, security, debuggability, and preserving video context.

## What exists

- `src/clipforge/cli.py`: commands `process`, `download`, `watch`, `publish`
- `src/clipforge/core.py`: orchestration and manifest generation
- `src/clipforge/transcribe.py`: faster-whisper word timestamps
- `src/clipforge/selection.py`: deterministic heuristic highlight scoring, non-overlap selection
- `src/clipforge/subtitles.py`: ASS captions
- `src/clipforge/render.py`: ffmpeg 9:16 blur/crop with burned-in ASS captions
- `src/clipforge/publishers.py`: official YouTube OAuth upload, IG Instagram Login media container flow; optional public S3/R2 upload
- `tests/`: passing unit tests and FFmpeg smoke tests (6 tests)
- `docs/`: architecture, publishing setup, roadmap

## Local setup

```bash
sudo pacman -S --needed ffmpeg python
python -m venv .venv
source .venv/bin/activate
pip install -e '.[all]'
pytest -q
```

## Next implementation tasks (in priority order)

1. Add end-to-end test mocking Whisper and YouTube/IG endpoints; ensure idempotency across partial publication failure.
2. Add scene boundary detection + sentence-aware highlights; preserve complete spoken thoughts and pause-aware split points.
3. Add crop tracking with OpenCV/MediaPipe and manual user crop override.
4. Add preview-and-approve web UI (FastAPI + React/Vite), timeline trimming and subtitle corrections.
5. Add persistent job states (SQLite then Postgres), async workers and approval-based scheduled publishing.
6. Hardening: video size limits, audio normalization, upload retries/backoff, credentials management, quality/rights checks, account OAuth flow.

Do not auto-publish publicly or access third-party content without authorization. Keep secrets out of code and version control. The ranking score is not a viral-probability measure.

## v0.3 autonomous workflow (December 2026)

ClipForge now includes `discovery.py` (YouTube Data API metadata search),
`acquisition.py` (allowlisted videos, direct yt-dlp Python API acquisition),
`autopilot.py` (end-to-end unattended cycles and publishing), and `state.py`
(SQLite source/post idempotency). The project adds
`docs/AUTOPILOT.md`, `automation.example.json`, `authorized_sources.example.json`,
`deploy/systemd/clipforge.service`, and `clipforge.timer`.

The autonomous cycle must never download or republish an unapproved source.
Keep the YouTube Terms / rights checks and do not add credential or DRM bypass.
`clipforge auto --config automation.json --dry-run` should not mutate state.
`clipforge auto --config automation.json --once` performs a full run after
one-time platform setup. `clipforge status` inspects attempted uploads.

All offline tests can be run with `PYTHONPATH=src pytest -q` (12 passing).
Future engineering: fresh 2026 YouTube/API quota edge cases; safe retries
for `uncertain` platform posts, webhook/status reconciliation, encrypted token
storage, Reels/Shorts engagement feedback, creator-license metadata ingestion,
semantic scoring/scene detection/active speaker crop, cloud task runner and UI.


## v0.6: Autonomous source video ranking

See `docs/VIDEO_SELECTION.md`. `src/clipforge/video_selection.py` scores
Most Replayed peak prominence, nearby activity and estimated views/day BEFORE
media acquisition. The `clipforge select-videos` command is metadata-only.
`autopilot.run_cycle` uses the pre-fetched heatmaps and SQLite source status
to rank authorized videos, backfill a failed source, and persist selection
reasons in the rendered manifest. `video_selection` settings in
`automation.example.json` enable the new behavior. Publishing remains opt-in.
Test with `pytest -q` before changes.

## v0.6.1: Entertainment + stand-up niche setup

- Default `automation.example.json` now searches stand-up, crowd work,
  funny entertainment podcasts, improv, interviews, and Hindi/Hinglish comedy.
- Video search requests are interleaved across approved channel IDs, preventing
  the first channel from exhausting a modest API quota.
- `automation.language` defaults to null for Whisper language autodetection.
- Clip windows are configured for 25–60s to allow joke setup and payoff.
- No laughter detector or comedy-specific semantic understanding is implemented.
- Respect reuse rights and terms; never silently disable the allowed-source gate.
- Before public posts, connect the correct YouTube/Instagram clipper accounts
  and do an authorized private/test run.


## v0.7 Custom Video Links
A persistent priority queue lives in `custom_video_links.json`, managed by `clipforge links` commands or `clipforge links serve` local browser UI. The worker now checks user-submitted links before general YouTube discovery, uses YouTube videos.list metadata lookup, retains explicit source-permission requirements, and falls back to general discovery when no priority entries are eligible. Custom links can fall back from missing Most Replayed data to transcript scoring. See `docs/CUSTOM_VIDEO_LINKS.md`.


## v0.8: Gemini API post metadata

`src/clipforge/metadata.py` generates separate YouTube Shorts/Instagram Reels
copy from the selected clip transcript with the official google-genai SDK.
`autopilot.enrich_gemini_metadata` runs **after** `attach_credit` and **before**
`state.finish_source` / any publishing attempts. The AI never fabricates the
original URL or source credits; those are reconstructed from permitted source
metadata. Captions and status are recorded in the manifest.

The default example config has `metadata.enabled=true` and `metadata.on_error=fallback`.
AI outages retain the transcript-based template and record
`metadata_generation.status=fallback`; `stop` remains available to block posts. The key
is in `.env` as `GEMINI_API_KEY`; model override `GEMINI_MODEL`. The SDK is in
`.[gemini]` and `.[all]`; never store keys in Git. `clipforge gemini-test` makes
one standalone text-generation API call and does not publish. Read
`docs/GEMINI_CAPTIONS.md`. Unit and offline integration tests are in
`tests/test_metadata.py`.

## v0.9 — standalone operation audit and reliability changes

- See `docs/STANDALONE_AUDIT.md` for the remaining manual tasks and safety boundaries.
- `clipforge health --config automation.json [--json]` shows offline readiness, unresolved posts, and action items. This command cannot verify credentials remotely or grant source rights.
- `clipforge install-timer --config automation.json --every-hours 6 [--dry-run]` installs a user-level systemd timer into the actual project path on Linux.
- `State.posts.attempts` is automatically added to older SQLite databases. Only failures represented by `SafeBeforePublishError` are retryable with cooldown and a capped attempt count. Other remote upload errors remain uncertain and are not retried automatically.
- `autopilot.exclusive_worker` prevents overlapping worker cycles. Pending manifests are rechecked against the current source rights index before posting.
- Optional `CLIPFORGE_ALERT_WEBHOOK_URL` sends short error notifications without transcripts, videos or secrets.
- Mandatory manual steps: one-time source licensing, Google Cloud/Meta authorization, Instagram Creator/Business switch, R2 public media hosting, and deployment to an always-on machine. Revoked credentials and uncertain API outcomes require human verification.
- The Gemini fallback remains enabled and uses the existing non-LLM template if the API fails.
