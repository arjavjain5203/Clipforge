from __future__ import annotations
import json
import time
from pathlib import Path
from clipforge.core import process_video

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


def watch_folder(input_dir: Path, output_dir: Path, *, every: int = 60,
                 once: bool = False, **process_kwargs):
    """Poll a drop folder. Never publishes; generated clips require approval."""
    if every < 3:
        raise ValueError("Poll interval must be >= 3 seconds")
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    state_file = output_dir / ".processed_sources.json"
    try:
        done = json.loads(state_file.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        done = {}
    while True:
        for path in sorted(input_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            stat = path.stat()
            if time.time() - stat.st_mtime < 3:
                continue  # avoid processing files still being copied
            marker = f"{stat.st_size}:{stat.st_mtime_ns}"
            if done.get(str(path.resolve())) == marker:
                continue
            try:
                process_video(path, output_dir, **process_kwargs)
            except Exception as exc:
                print(f"Error processing {path}: {exc}")
                continue
            done[str(path.resolve())] = marker
            tmp = state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(done, indent=2), encoding="utf-8")
            tmp.replace(state_file)
        if once:
            return
        time.sleep(every)
