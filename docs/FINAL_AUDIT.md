# ClipForge v0.9.2 — Final verification and production readiness

## Verification performed
- `PYTHONPATH=src pytest -q`: **87 local tests passed**, including a real FFmpeg vertical render test and simulation of automatic selection/publishing, SMTP alerts, retry behavior, metadata fallback and account-protection checks.
- `python -m compileall -q src tests`: Python source compiled.
- `python -m clipforge health --config automation.example.json --json`: reports setup required on a clean installation, rather than falsely showing READY.
- Package ZIP inspected: includes source, examples, CLI, documentation and tests, not `.env`, tokens, live SQLite state, cached files or renders.

## Known restrictions / manual onboarding
1. Convert the Instagram destination to **Creator or Business**; a Personal account cannot be published through the supported API.
2. Create Google Cloud and Meta developer applications and authorize the **correct destination** accounts. Confirm YouTube/Instagram account IDs locally.
3. Set up your public HTTPS media host for Instagram. Verify a test media URL can be fetched by Meta. Media files need retention until ingestion succeeds; cleanup is not implemented.
4. Configure source rights and acquisition routes. A YouTube URL alone does not grant permission to download or republish the video.
5. Configure the Gemini API key (or allow transcript-based fallback), optional alert SMTP credentials, and a systemd timer on a computer that stays on.
6. Perform one approved real-source processing cycle and private/test publishing before enabling public posting.

## Remaining operational limitations
- No live API request or upload was possible in this inspection: token scopes, actual provider permissions, cloud hosting and SMTP deliverability have not been verified.
- Most Replayed heatmap is not available for all videos; automatic discovery skips low-signal/no-heatmap sources.
- Unknown upload outcomes are deliberately not retried; manual reconciliation is required to prevent duplicate public posts.
- Automatic disk/cloud-object cleanup, remote upload-status reconciliation, provider quota budgeting, scheduled health-heartbeat mail and quality checking for sensitive/factually misleading clips remain future work.
- Mail notifications are best-effort only while the worker is running and SMTP credentials are valid; email-test must be executed locally.
- A local successful test suite is not a substitute for a live dry run with a licensed video and destination test accounts.

## Recommended checks after configuration
```bash
clipforge health --config automation.json --json
clipforge doctor --config automation.json
clipforge youtube-check
clipforge instagram-check
clipforge email-test
clipforge auto --config automation.json --dry-run
# First real run: keep YouTube private and avoid public Instagram until tested
clipforge auto --config automation.json --once
```

Set `publishing.auto_publish=true` only after the connection, rights, hosting and test-post checks pass. Activate `clipforge install-timer --config automation.json --every-hours 6` only on a persistent Linux worker.
