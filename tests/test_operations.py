import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from clipforge.operations import assess, timer_units
from clipforge.state import State
from clipforge.autopilot import publish_manifest
from clipforge.publishers import SafeBeforePublishError


def test_safe_prepublication_failure_retries_without_reposting_successful_platform(tmp_path):
    clip = tmp_path / 'clip.mp4'
    clip.write_bytes(b'sample')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'clips': [{'file': str(clip), 'index': 1, 'score': 88,
                'title': 'Test', 'youtube_description': 'Hello', 'instagram_caption': 'Hello'}]}))
    db = State(tmp_path/'test.sqlite3')
    attempts = []
    def publish(platform, *_args):
        attempts.append(platform)
        if platform == 'instagram' and attempts.count('instagram') == 1:
            raise SafeBeforePublishError('S3 upload failed before Instagram API request')
        return f'{platform}-post-id'
    settings = {'auto_publish': True, 'platforms': ['youtube', 'instagram'],
                'minimum_clip_score': 0, 'max_safe_upload_attempts': 3,
                'retry_safe_upload_errors_after_minutes': 60}
    try:
        assert publish_manifest('vid', manifest, db, settings, remaining_clips=1, publisher=publish) == (1, 1)
        assert db.post_overview()['retryable'] == 1
        assert db.post_overview()['published'] == 1
        assert publish_manifest('vid', manifest, db, settings, remaining_clips=1, publisher=publish) == (0, 0)
        assert attempts == ['youtube','instagram']
        db.connection.execute("UPDATE posts SET updated_at=? WHERE platform='instagram'",
            ((datetime.now(timezone.utc)-timedelta(hours=2)).isoformat(),))
        db.connection.commit()
        assert publish_manifest('vid', manifest, db, settings, remaining_clips=1, publisher=publish) == (1, 1)
        assert attempts == ['youtube', 'instagram','instagram']
        assert db.post_overview()['published'] == 2
    finally:
        db.close()


def test_uncertain_api_call_never_retries(tmp_path):
    clip = tmp_path/'clip.mp4'; clip.write_bytes(b'clip')
    manifest = tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'clips': [{'file': str(clip), 'index': 1, 'score': 90,
              'title': 'One','youtube_description':'a','instagram_caption':'b'}]}))
    state = State(tmp_path/'state.sqlite3')
    called=[]
    def publisher(*_args):
        called.append(1)
        raise TimeoutError('Unknown whether upload was completed')
    try:
        settings={'auto_publish':True,'platforms':['youtube']}
        assert publish_manifest('id',manifest,state,settings,remaining_clips=1,publisher=publisher)==(1,0)
        state.connection.execute('UPDATE posts SET updated_at=?',
            ((datetime.now(timezone.utc)-timedelta(days=90)).isoformat(),))
        state.connection.commit()
        assert publish_manifest('id',manifest,state,settings,remaining_clips=1,publisher=publisher)==(0,0)
        assert len(called)==1
        assert state.post_overview()['uncertain']==1
    finally:
        state.close()


def test_existing_database_migrates_attempt_column(tmp_path):
    import sqlite3
    db=tmp_path/'old.sqlite3'
    conn=sqlite3.connect(db)
    conn.execute('CREATE TABLE posts(video_id TEXT,clip_index INTEGER,platform TEXT,status TEXT,remote_id TEXT,error TEXT,updated_at TEXT,PRIMARY KEY(video_id,clip_index,platform))')
    conn.commit(); conn.close()
    state=State(db)
    try:
        assert 'attempts' in {r[1] for r in state.connection.execute('PRAGMA table_info(posts)')}
        assert state.claim_post('id',1,'youtube')
    finally:
        state.close()


def test_timer_uses_actual_config_path_and_no_install(tmp_path):
    config = tmp_path/'My Project'/'automation.json'
    config.parent.mkdir()
    config.write_text('{}')
    units = timer_units(config,every_hours=6,python='/usr/bin/python3')
    assert str(config) in units['clipforge.service']
    assert 'OnCalendar=*-*-* 00/6:00:00' in units['clipforge.timer']
    assert 'WorkingDirectory=' in units['clipforge.service']


def test_health_exposes_unresolved_and_setup_steps(tmp_path,monkeypatch):
    monkeypatch.delenv('YOUTUBE_API_KEY',raising=False)
    config={'_root':str(tmp_path),'rights_file':'missing.json',
            'automation':{'state_db':'state.sqlite3'},
            'publishing':{'auto_publish':False,'platforms':['youtube','instagram']}}
    result=assess(config)
    assert not result['ready_for_unattended_publishing_locally']
    assert any('authorized_sources.json' in step for step in result['setup_required'])
    assert len(result['manual_steps_that_cannot_be_automated']) >= 4


def test_concurrent_worker_refused(tmp_path):
    import pytest
    from clipforge.autopilot import exclusive_worker
    cfg={'_root': str(tmp_path), 'automation': {'state_db':'state.sqlite3'}}
    with exclusive_worker(cfg):
        with pytest.raises(RuntimeError, match='already running'):
            with exclusive_worker(cfg):
                pass
    with exclusive_worker(cfg):
        pass  # Lock released at end of cycle.


def test_pending_not_published_after_rights_revoked(tmp_path):
    from clipforge.autopilot import run_cycle
    from clipforge.discovery import Candidate
    source_id='11122233344'
    grants={'videos':{},'channels':{'UC_MY_CLIPS': {'permission_confirmed':True,
           'rights_basis':'Licensed for re-use','download_url':'https://example.com/clip.mp4'}}}
    rights_file=tmp_path/'rights.json'; rights_file.write_text(json.dumps(grants))
    mp4=tmp_path/'clip.mp4'; mp4.write_bytes(b'clip')
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'source_youtube_video_id': source_id,
        'source_channel_id':'UC_MY_CLIPS', 'rights_verified_from_config': True,
        'clips':[{'index':1,'file':str(mp4),'score':90,'title':'Clip',
                  'youtube_description':'Caption','instagram_caption':'Caption'}]}))
    cfg={'_root':str(tmp_path),'rights_file':'rights.json',
         'custom_links':{'enabled':False},'discovery':{},
         'automation':{'state_db':'state.sqlite3','max_videos_per_cycle':0},
         'publishing':{'auto_publish':True,'platforms':['youtube'], 'max_clips_per_cycle':1}}
    state=State(tmp_path/'state.sqlite3')
    state.claim_source(source_id,'Test video');state.finish_source(source_id,manifest);state.close()
    # Explicit video deny revokes channel-wide allow, old manifest cannot publish.
    grants['videos'][source_id]={'disabled':True}
    rights_file.write_text(json.dumps(grants))
    posts=[]
    class Discovery:
        def discover(self, _):return []
    result=run_cycle(cfg,discoverer=Discovery(),publisher=lambda *args: posts.append(args))
    assert result['uploads']==0 and not posts
