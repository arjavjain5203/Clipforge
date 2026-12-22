from __future__ import annotations
import argparse
import json
import os
from pathlib import Path


def cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clipforge", description="AI-assisted local-first clip automation")
    cmd = parser.add_subparsers(dest="command", required=True)
    process = cmd.add_parser("process", help="Create captioned vertical clips from a local video")
    process.add_argument("source", type=Path)
    process.add_argument("--output", type=Path, default=Path("output"))
    watch = cmd.add_parser("watch", help="Continuously process new files in a folder")
    watch.add_argument("--input", type=Path, default=Path("inbox"))
    watch.add_argument("--output", type=Path, default=Path("output"))
    watch.add_argument("--every", type=int, default=60)
    watch.add_argument("--once", action="store_true")
    for p in (process, watch):
        p.add_argument("--clips", type=int, default=3)
        p.add_argument("--min-seconds", type=float, default=20.0)
        p.add_argument("--max-seconds", type=float, default=45.0)
        p.add_argument("--model", type=str, default="small", help="tiny, base, small, medium, large-v3")
        p.add_argument("--language", type=str, default=None)
        p.add_argument("--style", choices=["blur", "crop"], default="blur")
        p.add_argument("--width", type=int, default=720)
        p.add_argument("--height", type=int, default=1280)
    dl = cmd.add_parser("download", help="Download your own / authorized video with yt-dlp")
    dl.add_argument("url")
    dl.add_argument("--output", type=Path, default=Path("downloads"))
    pub = cmd.add_parser("publish", help="Publish a selected, reviewed clip")
    pub.add_argument("platform", choices=["youtube", "instagram"])
    pub.add_argument("--manifest", type=Path, required=True)
    pub.add_argument("--index", type=int, required=True, help="1-based clip index from manifest")
    pub.add_argument("--confirm", action="store_true", help="Required to perform public API write")
    pub.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    pub.add_argument("--public-url", help="Public HTTPS MP4 URL for Instagram")
    pub.add_argument("--upload-s3", action="store_true", help="Upload to your configured public S3/R2 domain")
    auto = cmd.add_parser("auto", help="Discover authorized YouTube videos and auto-clip/publish them")
    auto.add_argument("--config", type=Path, default=Path("automation.json"))
    auto.add_argument("--once", action="store_true", help="Run one complete cycle")
    auto.add_argument("--dry-run", action="store_true", help="Search only; no downloads or uploads")
    auto.add_argument("--every", type=int, default=360, metavar="MINUTES", help="When running continuously")
    selection = cmd.add_parser('select-videos', help='Automatically shortlist source videos by replay quality (no download/upload)')
    selection.add_argument('--config', type=Path, default=Path('automation.json'))
    selection.add_argument('--top', type=int, default=5)
    selection.add_argument('--json', action='store_true', help='Output the ranked shortlist as JSON')
    links = cmd.add_parser("links", help="Manage priority custom video links; add, list, remove or open a local web page")
    links_commands = links.add_subparsers(dest="links_command", required=True)
    add = links_commands.add_parser("add", help="Add one or more YouTube links to priority queue")
    add.add_argument("urls", nargs="+", help="One or more YouTube video URLs")
    links_commands.add_parser("list", help="Show priority links and their processed status")
    remove = links_commands.add_parser("remove", help="Remove a priority queue entry")
    remove.add_argument("url_or_id", help="YouTube URL or 11-character video ID")
    serve = links_commands.add_parser("serve", help="Open local Custom Video Links form in browser")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true")
    for link_command in (add, remove, serve):
        link_command.add_argument("--config", type=Path, default=Path("automation.json"))
    links_commands.choices["list"].add_argument("--config", type=Path, default=Path("automation.json"))
    replay = cmd.add_parser("replay-peaks", help="Inspect YouTube Most Replayed peaks (metadata only; no download)")
    replay.add_argument("url", help="YouTube video URL")
    replay.add_argument("--top", type=int, default=5)
    preview = cmd.add_parser('gemini-test', help='Generate a sample YouTube + Instagram caption with the Gemini API; no publishing')
    preview.add_argument('--transcript', required=True, help='Example selected clip transcript')
    preview.add_argument('--source-title', default='Authorized entertainment video')
    preview.add_argument('--creator', default='Licensed creator')
    doctor = cmd.add_parser("doctor", help="Show missing credentials and rights-source configuration")
    doctor.add_argument("--config", type=Path, default=Path("automation.json"))
    state = cmd.add_parser("status", help="Show processed sources and remote posting status")
    state.add_argument("--config", type=Path, default=Path("automation.json"))
    health = cmd.add_parser("health", help="Audit unattended readiness, post failures and manual actions")
    health.add_argument("--config", type=Path, default=Path("automation.json"))
    health.add_argument("--json", action="store_true")
    timer = cmd.add_parser("install-timer", help="Install a user systemd timer for this project folder (Linux)")
    timer.add_argument("--config", type=Path, default=Path("automation.json"))
    timer.add_argument("--every-hours", type=int, default=6)
    timer.add_argument("--dry-run", action="store_true", help="Preview systemd units only")
    cmd.add_parser("youtube-auth", help="Authorize your clipper YouTube channel once")
    cmd.add_parser("youtube-check", help="Show and verify the actual OAuth destination channel")
    cmd.add_parser("email-test", help="Send an opt-in SMTP test alert to your configured operator email")
    cmd.add_parser("instagram-connect", help="Securely import a fresh Meta dashboard Instagram Login token")
    cmd.add_parser("instagram-check", help="Verify Instagram connection and refresh the token if due")
    ig_refresh = cmd.add_parser("instagram-refresh", help="Refresh a long-lived Instagram Login token")
    ig_refresh.add_argument("--force", action="store_true", help="Refresh even when not due (token must be >24h old)")
    return parser


def _configure_workspace_environment(args) -> None:
    """Load the selected project's .env and resolve account files from its root.

    This matters for CLI calls launched from a different working directory.
    It does not override already exported environment variables.
    """
    config_path = getattr(args, "config", None)
    root = Path(config_path).expanduser().resolve().parent if config_path is not None else Path.cwd()
    try:
        from dotenv import load_dotenv
        load_dotenv(root / ".env", override=False)
    except ImportError:
        pass
    if config_path is None:
        return
    for env_name, default in (
        ("YOUTUBE_CLIENT_SECRETS", "client_secrets.json"),
        ("YOUTUBE_TOKEN_FILE", ".youtube_token.json"),
        ("INSTAGRAM_TOKEN_FILE", ".instagram_token.json"),
    ):
        configured = os.getenv(env_name, default).strip()
        if configured:
            path = Path(configured).expanduser()
            os.environ[env_name] = str(path if path.is_absolute() else (root / path).resolve())


def main():
    parser = cli_parser()
    args = parser.parse_args()
    _configure_workspace_environment(args)
    if args.command in ("process", "watch"):
        opts = dict(count=args.clips, min_seconds=args.min_seconds,
                    max_seconds=args.max_seconds, model=args.model, language=args.language,
                    style=args.style, width=args.width, height=args.height)
        if args.command == "process":
            from clipforge.core import process_video
            process_video(args.source, args.output, **opts)
        else:
            from clipforge.watch import watch_folder
            watch_folder(args.input, args.output, every=args.every, once=args.once, **opts)
    elif args.command in ("auto", "doctor", "status", "health", "install-timer"):
        from clipforge.autopilot import read_config, diagnose, run_cycle, loop, workspace_path
        config = read_config(args.config)
        if args.command == "doctor":
            diagnose(config)
        elif args.command == "health":
            from clipforge.operations import assess
            result = assess(config)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print("Unattended local readiness:", "READY (remote services untested)" if result['ready_for_unattended_publishing_locally'] else "SETUP NEEDED")
                for item in result['setup_required']:
                    print("  SETUP:", item)
                print("Approved source entries:", result['permitted_source_entries'])
                print("Source states:", result['source_status_counts'])
                print("Post states:", result['post_status_counts'])
                print("Email alerts:", result['email_alert_status'])
                for issue in result['manual_action_required']:
                    print("  MANUAL INTERVENTION REQUIRED:", issue)
                print("Warning:", result['warnings'][0])
        elif args.command == "install-timer":
            from clipforge.operations import install_timer
            result = install_timer(args.config, every_hours=args.every_hours, dry_run=args.dry_run)
            print(json.dumps(result, indent=2, ensure_ascii=False))
        elif args.command == "status":
            from clipforge.state import State
            state = State(workspace_path(Path(config["_root"]), config.get("automation", {}).get("state_db", "clipforge.sqlite3")))
            try:
                print("SOURCES:")
                for row in state.list_sources():
                    print(row)
                print("POSTS:")
                for row in state.list_posts():
                    print(row)
            finally:
                state.close()
        elif args.once or args.dry_run:
            try:
                run_cycle(config, dry_run=args.dry_run)
            except Exception as exc:
                if not args.dry_run:
                    from clipforge.operations import notify_operator
                    try:
                        notify_operator('Cycle failed', f'Error type: {type(exc).__name__}. See logs and clipforge health.')
                    except ValueError:
                        pass
                    from clipforge.email_alerts import alert_fatal_setup_failure
                    alert_fatal_setup_failure(config, exc)
                raise
        else:
            loop(config, interval_minutes=args.every)
    elif args.command == 'email-test':
        from clipforge.email_alerts import send_test_email
        if send_test_email():
            print('Test email handed to SMTP server. Check your inbox and spam folder.')
    elif args.command == 'select-videos':
        from clipforge.autopilot import read_config, preview_video_selection
        result = preview_video_selection(read_config(args.config), top=args.top)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Found {result['discovered']} videos; {result['authorized']} authorized, "
                  f"{result['available']} unprocessed; checked {result['checks']['heatmaps_checked']} heatmaps.")
            for idx, r in enumerate(result['shortlist'], start=1):
                print(f"{idx}. {r['title']} ({r['channel']}) score={r['score']:.1f} "
                      f"peak={r['most_replayed_at_seconds']:.0f}s "
                      f"| {r['url']}\n   Why: {r['reason']}")
            if not result['shortlist']:
                print('No source passed the rights and replay-quality filters.')
    elif args.command == "links":
        from clipforge.autopilot import read_config, workspace_path
        from clipforge.custom_links import add_links, load_links, remove_link, custom_queue_path
        config = read_config(args.config)
        path = custom_queue_path(config)
        if args.links_command == "add":
            entries, added = add_links(path, args.urls)
            print(f"Added {added} link(s) to priority queue ({len(entries)} total). File: {path}")
        elif args.links_command == "remove":
            print("Removed" if remove_link(path, args.url_or_id) else "Not present")
        elif args.links_command == "list":
            from clipforge.state import State
            state = State(workspace_path(Path(config["_root"]), config.get("automation", {}).get("state_db", "clipforge.sqlite3")))
            try:
                statuses = {v: status for v, _title, status, _m, _e in state.list_sources()}
                for index, item in enumerate(load_links(path), 1):
                    print(f"{index:2}. {item['url']} [{statuses.get(item['video_id'], 'queued')}]")
            finally:
                state.close()
        else:
            from clipforge.links_dashboard import serve
            serve(config, port=args.port, open_browser=not args.no_browser)
    elif args.command == "replay-peaks":
        from clipforge.replay import fetch_youtube_heatmap, normalize_heatmap
        points = normalize_heatmap(fetch_youtube_heatmap(args.url))
        if not points:
            print("No Most Replayed heatmap available for this video.")
        else:
            print(f"Heatmap found: {len(points)} bins. Strongest moments:")
            shown = []
            for p in sorted(points, key=lambda q: (-q.value, q.start)):
                if all(abs(p.middle - prev) > 20 for prev in shown):
                    shown.append(p.middle)
                    print(f"  {p.middle:7.1f}s | replay intensity {p.value:.3f}")
                    if len(shown) >= max(1, args.top):
                        break
    elif args.command == 'gemini-test':
        from clipforge.metadata import generate_post_copy
        copy = generate_post_copy(excerpt=args.transcript,
                                  source_title=args.source_title, creator=args.creator)
        print(json.dumps(copy.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "youtube-auth":
        from clipforge.publishers import authorize_youtube
        print("YouTube OAuth token saved:", authorize_youtube())
    elif args.command == "youtube-check":
        from clipforge.publishers import check_youtube_channel
        info = check_youtube_channel()
        print(f"Connected YouTube channel: {info['title']} (ID: {info['id']})")
    elif args.command == "instagram-connect":
        from clipforge.instagram_auth import connect_instagram
        result = connect_instagram()
        print(f"Connected Instagram @{result['username']} (user ID: {result['user_id']}). Saved securely: {result['file']}")
    elif args.command == "instagram-check":
        from clipforge.instagram_auth import instagram_credentials, inspect_instagram_token, instagram_status
        uid, token = instagram_credentials()
        account = inspect_instagram_token(token)
        if uid != account['user_id']:
            raise RuntimeError("Configured Instagram user ID does not match connected Instagram account")
        print(instagram_status())
    elif args.command == "instagram-refresh":
        from clipforge.instagram_auth import refresh_instagram_token
        result = refresh_instagram_token(force=args.force)
        print("Instagram token refreshed" if result['refreshed'] else "Instagram token still recent; refresh not needed")
    elif args.command == "download":
        from clipforge.downloader import download_authorized_url
        print("\n".join(map(str, download_authorized_url(args.url, args.output))))
    elif args.command == "publish":
        if not args.confirm:
            parser.error("Publishing changes your social account. Review video and manifest, then add --confirm")
        path = args.manifest.resolve()
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if args.index < 1 or args.index > len(manifest.get("clips", [])):
            parser.error("Invalid --index for the supplied manifest")
        clip = manifest["clips"][args.index - 1]
        video = Path(clip["file"])
        if not video.is_file():
            parser.error(f"Clip not found: {video}")
        if clip.get("published", {}).get(args.platform):
            parser.error("This clip already has a recorded publish ID on that platform. Refusing accidental duplicate.")
        if args.platform == "youtube":
            from clipforge.publishers import publish_youtube
            post_id = publish_youtube(video, clip["title"], clip["youtube_description"], args.privacy)
        else:
            from clipforge.publishers import publish_instagram, upload_public_s3
            if args.upload_s3 and args.public_url:
                parser.error("Choose either --public-url or --upload-s3")
            public_url = (upload_public_s3(video) if args.upload_s3 else args.public_url)
            if not public_url:
                parser.error("Instagram requires --public-url HTTPS_URL or --upload-s3")
            post_id = publish_instagram(public_url, clip["instagram_caption"])
        clip.setdefault("published", {})[args.platform] = post_id
        clip["approved"] = True
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Published to {args.platform}. ID: {post_id}")


if __name__ == "__main__":
    main()
