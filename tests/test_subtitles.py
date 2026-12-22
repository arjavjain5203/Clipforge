from clipforge.models import Word
from clipforge.subtitles import ass_time, ass_for_clip


def test_ass_time_and_clip_relative(tmp_path):
    assert ass_time(61.2) == '0:01:01.20'
    path = tmp_path / "out.ass"
    ass_for_clip([Word(23.1, 23.6, "Hello"), Word(23.6, 24.0, "world!")], 20, 40, path)
    txt = path.read_text()
    assert 'Dialogue: 0,0:00:03.10,0:00:04.00' in txt
    assert 'Hello world!' in txt
