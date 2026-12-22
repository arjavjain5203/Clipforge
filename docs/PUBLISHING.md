# Publishing setup — account authorization is required

## YouTube Shorts

1. Go to the Google Cloud Console and create/select a project.
2. Enable **YouTube Data API v3**; configure OAuth consent for your use case.
3. Create an **OAuth Desktop Application** client and download `client_secrets.json` into the project directory.
4. Install the optional dependencies (`pip install -e '.[youtube]'`).
5. Run `clipforge publish youtube --manifest output/VIDEO/manifest.json --index 1 --privacy private --confirm`.
6. On the first run, complete Google account authorization in your browser. The OAuth token is saved locally to `.youtube_token.json` and must stay secret.
7. Inspect the uploaded video in YouTube Studio and change visibility if desired.

Official source: https://developers.google.com/youtube/data/guides/uploading_a_video

Shorts are determined by the *uploaded video itself*, not a special "Shorts API": portrait/square, up to 3 minutes. We default to <60 second vertical clips.
Official source: https://support.google.com/youtube/answer/15424877

## Instagram Reels

Use **Instagram API with Instagram Login**, not a username/password automation, private scraping or an unofficial bot. In the Meta Developers dashboard:

1. Create and configure a Meta app with Instagram Login / relevant Instagram API product.
2. Use an **Instagram Professional account** (Business or Creator). A personal account cannot publish through this API.
3. Obtain an Instagram user ID and an access token with publishing permissions (`instagram_business_basic` and `instagram_business_content_publishing` for this login route). Apps acting for other users may need App Review / appropriate access. Configure proper long-lived tokens and rotation for production.
4. Copy `.env.example` to `.env`, populate `INSTAGRAM_USER_ID` and `INSTAGRAM_ACCESS_TOKEN`. The default API version is `v27.0` in this project; adjust if Meta changes its current supported version.
5. Video URL must be **public HTTPS**, not a local `file://` path. You can supply an already hosted MP4 URL or configure an S3-compatible bucket with `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_PUBLIC_BASE_URL` and your provider's cloud credentials. Enable public access on the provider **only for the intended media objects**. The URL must be reachable by Meta.
6. Run `clipforge publish instagram --manifest output/VIDEO/manifest.json --index 1 --public-url https://YOUR_PUBLIC_URL/clip_01.mp4 --confirm` or `--upload-s3` (without `--public-url`).

The program calls Meta's create-media, check-media-status, and media-publish endpoints. Treat an `Instagram is still processing` timeout carefully: a container was created but no publish was triggered; don't create a duplicate without checking the container.

Meta Postman documentation (Meta-authored collection): https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api
Meta Instagram platform docs: https://developers.facebook.com/docs/instagram-platform/

**Important:** Facebook Login is a separate integration that uses `graph.facebook.com` and a Page-linked Instagram account, with a different permission set. This MVP currently implements Instagram Login at `graph.instagram.com`. Do not mix tokens from these two login flows.

## Security and operations

- `.env`, `client_secrets.json`, `.youtube_token.json` are excluded from git.
- Do not post account tokens in issue tickets, chat screenshots, logs, or demo recordings.
- Do not enable fully automatic public posting until you have a review UI, rate limits, retry/idempotency handling, and a rights-check workflow.
- Test private YouTube uploads and Instagram on a test professional account before live publishing.
