# Email alerts for issues needing manual intervention (v0.9.1)

ClipForge can send an email to one or more operator addresses through SMTP. **No email is sent until you opt in**. ClipForge does not need your main Gmail password, and it does not read your inbox. Google/Meta posting credentials are unrelated to SMTP credentials.

## Alert triggers

| Incident | Email? | What to do |
|---|---|---|
| YouTube/Instagram returned an uncertain publishing result | Yes, immediately after the cycle | Inspect the remote destination for the posted clip **before** rerunning that upload. |
| An upload was left `inflight` for more than 30 minutes (crashed worker) | Yes, next cycle | Verify the destination: it might have succeeded. |
| An error known to occur before publication has hit the configured retry limit (default 3) | Yes | Fix the account/storage/network prerequisite and resolve the stalled item. |
| Scheduled cycle cannot begin because required publishing configuration / account authorization is missing | Yes | Run `clipforge doctor`; reconnect or fix credentials. |
| Same permitted video fails processing three times (default) | Yes | Inspect downloader, disk storage, FFmpeg, transcription and worker logs. |
| Retryable connection error before the limit | No | Worker retries automatically after its cooldown. |
| Gemini caption generation fails with fallback mode enabled | No | Template captions are used; the upload is not blocked. |
| A source video has no replay heatmap | No | Worker skips that source according to configuration. |
| Ordinary transient discovery failures | No | Worker retries on a later cycle. |

A reminder for the **same unresolved condition** is sent at most once per `CLIPFORGE_ALERT_COOLDOWN_HOURS` (default 24). Alert status lives in the same SQLite database as publishing status, so a restarted worker does not immediately resend the same alert. If SMTP fails, no delivery is recorded and ClipForge can retry the alert on its next cycle. A successful SMTP transfer does not prove the recipient read the message; monitor the inbox and spam folder.

The email includes: incident category, destination platform, source ID, clip number, and instructions. It deliberately **does not include** API tokens, OAuth tokens, passwords, captions, original media, internal exception messages, or other potentially sensitive fields. Some metadata, such as video IDs, is still visible to the recipient.

## Configure with Gmail (optional; also works with any SMTP provider)

1. Enable **2-Step Verification** on the Google account you will send alerts from.
2. If your account supports app passwords, generate one for ClipForge in Google Account security settings: https://myaccount.google.com/apppasswords . Some managed and Advanced Protection accounts cannot create app passwords; in that case use an SMTP provider with service credentials. Never use your normal Gmail password.
3. Copy `.env.example` to `.env` (if not already done), then fill these settings:

```dotenv
CLIPFORGE_EMAIL_ALERTS_ENABLED=yes
CLIPFORGE_EMAIL_TO=you@example.com
CLIPFORGE_EMAIL_FROM=your-sending-address@gmail.com
CLIPFORGE_SMTP_HOST=smtp.gmail.com
CLIPFORGE_SMTP_PORT=465
CLIPFORGE_SMTP_SECURITY=ssl
CLIPFORGE_SMTP_USER=your-sending-address@gmail.com
CLIPFORGE_SMTP_PASSWORD=the_16_character_app_password
CLIPFORGE_ALERT_COOLDOWN_HOURS=24
CLIPFORGE_STALE_UPLOAD_MINUTES=30
CLIPFORGE_SOURCE_FAILURES_AFTER=3
```

Use comma-separated addresses in `CLIPFORGE_EMAIL_TO` to notify multiple operators (maximum 10). `CLIPFORGE_EMAIL_FROM` normally matches the authenticated sending mailbox. Both SSL port 465 and STARTTLS port 587 are supported; unencrypted SMTP is not supported. Make sure outgoing SMTP connections are allowed by your cloud hosting service.

4. Restrict local secrets file access:

```bash
chmod 600 .env
```

5. **Send a deliberate test email** — this command actually sends a test message, but does not publish anything:

```bash
clipforge email-test
```

6. Check local configuration and your recorded manual-action queue:

```bash
clipforge health --config automation.json
```

After this initial setup, the existing worker and systemd timer send alerts automatically when relevant situations occur. **No extra scheduled task is required**. If your worker never runs (machine powered down), it cannot send an email either. For complete host-outage monitoring, use an independent uptime monitor.

## Security and operation

- `.env` is gitignored. Never commit credentials, share them in chat, or print the SMTP password.
- Check that emails go to an address you actually monitor. Delivery could go to spam.
- The `email-test` CLI command works independently of YouTube/Instagram credentials.
- Automatic email notifications are not a substitute for verifying the remote post when an API outcome is ambiguous.
- Existing Discord/Slack webhook alerts (`CLIPFORGE_ALERT_WEBHOOK_URL`) remain supported. Email alerts are more selective (manual-action only).
- Live SMTP sending was **not** tested in the offline build; use `clipforge email-test` with your own credentials.
