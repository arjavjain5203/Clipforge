from datetime import datetime, timezone
import json
from clipforge.video_selection import rank_sources, score_source, diversify, passes_metadata
from clipforge.discovery import Candidate

NOW = datetime(2026,12,21,tzinfo=timezone.utc)

def candidate(i, views=15000, channel='authorized_channel'):
    return Candidate(f'{i:011d}',f'Interesting podcast {i}', channel, 'Channel',
                     '2026-12-18T12:00:00Z', 300, views, 'youtube')

def patterned(strong=True):
    bins=[{'start_time':i*5, 'end_time':(i+1)*5, 'value':.1} for i in range(60)]
    if strong:
        for j in range(19,26): bins[j]['value'] = .84 if j!=22 else 1.0
    else:
        for j in range(60): bins[j]['value'] = .9
    return bins

def test_replay_prominence_beats_raw_views():
    high_views=candidate(1,views=1000000)
    real_peak=candidate(2,views=5000)
    fetched={high_views.url:patterned(False),real_peak.url:patterned(True)}
    ranked,stats=rank_sources([(high_views,{}),(real_peak,{})],settings={},fetcher=fetched.get,now=NOW)
    assert [r.video.video_id for r in ranked]==[real_peak.video_id]
    assert stats['rejected_low_replay']==1

def test_peak_replay_rank_and_preview_metadata():
    r=score_source(candidate(1),{},patterned(),now=NOW)
    assert r.peak_time==112.5
    assert r.peak_prominence>.5
    assert 0<r.score<100
    assert r.report()['url'].endswith(candidate(1).video_id)
    assert 'Peak at' in r.reason

def test_missing_heatmap_skipped_and_capped():
    calls=[]; rejects=[]
    def fetch(url): calls.append(url); return []
    ranked, stats=rank_sources([(candidate(i),{}) for i in range(1,8)],
        settings={},fetcher=fetch,max_checks=3,on_reject=lambda v,reason: rejects.append(v.video_id))
    assert ranked==[] and len(calls)==3 and len(rejects)==3
    assert stats['rejected_no_heatmap']==3

def test_metadata_exclusions_are_safe():
    v=candidate(1)
    assert passes_metadata(v, {'exclude_title_patterns':['shorts', r'podcast\s+1']}) is False
    assert passes_metadata(v, {'exclude_channel_ids':['authorized_channel']}) is False

def test_different_channels_preferred_as_second_pick():
    a=score_source(candidate(1,channel='A'), {}, patterned(),now=NOW)
    b=score_source(candidate(2,channel='A'), {}, patterned(),now=NOW)
    c=score_source(candidate(3,channel='B'), {}, patterned(),now=NOW)
    ordered=diversify([a,b,c],channel_penalty=12.)
    assert ordered[0].video.channel_id=='B'
    assert ordered[1].video.channel_id=='A'
