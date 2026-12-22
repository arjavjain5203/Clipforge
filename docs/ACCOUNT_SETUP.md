# ClipForge v0.5: clipper account + Most Replayed setup

**Target:** user starts with a Personal Instagram account; no developer projects.
**Result after setup:** authorized videos -> clips -> scheduled YouTube Shorts + Instagram Reels publishing.
**Safety:** YouTube and Instagram passwords NEVER go into ClipForge. Keep tokens and secrets on your own machine.

## 1. Switch Instagram Personal -> Creator

In the Instagram app: Profile -> menu -> Settings and activity -> Account type and tools -> Switch to professional account -> select category -> **Creator**. The professional account must be public; switching a private account makes it public. You can skip linking a Facebook Page if using **Instagram API with Instagram Login**.

Instagram Help: https://srt.facebook.com/help/instagram/502981923235522/

## 2. Google Cloud project (YouTube)

1. https://console.cloud.google.com/ -> create project `ClipForge`.
2. APIs & Services -> Library -> enable **YouTube Data API v3**.
3. APIs & Services -> Credentials -> create **API key** (read-only video discovery) and put it in `.env` as `YOUTUBE_API_KEY`. Restrict API key access to YouTube Data API v3 where practical. Keep the key private.
4. Configure **Google Auth Platform** consent screen. For a single-user application, Google may offer **Personal mode**; otherwise choose External, add your own test account, and review the Publishing status before long-term automation. External *Testing* mode refresh tokens commonly expire in 7 days. Make an appropriate production choice under Google's policies.
5. Create **OAuth client ID** with type **Desktop app**, download JSON and save it locally as `client_secrets.json`.
6. Run `clipforge youtube-auth` in the project directory. Complete consent in the local browser. A refresh-capable token is written as `.youtube_token.json` (permissions 0600).
7. Use YouTube Studio to confirm your channel and test a **private** upload before enabling public posts.

Official: https://developers.google.com/youtube/data/guides/uploading_a_video
Official: https://developers.google.com/identity/protocols/oauth2

**Important current detail:** Since November 2, 2026, YouTube no longer automatically restricts videos uploaded from unverified API projects to private. The privacy setting is still explicitly configurable; ClipForge starts with `private`.
https://developers.google.com/youtube/data/revision_history

## 3. Meta Developer app (Instagram)

1. https://developers.facebook.com/apps/ -> create a Meta developer app. Choose the Instagram use case/product and **Instagram API with Instagram Login** (not Instagram API with Facebook Login). Dashboard labels vary.
2. In Instagram product settings, open **API setup with Instagram login**. Connect your professional Instagram Creator account to your own app; you may need to accept an account role/invitation in your Instagram account.
3. Generate an access token through the **Generate access tokens** section for your own account, with permissions `instagram_business_basic` and `instagram_business_content_publishing`. Use a **long-lived Instagram User token** (typically 60 days). The token you generate is for **Instagram Login** (`graph.instagram.com`), not a Facebook Page access token.
4. In the ClipForge folder, run `clipforge instagram-connect` and paste the token into the terminal's **hidden prompt**. It verifies the account, records your Instagram User ID, and saves `.instagram_token.json` with mode 0600.
5. Run `clipforge instagram-check` to check the connection. ClipForge automatically calls the long-lived token refresh endpoint after 25 days when its automated cycle runs (or `clipforge instagram-refresh` can be called manually). Tokens must still be valid and at least 24 hours old to refresh; revoked or expired access requires reconnecting.
6. App Review/advanced access is generally required when serving third-party accounts not assigned as app testers/developers. This project is initially configured for your own authorized Creator account.

Official docs index: https://developers.facebook.com/docs/instagram-platform/
Meta-authored Postman API: https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api

## 4. Public HTTPS media hosting for Instagram

Meta requires a fetchable video URL. ClipForge supports Cloudflare R2 or S3-compatible storage.

- Create a dedicated R2 bucket and S3-compatible access keys with access limited to that bucket.
- Configure a public HTTPS custom domain for the media objects (ensure individual uploaded clips are actually downloadable without authentication).
- Fill `.env` with `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=auto`, `S3_BUCKET`, `S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`, `S3_PUBLIC_BASE_URL=https://media.yourdomain.com`.
- **Never** treat the private R2 API endpoint as the public video URL. Verify public access to a non-sensitive test file before publishing.
- A public clip may remain accessible after publishing. Set up object expiry/retention and storage cost controls.

## 5. Install, verify, and activate

```bash
sudo pacman -S --needed python ffmpeg
python -m venv .venv
source .venv/bin/activate
pip install -e '.[all]'
cp .env.example .env
cp automation.example.json automation.json
cp authorized_sources.example.json authorized_sources.json
# Fill .env and authorized_sources.json before publishing.
clipforge youtube-auth
clipforge youtube-check  # record this destination channel ID as YOUTUBE_TARGET_CHANNEL_ID in .env
clipforge instagram-connect # record the returned user ID as INSTAGRAM_TARGET_USER_ID in .env
clipforge instagram-check
clipforge doctor --config automation.json
clipforge auto --config automation.json --dry-run
```

Configuration starts with `auto_publish=false`, `youtube_privacy=private` so you can validate processing first. For safe first test, enable only YouTube uploads with `youtube_privacy=private`; after verifying it worked, add Instagram, confirm the R2 URL and a test Reel. Once satisfied:

```json
"publishing": {
  "auto_publish": true,
  "platforms": ["youtube", "instagram"],
  "youtube_privacy": "public",
  "instagram_upload_s3": true,
  "minimum_clip_score": 40,
  "max_clips_per_cycle": 2
}
```

Then `clipforge auto --config automation.json --once` or use the included systemd user timer. ClipForge must run on an always-on machine for unattended scheduling. `clipforge doctor` checks local configuration; only actual authorized test uploads can validate live platform access.

## Important restrictions and failure behavior

- You may download and republish **only sources for which you have the required permissions**, including any applicable YouTube authorization. Place these in `authorized_sources.json`.
- New API tokens can expire or be revoked; errors require attention. Instagram refreshes while the worker runs even if no videos pass search filters.
- Missing credentials and public-host configuration are detected **before** any automatic publishing attempt is marked in SQLite.
- Once a remote upload has been attempted, an uncertain API outcome is **not** retried blindly. Check the platform dashboards and reconcile ambiguous cases to avoid duplicate posts.
- No real accounts were connected by the project generator; you must finish the steps above on your own device.

## Publishing destination protection (v0.5)

Do not connect a personal channel if the intended destination is your dedicated
clipper channel. After `youtube-auth`, run `youtube-check`, then put the exact
channel ID in `.env` as `YOUTUBE_TARGET_CHANNEL_ID`. If a different channel is
connected later, uploads fail before sending media. v0.5 requests both YouTube
`youtube.upload` and `youtube.readonly` scopes to verify the destination.

Run `instagram-connect` with the *dedicated professional clipper* Instagram
account and set `INSTAGRAM_TARGET_USER_ID` to the returned user ID. Publishing
is blocked if the saved Instagram token doesn't match this target. A personal
Instagram account cannot be posted to through the supported Instagram API.

After accounts and hosting are configured, start with a private YouTube post
and a deliberate Instagram test Reel. Only then enable `auto_publish` and
change YouTube privacy to `public`.

YouTube Most Replayed selection requires no separate official heatmap API key.
It uses `yt-dlp` metadata extraction and may not work on every video. Run
`clipforge replay-peaks URL` to inspect availability without downloading.
