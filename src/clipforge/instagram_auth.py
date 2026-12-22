"""Secure credential storage and maintenance for Instagram Login API.

Use only long-lived Instagram User tokens (from Meta's Instagram Login
app dashboard). We do not take Instagram usernames/passwords.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import getpass
import json
import os
from pathlib import Path
from typing import Any

DEFAULT_TOKEN_FILE = '.instagram_token.json'
REFRESH_AFTER_DAYS = 25  # Well before the usual 60-day token lifetime.


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def token_file_path() -> Path:
    return Path(os.getenv('INSTAGRAM_TOKEN_FILE', DEFAULT_TOKEN_FILE)).expanduser()


def read_token_file(path: Path | None = None) -> dict[str, Any] | None:
    target = path or token_file_path()
    if not target.is_file():
        return None
    data = json.loads(target.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not data.get('access_token') or not data.get('user_id'):
        raise RuntimeError(f'Invalid Instagram token file: {target}')
    return data


def _save_token_file(data: dict[str, Any], path: Path | None = None) -> None:
    target = path or token_file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + '.tmp')
    # Do not write sensitive tokens with world-readable permissions.
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2)
        os.chmod(temp, 0o600)
        os.replace(temp, target)
        os.chmod(target, 0o600)
    finally:
        temp.unlink(missing_ok=True)


def _get_json(url: str, params: dict) -> dict:
    try:
        import requests
    except ImportError as exc:
        raise RuntimeError("Install: pip install -e '.[instagram]'") from exc
    response = requests.get(url, params=params, timeout=30)
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f'Instagram API returned HTTP {response.status_code} with non-JSON content') from None
    if not response.ok or result.get('error'):
        error = result.get('error', {})
        # Never print URLs or tokens: requests' exception string can expose params.
        msg = error.get('message', 'Authorization failed') if isinstance(error, dict) else 'Authorization failed'
        raise RuntimeError(f'Instagram API rejected the request (HTTP {response.status_code}): {msg}')
    return result


def inspect_instagram_token(token: str) -> dict[str, str]:
    """Verify login and obtain the Instagram-scoped user ID, without publishing."""
    version = os.getenv('INSTAGRAM_GRAPH_VERSION', 'v27.0')
    response = _get_json(
        f'https://graph.instagram.com/{version}/me',
        {'fields': 'user_id,username', 'access_token': token},
    )
    uid = str(response.get('user_id') or response.get('id') or '')
    if not uid:
        raise RuntimeError('Instagram did not return an account ID; check the token and permissions')
    return {'user_id': uid, 'username': str(response.get('username', ''))}


def connect_instagram(*, token: str | None = None, path: Path | None = None) -> dict:
    """Import a fresh, long-lived Instagram Login token from Meta's app dashboard."""
    if token is None:
        token = getpass.getpass('Paste a newly generated LONG-LIVED Instagram token (hidden input): ').strip()
    if not token:
        raise ValueError('An Instagram access token is required')
    account = inspect_instagram_token(token)
    now = _now().isoformat()
    record = {
        'access_token': token,
        'user_id': account['user_id'],
        'username': account['username'],
        'connected_at': now,
        'refreshed_at': now,
        'token_type': 'long_lived_instagram_login',
    }
    _save_token_file(record, path)
    return {'user_id': record['user_id'], 'username': record['username'],
            'file': str((path or token_file_path()).resolve())}


def refresh_instagram_token(*, force: bool = False, path: Path | None = None) -> dict:
    """Rotate the long-lived Instagram Login token when needed (no app secret)."""
    target = path or token_file_path()
    record = read_token_file(target)
    if not record:
        raise RuntimeError('No Instagram token file. Run: clipforge instagram-connect')
    last = _date(record.get('refreshed_at') or record['connected_at'])
    elapsed = _now() - last
    if not force and elapsed < timedelta(days=REFRESH_AFTER_DAYS):
        return {'refreshed': False, 'username': record.get('username', '')}
    if elapsed < timedelta(hours=24):
        raise RuntimeError('Instagram long-lived tokens can be refreshed only after 24 hours')
    response = _get_json(
        'https://graph.instagram.com/refresh_access_token',
        {'grant_type': 'ig_refresh_token', 'access_token': record['access_token']},
    )
    new_token = response.get('access_token')
    if not new_token:
        raise RuntimeError('Instagram returned no token during refresh')
    record['access_token'] = new_token
    record['refreshed_at'] = _now().isoformat()
    record['expires_in'] = int(response.get('expires_in', 0))
    _save_token_file(record, target)
    return {'refreshed': True, 'username': record.get('username', '')}


def instagram_credentials(*, auto_refresh: bool = True) -> tuple[str, str]:
    """Return (user_id, token), favoring file-based credentials over legacy .env."""
    record = read_token_file()
    if record:
        if auto_refresh:
            refresh_instagram_token()
            record = read_token_file()
        return str(record['user_id']), str(record['access_token'])
    uid = os.getenv('INSTAGRAM_USER_ID')
    token = os.getenv('INSTAGRAM_ACCESS_TOKEN')
    if uid and token:
        # Legacy .env tokens work, but cannot be refreshed unattended.
        return uid, token
    raise RuntimeError('Instagram not connected. Switch to Creator, generate a long-lived token, and run clipforge instagram-connect')


def instagram_status() -> str:
    record = read_token_file()
    if record:
        days = (_now() - _date(record.get('refreshed_at') or record['connected_at'])).days
        return f"CONNECTED @{record.get('username','?')} (token age {days}d; automatic refresh enabled)"
    if os.getenv('INSTAGRAM_USER_ID') and os.getenv('INSTAGRAM_ACCESS_TOKEN'):
        return 'LEGACY .env token (automatic refresh disabled; run instagram-connect)'
    return 'NOT CONNECTED'
