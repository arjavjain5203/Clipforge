# ClipForge v0.9: autonomous operations, known limits and recovery

## Pipeline

1. Official YouTube Data API `search.list` finds relevant public videos by query and/or channel ID. `videos.list` fetches duration, views, channel and license metadata. Discovery **does not** download anything.
2. The **permission filter** checks `authorized_sources.json`: deny by default, allow only explicitly approved videos/channels and only for reuse routes for which you hold required rights. Reposting an unrelated creator's work without rights is not supported.
3. Before media acquisition, metadata-only `yt-dlp` extracts the optional YouTube Most Replayed heatmap. The default `selection_mode: "most_replayed"` skips sources lacking replay data and checks the next authorized candidate (bounded per cycle).
4. The **acquisition** step uses the same discovered URL with either a local master, public creator-hosted HTTPS file, or Python's free **`yt-dlp`** library (only when permissions are documented).
5. `faster-whisper` transcribes, and the strongest distinct heatmap peaks anchor clips; speech boundaries guide trims. FFmpeg renders 720×1280 9:16 H.264 + burned captions.
6. `publish_manifest` posts through official YouTube and Instagram APIs without per-post human approval when `publishing.auto_publish=true`. For Instagram, upload to a publicly fetchable HTTPS S3/R2 media bucket first.
7. SQLite remembers source processing and post attempts. Each source/clip/platform combination is claimed once, to avoid silent duplicate posts. Ambiguous network upload failures stay `uncertain` and must be reconciled manually.

## Install (Arch Linux)

```bash
sudo pacman -S --needed python ffmpeg
python -m venv .venv
source .venv/bin/activate
pip install -e '.[all]'
```

Create `automation.json`, `authorized_sources.json`, and `.env` from their `.example` versions. `YOUTUBE_API_KEY` in `.env` is the official discovery API key. Configure `YOUTUBE_CLIENT_SECRETS`, then run `clipforge youtube-auth` once on a computer with a browser for YouTube upload permission. Configure the Instagram Professional account/Meta API credentials and HTTPS public R2/S3 media endpoint separately. No username/password login bots are used.

### Enable authorized yt-dlp acquisition

In `authorized_sources.json`, add each video or approved channel with `permission_confirmed:true`, meaningful `rights_basis`, `youtube_download_with_permission:true`, and a nonempty `youtube_permission_reference` documenting the platform allowance. Set `CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED=yes` in `.env` only when justified. An empty/unapproved grant never downloads.

### Start/run

```bash
clipforge doctor --config automation.json
clipforge auto --config automation.json --dry-run
clipforge auto --config automation.json --once
clipforge status --config automation.json
```

To run continuously while your machine is on, use `clipforge auto --config automation.json --every 360`. For a more resilient scheduler on Arch Linux, use the v0.9 installer rather than copying the template units with hard-coded paths:

```bash
clipforge install-timer --config automation.json --every-hours 6 --dry-run
clipforge install-timer --config automation.json --every-hours 6
systemctl --user status clipforge.timer
systemctl --user list-timers
clipforge health --config automation.json
```

The user timer runs only while the host is running. A 24/7 VPS or always-on home system is needed when your laptop is off; login lingering may be needed when you log out. Optional HTTPS failure alerts are controlled by `CLIPFORGE_ALERT_WEBHOOK_URL` in `.env`.

**v0.9 retry semantics:** errors proven to happen before publication, such as media-host upload failure, are retried with backoff; errors after beginning a platform API operation are marked *uncertain* and require remote verification before any retry. Previously rendered, permitted clips are considered for posting in later cycles. Permission revocation prevents delayed uploads. Run `clipforge health` to inspect unresolved outcomes.

## Publishing reality check

- The bundled credentials are empty. Nothing was authenticated or uploaded during development.
- Verify your Meta app's current Graph API version and permissions. Instagram professional account and publicly accessible HTTPS MP4 are required.
- Current YouTube uploads need the user's OAuth consent (upload + readonly scopes for destination verification); use a dedicated project and quota.
- API uploads may fail or be subject to content/creator/account restrictions, even when code is correct.
- Source selection is based on metadata; highlight selection uses YouTube replay heatmap peaks and speech-bounded windows. Replay intensity does not guarantee engagement.
- For safe operation, keep quotas low, attribute source creators when required, and monitor your account for copyright and community-policy notices.
- Security: keep `.env`, token files, and customer videos private.

## v0.5 configuration (important)

- `automation.selection_mode: "most_replayed"` — prefer hottest audience replay peaks.
- `automation.missing_heatmap: "skip"` — skip unqualified videos and record a retryable skip.
- `automation.max_heatmap_checks_per_cycle: 8` — number of candidates to inspect per run.
- `automation.clips_per_video: 1` — one strongest replayed section per video by default.
- `publishing.auto_publish: false` — enable only after authentication and private test posts.
- `YOUTUBE_TARGET_CHANNEL_ID`, `INSTAGRAM_TARGET_USER_ID` — both required when posting
  automatically to prevent a personal-channel misconfiguration.
- `clipforge replay-peaks URL` — view strongest replay peaks without downloading.

The `yt-dlp` heatmap depends on YouTube's player metadata and may change or be
unavailable. It is not part of YouTube Data API v3. A missing heatmap is not a
software defect. Source/reposting rights and YouTube's download restrictions
remain in force, even for videos whose heatmap is visible.
