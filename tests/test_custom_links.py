import json
from pathlib import Path

import pytest

from clipforge.autopilot import run_cycle
from clipforge.custom_links import add_links, load_links, parse_youtube_url, remove_link
from clipforge.discovery import Candidate, YouTubeDiscovery
from clipforge.state import State


def video(num):
    return Candidate(video_id=f'{num:011d}', title=f'Standup {num}',
                     channel_id='UC_RIGHTS', channel_title='Licensed Comedian',
                     published_at='2026-12-05T00:00:00Z',
                     duration_seconds=1200, views=10000, license='youtube')


def url(num):
    return video(num).url


@pytest.mark.parametrize('link', [
    'https://www.youtube.com/watch?v=00000000001',
    'https://youtu.be/00000000001?t=12',
    'https://youtube.com/shorts/00000000001',
    'https://m.youtube.com/live/00000000001',
    'https://www.youtube-nocookie.com/embed/00000000001',
])
def test_normalize_urls(link):
    assert parse_youtube_url(link) == ('00000000001', url(1))


@pytest.mark.parametrize('link', [
    'http://youtube.com/watch?v=00000000001',
    'https://notyoutube.com/watch?v=00000000001',
    'https://youtube.com/playlist?list=12345',
    'https://youtube.com/watch?v=not-an-id',
    'https://youtube.com/channel/00000000001',
    'https://youtube.com/watch?v=00000000001&v=00000000002',
    'file:///etc/passwd',
])
def test_reject_untrusted_urls(link):
    with pytest.raises(ValueError):
        parse_youtube_url(link)


def test_queue_add_dedupe_fifo_and_remove(tmp_path):
    path = tmp_path/'links.json'
    records, count = add_links(path,[url(1), url(2), 'https://youtu.be/00000000001'])
    assert count == 2
    assert [r['video_id'] for r in records] == ['00000000001', '00000000002']
    raw = json.loads(path.read_text())
    assert len(raw['urls']) == 2
    before = path.read_text()
    with pytest.raises(ValueError):
        add_links(path,[url(3),'https://evil.invalid/watch?v=00000000001'])
    assert path.read_text() == before
    assert remove_link(path, '00000000001')
    assert not remove_link(path, '00000000001')
    assert [r['video_id'] for r in load_links(path)] == ['00000000002']


def setup(tmp_path, links=(1,2), permitted=(1,2,3), *, no_heatmap='transcript'):
    rights = {'channels':{}, 'videos':{video(i).video_id:{
        'permission_confirmed':True, 'rights_basis':'Licensed by author',
        'local_file':f'masters/{i}.mp4'} for i in permitted}}
    (tmp_path/'rights.json').write_text(json.dumps(rights))
    add_links(tmp_path/'custom.json',[url(i) for i in links])
    return {
        '_root':str(tmp_path), 'rights_file':'rights.json',
        'custom_links':{'enabled':True,'file':'custom.json', 'missing_heatmap':no_heatmap},
        'automation':{'state_db':'state.sqlite3','max_videos_per_cycle':1,
                      'max_processing_attempts_per_cycle':3,'clips_per_video':1,
                      'selection_mode':'most_replayed','missing_heatmap':'skip'},
        'publishing':{'platforms':['youtube','instagram'], 'auto_publish':True,
                      'minimum_clip_score':40,'max_clips_per_cycle':1},
        'video_selection':{'enabled':False},
    }


def fake_process(tmp_path, file, **kwargs):
    sub = tmp_path / ('rendered_' + file.stem)
    sub.mkdir(exist_ok=True)
    clip = sub/'clip_01.mp4'
    clip.write_bytes(b'mp4')
    manifest = sub/'manifest.json'
    manifest.write_text(json.dumps({'clips':[{'index':1, 'file':str(clip), 'score':90,
        'title':'Test standup highlight', 'youtube_description':'source', 'instagram_caption':'source'}]}))
    return manifest


class Discovery:
    def __init__(self):
        self.lookup_ids = []
        self.searches = 0
    def lookup(self, ids):
        self.lookup_ids.append(ids)
        return [video(int(x)) for x in ids]
    def discover(self, _settings):
        self.searches += 1
        return [video(3)]


def run_fixture(cfg, discovery, calls):
    root=Path(cfg['_root'])
    def acquire(v, grant, root, downloads):
        calls.append(v.video_id)
        target=Path(cfg['_root'])/(v.video_id + '.mp4')
        target.write_bytes(b'fake video')
        return target
    def process(file, out, **kwargs):
        assert kwargs['selection_mode'] == 'most_replayed'
        assert kwargs['missing_heatmap'] == 'transcript' if file.stem in ('00000000001','00000000002') else True
        return fake_process(root,file,**kwargs)
    return run_cycle(cfg,discoverer=discovery, acquirer=acquire, processor=process,
                     publisher=lambda *args: 'pub-id', heatmap_fetcher=lambda _: [])


def test_custom_priority_processes_all_before_general_search(tmp_path):
    cfg=setup(tmp_path)
    d=Discovery(); downloaded=[]
    first=run_fixture(cfg,d,downloaded)
    assert first['processed']==1 and first['custom_processed']==1
    assert first['discovery_used'] is False
    assert d.searches==0 and downloaded==['00000000001']
    manifest=json.loads((tmp_path/'rendered_00000000001'/'manifest.json').read_text())
    assert manifest['automated_source_selection']['source_priority']=='custom_link'
    second=run_fixture(cfg,d,downloaded)
    assert second['custom_processed']==1 and d.searches==0
    assert downloaded==['00000000001','00000000002']
    third=run_fixture(cfg,d,downloaded)
    assert third['custom_processed']==0 and d.searches==1
    # General source had no heatmap, so skip according to the ordinary policy.
    assert downloaded==['00000000001','00000000002']


def test_unpermitted_link_does_not_block_general_discovery(tmp_path):
    cfg=setup(tmp_path,links=(1,),permitted=(3,))
    d=Discovery(); calls=[]
    outcome=run_fixture(cfg,d,calls)
    assert outcome['custom_rejected_rights']==1
    assert outcome['discovery_used'] is True
    assert d.searches==1
    assert calls == []


def test_missing_custom_heatmap_can_be_configured_to_skip(tmp_path):
    cfg=setup(tmp_path,links=(1,),permitted=(1,),no_heatmap='skip')
    d=Discovery(); calls=[]
    result=run_fixture(cfg,d,calls)
    assert result['skipped_no_heatmap'] >= 1
    assert result['processed']==0 and d.searches==1
    assert calls == []
    state=State(tmp_path/'state.sqlite3')
    assert state.list_sources()[0][2] == 'skipped_no_heatmap'
    state.close()


def test_dry_run_uses_custom_first(tmp_path):
    cfg=setup(tmp_path,links=(1,),permitted=(1,))
    d=Discovery()
    outcome=run_cycle(cfg,dry_run=True,discoverer=d, publisher=lambda *args:'unused')
    assert outcome['custom_queued']==1 and d.searches==0


def test_lookup_video_ids_does_not_apply_discovery_min_view_filter():
    d=YouTubeDiscovery('fake-key')
    def fake_request(endpoint, **params):
        assert endpoint=='videos'
        assert params['id']=='00000000001,00000000002'
        return {'items':[{'id':'00000000002','snippet':{'title':'Comedy 2'},
                'contentDetails':{'duration':'PT45S'},'statistics':{'viewCount':'2'}},
                {'id':'00000000001','snippet':{'title':'Comedy 1'},
                'contentDetails':{'duration':'PT9M'},'statistics':{'viewCount':'1'}}]}
    d._request=fake_request
    result=d.lookup(['00000000001','00000000002'])
    assert [v.video_id for v in result] == ['00000000001','00000000002']
    assert result[0].views==1


def test_custom_batches_rotate_so_later_entries_are_not_starved(tmp_path):
    cfg=setup(tmp_path,links=(1,2),permitted=(2,3))
    cfg['custom_links']['max_lookups_per_cycle']=1
    d=Discovery(); acquired=[]
    first=run_fixture(cfg,d,acquired)
    assert first['custom_rejected_rights']==1
    assert first['discovery_used'] is False
    second=run_fixture(cfg,d,acquired)
    assert second['custom_processed']==1
    assert acquired == ['00000000002']
    assert d.searches == 0
