# ClipForge v0.9.2 — Final Local Audit

This is the cleaned and rechecked v0.9.1 release, **not a live-production verification**.

- Workspace-aware `.env` and credential paths for `--config /path/to/automation.json` even if launched from another directory.
- The distributable ZIP excludes generated `.sqlite3` state, `.pytest_cache`, and bytecode.
- 87 automated tests pass locally, including real FFmpeg rendering.
- Default auto-publishing is **off**; YouTube uploads default to **private**.
- This project needs platform OAuth, Instagram Creator/Business account, R2/S3 hosting, your Gemini key (or caption fallback), authorized sources, SMTP settings, and an always-on scheduler before public posting.
- `docs/FINAL_AUDIT.md` records the test results, capabilities, gaps and operator checklist.

# ClipForge v0.9.1 — Operator Email Alerts

**New:** Opt-in SMTP email notifications for failures that require manual action, including uncertain uploads, stale uploads after a crash, exhausted safe retries, repeated video processing failures, and blocked publishing authentication/configuration. Repeated alerts for the same incident are suppressed for 24 hours by default. Ordinary temporary failures and Gemini caption fallback do **not** send email.

Setup: see **[Email alert instructions](docs/EMAIL_ALERTS.md)**. Configure the `CLIPFORGE_EMAIL_*` and `CLIPFORGE_SMTP_*` variables in your **local `.env`** file, then run `clipforge email-test`. Your YouTube/Instagram authorization is separate; no live email or platform upload has been attempted by this release.

---

# ClipForge v0.9 — Operational Reliability Audit + Safer Unattended Worker

**Status: 73 local/offline tests passed. No live YouTube or Instagram posts have been made.**

This version focuses on what is *actually unattended* versus which steps still need an account owner.
See **[Standalone Automation Audit](docs/STANDALONE_AUDIT.md)** before activating automatic public posts.

### Changes in v0.9

- **Automatic safe retries** (default: 3 attempts, 60-minute backoff) **only** if the failure was demonstrably **before** a platform publishing API request, such as an R2 upload failure or a failed YouTube channel identity check. Successes on the other platform are not reposted.
- **No auto-retry of uncertain results.** A timeout after a YouTube upload or after an Instagram API request may have published successfully; a second upload could duplicate the clip. Such posts remain for manual verification.
- **Rights revocation guard:** existing rendered clips won't publish when their source is no longer approved in `authorized_sources.json`.
- **Single-worker lock:** prevents overlapping worker runs from accidentally publishing the same video twice.
- **`clipforge health` / `clipforge health --json`:** local readiness, pending retry counts, unresolved upload outcomes and setup checklist.
- **`clipforge install-timer --config automation.json --every-hours 6`:** installs a user-level systemd timer for the **actual** project directory rather than assuming `~/clipforge`. Add `--dry-run` to inspect the generated units without enabling them.
- **Optional failure notification:** set `CLIPFORGE_ALERT_WEBHOOK_URL` in `.env` for HTTPS Discord/Slack-style operational alerts on cycle errors and uncertain posts. It is *not* required for basic operation; it does not replace a working scheduler.
- **Corrected Meta permission name** in onboarding docs: `instagram_business_content_publishing` (Instagram Login route).
- Backward-compatible SQLite migration adds a post-attempt count without deleting your existing records.

### Quick operational check

```bash
cp .env.example .env
cp automation.example.json automation.json
cp authorized_sources.example.json authorized_sources.json
cp custom_video_links.example.json custom_video_links.json
pip install -e '.[all]'
clipforge health --config automation.json
clipforge install-timer --config automation.json --every-hours 6 --dry-run
```

Only enable public posting after a **private YouTube test**, a deliberate **Instagram test Reel**, and verified source permissions. Initial Google/Meta OAuth, creator licenses, cloud hosting, and account conversion cannot be performed by the worker without your authorization. Your laptop must be on, or the worker must be deployed to an always-on host.

---

# ClipForge — AI-assisted clipping automation for Instagram & YouTube

A **local-first Python MVP** that turns your own / licensed long-form videos into captioned, portrait MP4 clips. It watches a folder, transcribes with `faster-whisper`, ranks highlight windows using replay heatmap peaks (or optional transcript heuristics), renders with `FFmpeg` / `libass`, and can publish automatically to explicitly connected YouTube/Instagram clipper accounts via official APIs.

**Status:** v0.8.1 (Custom-link-first entertainment + stand-up, Gemini AI post captions) — YouTube **Most Replayed** heatmap-first selection is implemented for the autonomous worker. YouTube's `yt-dlp` metadata extractor returns replay intensity bins where available; the worker anchors each selected clip on the strongest distinct heatmap peak, trims near spoken boundaries, and renders subtitles. If no heatmap exists, the default is **skip the source** and retry after the source cooldown. The optional transcript-scoring fallback is OFF in the example. Heatmap signal is not a predictor of virality. No live account upload is configured or verified in this build. No face tracking or browser dashboard.


## AI post descriptions — Gemini integration (v0.8)

ClipForge generates YouTube Shorts titles/descriptions and Instagram Reels captions
**from the selected clip's transcript** using Google Gemini, then **appends verified
creator/source credit itself**. This happens after Most Replayed clip selection
and before automatic uploads. YouTube and Instagram get distinct descriptions
and relevant hashtags, including Hindi/Hinglish content when present.

Get a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey),
then put it in `.env` (never in Git):

```dotenv
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
```

Enable Gemini in `automation.json` (already enabled in the sample config):

```json
"metadata": {
  "enabled": true,
  "provider": "gemini",
  "on_error": "fallback",
  "temperature": 0.7
}
```

Install the new optional SDK (`pip install -e '.[gemini]'` or `pip install -e '.[all]'`).
Safely test real API captions without uploading:

```bash
clipforge gemini-test --transcript "Mere dost ne phir se late aane ka excuse diya!" --source-title "Licensed Comedy Set" --creator "Licensed Comedian"
```

`metadata.on_error=fallback` (default) keeps the existing transcript-based title and
caption if Gemini is unavailable (including an unset or invalid key, timeouts,
rate limits, or invalid responses) and marks the fallback in the manifest.
`stop` remains available if you prefer to block publishing on an AI error. **You must still configure Meta/YouTube OAuth,
rights to reuse the source, and set `publishing.auto_publish=true`** before any
posts can be made. Read **[Gemini caption setup](docs/GEMINI_CAPTIONS.md)**.

## Custom Video Links — first priority (v0.7)

The worker now **checks explicitly supplied YouTube URLs before doing any general
YouTube searching**. The priority queue is persistent. One queued video is
processed per cycle with the supplied example settings; once the custom queue
is exhausted, the worker resumes automatic discovery of stand-up and
entertainment videos. Already-completed links are not reprocessed.

**Easiest: open a local browser form** (requires no separate frontend):

```bash
cp custom_video_links.example.json custom_video_links.json
clipforge links serve --config automation.json
# Open http://127.0.0.1:8765/ if it does not launch automatically.
```

Paste one YouTube video URL per line. The page lists each link with its queue
status and lets you remove links. It runs on loopback only, not a public website.

Or use the terminal directly:

```bash
clipforge links add 'https://www.youtube.com/watch?v=VIDEO_ID' --config automation.json
clipforge links list --config automation.json
clipforge links remove 'https://www.youtube.com/watch?v=VIDEO_ID' --config automation.json
```

Or edit `custom_video_links.json`:

```json
{ "urls": ["https://www.youtube.com/watch?v=VIDEO_ID"] }
```

`automation.json` now has a `custom_links` section:

```json
"custom_links": {
  "enabled": true,
  "file": "custom_video_links.json",
  "max_lookups_per_cycle": 20,
  "missing_heatmap": "transcript"
}
```

- The first entries are tried first (FIFO). Only a video `watch?v=`, `youtu.be/`,
  `/live/`, `/shorts/`, or `/embed/` URL is accepted; playlist and external URLs are rejected.
- Custom links bypass normal discovery filters (age, minimum views, and the
  search ranking), but **do not bypass reuse-rights or download authorization**.
- The worker checks the video's Most Replayed heatmap. If it is missing, custom
  links can use transcript highlight scoring (`missing_heatmap: transcript`)
  so user-picked videos still have a chance to be clipped. Set `skip` to require
  a replay heatmap even for manually specified links.
- A custom link is eligible only when its video **or channel** has an entry in
  `authorized_sources.json`, including an actual source-master acquisition route.
  Adding a URL here **does not** grant permission to reuse another person's work.
- After priority links are completed, skipped, or temporarily unavailable, the
  next eligible general-discovery video is selected automatically.
- Rendering and posting follow the same safety/configuration checks as before.
  The default example has `publishing.auto_publish = false`.

See `docs/CUSTOM_VIDEO_LINKS.md` for the detailed setup and tests.

## Entertainment + stand-up discovery preset (v0.6.1)

The default `automation.example.json` searches for comedy/stand-up, crowd work,
Hindi/Hinglish sets, funny interviews, comedic storytelling, improv, and comedy
podcasts. It no longer searches programming/engineering videos. Source ranking
still prioritizes **Most Replayed** heatmaps, not an unimplemented
laughter-detection model. Clips are configured for 25–60 seconds to allow more
setup and punchline context; Whisper language detection is automatic so Hindi,
English, and code-switching clips can be transcribed (quality varies).

**Important:** Comedy performances are typically copyrighted, including the
underlying recording and any music. `authorized_sources.json` must contain
creators/videos for which you have the necessary rights and download permissions;
search queries do not grant those rights. With an empty allowlist, the automated
worker intentionally selects and posts nothing. Publishing also stays disabled
until you configure official platform credentials and explicitly enable it.

```bash
cp automation.example.json automation.json
cp authorized_sources.example.json authorized_sources.json
clipforge select-videos --config automation.json --top 5
```

For multiple approved source channels, the YouTube discovery search budget is
now distributed across channels instead of exhausting it on the first one.

## New in v0.6 — source video selection without manual choices

ClipForge now **automatically chooses which authorized source video to download**.
Instead of picking the first search result with the most views, it scans several
candidates' Most Replayed heatmaps *before downloading*, rejects flat/unavailable
heatmaps, and ranks the strongest replay moments using prominence, local replay
coverage, and approximate recent viewing rate. Already processed videos are
skipped, and the selection score/reasons are written into `manifest.json`.

```bash
# Metadata-only preview; no downloads, no posts
clipforge select-videos --config automation.json --top 5
clipforge select-videos --config automation.json --top 5 --json

# One full cycle; auto publishing remains disabled until you explicitly turn it on
clipforge auto --config automation.json --once
```

Source search topics, approved channels, thresholds, channel diversity,
search API quotas, and processing limits are configurable in
`automation.example.json`. See [Video Selection Guide](docs/VIDEO_SELECTION.md).
**This ZIP does not include a YouTube API key or connected posting accounts.**
An empty rights list means no eligible videos and no uploads.

## New in v0.5 — automatically clip Most Replayed peaks

The `automation.example.json` file is now configured for **one best Most Replayed
clip per source video** (editable to more clips). The worker:

1. Discovers video URLs through YouTube's official search API and filters them
   against `authorized_sources.json` **before touching media**.
2. Retrieves metadata-only `heatmap` bins using `yt-dlp`, without downloading.
3. **Skips** videos without a heatmap by default and checks other eligible
   videos (up to `max_heatmap_checks_per_cycle` per run). Skipped sources can be
   retried after `retry_after_hours`. Set `missing_heatmap: "transcript"` only if
   you intentionally want transcript-based clips from videos without heatmaps.
4. Downloads only from an authorized local file / licensed HTTPS source or
   documented YouTube-authorized yt-dlp route.
5. Transcribes with Whisper, selects a 20–45 second section anchored on the
   highest heatmap peak, records the peak's relative intensity in `manifest.json`,
   renders it, then sends it to the enabled social publishers.
6. The publishers verify the configured destination account before sending
   posts. Each post attempt is stored in SQLite; ambiguous failures are not
   automatically retried.

For inspection of a video *without downloading or posting*:

```bash
clipforge replay-peaks 'https://www.youtube.com/watch?v=VIDEO_ID' --top 5
```

To send uploads to your **clipper accounts**, authenticate the *correct* channels:

```bash
clipforge youtube-auth
clipforge youtube-check      # copy channel ID to YOUTUBE_TARGET_CHANNEL_ID
clipforge instagram-connect # copy user ID to INSTAGRAM_TARGET_USER_ID
clipforge instagram-check
clipforge doctor --config automation.json
```

Instagram must be **Creator or Business**, not Personal. Set both target IDs in
`.env` before enabling `publishing.auto_publish: true` in `automation.json`.
Instagram also needs publicly accessible HTTPS MP4 hosting (R2/S3).
YouTube's OAuth flow requires YouTube upload **and readonly** scopes in v0.5
so ClipForge can verify the selected channel. Reauthorize if upgrading from
older credentials; `youtube-auth` creates a fresh token.

Nothing is posted unless you activate automatic publishing and supply valid
platform credentials, source rights, and video hosting. The example starts
with `auto_publish: false` and YouTube `private` for safe testing.

## Automatic YouTube discovery → download → replay clip → upload

ClipForge can **discover new YouTube videos itself**, retrieve each video URL,
**download the approved sources with the free `yt-dlp` Python library**, transcribe,
select highlights, render 9:16 captions, and auto-publish them to YouTube Shorts and
Instagram Reels after initial account/API authorization. No manual per-video paste or approval.

YouTube's Terms restrict downloading and redistribution. **A public URL or YouTube
Creative Commons label alone doesn't authorize arbitrary downloads**. Only enable
`yt-dlp` acquisition for videos/channels for which you have both reuse rights
and any applicable YouTube download authorization/exception. ClipForge never
tries to bypass access restrictions or scrape private videos.

```bash
# 1. After installing dependencies, create your non-secret settings files
cp automation.example.json automation.json
cp authorized_sources.example.json authorized_sources.json
cp .env.example .env

# 2. Edit automation.json topics and channel IDs, and authorized_sources.json
#    for permitted video/channel IDs. Supply API IDs/secrets in .env.
#    Set CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED=yes only when warranted.

# 3. One-time authorization for unattended YouTube uploads
clipforge youtube-auth

# 4. Check configuration and discover matching sources, without downloading
clipforge doctor --config automation.json
clipforge auto --config automation.json --dry-run

# 5. Run one full unattended discovery/download/edit/publish cycle
clipforge auto --config automation.json --once

# 6. Or run continuously (requires a machine that remains online)
clipforge auto --config automation.json --every 360
```

For Arch Linux, `deploy/systemd/` contains user service/timer files for
a more robust every-six-hours scheduler. See [Autopilot instructions](docs/AUTOPILOT.md).
Instagram publishing requires a Professional account and public HTTPS video
hosting (Cloudflare R2 / S3 compatible); both social accounts need their own
API setup. No credentials are bundled.

## 1. Install (Arch Linux)

Prerequisites: Python 3.11+, FFmpeg with libass, Internet access when downloading the first speech model.

```bash
sudo pacman -S --needed ffmpeg python
cd clipforge
python -m venv .venv
source .venv/bin/activate
pip install -e '.[all]'
clipforge --help
```

For CPU-only laptops, `--model base` is faster and `--model small` is more accurate, but slower. Default is CPU/int8; GPU acceleration is a future enhancement.

## 2. Clip a local video

```bash
clipforge process '/path/to/my_long_video.mp4' \
  --clips 3 --min-seconds 20 --max-seconds 45 --model small --language en
```

Output (no uploads happen here):

```
output/my_long_video/
├── clip_01.mp4
├── clip_01.ass
├── clip_02.mp4
├── clip_02.ass
├── clip_03.mp4
├── clip_03.ass
├── transcript.json
└── manifest.json
```

Clips default to **720×1280, 9:16, H.264, AAC**, with white bold burned-in subtitles and blurred portrait fill. Try `--style crop` for zoomed-in central cropping (can cut off subjects), or `--width 1080 --height 1920` for higher resolution.

`manifest.json` stores source timestamps, reasons for clip selection, estimated highlight scores, suggested captions, and upload tracking. Scores are **relative heuristic scores**, not probabilities of virality.

## 3. Automatic folder processing

Drop videos in `inbox/`; ClipForge creates batches for review in `output/`.

```bash
mkdir -p inbox output
clipforge watch --input inbox --output output --every 60 --clips 3
```

The watch process runs while the command is running. For always-on operation, use a machine or server that stays powered on (or a systemd service); this is **not** a ChatGPT scheduled task. Clips are never auto-posted by the watcher. `--once` processes only the current batch, useful for cron or systemd timers. It remembers completed inputs by path, size and modified time.

## 4. Optional: use a YouTube video as input

Only download content you own, are licensed to reuse, or otherwise have permission to process, and follow platform rules.

```bash
clipforge download 'https://www.youtube.com/watch?v=YOUR_ID' --output downloads
clipforge process 'downloads/<downloaded_filename>.mp4'
```

`yt-dlp` supports many websites, but **support varies** and is not an endorsement of bypassing permissions or access controls. If the download uses MKV or WebM, pass that filename instead.

## 5. Publishing (opt-in, manual approval)

Publishing requires your accounts, OAuth/API credentials and `--confirm`. It never happens automatically when clipping. See [Publishing setup](docs/PUBLISHING.md).

**YouTube:** reviewed clip uploads *private* by default, unless `--privacy unlisted` or `--privacy public`.

```bash
clipforge publish youtube \
  --manifest output/my_long_video/manifest.json \
  --index 1 --privacy private --confirm
```

**Instagram:** requires a professional Instagram account, approved permissions and an MP4 accessible through a public HTTPS URL. Either supply your own URL or configure S3-compatible public hosting (e.g. Cloudflare R2 with a public custom domain).

```bash
clipforge publish instagram \
  --manifest output/my_long_video/manifest.json \
  --index 1 --public-url 'https://media.example.com/clip_01.mp4' --confirm
```

Or upload the local clip automatically to your configured S3 bucket before publishing:

```bash
clipforge publish instagram \
  --manifest output/my_long_video/manifest.json \
  --index 1 --upload-s3 --confirm
```

The publisher records the returned platform post ID to help prevent duplicate uploads. Publishing will only work after you set up real platform credentials; none are included in this project.

## 6. Test

```bash
pytest -q
```

Smoke tests run without downloading any Whisper model and exercise FFmpeg render output if FFmpeg and libass are installed. Full transcription needs a model download and a real speech video.

## Safety and limitations

- Review **copyright, accuracy, and context** before publishing. Never auto-post clips from videos without rights.
- **No guarantee of viral output.** The score measures transcription-based signals like hooks and word density, not actual engagement.
- Clips are single contiguous windows, not multi-scene montages; background music, face centering, word-by-word karaoke styling and LLM semantic scoring are planned.
- The model may transcribe speech incorrectly, especially slang, noisy audio or non-English speech. Check subtitles.
- IG publishing will not work for personal accounts. Tokens, permissions, Meta app setup, and public hosting are yours to configure; do not store tokens in Git.
- YouTube API quota and app verification requirements may apply. Initial YouTube OAuth requires browser consent.
- YouTube/Instagram can reject or change requirements. Inspect API errors and official documentation when configuring.

## Project documents

- [Architecture](docs/ARCHITECTURE.md)
- [Official publishing setup](docs/PUBLISHING.md)
- [Gemini AI caption setup](docs/GEMINI_CAPTIONS.md)
- [Roadmap](docs/ROADMAP.md)
- [Autopilot setup](docs/AUTOPILOT.md)

## v0.4: safer unattended publishing setup

See **[Start here: Creator account + Google/Meta setup](docs/ACCOUNT_SETUP.md)**.

- Added `clipforge instagram-connect` (prompts invisibly for a **fresh long-lived Instagram Login access token**, validates account and saves to a private `.instagram_token.json`).
- Added `clipforge instagram-check` and `clipforge instagram-refresh`; the automated worker refreshes the Instagram token when due, including cycles with no qualifying videos.
- Added publishing preflight: missing accounts or HTTPS media host now stop the worker **before** recording an upload attempt.
- Kept legacy `.env` Instagram credentials for backward compatibility, but these don't auto-refresh; use `instagram-connect`.
- **Changed starter config:** `auto_publish=false`, `youtube_privacy=private` until you finish testing. Set to `true` and `public` only when ready.
- Existing `youtube-auth` still runs once locally; YouTube credentials refresh in unattended mode when permitted.

### New commands

```bash
clipforge instagram-connect  # Local hidden prompt; never paste tokens into chat
clipforge instagram-check    # Verify and refresh if necessary
clipforge instagram-refresh  # Refresh when due (25 days)
clipforge doctor --config automation.json
```

**Security note:** `.instagram_token.json` is excluded from Git and stored with permissions 0600. Never share the token file.
