"""Local-only Custom Video Links page; never collects account passwords/tokens."""
from __future__ import annotations

from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
from urllib.parse import parse_qs
import webbrowser

from clipforge.custom_links import add_links, custom_queue_path, load_links, remove_link
from clipforge.autopilot import workspace_path
from clipforge.state import State


def serve(config: dict, *, port: int = 8765, open_browser: bool = True) -> None:
    if not (1024 <= port <= 65535):
        raise ValueError("Port must be between 1024 and 65535")
    token = secrets.token_urlsafe(32)
    root = Path(config["_root"])
    link_path = custom_queue_path(config)
    state_path = workspace_path(root, config.get("automation", {}).get("state_db", "clipforge.sqlite3"))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            print("[links-ui] " + format % args)

        def _respond(self, body: str, *, status: int = 200):
            raw = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _allowed_host(self) -> bool:
            return self.headers.get("Host", "") in {f"127.0.0.1:{port}", f"localhost:{port}"}

        def _render(self, message: str = "", error: bool = False):
            entries = load_links(link_path)
            db = State(state_path)
            try:
                statuses = {vid: status for vid, _title, status, _manifest, _error in db.list_sources()}
            finally:
                db.close()
            rows = "".join(
                f'<tr><td><a href="{escape(item["url"], quote=True)}">{escape(item["url"])}</a></td>'
                f'<td>{escape(statuses.get(item["video_id"], "queued"))}</td>'
                '<td><form method="POST" action="/remove">'
                f'<input type="hidden" name="csrf" value="{token}">'
                f'<input type="hidden" name="video_id" value="{escape(item["video_id"], quote=True)}">'
                '<button type="submit">Remove</button></form></td></tr>'
                for item in entries
            ) or '<tr><td colspan="3" class="muted">No custom URLs added yet.</td></tr>'
            notice = f'<p class="{"error" if error else "ok"}">{escape(message)}</p>' if message else ''
            html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>ClipForge — Custom Video Links</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font:16px system-ui,sans-serif;max-width:900px;margin:35px auto;padding:0 20px;background:#101820;color:#f1f5fa}}
h1{{font-size:28px}}p,.muted{{color:#b7c3d0}}.panel{{background:#192532;border:1px solid #344554;border-radius:14px;padding:22px;margin:20px 0}}
textarea{{box-sizing:border-box;width:100%;padding:12px;background:#0d1720;color:white;border:1px solid #566676;border-radius:8px;min-height:125px}}
button{{background:#58c4a6;border:0;border-radius:8px;padding:10px 16px;cursor:pointer;font-weight:700}}table{{width:100%;border-collapse:collapse;table-layout:fixed}}
td,th{{text-align:left;padding:13px 6px;border-bottom:1px solid #344554;overflow-wrap:anywhere}}td:first-child{{width:70%}}a{{color:#89caff}}
.error{{color:#ff9999}}.ok{{color:#71ddbb}}code{{color:#c7d6ea}}h2{{font-size:19px}}</style></head><body>
<h1>🎬 ClipForge · Custom Video Links</h1><p>Videos here have priority over general entertainment / stand-up discovery. Sources are processed in list order, subject to the configured per-cycle limit.</p>
<div class="panel"><h2>Add YouTube links</h2>{notice}
<form action="/add" method="POST"><input type="hidden" name="csrf" value="{token}">
<label for="urls">Paste one full video URL per line</label><p><textarea id="urls" name="urls" placeholder="https://www.youtube.com/watch?v=..." required maxlength="24000"></textarea></p>
<button type="submit">Add to priority queue</button></form></div>
<div class="panel"><h2>Priority queue ({len(entries)})</h2><table><thead><tr><th>YouTube video</th><th>Processing status</th><th>Action</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="panel"><h2>Before automatic publishing</h2><p>Adding a URL does not grant download or reuse rights. Add an appropriate grant to <code>authorized_sources.json</code>. ClipForge also requires the YouTube API key and the publishing accounts connected before uploads can run. This page operates only on your computer.</p></div></body></html>'''
            self._respond(html)

        def do_GET(self):
            if not self._allowed_host():
                self._respond("Invalid host", status=403)
            elif self.path == "/":
                self._render()
            else:
                self._respond("Not found", status=404)

        def do_POST(self):
            if not self._allowed_host() or self.path not in ("/add", "/remove"):
                self._respond("Forbidden", status=403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not (0 < size <= 30000):
                    raise ValueError("Invalid form size")
                data = parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True)
                if data.get("csrf", [None])[0] != token:
                    self._respond("Invalid form token", status=403)
                    return
                if self.path == "/add":
                    submitted = [line.strip() for line in data.get("urls", [""])[0].splitlines() if line.strip()]
                    if not submitted:
                        raise ValueError("Paste at least one YouTube URL")
                    _, added = add_links(link_path, submitted)
                    self._render(f"Added {added} new link(s); duplicate URLs were ignored.")
                else:
                    vid = data.get("video_id", [""])[0]
                    self._render("Link removed." if remove_link(link_path, vid) else "Link not found.")
            except (ValueError, OSError) as exc:
                self._render(str(exc), error=True)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"ClipForge Custom Video Links page: {url} (local computer only). Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
