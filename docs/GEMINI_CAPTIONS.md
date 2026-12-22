# Gemini AI captions for ClipForge v0.8

ClipForge now automatically writes separate **YouTube Shorts** and **Instagram Reels** text from the **selected 25–60-second clip's transcript**, after Most Replayed (or the custom-link fallback) has chosen the segment and before auto-publishing.

The current workflow is:

1. YouTube source discovery **or** your priority custom URL -> rights check -> acquisition.
2. Most Replayed heatmap peak -> transcript -> final clip + subtitles.
3. **Gemini** receives only that selected clip's speech transcript plus the source video's title and creator name. It does not receive the video binary, user API credentials, or platform tokens.
4. Gemini returns a structured YouTube title, YouTube description, Instagram caption, and separate hashtag arrays.
5. ClipForge normalizes/limits the text and **appends the original video URL, creator name, and configured license attribution from trusted source metadata** (not from Gemini's output).
6. ClipForge writes the new fields into `output/<video>/manifest.json`. The existing official upload integrations consume those fields and publish when `publishing.auto_publish=true` and credentials are ready.

## 1. Get a Gemini API key

Go to **Google AI Studio**: https://aistudio.google.com/apikey. Sign in to Google and choose **Create API key**. A Google Cloud project can be linked or created via AI Studio. The Gemini API key is **different** from the `YOUTUBE_API_KEY` used by the YouTube Data API.

Never share the key in chat or commit `.env` to Git. Gemini usage may be subject to quota/rate limits and billing depending on your project and selected model.

## 2. Set it in `.env`

After copying `.env.example` to `.env`, fill in the Gemini section:

```dotenv
# Gemini post captions
GEMINI_API_KEY=your_actual_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```

`gemini-3.5-flash-lite` is an example default targeted at lightweight caption generation. Use a model actually available to your API key; edit `GEMINI_MODEL` if needed. Do **not** reuse your YouTube API key here.

Install the Gemini SDK:

```bash
pip install -e '.[gemini]'
# Or install all ClipForge components (transcription, download, publishing, Gemini, tests):
pip install -e '.[all]'
```

The project uses the official `google-genai` Python SDK, **not** the older `google-generativeai` library.

## 3. Configure automatic captions

The sample `automation.example.json` contains:

```json
"metadata": {
  "enabled": true,
  "provider": "gemini",
  "on_error": "fallback",
  "temperature": 0.7
}
```

- `enabled=true`: generate platform-specific copy for each newly processed clip.
- `on_error=fallback` (**default**): if Gemini fails or the transcript is empty, use the earlier speech-based title/captions (and retain exact creator attribution). The manifest records that a fallback was used.
- `on_error=stop`: if Gemini fails, stop this source before posting. A later scheduled cycle can retry; no AI error will lead to a template caption post.
- `temperature`: creativity control, 0–2. Lower values often produce more consistent text. Gemini results are not guaranteed to be accurate; monitor the output.

Auto-publishing remains disabled by default even with a Gemini API key.

## 4. Safely test the Gemini connection

From inside the ClipForge project folder after activating your virtual environment:

```bash
clipforge gemini-test \
  --transcript 'Bhai, my friend turned up late and blamed the traffic again!' \
  --source-title 'Licensed Comedy Performance' \
  --creator 'Licensed Comedian'
```

This makes one **real Gemini API request** and prints draft copy in JSON. It **does not upload anything** to Instagram or YouTube.

Check your general setup and eventual publishing readiness:

```bash
clipforge doctor --config automation.json
clipforge auto --config automation.json --dry-run
```

When running a real rendering cycle, inspect:

```json
{
  "title": "When your friend always blames traffic 😂",
  "youtube_description": "The excuses never end 😂\n\n#StandUpComedy #Shorts\n\nSource: ...",
  "instagram_caption": "We all know that friend 😂\n\n#ComedyReels #Reels\n\nSource: ...",
  "metadata_generation": {
    "provider": "gemini",
    "status": "generated",
    "model": "gemini-3.5-flash-lite"
  }
}
```

This sample is illustrative, not an actual output. Descriptions are truncated to platform limits while **preserving source credit**. The output is still based on speech recognition, so factual/context mistakes are possible.

## 5. Troubleshooting

- **`GEMINI_API_KEY is missing`**: set the value in `.env` and run from the project directory; the CLI loads `.env` automatically.
- **`Gemini SDK not installed`**: `pip install -e '.[gemini]'`.
- **Model unavailable or API 404**: check model availability in Google AI Studio and change `GEMINI_MODEL`.
- **Rate limits / quota**: check your AI Studio project usage and quota; ClipForge logs the failure. With `on_error=fallback`, it uses the existing template copy and records the failure; switch to `stop` to block publishing.
- **Captions are inaccurate**: verify the underlying Whisper transcript. Gemini only sees the selected clip's text. It is not analyzing images, music or video frames.
- **No posts**: Gemini alone does not provide YouTube or Instagram authentication. Follow `docs/ACCOUNT_SETUP.md` for OAuth, Creator/Business account and public media storage. Creator permission to use a video is separate from platform upload authentication.

All API keys, `.env` and saved publishing tokens remain local and git-ignored. The Gemini output and source attribution are saved in the clip manifest for inspection and troubleshooting.
