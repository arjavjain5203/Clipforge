"""Offline end-to-end source ranking -> render -> publish tests."""
import json
from pathlib import Path

from clipforge.autopilot import run_cycle, preview_video_selection
from clipforge.discovery import Candidate
from clipforge.state import State


def video(number, views):
    return Candidate(f'{number:011d}', f'Authorized long video {number}', 'UC_LICENSED',
                     'Licensed Creator', '2026-12-19T12:00:00Z', 300, views, 'youtube')


def replay(good):
    points=[{'start_time': i*5, 'end_time': (i+1)*5, 'value': .1 if good else .87}
            for i in range(60)]
    if good:
        for i in range(20, 25): points[i]['value']=1 if i==22 else .85
    return points


def config(tmp_path):
    (tmp_path/'rights.json').write_text(json.dumps({
        'videos': {}, 'channels': {'UC_LICENSED': {
            'permission_confirmed': True, 'rights_basis': 'Contract for reuse',
            'download_url': 'https://authorized.example/videos/{video_id}.mp4',
        }}}))
    return {'_root': str(tmp_path), 'rights_file': 'rights.json',
        'discovery': {},
        'video_selection': {'enabled': True, 'min_peak_prominence': .2,
                            'minimum_source_score': 35, 'diversify_channels': True},
        'automation': {'selection_mode': 'most_replayed', 'missing_heatmap': 'skip',
                       'max_heatmap_checks_per_cycle': 5, 'max_videos_per_cycle': 1,
                       'max_processing_attempts_per_cycle': 3,
                       'clips_per_video': 1, 'state_db': 'clips.sqlite3'},
        'publishing': {'auto_publish': True, 'platforms': ['youtube','instagram'],
                       'max_clips_per_cycle': 1}}


class Discovery:
    def discover(self, settings):
        return [video(1, 1_000_000), video(2, 5_000), video(3, 100_000)]


def get_heatmap(url):
    if url.endswith('00000000003'):
        return []
    return replay(good=url.endswith('00000000002'))


def fake_process(tmp_path, acquired):
    out = tmp_path / f'clip_{acquired.stem}'
    out.mkdir(exist_ok=True)
    mp4 = out / 'clip_01.mp4'
    mp4.write_bytes(b'test rendered mp4')
    manifest = out / 'manifest.json'
    manifest.write_text(json.dumps({'clips': [{
        'index': 1, 'file': str(mp4), 'score': 81, 'title': 'Most replayed',
        'youtube_description': 'Source credit', 'instagram_caption': 'Source credit',
    }]}))
    return manifest


def test_ranks_sources_before_acquiring_and_publishes(tmp_path):
    cfg=config(tmp_path)
    acquired=[]; posts=[]; heatmap_calls=[]
    def heatmap(url):
        heatmap_calls.append(url)
        return get_heatmap(url)
    def acquire(v, grant, root, downloads):
        acquired.append(v.video_id)
        dest=tmp_path / f'{v.video_id}.mp4'
        dest.write_bytes(b'fake video')
        return dest
    def process(file, out, **kwargs):
        assert kwargs['heatmap'] == replay(True)
        return fake_process(tmp_path, file)
    def publisher(platform, file, clip, settings):
        posts.append(platform)
        return f'id_{platform}'
    result=run_cycle(cfg,discoverer=Discovery(),heatmap_fetcher=heatmap,
                     acquirer=acquire,processor=process,publisher=publisher)
    assert result['discovered']==3 and result['authorized']==3
    assert result['heatmaps_checked']==3
    assert result['rejected_low_replay']==1
    assert result['skipped_no_heatmap']==1
    assert acquired==['00000000002']
    assert set(posts)=={'youtube','instagram'}
    manifest=json.loads((tmp_path/'clip_00000000002'/'manifest.json').read_text())
    assert manifest['automated_source_selection']['peak_prominence'] > .5
    assert manifest['automated_source_selection']['video_id']=='00000000002'
    with State(tmp_path/'clips.sqlite3').connection as conn:
        statuses=dict(conn.execute('select video_id,status from sources').fetchall())
    assert statuses=={'00000000001':'deferred_low_quality',
                      '00000000002':'processed','00000000003':'skipped_no_heatmap'}
    # Cooldown means no repeat metadata lookups of previously handled sources.
    again=run_cycle(cfg,discoverer=Discovery(),heatmap_fetcher=heatmap,
                    acquirer=acquire,processor=process,publisher=publisher)
    assert again['heatmaps_checked']==0 and again['processed']==0
    assert acquired==['00000000002'] and len(heatmap_calls)==3


def test_shortlist_preview_has_no_download_and_no_reserved_sources(tmp_path):
    cfg=config(tmp_path)
    result=preview_video_selection(cfg,top=5,discoverer=Discovery(),heatmap_fetcher=get_heatmap)
    assert result['shortlist'][0]['video_id']=='00000000002'
    assert result['checks']['rejected_low_replay']==1
    state=State(tmp_path/'clips.sqlite3')
    assert state.list_sources()==[]
    state.close()


def test_failed_top_candidate_falls_back_to_next_source(tmp_path):
    cfg=config(tmp_path)
    class TwoGood:
        def discover(self, settings):
            return [video(1, 50000),video(2, 2000)]
    acquired=[]
    def grab(v, grant, root, downloads):
        acquired.append(v.video_id)
        if v.video_id=='00000000001':
            raise RuntimeError('Temporary source download issue')
        p=tmp_path/f'{v.video_id}.mp4'; p.write_bytes(b'video'); return p
    result=run_cycle(cfg,discoverer=TwoGood(),heatmap_fetcher=lambda url: replay(True),
                     acquirer=grab,processor=lambda f,o,**kw: fake_process(tmp_path,f),
                     publisher=lambda *args: 'remote_id')
    assert result['processed']==1 and result['errors']==1
    assert acquired==['00000000001','00000000002']
