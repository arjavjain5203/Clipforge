"""Operator-only email notifications for manual intervention incidents.

The email pipeline deliberately never includes exception messages, tokens,
post captions, source media URLs, or full transcripts. No outbound mail is
sent unless an operator explicitly opts in via the environment.
"""
from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
import os
import re
import smtplib
import ssl
from typing import Callable


TRUE_VALUES = {'1', 'yes', 'true', 'on'}


def enabled() -> bool:
    return os.getenv('CLIPFORGE_EMAIL_ALERTS_ENABLED', '').strip().lower() in TRUE_VALUES


@dataclass(frozen=True)
class MailConfig:
    host: str
    port: int
    security: str
    username: str
    password: str
    sender: str
    recipients: tuple[str, ...]


def _validate_email(address: str) -> str:
    address = address.strip()
    if (not address or any(c in address for c in '\r\n<>')
            or not re.fullmatch(r'[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+', address)):
        raise ValueError('Invalid email address in CLIPFORGE_EMAIL_FROM / CLIPFORGE_EMAIL_TO')
    return address


def mail_config() -> MailConfig:
    """Validate configuration before opening a connection (TLS required)."""
    host = os.getenv('CLIPFORGE_SMTP_HOST', '').strip()
    if not host or any(c in host for c in '\r\n\x00 /'):
        raise ValueError('CLIPFORGE_SMTP_HOST must be configured')
    security = os.getenv('CLIPFORGE_SMTP_SECURITY', 'ssl').strip().lower()
    if security not in ('ssl', 'starttls'):
        raise ValueError('Only ssl and starttls SMTP security modes are supported')
    port = int(os.getenv('CLIPFORGE_SMTP_PORT', '465' if security == 'ssl' else '587'))
    if not 1 <= port <= 65535:
        raise ValueError('Invalid SMTP port')
    username = os.getenv('CLIPFORGE_SMTP_USER', '').strip()
    password = os.getenv('CLIPFORGE_SMTP_PASSWORD', '')
    if not username or not password:
        raise ValueError('CLIPFORGE_SMTP_USER and CLIPFORGE_SMTP_PASSWORD must be configured')
    sender = _validate_email(os.getenv('CLIPFORGE_EMAIL_FROM', username))
    raw_recipients = os.getenv('CLIPFORGE_EMAIL_TO', '')
    recipients = tuple(_validate_email(value) for value in raw_recipients.split(',') if value.strip())
    if not recipients or len(recipients) > 10:
        raise ValueError('Configure 1–10 recipients in CLIPFORGE_EMAIL_TO')
    return MailConfig(host, port, security, username, password, sender, recipients)


def send_email(subject: str, body: str, *, config: MailConfig | None = None) -> bool:
    """Send one TLS-protected incident message. Caller must opt in first.

    Raises on configuration or SMTP errors; callers catch and log exception
    *types only* to avoid spilling secrets from provider error messages.
    """
    if not enabled():
        return False
    cfg = config or mail_config()
    if '\r' in subject or '\n' in subject:
        raise ValueError('Invalid subject header')
    msg = EmailMessage()
    msg['From'] = cfg.sender
    msg['To'] = ', '.join(cfg.recipients)
    msg['Subject'] = '[ClipForge] ' + subject[:150]
    msg.set_content(body[:6000])
    context = ssl.create_default_context()
    if cfg.security == 'ssl':
        with smtplib.SMTP_SSL(cfg.host, cfg.port, context=context, timeout=20) as smtp:
            smtp.login(cfg.username, cfg.password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(cfg.host, cfg.port, timeout=20) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(cfg.username, cfg.password)
            smtp.send_message(msg)
    return True


def send_test_email() -> bool:
    if not enabled():
        raise ValueError('Set CLIPFORGE_EMAIL_ALERTS_ENABLED=yes before testing email alerts')
    return send_email('Test email — delivery check',
        'ClipForge test email. SMTP configuration is working.\n'
        'This is not a processing or publishing failure.\n'
        'No automatic posts were triggered by this test.\n')


def _cooldown() -> float:
    try:
        return max(1.0, float(os.getenv('CLIPFORGE_ALERT_COOLDOWN_HOURS', '24')))
    except ValueError:
        return 24.0


def _stale_after() -> float:
    try:
        return max(5.0, float(os.getenv('CLIPFORGE_STALE_UPLOAD_MINUTES', '30')))
    except ValueError:
        return 30.0


def alert_manual_posts(state, *, max_attempts: int = 3,
                       sender: Callable[[str, str], bool] | None = None) -> dict[str, int]:
    """Notify for uncertain, stale inflight and exhausted pre-publication retries.

    A success is persisted only after mail transport accepts the message.
    Duplicate reminders for the same unresolved issue are rate limited in SQLite.
    """
    stats = {'attention_needed': 0, 'sent': 0, 'suppressed': 0, 'failed': 0}
    if not enabled():
        return stats
    sender = sender or send_email
    for issue in state.manual_post_incidents(max_attempts=max_attempts, stale_minutes=_stale_after()):
        stats['attention_needed'] += 1
        video_id, clip_index, platform, kind = issue
        key = f'post:{video_id}:{clip_index}:{platform}:{kind}'
        if not state.alert_due(key, cooldown_hours=_cooldown()):
            stats['suppressed'] += 1
            continue
        action = (
            'Check the destination account to see whether the video was published. '
            'DO NOT retry the upload until the remote result is reconciled.'
            if kind in ('uncertain', 'stale_inflight') else
            'Investigate the failed prerequisite (account authentication, storage, or local configuration). '
            'The safe pre-publication retry limit has been reached.'
        )
        subject = f'Manual action needed: {platform} {kind.replace("_", " ")}'
        body = (f'ClipForge detected an issue requiring operator action.\n\n'
                f'Issue: {kind}\nPlatform: {platform}\n'
                f'Source video ID: {video_id}\nClip number: {clip_index}\n\n'
                f'Action required: {action}\n\n'
                f'Investigate locally: clipforge health --config automation.json\n'
                f'See all jobs: clipforge status --config automation.json\n\n'
                f'This notification is rate-limited while the issue remains unresolved.\n')
        try:
            if sender(subject, body):
                state.mark_alert_sent(key)
                stats['sent'] += 1
            else:
                stats['failed'] += 1
        except Exception as exc:
            stats['failed'] += 1
            print(f'ClipForge email notification failed ({type(exc).__name__}); check SMTP settings.')
    return stats


def alert_repeated_source_failures(state, *, sender: Callable[[str, str], bool] | None = None) -> dict[str, int]:
    """Escalate repeated video processing failures; single failures remain automatic retries."""
    stats = {'attention_needed': 0, 'sent': 0, 'suppressed': 0, 'failed': 0}
    if not enabled():
        return stats
    sender = sender or send_email
    try:
        threshold = max(2, int(os.getenv('CLIPFORGE_SOURCE_FAILURES_AFTER', '3')))
    except ValueError:
        threshold = 3
    for video_id in state.manual_source_incidents(failures_after=threshold):
        stats['attention_needed'] += 1
        key = f'source:{video_id}:repeated_failure'
        if not state.alert_due(key, cooldown_hours=_cooldown()):
            stats['suppressed'] += 1
            continue
        body = (f'ClipForge failed to process the same permitted video at least {threshold} times.\n\n'
                f'Source video ID: {video_id}\n'
                'Action required: inspect clipforge status / service logs; verify the authorized '
                'video acquisition route, available disk space, FFmpeg, and transcription setup.\n'
                'Do not change source permissions without the actual rights.\n')
        try:
            if sender('Manual action needed: recurring source processing failure', body):
                state.mark_alert_sent(key)
                stats['sent'] += 1
            else:
                stats['failed'] += 1
        except Exception as exc:
            stats['failed'] += 1
            print(f'ClipForge email notification failed ({type(exc).__name__}); check SMTP settings.')
    return stats

def alert_fatal_setup_failure(config: dict, exc: Exception, *, sender=None) -> bool:
    """Email when unattended publishing is blocked by an account/setup issue.

    Transient discovery errors are not escalated. Never copy exception content
    (which may contain private API URLs or token values) into an email.
    """
    if not enabled() or not config.get('publishing', {}).get('auto_publish', False):
        return False
    issue = str(exc).lower()
    known_setup_problem = (
        'publishing setup incomplete' in issue or
        ('authorized_sources' in issue and isinstance(exc, FileNotFoundError)) or
        'token expired' in issue or 'token invalid' in issue or
        'reauthoriz' in issue or 're-authoriz' in issue or
        ('instagram' in issue and ('token' in issue or 'permission' in issue)) or
        ('youtube' in issue and ('oauth' in issue or 'permission' in issue))
    )
    if not known_setup_problem:
        return False
    from pathlib import Path
    from clipforge.state import State
    from clipforge.autopilot import workspace_path
    root = Path(config['_root'])
    state = State(workspace_path(root, config.get('automation', {}).get('state_db', 'clipforge.sqlite3')))
    try:
        key = 'cycle:publishing_configuration'
        if not state.alert_due(key, cooldown_hours=_cooldown()):
            return False
        sender = sender or send_email
        try:
            delivered = sender('Manual action needed: publishing connection / configuration',
                'ClipForge cannot start automatic publishing due to an account or setup problem.\n\n'
                f'Failure category: {type(exc).__name__}\n'
                'Action required: run clipforge doctor --config automation.json, '
                'then reconnect or correct the relevant YouTube/Instagram credentials.\n'
                'No video publishing was initiated by this notification.\n')
            if delivered:
                state.mark_alert_sent(key)
            return bool(delivered)
        except Exception as mail_exc:
            print(f'ClipForge email notification failed ({type(mail_exc).__name__}); check SMTP settings.')
            return False
    finally:
        state.close()
