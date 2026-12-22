from clipforge.models import Segment
from clipforge.selection import rank_window, select_clips


def test_ranking_favors_hooks():
    plain = [Segment(0, 30, "We are talking about a few things in our program today.")]
    hooks = [Segment(0, 30, "Why is this the biggest mistake? Here's how to avoid the problem! What if you change it?")]
    assert rank_window(hooks, 0, 30).score > rank_window(plain, 0, 30).score


def test_selection_nonoverlap():
    pieces = [Segment(i*10, (i+1)*10, f"How to solve this important problem? This is the secret reason number {i}.") for i in range(12)]
    selected = select_clips(pieces, count=3, min_seconds=20, max_seconds=30)
    assert 1 <= len(selected) <= 3
    for c in selected:
        assert 19.8 <= c.end - c.start <= 30.2
    for i, a in enumerate(selected):
        for b in selected[i+1:]:
            overlap = max(0, min(a.end,b.end)-max(a.start,b.start))
            assert overlap / min(a.end-a.start,b.end-b.start) <= 0.151


def test_no_speech_and_invalid_args():
    assert select_clips([], count=3) == []
    import pytest
    with pytest.raises(ValueError):
        select_clips([Segment(0,3,"x")], min_seconds=40, max_seconds=20)
