"""Operational checks and installable user-level scheduler for autonomous ClipForge.

This module deliberately DOES NOT create OAuth tokens, supply source licenses,
configure Meta accounts, or silently enable public publishing.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import json
import os
import subprocess
import sys

from clipforge.acquisition import load_rights_index
from clipforge.autopilot import publishing_preflight, workspace_path
from clipforge.state import State


def assess(config: dict) -> dict:
    """Offline operator view. No external API calls; clearly mark unchecked items."""
    root = Path(config['_root'])
    rights_file = workspace_path(root, config.get('rights_file', 'authorized_sources.json'))
    rights = load_rights_index(rights_file) if rights_file.is_file() else {'videos': {}, 'channels': {}}
    grants = [g for group in ('videos', 'channels')
              for g in rights.get(group, {}).values()
              if isinstance(g, dict) and g.get('permission_confirmed')
              and g.get('rights_basis') and not g.get('disabled')]
    approved = len(grants)
    routes = sum(bool(g.get('local_file') or g.get('download_url') or g.get('mirror_url_template')
        or (g.get('youtube_download_with_permission') and g.get('youtube_permission_reference')
            and os.getenv('CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED') == 'yes')) for g in grants)
    pub = config.get('publishing', {})
    errors = []
    if not rights_file.is_file():
        errors.append('Create and configure authorized_sources.json (rights must be real, not assumed).')
    elif not approved:
        errors.append('No approved source videos/channels configured; automatic discovery will yield no permitted jobs.')
    elif routes == 0:
        errors.append('Approved sources have no usable master download route; configure authorized local/HTTPS masters or documented YouTube download authorization.')
    if not os.getenv('YOUTUBE_API_KEY', '').strip():
        errors.append('Configure YOUTUBE_API_KEY for YouTube search and custom-link lookups.')
    if not pub.get('auto_publish', False):
        errors.append('publishing.auto_publish is false. Publishing is intentionally disabled.')
    if not pub.get('platforms'):
        errors.append('No publishing platforms selected; choose YouTube, Instagram or both.')
    check = dict(config)
    check['publishing'] = {**pub, 'auto_publish': True}
    errors += publishing_preflight(check)
    state = State(workspace_path(root, config.get('automation', {}).get('state_db', 'clipforge.sqlite3')))
    try:
        sources = Counter(row[2] for row in state.list_sources())
        posts = state.post_overview(max_attempts=int(pub.get('max_safe_upload_attempts', 3)))
        incidents = state.manual_post_incidents(
            max_attempts=int(pub.get('max_safe_upload_attempts', 3)),
            stale_minutes=float(os.getenv('CLIPFORGE_STALE_UPLOAD_MINUTES', '30')))
        needs_attention = [
            {'video_id': video_id, 'clip_index': index,
             'platform': platform, 'issue': issue}
            for video_id, index, platform, issue in incidents
            if issue in ('uncertain', 'stale_inflight')
        ]
        all_manual = [
            {'video_id': video_id, 'clip_index': index,
             'platform': platform, 'issue': issue}
            for video_id, index, platform, issue in incidents
        ]
        all_manual.extend({'video_id': video_id, 'issue': 'recurring_source_failure'}
            for video_id in state.manual_source_incidents(failures_after=max(
                2, int(os.getenv('CLIPFORGE_SOURCE_FAILURES_AFTER', '3')))))
    finally:
        state.close()
    from clipforge.email_alerts import enabled as email_enabled, mail_config
    email_status = 'disabled'
    if email_enabled():
        try:
            mail_config()  # Local configuration check only; no outbound email.
            email_status = 'configured (delivery not tested)'
        except (ValueError, TypeError):
            email_status = 'misconfigured'
            errors.append('Email alerts are enabled but not fully configured; see docs/EMAIL_ALERTS.md')
    return {
        'email_alert_status': email_status,
        'ready_for_unattended_publishing_locally': not errors,
        'setup_required': errors,
        'permitted_source_entries': approved,
        'permitted_entries_with_configured_acquisition': routes,
        'source_status_counts': dict(sources),
        'post_status_counts': posts,
        'manual_remote_reconciliation': needs_attention,
        'manual_action_required': all_manual,
        'manual_steps_that_cannot_be_automated': [
            'Obtain and document download/republication rights from the creator and platform as applicable.',
            'Switch Instagram Personal to Creator/Business and create/authorize the Meta app.',
            'Create Google Cloud project, YouTube API credentials, and approve OAuth access to your clipper channel.',
            'Provision R2/S3 public HTTPS hosting and restricted storage credentials for Instagram.',
            'Connect Gemini key (optional because transcript-caption fallback is enabled).',
            'Install and activate a persistent scheduler on a machine that stays powered on.',
        ],
        'warnings': [
            'Readiness is a LOCAL check only; remote API permissions, cloud storage public URLs, media policy, and real uploads need live testing.',
            'Ambiguous publication outcomes are never silently retried to avoid duplicate public posts.',
        ],
    }


def _quote(value: str) -> str:
    """Quote a systemd unit directive argument, not a shell argument."""
    if any(char in value for char in '\n\r\x00'):
        raise ValueError('Invalid filename containing control characters')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def timer_units(config_file: Path, *, every_hours: int, python: str | None = None) -> dict[str, str]:
    """Create units for an absolute project path; no hardcoded ~/clipforge."""
    if not (1 <= every_hours <= 24) or 24 % every_hours:
        raise ValueError('Interval must be a divisor of 24 (1, 2, 3, 4, 6, 8, 12, 24 hours).')
    config_file = config_file.expanduser().resolve()
    if not config_file.is_file():
        raise FileNotFoundError(f'Cannot install timer without {config_file}')
    runner = str(Path(python or sys.executable).resolve())
    service = (
        '[Unit]\nDescription=ClipForge autonomous cycle\nWants=network-online.target\nAfter=network-online.target\n\n'
        '[Service]\nType=oneshot\n'
        f'WorkingDirectory={_quote(str(config_file.parent))}\n'
        f'ExecStart={_quote(runner)} -m clipforge auto --config {_quote(str(config_file))} --once\n'
        'TimeoutStartSec=6h\n\n[Install]\nWantedBy=default.target\n'
    )
    timer = (
        '[Unit]\nDescription=ClipForge automatic cycle timer\n\n[Timer]\n'
        f'OnCalendar=*-*-* 00/{every_hours}:00:00\n'
        'Persistent=true\nRandomizedDelaySec=10m\nUnit=clipforge.service\n\n'
        '[Install]\nWantedBy=timers.target\n'
    )
    return {'clipforge.service': service, 'clipforge.timer': timer}


def install_timer(config_file: Path, *, every_hours: int, dry_run: bool = False) -> dict:
    """Install opt-in user-level systemd timer; never requires root."""
    units = timer_units(config_file, every_hours=every_hours)
    target = Path.home() / '.config' / 'systemd' / 'user'
    if dry_run:
        return {'destination': str(target), 'units': units, 'installed': False}
    if sys.platform != 'linux':
        raise RuntimeError('User systemd timer installation is only supported on Linux.')
    target.mkdir(parents=True, exist_ok=True)
    for filename, content in units.items():
        (target / filename).write_text(content, encoding='utf-8')
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', '--user', 'enable', '--now', 'clipforge.timer'], check=True)
    return {'destination': str(target), 'installed': True,
            'note': 'Laptop must remain on; for cycles after logout/reboot ask your system administrator about loginctl enable-linger.'}


def notify_operator(subject: str, details: str) -> bool:
    """Optional Discord/Slack-style HTTPS webhook for unattended failures.

    Send only brief operational status, no tokens, URLs or private transcripts.
    Failure to send an alert must never trigger a repeated video upload.
    """
    endpoint = os.getenv('CLIPFORGE_ALERT_WEBHOOK_URL', '').strip()
    if not endpoint:
        return False
    from urllib.parse import urlparse
    from urllib.request import Request, urlopen
    target = urlparse(endpoint)
    if target.scheme != 'https' or not target.hostname:
        raise ValueError('CLIPFORGE_ALERT_WEBHOOK_URL must be HTTPS')
    message = f'ClipForge | {subject}\n{details}'[:1800]
    payload = json.dumps({'content': message, 'text': message}).encode('utf-8')
    try:
        with urlopen(Request(endpoint, data=payload, headers={
                'Content-Type': 'application/json', 'User-Agent': 'ClipForge/0.9'},
                method='POST'), timeout=10):
            return True
    except Exception as exc:
        print(f'ClipForge alert webhook delivery failed: {type(exc).__name__}')
        return False
