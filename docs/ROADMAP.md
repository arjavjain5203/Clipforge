# Development roadmap

## v0.1 — Included in this deliverable

- Local video / authorized online download
- Offline speech-to-text (faster-whisper)
- Simple highlight heuristics, 3 clips by default
- Burned-in captions, FFmpeg 9:16 blur/crop
- Manifest JSON, folder watch automation, duplicate source tracking
- Manual-reviewed YouTube and Instagram publishing code
- Unit and FFmpeg smoke tests

## v0.2 — Better clips

- LLM-based coherent hook-to-payoff selection; semantic and visual scoring
- PySceneDetect scene cuts, Silero audio engagement cues, loudness normalization
- Adaptive clip-length targets, duplicate-speech suppression
- Face detection (OpenCV / MediaPipe), speaker-aware crop
- Word-by-word kinetic subtitles, brand templates, music licensed by user

## v0.3 — Web dashboard

- FastAPI backend + React dashboard with preview, trim, captions and approval controls
- SQLite/Postgres jobs and scheduling; Redis/Celery or RQ workers
- Social account connection management (OAuth), rate limiting, retry and audit logs
- Schedule public posts in each account's preferred timezone after approval
- Usage/analytics, title A/B variants and explainable scoring

## v1.0 — Hosted scalable pipeline

- Cloud storage and worker system with GPU support
- Shared workspaces, quotas, monetization analytics and security review
- Multi-platform distribution; platform-specific constraints and proper rights management
