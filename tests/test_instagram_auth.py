import json
from datetime import datetime, timedelta, timezone

import pytest
from clipforge.instagram_auth import connect_instagram, instagram_credentials, refresh_instagram_token, read_token_file
from clipforge.autopilot import publishing_preflight


def test_import_token_saves_private_credentials(tmp_path, monkeypatch):
    path = tmp_path / '.instagram_token.json'
    monkeypatch.setattr('clipforge.instagram_auth.inspect_instagram_token',
                        lambda token: {'user_id': '1784140001', 'username': 'creator'})
    result = connect_instagram(token='TEST_SECRET', path=path)
    assert result['username'] == 'creator'
    assert read_token_file(path)['access_token'] == 'TEST_SECRET'
    assert path.stat().st_mode & 0o077 == 0
    assert 'TEST_SECRET' not in repr(result)


def test_refresh_old_token(tmp_path, monkeypatch):
    path = tmp_path / 'token.json'
    monkeypatch.setattr('clipforge.instagram_auth.inspect_instagram_token',
                        lambda token: {'user_id': '55', 'username': 'creator'})
    connect_instagram(token='OLD', path=path)
    data = read_token_file(path)
    data['refreshed_at'] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    path.write_text(json.dumps(data))
    recorded=[]
    def mock_api(url, params):
        recorded.append((url, params))
        return {'access_token':'NEW', 'expires_in':5000000}
    monkeypatch.setattr('clipforge.instagram_auth._get_json', mock_api)
    result = refresh_instagram_token(path=path)
    assert result['refreshed']
    assert read_token_file(path)['access_token'] == 'NEW'
    assert recorded[0][1]['grant_type'] == 'ig_refresh_token'
    assert path.stat().st_mode & 0o077 == 0


def test_recent_token_skips_refresh(tmp_path, monkeypatch):
    path = tmp_path / 'token.json'
    monkeypatch.setattr('clipforge.instagram_auth.inspect_instagram_token',
                        lambda token: {'user_id': '55', 'username': 'creator'})
    connect_instagram(token='NEW', path=path)
    monkeypatch.setattr('clipforge.instagram_auth._get_json',
                        lambda *args: pytest.fail('should not refresh immediately'))
    assert refresh_instagram_token(path=path)['refreshed'] is False


def test_publishing_preflight_fails_before_remote_writes(tmp_path, monkeypatch):
    config={'_root': str(tmp_path), 'publishing':{
        'auto_publish':True, 'platforms':['youtube', 'instagram'], 'instagram_upload_s3': True}}
    monkeypatch.delenv('INSTAGRAM_ACCESS_TOKEN',raising=False)
    monkeypatch.delenv('INSTAGRAM_USER_ID',raising=False)
    monkeypatch.delenv('S3_BUCKET',raising=False)
    monkeypatch.delenv('S3_PUBLIC_BASE_URL',raising=False)
    monkeypatch.setenv('INSTAGRAM_TOKEN_FILE', str(tmp_path / '.instagram_token.json'))
    issues=publishing_preflight(config)
    assert any('YouTube OAuth' in issue for issue in issues)
    assert any('Instagram token missing' in issue for issue in issues)
    assert any('S3_BUCKET' in issue for issue in issues)
