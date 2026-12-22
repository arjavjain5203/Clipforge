"""Offline tests for Most Replayed extraction, selection, and unattended flow."""
import json
from pathlib import Path
import sys
import types

import pytest

from clipforge.replay import (fetch_youtube_heatmap, normalize_heatmap,
                              select_most_replayed)
from clipforge.models import Segment
from clipforge.autopilot import run_cycle
from clipforge.discovery import Candidate
from clipforge.state import State
from clipforge.publishers import check_youtube_channel


def bins():
    # A low-interest conversation, a highly replayed scene at 110s,
    # and a different, moderately replayed one at 205s.
    result = [{'start_time': i * 5, 'end_time': (i + 1) * 5, 'value': .1}
              for i in range(60)]
    for i in range(20, 25):
        result[i]['value'] = .95 if i == 22 else .8
    for i in range(39, 44):
        result[i]['value'] = .9 if i == 41 else .72
    return result


def test_normalization_rejects_nonfinite_and_malformed():
    points = normalize_heatmap([
        {'start_time': 0, 'end_time': 5, 'value': 1.2},
        {'start_time': 5, 'end_time': 5, 'value': .7},
        {'start_time': 5, 'end_time': 12, 'value': float('nan')},
        {'start_time': -2, 'end_time': 3, 'value': -1},
        {'start_time': 10, 'value': 1},
    ], video_duration=9)
    assert len(points) == 2
    assert [p.value for p in points] == [0, 1]


def test_heatmap_metadata_does_not_download(monkeypatch):
    calls = []
    class FakeDL:
        def __init__(self, opts):
            assert opts['skip_download'] and opts['noplaylist']
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def extract_info(self, url, download):
            assert download is False
            calls.append(url)
            return {'duration': 300, 'heatmap': bins()}
    monkeypatch.setitem(sys.modules, 'yt_dlp', types.SimpleNamespace(YoutubeDL=FakeDL))
    result = fetch_youtube_heatmap('https://www.youtube.com/watch?v=AAAAAAAAAAA')
    assert len(result) == 60
    assert calls == ['https://www.youtube.com/watch?v=AAAAAAAAAAA']


def test_first_clip_contains_the_strongest_replayed_peak():
    # Transcript intentionally more exciting in a LOW replay area.
    segments = [Segment(i * 5., (i + 1) * 5.,
                        'Why is this the biggest secret? This is a fantastic mistake!'
                        if 10 <= i < 15 else 'We talked about normal information.')
                for i in range(60)]
    chosen = select_most_replayed(segments, bins(), duration=300, count=1)
    assert len(chosen) == 1
    assert chosen[0].start <= 112.5 <= chosen[0].end
    assert 'most replayed peak' in chosen[0].reasons[0]
    assert chosen[0].score > 70


def test_multiple_clips_are_separate_peaks():
    segs = [Segment(i*5, (i+1)*5, 'A complete sentence of speech.') for i in range(60)]
    chosen = select_most_replayed(segs, bins(), duration=300, count=2)
    assert len(chosen) == 2
    assert any(c.start <= 112.5 <= c.end for c in chosen)
    assert any(c.start <= 207.5 <= c.end for c in chosen)
    overlap = max(0, min(chosen[0].end, chosen[1].end) - max(chosen[0].start, chosen[1].start))
    assert overlap == 0


def test_silent_video_still_uses_replay():
    clips = select_most_replayed([], bins(), duration=300, count=1)
    assert clips and clips[0].start <= 112.5 <= clips[0].end
    assert clips[0].excerpt == ''


def test_missing_heatmap_does_not_create_an_arbitrary_clip():
    assert select_most_replayed([Segment(0, 30, 'Amazing speech')], [], duration=100) == []


def _candidate(number):
    return Candidate(video_id=f'{number:011d}', title='Authorized video',
                     channel_id='UC_LICENSED', channel_title='Licensed Creator',
                     published_at='2026-12-20T10:00:00Z', duration_seconds=300,
                     views=30000, license='youtube')


def test_autopilot_skips_missing_heatmap_then_posts_strongest(tmp_path):
    (tmp_path / 'rights.json').write_text(json.dumps({
        'channels': {'UC_LICENSED': {'permission_confirmed': True, 'rights_basis': 'Rights holder license'}},
        'videos': {},
    }))
    config = {
        '_root': str(tmp_path), 'rights_file': 'rights.json', 'discovery': {},
        'automation': {'selection_mode': 'most_replayed', 'missing_heatmap': 'skip',
                       'max_heatmap_checks_per_cycle': 3, 'max_videos_per_cycle': 1,
                       'clips_per_video': 1, 'state_db': 'test.sqlite3'},
        'publishing': {'platforms': ['youtube', 'instagram'], 'auto_publish': True,
                       'minimum_clip_score': 40, 'max_clips_per_cycle': 1},
    }
    class Discover:
        def discover(self, settings): return [_candidate(1), _candidate(2)]
    events = []
    def get_heatmap(url):
        events.append(('heatmap', url))
        return [] if '00000000001' in url else bins()
    def acquire(v, grant, root, downloads):
        events.append(('acquire', v.video_id))
        p = tmp_path / f'{v.video_id}.mp4'
        p.write_bytes(b'video master')
        return p
    def process(src, output, **kwargs):
        assert kwargs['selection_mode'] == 'most_replayed'
        selected = select_most_replayed([], kwargs['heatmap'], duration=300, count=1)
        assert selected[0].start <= 112.5 <= selected[0].end
        out = tmp_path/'clips'
        out.mkdir(exist_ok=True)
        mp4 = out/'clip_01.mp4'
        mp4.write_bytes(b'short clip')
        manifest = out/'manifest.json'
        manifest.write_text(json.dumps({'clips': [{
            **selected[0].to_dict(), 'index': 1, 'file': str(mp4),
            'title': 'Replay highlight', 'youtube_description': 'source',
            'instagram_caption': 'source',
        }]}))
        return manifest
    def publish(platform, path, clip, settings):
        events.append(('published', platform))
        return platform + '-id'
    outcome = run_cycle(config, discoverer=Discover(), heatmap_fetcher=get_heatmap,
                        acquirer=acquire, processor=process, publisher=publish)
    assert outcome['skipped_no_heatmap'] == 1
    assert outcome['processed'] == 1
    assert outcome['uploads'] == 2
    assert [e[1] for e in events if e[0] == 'acquire'] == ['00000000002']
    state = State(tmp_path/'test.sqlite3')
    try:
        rows = {row[0]: row[2] for row in state.list_sources()}
        assert rows['00000000001'] == 'skipped_no_heatmap'
        assert rows['00000000002'] == 'processed'
    finally:
        state.close()


def test_youtube_destination_guard(monkeypatch):
    monkeypatch.setenv('YOUTUBE_TARGET_CHANNEL_ID', 'UC_CLIPPER')
    class Channels:
        def list(self, **kwargs):
            assert kwargs == {'part': 'id,snippet', 'mine': True}
            return self
        def execute(self):
            return {'items': [{'id': 'UC_PERSONAL', 'snippet': {'title': 'Personal'}}]}
    class FakeService:
        def channels(self): return Channels()
    with pytest.raises(RuntimeError, match='Wrong YouTube destination'):
        check_youtube_channel(FakeService())


def test_core_manifest_records_replay_peak(tmp_path, monkeypatch):
    from clipforge import core
    src = tmp_path/'test_source.mp4'
    src.write_bytes(b'fake_source')
    monkeypatch.setattr(core, 'duration_seconds', lambda p: 300)
    segs = [Segment(i*5, (i+1)*5, 'A complete narrative sentence about this topic.') for i in range(60)]
    monkeypatch.setattr(core, 'transcribe_video', lambda *a, **kw: (segs, []))
    def fake_render(source, output, clip, words, **options):
        assert clip.start <= 112.5 <= clip.end
        Path(output).write_bytes(b'rendered')
    monkeypatch.setattr(core, 'render_clip', fake_render)
    manifest_path = core.process_video(
        src, tmp_path/'output', count=1, min_seconds=20, max_seconds=45,
        selection_mode='most_replayed', heatmap=bins())
    manifest = json.loads(manifest_path.read_text())
    assert manifest['clip_selection'] == 'most_replayed_heatmap'
    assert manifest['replay_heatmap_available'] is True
    assert manifest['clips'][0]['replay_peak_intensity'] == .95
    assert manifest['clips'][0]['replay_peak_time'] == 112.5
    assert manifest['clips'][0]['file'].endswith('clip_01.mp4')


def test_core_rejects_missing_heatmap_in_replay_mode(tmp_path, monkeypatch):
    from clipforge import core
    video = tmp_path/'source.mp4'
    video.write_bytes(b'fake')
    monkeypatch.setattr(core, 'duration_seconds', lambda *a: 300)
    monkeypatch.setattr(core, 'transcribe_video', lambda *a, **kw: ([Segment(0, 30, 'Why is this interesting?')], []))
    with pytest.raises(RuntimeError, match='Most Replayed data unavailable'):
        core.process_video(video, tmp_path/'out', selection_mode='most_replayed', heatmap=[])
