import json
import os
from pathlib import Path
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

from clipforge.acquisition import permission_for, download_youtube_with_permission
from clipforge.autopilot import run_cycle
from clipforge.discovery import Candidate, duration_from_iso
from clipforge.state import State


def video(i=1):
    return Candidate(
        video_id=f'{i:011d}', title=f'My long video {i}', channel_id='UC_MINE',
        channel_title='My Channel', published_at='2026-12-15T10:00:00Z',
        duration_seconds=900, views=50000, license='youtube',
    )


def rights():
    return {'permission_confirmed': True, 'rights_basis': 'Author owns all audiovisual rights',
            'youtube_download_with_permission': True,
            'youtube_permission_reference': 'Authorized usage grant on file'}


def test_permissions_fail_closed():
    assert permission_for(video(), {'videos':{},'channels':{}}) is None
    assert permission_for(video(), {'channels': {'UC_MINE': {'rights_basis': 'owner'}}, 'videos': {}}) is None
    assert permission_for(video(), {'channels': {'UC_MINE': rights()}, 'videos': {}})
    # Explicit per-video rejection overrides a channel allowlist.
    assert permission_for(video(), {'channels': {'UC_MINE': rights()}, 'videos': {
        video().video_id: {'disabled': True}}}) is None


def test_ytdlp_uses_discovered_url_without_manual_step(tmp_path, monkeypatch):
    calls=[]
    class FakeDL:
        def __init__(self, settings):
            calls.append(settings)
            self.settings=settings
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def download(self, urls):
            calls.append(urls)
            Path(self.settings['outtmpl'].replace('%(ext)s', 'mp4')).write_bytes(b'video content')
    monkeypatch.setitem(sys.modules, 'yt_dlp', types.SimpleNamespace(YoutubeDL=FakeDL))
    monkeypatch.setenv('CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED','yes')
    result = download_youtube_with_permission(video(), rights(), tmp_path/'downloads')
    assert result.exists() and result.name == video().video_id + '.mp4'
    assert calls[1] == [video().url]
    assert calls[0]['noplaylist'] is True
    # Cached input isn't downloaded again.
    assert download_youtube_with_permission(video(), rights(), tmp_path/'downloads') == result
    assert len(calls)==2


def test_ytdlp_denies_missing_authorization(tmp_path, monkeypatch):
    monkeypatch.delenv('CLIPFORGE_YOUTUBE_DOWNLOAD_AUTHORIZED', raising=False)
    with pytest.raises(PermissionError, match='YouTube Terms'):
        download_youtube_with_permission(video(), rights(), tmp_path/'downloads')


def test_youtube_duration_parser():
    assert duration_from_iso('PT1H2M3S') == 3723
    assert duration_from_iso('PT25M') == 1500
    assert duration_from_iso('P1DT1S') == 86401


def test_autopilot_finds_downloads_clips_and_posts_with_limits(tmp_path):
    rights_file=tmp_path/'rights.json'
    rights_file.write_text(json.dumps({'videos': {}, 'channels': {'UC_MINE':rights()}}))
    config={
        '_root':str(tmp_path), 'rights_file':'rights.json', 'discovery':{},
        'automation':{'state_db':'state.sqlite3','max_videos_per_cycle':1, 'clips_per_video':2},
        'publishing':{'platforms':['youtube','instagram'], 'auto_publish':True,
                      'minimum_clip_score':40, 'max_clips_per_cycle':1},
    }
    class Discovery:
        def discover(self, settings):
            return [video(1),video(2),video(3)]
    calls={'sources':[], 'posts':[]}
    def acquire(v, grant, root, downloads):
        calls['sources'].append(v.video_id)
        return tmp_path/f'{v.video_id}.mp4'
    def process(source, out, **kwargs):
        output=tmp_path/source.stem
        output.mkdir()
        clips=[]
        for index in (1,2):
            mp4=output/f'clip_{index:02d}.mp4'
            mp4.write_bytes(b'video')
            clips.append({'index':index,'file':str(mp4),'score':70 if index==1 else 60,
                          'title':'some title','youtube_description':'caption #Shorts',
                          'instagram_caption':'caption #Reels'})
        manifest=output/'manifest.json'
        manifest.write_text(json.dumps({'clips':clips}))
        return manifest
    def publish(platform, path, clip, settings):
        calls['posts'].append((platform, clip['index'],str(path)))
        return f'{platform}-remote'
    one=run_cycle(config,discoverer=Discovery(),acquirer=acquire,processor=process,publisher=publish)
    assert one['discovered']==3 and one['authorized']==3
    assert one['processed']==1 and one['uploads']==2
    assert len(calls['sources'])==1 and len(calls['posts'])==2
    manifest=json.loads((tmp_path/video().video_id/'manifest.json').read_text())
    assert manifest['source_youtube_url']==video().url
    assert 'Original:' in manifest['clips'][0]['instagram_caption']
    assert not manifest['clips'][1].get('published')
    # Next cycle publishes the second clip from source #1, and processes source #2,
    # but does not exceed the configured one-clip per-cycle posting budget.
    two=run_cycle(config,discoverer=Discovery(),acquirer=acquire,processor=process,publisher=publish)
    assert two['processed']==1 and two['uploads']==2
    assert len(calls['sources'])==2
    assert len(calls['posts'])==4
    # Subsequent cycles never repost the same source+clip+platform combination.
    three=run_cycle(config,discoverer=Discovery(),acquirer=acquire,processor=process,publisher=publish)
    assert three['processed']==1 and three['uploads']==2


def test_failed_source_is_retryable_after_cooldown(tmp_path):
    state=State(tmp_path/'queue.sqlite3')
    try:
        assert state.claim_source('12345678901','A')
        state.fail_source('12345678901',ValueError('temporary'))
        assert not state.claim_source('12345678901','A',retry_after_hours=24)
        state.connection.execute('UPDATE sources SET updated_at=?',(
            (datetime.now(timezone.utc)-timedelta(hours=25)).isoformat(),))
        state.connection.commit()
        assert state.claim_source('12345678901','A',retry_after_hours=24)
    finally:
        state.close()
