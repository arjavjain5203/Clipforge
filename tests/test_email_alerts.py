"""Offline SMTP/incident tests: no real email is sent."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os

import pytest

from clipforge.email_alerts import (
    alert_fatal_setup_failure, alert_manual_posts, mail_config, send_email,
    send_test_email,
)
from clipforge.state import State


def setup_env(monkeypatch):
    monkeypatch.setenv('CLIPFORGE_EMAIL_ALERTS_ENABLED', 'yes')
    monkeypatch.setenv('CLIPFORGE_EMAIL_TO', 'owner@example.org, backup@example.org')
    monkeypatch.setenv('CLIPFORGE_EMAIL_FROM', 'alerts@example.org')
    monkeypatch.setenv('CLIPFORGE_SMTP_HOST', 'smtp.example.org')
    monkeypatch.setenv('CLIPFORGE_SMTP_PORT', '465')
    monkeypatch.setenv('CLIPFORGE_SMTP_SECURITY', 'ssl')
    monkeypatch.setenv('CLIPFORGE_SMTP_USER', 'alerts@example.org')
    monkeypatch.setenv('CLIPFORGE_SMTP_PASSWORD', 'dummy-app-secret')


def test_disabled_never_emails(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    monkeypatch.setenv('CLIPFORGE_EMAIL_ALERTS_ENABLED', 'no')
    db = State(tmp_path / 'db.sqlite3')
    try:
        db.claim_post('vid', 1, 'instagram')
        db.uncertain_post('vid', 1, 'instagram', RuntimeError('secret in error'))
        assert alert_manual_posts(db, sender=lambda *_: pytest.fail('called'))['sent'] == 0
        assert send_email('hi', 'there') is False
    finally:
        db.close()


def test_uncertain_alert_deduplicated_and_no_error_string(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    db = State(tmp_path / 'db.sqlite3')
    sent = []
    try:
        db.claim_post('x123', 1, 'youtube')
        db.uncertain_post('x123', 1, 'youtube', RuntimeError('SECRET-API-KEY-HERE'))
        result = alert_manual_posts(db, sender=lambda subject, body: sent.append((subject, body)) or True)
        assert result['sent'] == 1
        assert result['attention_needed'] == 1
        assert 'x123' in sent[0][1]
        assert 'Do NOT retry'.lower() in sent[0][1].lower()
        assert 'SECRET' not in sent[0][1]
        result = alert_manual_posts(db, sender=lambda *_: pytest.fail('duplicate mail'))
        assert result['suppressed'] == 1
        # Re-open the DB to ensure cooldown is durable across worker restarts.
    finally:
        db.close()
    other = State(tmp_path / 'db.sqlite3')
    try:
        assert alert_manual_posts(other, sender=lambda *_: pytest.fail('duplicate mail'))['suppressed'] == 1
    finally:
        other.close()


def test_retry_exhausted_escalated_but_waiting_retries_not(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    db = State(tmp_path/'db.sqlite3')
    notes = []
    try:
        db.claim_post('v1', 1, 'instagram')
        db.retryable_post('v1', 1, 'instagram', RuntimeError('hosting is down'))
        assert alert_manual_posts(db, max_attempts=3, sender=lambda *args: notes.append(args) or True)['sent'] == 0
        db.connection.execute("UPDATE posts SET attempts=3 WHERE video_id='v1'")
        db.connection.commit()
        result = alert_manual_posts(db, max_attempts=3, sender=lambda *args: notes.append(args) or True)
        assert result['sent'] == 1
        assert 'retry limit' in notes[0][1]
    finally:
        db.close()


def test_stale_inflight_escalated_after_threshold(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    db=State(tmp_path/'db.sqlite3')
    notes=[]
    try:
        db.claim_post('v2', 2, 'youtube')
        assert alert_manual_posts(db, sender=lambda *args: notes.append(args) or True)['sent']==0
        past=(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()
        db.connection.execute('UPDATE posts SET updated_at=?', (past,))
        db.connection.commit()
        assert alert_manual_posts(db, sender=lambda *args: notes.append(args) or True)['sent']==1
        assert 'verify' not in notes[0][0].lower() or 'Manual action' in notes[0][0]
    finally:
        db.close()


def test_failed_notification_is_not_marked_delivered(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    db=State(tmp_path/'db.sqlite3')
    try:
        db.claim_post('v3',1,'youtube')
        db.uncertain_post('v3',1,'youtube',TimeoutError())
        assert alert_manual_posts(db, sender=lambda *_: (_ for _ in ()).throw(ConnectionError('unsafe credentials in server response')))['failed']==1
        assert alert_manual_posts(db, sender=lambda *_: True)['sent']==1
    finally:
        db.close()


def test_cycle_config_alert_only_for_manual_blocker(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    config={'_root':str(tmp_path),'automation':{'state_db':'db.sqlite3'},
            'publishing':{'auto_publish':True}}
    calls=[]
    sender=lambda *args: calls.append(args) or True
    assert not alert_fatal_setup_failure(config, TimeoutError('transient internet outage'), sender=sender)
    assert not calls
    exc=RuntimeError('Publishing setup incomplete; no videos processed: token=VERY_SECRET')
    assert alert_fatal_setup_failure(config, exc, sender=sender)
    assert 'VERY_SECRET' not in calls[0][1]
    assert not alert_fatal_setup_failure(config, exc, sender=sender)


def test_no_config_alert_when_publish_disabled(tmp_path, monkeypatch):
    setup_env(monkeypatch)
    assert not alert_fatal_setup_failure(
        {'_root':str(tmp_path),'publishing':{'auto_publish':False}},
        RuntimeError('Publishing setup incomplete'), sender=lambda *_: pytest.fail('called'))


def test_ssl_uses_authenticated_smtp_and_correct_addresses(monkeypatch):
    setup_env(monkeypatch)
    sent=[]
    class FakeSmtp:
        def __init__(self, host, port, *, context=None, timeout=None):
            assert host=='smtp.example.org'
            assert port==465
            assert timeout==20
            assert context is not None
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def login(self, username, password):
            assert (username,password)==('alerts@example.org','dummy-app-secret')
        def send_message(self, msg): sent.append(msg)
    monkeypatch.setattr('clipforge.email_alerts.smtplib.SMTP_SSL', FakeSmtp)
    assert send_test_email()
    assert sent[0]['To']=='owner@example.org, backup@example.org'
    assert sent[0]['Subject'].startswith('[ClipForge] Test email')
    assert 'No automatic posts' in sent[0].get_content()


def test_starttls_uses_tls_before_auth(monkeypatch):
    setup_env(monkeypatch)
    monkeypatch.setenv('CLIPFORGE_SMTP_SECURITY', 'starttls')
    monkeypatch.setenv('CLIPFORGE_SMTP_PORT', '587')
    calls=[]
    class SMTP:
        def __init__(self, host, port, *, timeout):
            assert (host,port)==('smtp.example.org',587)
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def ehlo(self): calls.append('ehlo')
        def starttls(self, *, context): calls.append('starttls')
        def login(self,*_): calls.append('login')
        def send_message(self,*_): calls.append('send')
    monkeypatch.setattr('clipforge.email_alerts.smtplib.SMTP', SMTP)
    assert send_email('incident', 'safe body')
    assert calls == ['ehlo','starttls','ehlo','login','send']


def test_invalid_addresses_or_plain_smtp_are_rejected(monkeypatch):
    setup_env(monkeypatch)
    monkeypatch.setenv('CLIPFORGE_EMAIL_TO','hello@example.com\nBcc:bad@example.com')
    with pytest.raises(ValueError): mail_config()
    monkeypatch.setenv('CLIPFORGE_EMAIL_TO','admin@example.com')
    monkeypatch.setenv('CLIPFORGE_SMTP_SECURITY','plain')
    with pytest.raises(ValueError, match='Only ssl and starttls'): mail_config()


def test_summary_calls_alerts_without_manual_steps(tmp_path, monkeypatch):
    from clipforge.autopilot import record_cycle
    setup_env(monkeypatch)
    db=State(tmp_path/'db.sqlite3')
    try:
        db.claim_post('v4',1,'youtube')
        db.uncertain_post('v4',1,'youtube',TimeoutError('secret'))
        mails=[]
        monkeypatch.setattr('clipforge.email_alerts.send_email', lambda subject,body: mails.append(body) or True)
        summary={'errors':0}
        record_cycle(db,summary)
        assert summary['manual_email_notifications']['publishing']['sent']==1
        assert len(mails)==1
        record_cycle(db,{'errors':0})
        assert len(mails)==1
    finally:
        db.close()


def test_repeated_source_failure_alert_after_threshold(tmp_path, monkeypatch):
    from clipforge.email_alerts import alert_repeated_source_failures
    setup_env(monkeypatch)
    state = State(tmp_path / 'db.sqlite3')
    notifications = []
    try:
        assert state.claim_source('video111222','Licensed standup')
        state.fail_source('video111222', RuntimeError('contains SECRET token'))
        assert alert_repeated_source_failures(state, sender=lambda *v: notifications.append(v) or True)['sent']==0
        state.connection.execute("UPDATE sources SET failures=2 WHERE video_id='video111222'")
        state.connection.commit()
        assert alert_repeated_source_failures(state, sender=lambda *v: notifications.append(v) or True)['sent']==0
        state.fail_source('video111222', RuntimeError('contains SECRET token'))
        assert alert_repeated_source_failures(state, sender=lambda *v: notifications.append(v) or True)['sent']==1
        assert 'SECRET' not in notifications[0][1]
        assert alert_repeated_source_failures(state, sender=lambda *_: pytest.fail('dupe'))['suppressed']==1
    finally:
        state.close()
