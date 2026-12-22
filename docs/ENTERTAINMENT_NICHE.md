# ClipForge — entertainment and stand-up niche

## Target content
- Stand-up sets and crowd work (English/Hindi/Hinglish)
- Comedy podcasts and funny interviews
- Improvisational comedy and comedic storytelling
- Long-form entertainment shows with high-replay sections

## Selection logic
1. Search eight niche queries with the YouTube Data API.
2. Restrict processing to authorized videos/channels. Public search hits are **not** automatically reusable.
3. Compare available `yt-dlp` Most Replayed heatmaps.
4. Rank source videos by replay prominence and nearby sustained replay intensity.
5. Choose a strong peak; form 25–60 second clip windows centered on it and try to align cuts to speech boundaries.
6. Auto-detect transcription language, render 9:16 with captions, and (once independently configured) publish to the selected clipper accounts.

## Important caveats
- YouTube replay peaks identify replayed moments, not necessarily the funniest joke or cleanest punchline.
- No laughter detector, joke/comedic-semantics evaluator, or multilingual translation engine is implemented in this release.
- Hindi/Hinglish transcription quality varies, especially when a speaker code-switches.
- If a replay peak sits in the setup of a joke, even 60 seconds might cut off the punchline. Preview results before activating public autopost.
- Clips often retain copyright and require reuse permissions. `authorized_sources.json` needs explicit rights grants.
- For Instagram, connect a Creator/Business account and HTTPS media hosting; YouTube needs OAuth.

## Quickstart
```bash
cp automation.example.json automation.json
cp authorized_sources.example.json authorized_sources.json
cp .env.example .env
# Fill in API keys, authorized sources, and connect the correct clipper accounts
clipforge select-videos --config automation.json --top 5
clipforge auto --config automation.json --dry-run
```

The example keeps `publishing.auto_publish=false` and `youtube_privacy=private` until successful test publishing.
