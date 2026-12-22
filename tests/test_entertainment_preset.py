import json
from pathlib import Path

from clipforge.autopilot import read_config
from clipforge.video_selection import passes_metadata
from clipforge.discovery import Candidate


def test_entertainment_preset_queries_language_and_safety():
    root = Path(__file__).resolve().parents[1]
    cfg = read_config(root / 'automation.example.json')
    queries = ' '.join(cfg['discovery']['queries']).lower()
    assert 'stand up' in queries
    assert 'entertainment' in queries
    assert 'hindi' in queries or 'hinglish' in queries
    assert 'python engineering' not in queries
    assert cfg['automation']['language'] is None
    assert cfg['automation']['selection_mode'] == 'most_replayed'
    assert cfg['automation']['min_seconds'] == 25
    assert cfg['automation']['max_seconds'] == 60
    assert cfg['publishing']['auto_publish'] is False


def test_preset_excludes_trailers_from_long_form_selection():
    root = Path(__file__).resolve().parents[1]
    cfg = json.loads((root / 'automation.example.json').read_text())
    video = Candidate('a'*11, 'Comedy Show Official Trailer', 'UC_A', 'Comedian',
                      '2026-12-01T10:00:00Z', 900, 10000, 'youtube')
    assert not passes_metadata(video, cfg['video_selection'])
