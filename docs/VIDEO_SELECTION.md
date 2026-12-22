# Automatic source video selection (v0.6.1)

ClipForge now makes **two separate decisions**. It first chooses *which source videos*
are worth processing, then v0.5's Most Replayed selector chooses *which timestamp
inside the chosen video* to clip.

## Autonomous cycle

1. The YouTube Data API searches keywords in `discovery.queries` and/or source channels.
   When `video_selection.search_authorized_channels` is true, explicitly authorized
   channel IDs in `authorized_sources.json` are inserted automatically.
2. Only videos in the **explicit rights index** survive. A public video or
   Creative Commons label alone does not enable downloading/reposting.
3. Videos already processed, currently reserved, or within a failure cooldown
   are filtered *before* paying for another replay-heatmap lookup.
4. `yt-dlp` retrieves **metadata only** for up to
   `automation.max_heatmap_checks_per_cycle` candidates; it does not download video.
5. A video is rejected when the Most Replayed heatmap is absent, flat, or below
   the configured minimum thresholds. Rejections can be reconsidered after
   `retry_after_hours`.
6. Remaining sources are ranked by replay peak prominence (45%), sustained
   replay activity in a 35-second region (35%), approximate views per day
   (15%), and normalized peak intensity (5%). The score is a **heuristic**, not
   a scientifically validated engagement/virality probability. Because each
   video's heatmap is normalized to its own values, `1.0` alone is not a
   valid cross-video comparison.
7. Channel diversity can discourage repeated back-to-back picks from one creator.
8. ClipForge chooses the highest ranked available source, uses the **same
   already-fetched heatmap** to select its strongest clip, and then downloads
   an authorized master, transcribes, renders and publishes if enabled.
   When acquisition fails, it can try another ranked source, within
   `max_processing_attempts_per_cycle`.
9. The selected video's ranking metrics are saved in the clip `manifest.json`.
   SQLite prevents repeat processing and uncertain duplicate publishes.

## Preview — no downloads or publishing

```bash
clipforge select-videos --config automation.json --top 5
clipforge select-videos --config automation.json --top 10 --json
```

The preview queries YouTube metadata/heatmaps and reports a ranked shortlist and
reasons; it doesn't change source/post status, touch masters, transcribe or
publish. It needs `YOUTUBE_API_KEY`, internet access, authorized source entries,
and videos with public Most Replayed heatmaps.

## Live cycle (after you configure *your* accounts)

```bash
clipforge doctor --config automation.json
clipforge auto --config automation.json --once
# Or a running worker:
clipforge auto --config automation.json --every 360
```

`auto_publish` remains false until explicitly enabled after testing. Scheduled
processing needs a running computer/server; these are NOT cloud automations
installed in your ChatGPT account.

## Configuration

- `discovery.queries`: Niche search terms. The example prioritizes entertainment and stand-up comedy, including Hindi/Hinglish.
  Adjust queries to narrow your niche, and configure source permissions.
- `discovery.order`: `relevance` by default to avoid prematurely narrowing to
  only the highest-viewed videos. Video ranking is independent of this API order.
- `discovery.published_within_days`, `min_views`, and duration limits: metadata
  prefilters.
- `discovery.max_search_requests_per_cycle`: cap YouTube search API consumption.
- `video_selection.search_authorized_channels`: search permitted creators' uploads.
- `video_selection.min_peak_prominence`: reject nearly flat replay graphs.
- `video_selection.minimum_source_score`: rank quality threshold.
- `video_selection.exclude_title_patterns`: regular expressions for keywords
  such as trailer/shorts; optional.
- `video_selection.diversify_channels`: optionally penalize repeating a creator
  across multiple videos *within the current selection order*.
- `automation.max_heatmap_checks_per_cycle`: cap `yt-dlp` metadata checks.
- `automation.max_videos_per_cycle`: number of successful videos to process.
- `automation.max_processing_attempts_per_cycle`: cap failures/retries during a cycle.
- `automation.clips_per_video`: strongest replay sections to clip (default one).
- `publishing.max_clips_per_cycle`: cap unique clips submitted for publishing.

### Required to function

1. YouTube Data API key for discovery.
2. `authorized_sources.json` containing real permission grants and safe masters.
3. `yt-dlp` + FFmpeg + Whisper runtime.
4. To post automatically, target clipper channel/account IDs, YouTube OAuth,
   Meta Creator/Business account with publishing authorization, and a public
   HTTPS media host such as R2 for Instagram.

If the authorized-source list is empty or accounts aren't authenticated, the
worker **cannot** post. No YouTube/Instagram connection is included in this ZIP.

### Limitations

- Heatmaps are not available for every video, may change over time, and are not
  part of YouTube's public Data API; reliance on `yt-dlp` can break.
- Most Replayed may show confusion/repeated instruction, not entertainment.
- The full-video view count is not short-video performance. Views/day is an
  estimate, not a genuine trend velocity time series.
- Rights clearance and YouTube's downloading restrictions still apply.
- Automatic posting can fail due to OAuth/token issues, API limits or content
  policies. Test with private uploads before enabling public posting.
