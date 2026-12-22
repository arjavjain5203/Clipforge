# Custom Video Links: priority queue

## Intended behavior

`clipforge links serve` opens a localhost-only page with a multi-line URL input
and a status table. The queue is persisted in `custom_video_links.json`. Source
entries are tried in the order the user adds them, **before** automatically
searching YouTube. The worker processes a maximum of `max_videos_per_cycle`
source videos per cycle (default 1), then resumes on its next scheduled run.

The worker reads the queue at the start of every cycle. You can add links while
it is running; new ones will be considered next cycle. A source that was
already completed in SQLite is never reprocessed merely because its URL
remains in the file. Removing a link only removes future queue priority; it
never deletes its already generated clips or public posts.

## Setup on Arch Linux

```bash
cp automation.example.json automation.json
cp custom_video_links.example.json custom_video_links.json
cp authorized_sources.example.json authorized_sources.json
clipforge links serve --config automation.json
```

Navigate to `http://127.0.0.1:8765/` and paste one or more YouTube links.
The page is not externally reachable and does not ask for platform secrets.
Stop with Ctrl+C. The automatic worker runs separately:

```bash
clipforge auto --config automation.json --dry-run
clipforge auto --config automation.json --once
clipforge auto --config automation.json --every 360
```

## Source permission and file acquisition

The queue is **not** an authorization allowlist. `authorized_sources.json` is a
separate permission record. For example, after confirming permission from the
rightsholder and obtaining your own authorized MP4 master file:

```json
{
  "videos": {
    "YOUR_11_CHAR_VIDEO_ID": {
      "permission_confirmed": true,
      "rights_basis": "I created and own this original recording",
      "local_file": "masters/recording.mp4",
      "credit_name": "Original creator"
    }
  },
  "channels": {}
}
```

Alternately, a creator may provide an authorized HTTPS MP4 `download_url`.
Using `yt-dlp` to acquire content from YouTube is separately guarded by
`youtube_permission_reference`, `youtube_download_with_permission`, and
`CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED=yes`. Do not use them without the
necessary authorization or exception. A posted video URL isn't permission.

## Missing heatmaps and discovery fallback

The normal general-discovery setting continues to skip videos without Most
Replayed data. Custom links use `custom_links.missing_heatmap = transcript`
by default, allowing existing transcript scoring to generate a clip when replay
data isn't available. Use `skip` if you only want replay-based custom clips.

If the queue is empty, completed, not authorized, or cooling down after an
error, the worker falls back to topic-based discovery. Unprocessed entries
beyond `max_lookups_per_cycle` stay higher priority for the next run.

## Troubleshooting

- `clipforge links list`: see priority entries and statuses.
- `clipforge doctor`: inspect rights-file and account setup.
- `clipforge status`: see source processing and publication attempts.
- `clipforge auto --dry-run`: list eligible custom sources without downloading.
- Instagram requires a Creator/Business clipper account, developer setup and
  HTTPS media hosting before automatic publishing works.
- Successful offline tests do not prove live download, transcription, or
  platform uploads work; perform a private end-to-end test before enabling posts.
