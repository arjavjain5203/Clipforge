"""Offline Gemini metadata tests: no network, no tokens, no real posting."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from clipforge.autopilot import enrich_gemini_metadata, publishing_preflight, run_cycle
from clipforge.discovery import Candidate
from clipforge.metadata import PostCopy, generate_post_copy, with_attribution


def source() -> Candidate:
    return Candidate('00000000001', 'Hindi Standup Crowd Work', 'UC_PERMITTED',
                     'Original Comedian', '2026-12-20T12:00:00Z', 600, 10000, 'youtube')


def grant() -> dict:
    return {'permission_confirmed': True, 'rights_basis': 'Contract with creator',
            'credit_name': 'Original Comedian', 'license_label': 'Licensed clip'}


def good_copy() -> PostCopy:
    return PostCopy('When the crowd answers back 😂',
                    'The comeback caught everyone off guard!',
                    'That crowd response was unexpected 😂',
                    ('#StandUpComedy', '#Shorts'), ('#ComedyReels', '#Reels'))


def build_manifest(tmp_path, *, excerpt='Bhai tum toh kamaal karte ho, audience se funny baat!'):
    output = tmp_path/'output'
    output.mkdir(exist_ok=True)
    video = output/'clip_01.mp4'
    video.write_bytes(b'mp4 placeholder')
    manifest = output/'manifest.json'
    manifest.write_text(json.dumps({'clips':[{'index':1, 'file':str(video), 'score':90,
        'excerpt':excerpt,'title':'Transcript title',
        'youtube_description':'Template from speech #Shorts',
        'instagram_caption':'Template from speech #Reels'}]}),encoding='utf-8')
    return manifest


def test_gemini_output_uses_exact_clip_excerpt_and_different_copy(tmp_path, monkeypatch):
    monkeypatch.setenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
    manifest = build_manifest(tmp_path)
    seen = {}
    def generator(**kwargs):
        seen.update(kwargs)
        return good_copy()
    enrich_gemini_metadata(manifest, source(), grant(),
                           {'enabled':True, 'temperature':0.3}, generator=generator)
    item = json.loads(manifest.read_text())['clips'][0]
    assert seen['excerpt'].startswith('Bhai tum')
    assert seen['temperature'] == 0.3
    assert item['title'] == 'When the crowd answers back 😂'
    assert 'The comeback' in item['youtube_description']
    assert 'That crowd response' in item['instagram_caption']
    assert '#Shorts' in item['youtube_description']
    assert '#Reels' in item['instagram_caption']
    for field in ('youtube_description','instagram_caption'):
        assert item[field].count('Original: https://www.youtube.com/watch?v=00000000001') == 1
        assert 'License: Licensed clip' in item[field]
    assert item['metadata_generation'] == {'provider':'gemini', 'status':'generated','model':'gemini-3.5-flash-lite'}


def test_fallback_when_provider_errors_preserves_original(tmp_path):
    manifest = build_manifest(tmp_path)
    def fail(**kwargs):
        raise TimeoutError('upstream timeout')
    enrich_gemini_metadata(manifest, source(), grant(),
                           {'enabled':True, 'on_error':'fallback'}, generator=fail)
    item=json.loads(manifest.read_text())['clips'][0]
    assert item['title']=='Transcript title'
    assert item['metadata_generation']['status']=='fallback'
    assert 'Template from speech #Shorts' in item['youtube_description']


def test_default_policy_falls_back_and_retains_attached_credit(tmp_path):
    from clipforge.autopilot import attach_credit
    manifest = build_manifest(tmp_path)
    attach_credit(manifest, source(), grant())
    before = json.loads(manifest.read_text())['clips'][0]

    def fail(**kwargs):
        raise TimeoutError('Gemini request timed out')

    enrich_gemini_metadata(manifest, source(), grant(),
                           {'enabled': True}, generator=fail)
    item = json.loads(manifest.read_text())['clips'][0]
    assert item['metadata_generation']['status'] == 'fallback'
    assert item['title'] == before['title']
    assert item['youtube_description'] == before['youtube_description']
    assert item['instagram_caption'] == before['instagram_caption']
    assert 'Original: https://www.youtube.com/watch?v=00000000001' in item['youtube_description']


def test_stop_policy_does_not_publish_when_provider_errors(tmp_path):
    manifest=build_manifest(tmp_path)
    def fail(**kwargs):
        raise ConnectionError('Gemini service unavailable')
    with pytest.raises(RuntimeError,match='no clip will be auto-published'):
        enrich_gemini_metadata(manifest,source(),grant(),
                               {'enabled':True, 'on_error':'stop'}, generator=fail)
    assert json.loads(manifest.read_text())['clips'][0]['metadata_generation']['status']=='error'


def test_metadata_preflight_requires_api_key_before_auto_post(tmp_path,monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    config={'_root':str(tmp_path), 'publishing':{'auto_publish':True,'platforms':[]},
            'metadata':{'enabled':True, 'provider':'gemini', 'on_error':'stop'}}
    assert any('GEMINI_API_KEY' in e for e in publishing_preflight(config))
    config['metadata']['on_error']='fallback'
    assert not publishing_preflight(config)


def test_gemini_parser_and_prompt_request_json(monkeypatch):
    import clipforge.metadata as md
    monkeypatch.setenv('GEMINI_API_KEY','test-secret')
    monkeypatch.setenv('GEMINI_MODEL','gemini-3.5-flash-lite')
    seen={}
    def mocked(prompt, **kwargs):
        seen['prompt']=prompt
        seen.update(kwargs)
        return {
            'youtube_title':'This joke 😂',
            'youtube_description':'Listen to this.',
            'instagram_caption':'Was not expecting that punchline.',
            'youtube_hashtags':['#Shorts','standupcomedy','#Shorts','#okay!',99],
            'instagram_hashtags':['#Reels','#Comedy'],
        }
    monkeypatch.setattr(md,'_gemini_payload', mocked)
    result=generate_post_copy(excerpt='Sun bhai, this is a joke',source_title='Recorded Live Show',
                              creator='Original Comedian')
    assert seen['api_key']=='test-secret'
    assert seen['model']=='gemini-3.5-flash-lite'
    assert 'Sun bhai' in seen['prompt']
    assert 'Recorded Live Show' in seen['prompt']
    assert result.youtube_hashtags==('#Shorts','#standupcomedy','#okay')
    assert result.instagram_hashtags==('#Reels','#Comedy')
    assert 'test-secret' not in seen['prompt']


def test_original_credit_survives_caption_limit():
    credit='Source: Licensed original by its creator\nOriginal: https://youtube.com/watch?v=abcd'
    result=with_attribution('Funny ' * 800,credit,max_chars=2200)
    assert len(result)<=2200
    assert result.endswith(credit)


def test_integration_gemini_runs_after_render_before_publishing(tmp_path, monkeypatch):
    from clipforge import metadata
    rights={'videos':{}, 'channels':{'UC_PERMITTED':{
        **grant(), 'local_file':'masters/clip.mp4'}}}
    (tmp_path/'rights.json').write_text(json.dumps(rights))
    cfg={
       '_root':str(tmp_path), 'rights_file':'rights.json',
       'custom_links':{'enabled':False},'discovery':{},
       'video_selection':{'enabled':False},
       'metadata':{'enabled':True,'provider':'gemini','on_error':'stop'},
       'automation':{'state_db':'state.sqlite3','max_videos_per_cycle':1,'clips_per_video':1},
       'publishing':{'auto_publish':True,'platforms':['youtube','instagram'],
                     'max_clips_per_cycle':1,'minimum_clip_score':40},
    }
    monkeypatch.setenv('GEMINI_API_KEY','test-key')
    monkeypatch.setattr(metadata,'generate_post_copy',lambda **kwargs: good_copy())
    class Discovery:
        def discover(self,_):return [source()]
    def acquirer(video, grant, root, output):
        return tmp_path/'input_video.mp4'
    def processor(_source,_dest,**kwargs):
        return build_manifest(tmp_path)
    published=[]
    def publisher(platform,_video,clip,_settings):
        assert clip['metadata_generation']['status']=='generated'
        assert clip['title']==good_copy().youtube_title
        assert 'Original Comedian' in clip['youtube_description']
        published.append(platform)
        return f'{platform}_post_001'
    outcome=run_cycle(cfg,discoverer=Discovery(),acquirer=acquirer,
                      processor=processor,publisher=publisher)
    assert outcome['processed']==1 and outcome['uploads']==2
    assert set(published)=={'youtube','instagram'}


def test_old_manifest_cannot_autopublish_without_gemini_caption(tmp_path):
    from clipforge.autopilot import publish_manifest
    from clipforge.state import State
    manifest=build_manifest(tmp_path)
    state=State(tmp_path/'state.sqlite3')
    calls=[]
    try:
        attempted, posted=publish_manifest(
            '00000000001',manifest,state,
            {'auto_publish':True,'platforms':['youtube','instagram'],
             'require_gemini_metadata':True,'max_clips_per_cycle':1},
            remaining_clips=1,
            publisher=lambda *args: calls.append(args) or 'id')
        assert (attempted,posted)==(0,0)
        assert not calls
        assert state.list_posts()==[]
    finally:
        state.close()
