import shutil
import subprocess
import pytest
from clipforge.models import Clip, Word
from clipforge.render import render_clip, duration_seconds


@pytest.mark.parametrize("style", ["blur", "crop"])
def test_ffmpeg_can_render_portrait_mp4(tmp_path, style):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg not installed")
    source = tmp_path / "source.mp4"
    proc = subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "3",
        "-c:v", "libx264", "-c:a", "aac", str(source),
    ], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    dest = tmp_path / f"{style}.mp4"
    render_clip(source, dest, Clip(0, 2.0, 80, ("test",), "Hello"),
                [Word(0.3, 0.9, "Hello"), Word(1.0, 1.8, "world!")],
                style=style, width=360, height=640)
    assert dest.exists() and dest.stat().st_size > 1000
    assert 1.8 <= duration_seconds(dest) <= 2.2
