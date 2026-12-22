# Standalone automation audit — ClipForge v0.9

**Definition:** An autonomous worker should run a discovery → download → replay-peak selection → render → Gemini-or-template metadata → account-specific publish cycle repeatedly, without a person approving each eligible clip.

## One-time actions the worker cannot safely do for you

| Requirement | Why a person is required | After one-time setup |
|---|---|---|
| Rights and source masters | A public YouTube URL is not a license to download/repost. Rights holders and YouTube's terms must permit the intended download/use. | Worker only considers permitted sources and checks permission again for delayed posts. |
| Creator account conversion | Instagram Personal accounts cannot use the supported publishing API. | Professional clipper account publishes automatically via Meta API. |
| Google Cloud + OAuth | You must create credentials and grant upload/read permissions to the right YouTube channel. | Refresh-capable token is stored locally; may require new consent if revoked/expired. |
| Meta app + authorization | You must create the developer app and issue/authorize a long-lived Instagram token. | Token refresh is attempted automatically after 25 days; revoked tokens require reconnection. |
| Public HTTPS storage | Meta needs a publicly downloadable video URL, e.g. an R2 bucket behind a custom domain. | Worker uploads generated clips to the bucket automatically. |
| Gemini API key | Developer credential creation is one-time. | If Gemini fails, transcript-based captions are used automatically. |
| Approved deployment host | Scheduling cannot run when your laptop is off; choose an always-on VPS or leave the computer on. | User-level systemd timer can run every 6 hours with `clipforge install-timer`. |
| First platform test | Confirm correct destinations and API rights, avoid publishing publicly to the wrong channel. | Enable `publishing.auto_publish` and explicit public privacy after successful tests. |

## Repeated cycle after activation

1. Existing custom links are processed first (if available and authorized); otherwise search for entertainment and stand-up on YouTube.
2. Rank qualified, approved videos by their replay heatmap, favor the strongest replay peak; custom links may opt into transcript fallback.
3. Download a licensed source file, select 25–60 seconds, transcribe, render portrait H.264 video and subtitles.
4. Generate separate YouTube/Instagram captions with Gemini; fall back automatically to transcript-based copy on an API error.
5. Recheck permission, platform destination, token and hosting; post through official APIs, record remote IDs.
6. Persist source/post state in SQLite. Successful posts won't be duplicated. Known prepublication errors retry with backoff; ambiguous errors are held for verification.
7. On errors, optionally notify an HTTPS webhook and record `last_cycle_summary` in SQLite. `clipforge health` displays setup and reconciliation issues.

## Remaining interventions *after* setup

| Event | v0.9 behavior | Requires a person? |
|---|---|---|
| Empty custom link list | General search automatically takes over | No |
| Gemini unavailable | Template caption fallback | No |
| Video has no replay heatmap | Skip or use configured custom-link transcript fallback | No |
| Low-quality source/no transcript | Try next eligible video/cooldown | No, unless all sources are ineligible |
| R2 media upload unavailable before Meta API | Automatic capped safe retry | Usually no |
| YouTube channel verification fails before upload | Automatic capped safe retry | If credentials revoked/wrong account, yes |
| YouTube/Instagram upload times out after the platform may have accepted it | Quarantined as uncertain, **never blind-retry** | Yes, verify platform posts to prevent duplicates |
| Meta/Google revokes credentials or removes permissions | Publishing stops until a new authorized token is provided | Yes |
| No authorized sources, source rights revoked, or expired license | Skip instead of copying somebody else's work | Yes, obtain/renew permission |
| Machine offline or disk full | Worker cannot run/render | Yes, ensure machine/disk health |
| Source material includes copyrighted music, reused clips, or policy-sensitive segments | No comprehensive automated content-policy clearance in v0.9 | Yes, rights/compliance remains your responsibility |

## Production-readiness gaps NOT fixed in v0.9

- No remote end-to-end verification: Google/Meta accounts and R2 are **not connected** in the project artifact.
- No automatic reconstruction of an unknown remote publish ID. Such cases must be verified before attempting again.
- No self-serve fully featured admin dashboard or one-click cloud provisioning: custom link form and CLI health only.
- No automated local/media-store deletion or retention policies. Configure R2 lifecycle and monitor disk usage.
- Heatmap availability can vary; it is not an official YouTube Data API field. It does not guarantee a funny or coherent joke.
- No scene/laughter understanding or human-grade content QA. Automatic posting may publish weak clips.
- Some platform errors/quotas require account changes or renewed access, which cannot be silently bypassed.

## Commands

```bash
clipforge health --config automation.json
clipforge health --config automation.json --json
clipforge doctor --config automation.json
clipforge auto --config automation.json --dry-run
clipforge install-timer --config automation.json --every-hours 6 --dry-run
clipforge install-timer --config automation.json --every-hours 6
```

Optional `.env`: `CLIPFORGE_ALERT_WEBHOOK_URL=https://...` (secret; never share this URL). For webhook safety the app reports aggregate failures rather than transcripts or tokens.

**Important:** This project does not contain any channel access, cloud credentials, Gemini key, or permission grants. Passing offline tests does not mean the complete service has been tested live.
