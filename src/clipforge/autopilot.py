"""YouTube discovery -> explicitly authorized video source -> clips -> automatic official API publishing.

Works without a human per-post approval only after one-time API authorization
and rights-source configuration. Never fetches random creators' videos.
"""
from __future__ import annotations

from datetime import datetime, timezone
from contextlib import contextmanager
import json
import os
from pathlib import Path
import time
from typing import Callable

from clipforge.acquisition import acquire_authorized, load_rights_index, permission_for
from clipforge.discovery import YouTubeDiscovery, Candidate
from clipforge.custom_links import load_links, custom_queue_path
from clipforge.state import State
from clipforge.replay import fetch_youtube_heatmap, normalize_heatmap
from clipforge.video_selection import rank_sources, diversify


def read_config(path: Path) -> dict:
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Automation config missing: {path}. Copy automation.example.json to automation.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["_root"] = str(path.parent)
    publishing = data.get("publishing", {})
    if any(p not in ("youtube", "instagram") for p in publishing.get("platforms", [])):
        raise ValueError("Unsupported publishing platform")
    if publishing.get("youtube_privacy", "private") not in ("private", "unlisted", "public"):
        raise ValueError("Unsupported YouTube privacy level")
    return data


def workspace_path(root: Path, name: str) -> Path:
    result = Path(name).expanduser()
    return result if result.is_absolute() else root / result


def _atomic_json(path: Path, document: dict):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def credit_text(video: Candidate, grant: dict) -> str:
    creator = grant.get("credit_name") or video.channel_title
    attribution = f"Source: {video.title} by {creator}\nOriginal: {video.url}"
    if grant.get("license_label"):
        attribution += f"\nLicense: {grant['license_label']}"
    if grant.get("credit_url"):
        attribution += f"\nCreator: {grant['credit_url']}"
    return attribution


def attach_credit(manifest_file: Path, video: Candidate, grant: dict, *, selection_report: dict | None = None):
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["source_youtube_video_id"] = video.video_id
    manifest["source_youtube_url"] = video.url
    manifest["source_channel_id"] = video.channel_id
    manifest["source_creator"] = video.channel_title
    manifest["rights_verified_from_config"] = True  # Explicit user assertion, not third-party verification.
    manifest["status"] = "automated_review_not_performed"
    if selection_report:
        manifest["automated_source_selection"] = selection_report
    credit = credit_text(video, grant)
    for clip in manifest["clips"]:
        clip["youtube_description"] = clip["youtube_description"].strip() + "\n\n" + credit
        clip["instagram_caption"] = clip["instagram_caption"].strip() + "\n\n" + credit
    _atomic_json(manifest_file, manifest)


def enrich_gemini_metadata(manifest_file: Path, video: Candidate, grant: dict, settings: dict, *,
                           generator: Callable | None = None) -> None:
    """Replace basic post text with Gemini captions before any publishing attempt.

    The source URL and creator credit come from trusted discovery/rights metadata,
    never AI-generated attribution. On errors, either stop or retain basic text,
    explicitly recording the fallback choice in the manifest.
    """
    if not settings.get('enabled', False):
        return
    if settings.get('provider', 'gemini') != 'gemini':
        raise ValueError('Unsupported metadata provider; expected gemini')
    on_error = settings.get('on_error', 'fallback')
    if on_error not in ('stop', 'fallback'):
        raise ValueError("metadata.on_error must be 'stop' or 'fallback'")
    from clipforge.metadata import generate_post_copy, with_attribution, with_tags
    generator = generator or generate_post_copy
    model = os.environ.get('GEMINI_MODEL', 'gemini-3.5-flash-lite').strip()
    doc = json.loads(manifest_file.read_text(encoding='utf-8'))
    credit = credit_text(video, grant)
    for clip in doc.get('clips', []):
        # The transcript excerpt is from the finalized selected clip, not the
        # entire source video, so generated captions describe only that segment.
        try:
            result = generator(
                excerpt=str(clip.get('excerpt', '')),
                source_title=video.title,
                creator=grant.get('credit_name') or video.channel_title,
                model=model,
                temperature=float(settings.get('temperature', 0.7)),
            )
            title = result.youtube_title
            yt_desc = with_attribution(
                with_tags(result.youtube_description, result.youtube_hashtags),
                credit, max_chars=5000)
            ig_caption = with_attribution(
                with_tags(result.instagram_caption, result.instagram_hashtags),
                credit, max_chars=2200)
            # Only write all three fields after everything has validated.
            clip['title'] = title
            clip['youtube_description'] = yt_desc
            clip['instagram_caption'] = ig_caption
            clip['metadata_generation'] = {'provider':'gemini', 'status':'generated',
                                           'model': model}
        except Exception as exc:
            # Never log the actual API credential even if provider exception prints it.
            safe_error = f'{type(exc).__name__}: {str(exc).replace(os.getenv("GEMINI_API_KEY", ""), "[REDACTED]")[:250]}' if os.getenv('GEMINI_API_KEY') else f'{type(exc).__name__}: {str(exc)[:250]}'
            clip['metadata_generation'] = {
                'provider':'gemini', 'status':'fallback' if on_error == 'fallback' else 'error',
                'model':model, 'reason':safe_error,
            }
            # Persist error so the user knows why AI was not used.
            _atomic_json(manifest_file, doc)
            if on_error == 'stop':
                raise RuntimeError('Gemini caption generation failed; no clip will be auto-published. '
                                   + safe_error) from exc
            print(f'  Gemini caption failure; keeping template description: {safe_error}')
    _atomic_json(manifest_file, doc)


def _default_publisher(platform: str, video: Path, clip: dict, config: dict) -> str:
    from clipforge.publishers import (publish_youtube, publish_instagram,
                                      upload_public_s3, SafeBeforePublishError)
    if platform == "youtube":
        from clipforge.publishers import check_youtube_channel
        try:
            check_youtube_channel()
        except Exception as exc:
            raise SafeBeforePublishError(
                f"YouTube channel validation failed before publishing: {type(exc).__name__}") from exc
        # An upload error AFTER this point is ambiguous: never blindly retry it.
        return publish_youtube(video, clip["title"], clip["youtube_description"],
                               config.get("youtube_privacy", "private"), interactive=False)
    if platform == "instagram":
        if not config.get("instagram_upload_s3", True):
            raise RuntimeError("Instagram automated publishing needs instagram_upload_s3=true and HTTPS S3/R2 media hosting")
        try:
            media_url = upload_public_s3(video)
        except Exception as exc:
            # No Instagram API request has been made, so this is safe to retry.
            raise SafeBeforePublishError(f"Media hosting failed before Instagram publishing: {type(exc).__name__}") from exc
        return publish_instagram(media_url, clip["instagram_caption"])
    raise ValueError(f"Unsupported platform: {platform}")


def publish_manifest(video_id: str, manifest_file: Path, state: State, settings: dict,
                     *, remaining_clips: int, publisher: Callable | None = None) -> tuple[int, int]:
    """Attempt no more than remaining_clips high-scoring clips; return (attempted, successes)."""
    doc = json.loads(manifest_file.read_text(encoding="utf-8"))
    platforms = settings.get("platforms", ["youtube", "instagram"])
    if not platforms or not settings.get("auto_publish", False):
        return 0, 0
    publisher = publisher or _default_publisher
    min_score = float(settings.get("minimum_clip_score", 40))
    attempted, succeeded = 0, 0
    for clip in sorted(doc.get("clips", []), key=lambda item: (-item["score"], item["index"])):
        if attempted >= remaining_clips:
            break
        if clip["score"] < min_score:
            continue
        if settings.get('require_gemini_metadata', False):
            # Avoid uploading queued v0.7 manifests without AI captions after
            # upgrading to Gemini. The guard runs before claiming the post.
            actual = clip.get('metadata_generation', {}).get('status')
            allowed = {'generated'}
            if settings.get('allow_metadata_fallback', False):
                allowed.add('fallback')
            if actual not in allowed:
                print(f"  SKIPPED clip {clip.get('index')}: Gemini copy not prepared "
                      "(old manifest or failed caption generation)")
                continue
        if not Path(clip["file"]).is_file():
            print(f"  SKIPPED missing rendered clip: {clip['file']}")
            continue
        idx = int(clip["index"])
        to_post = [platform for platform in platforms if state.claim_post(
            video_id, idx, platform,
            retry_after_minutes=int(settings.get('retry_safe_upload_errors_after_minutes', 60)),
            max_attempts=int(settings.get('max_safe_upload_attempts', 3)))]
        if not to_post:
            continue
        attempted += 1
        for platform in to_post:
            try:
                post_id = publisher(platform, Path(clip["file"]), clip, settings)
                if not post_id:
                    raise RuntimeError("Platform did not provide a post ID")
                state.finish_post(video_id, idx, platform, str(post_id))
                clip.setdefault("published", {})[platform] = str(post_id)
                clip["approved"] = True  # Explicit one-time permission for auto-posting.
                _atomic_json(manifest_file, doc)
                succeeded += 1
                print(f"  PUBLISHED {video_id} clip {idx} -> {platform}: {post_id}")
            except Exception as exc:
                from clipforge.publishers import SafeBeforePublishError
                if isinstance(exc, SafeBeforePublishError):
                    state.retryable_post(video_id, idx, platform, exc)
                    print(f"  RETRYABLE {video_id} clip {idx} -> {platform}: known pre-publish failure")
                else:
                    state.uncertain_post(video_id, idx, platform, exc)
                    print(f"  WARNING {video_id} clip {idx} -> {platform}: {type(exc).__name__}")
                    print("  Marked uncertain: remote result may have succeeded; manual verification is required.")
    return attempted, succeeded


def _discovery_settings(discovery: dict, rights: dict, selection: dict) -> dict:
    """Optionally discover uploads from whitelisted channels without pasting URLs."""
    settings = dict(discovery)
    if selection.get('search_authorized_channels', False):
        ids = [cid for cid, grant in rights.get('channels', {}).items()
               if grant.get('permission_confirmed') and not grant.get('disabled') and grant.get('rights_basis')]
        # Avoid unbounded search API calls when many source channels are listed.
        max_channels = max(0, int(selection.get('max_source_channels', 8)))
        settings['channel_ids'] = list(dict.fromkeys(list(settings.get('channel_ids', [])) + ids))[:max_channels]
    return settings


def preview_video_selection(config: dict, *, top: int = 5,
                            discoverer=None, heatmap_fetcher=None) -> dict:
    """Preview source ranking with metadata only; no download, processing or posting."""
    root = Path(config['_root'])
    rights = load_rights_index(workspace_path(root, config.get('rights_file', 'authorized_sources.json')))
    selection = config.get('video_selection', {})
    discovery = _discovery_settings(config.get('discovery', {}), rights, selection)
    discoverer = discoverer or YouTubeDiscovery(os.getenv('YOUTUBE_API_KEY', ''))
    heatmap_fetcher = heatmap_fetcher or fetch_youtube_heatmap
    candidates = discoverer.discover(discovery)
    authorized = [(video, permission_for(video, rights)) for video in candidates]
    authorized = [(video, grant) for video, grant in authorized if grant is not None]
    settings = config.get('automation', {})
    state = State(workspace_path(root, settings.get('state_db', 'clipforge.sqlite3')))
    try:
        remaining = [(video, grant) for video, grant in authorized if state.source_available(
            video.video_id, retry_after_hours=float(settings.get('retry_after_hours',24)))]
        ranked, stats = rank_sources(remaining, settings=selection, fetcher=heatmap_fetcher,
                   max_checks=max(1,int(settings.get('max_heatmap_checks_per_cycle', 8))))
        if selection.get('diversify_channels', True):
            ranked = diversify(ranked, channel_penalty=float(selection.get('channel_repeat_penalty',12)))
        return {'discovered': len(candidates), 'authorized': len(authorized),
                'available': len(remaining), 'checks': stats,
                'shortlist': [item.report() for item in ranked[:max(1,top)]]}
    finally:
        state.close()


def _run_cycle_unlocked(config: dict, *, dry_run: bool = False,
              discoverer=None, acquirer: Callable | None = None,
              processor: Callable | None = None, publisher: Callable | None = None,
              heatmap_fetcher: Callable | None = None) -> dict:
    """Prioritize queued custom links, then search/rank general permitted videos.

    A single completed custom source satisfies the one-video-per-cycle default.
    The next cycle returns to general discovery only after the custom queue is
    exhausted (completed, unavailable, unauthorized, or cooling down).
    """
    root = Path(config["_root"])
    settings = config.get("automation", {})
    publishing = dict(config.get("publishing", {}))
    metadata_settings = config.get('metadata', {})
    publishing['require_gemini_metadata'] = bool(metadata_settings.get('enabled', False))
    publishing['allow_metadata_fallback'] = metadata_settings.get('on_error', 'fallback') == 'fallback'
    rights_file = workspace_path(root, config.get("rights_file", "authorized_sources.json"))
    rights = load_rights_index(rights_file)
    custom_settings = config.get("custom_links", {})
    custom_entries = load_links(custom_queue_path(config)) if custom_settings.get("enabled", True) else []
    summary = {"discovered": 0, "authorized": 0, "processed": 0, "uploads": 0, "errors": 0,
               "skipped_no_heatmap": 0, "heatmaps_checked": 0, "rejected_low_replay": 0,
               "selected_sources": [], "custom_queued": len(custom_entries),
               "custom_available": 0, "custom_processed": 0, "custom_rejected_rights": 0,
               "custom_missing_metadata": 0, "discovery_used": False}
    discoverer = discoverer or YouTubeDiscovery(os.getenv("YOUTUBE_API_KEY", ""))
    retry_after = float(settings.get("retry_after_hours", 24))
    maximum = max(0, int(settings.get("max_videos_per_cycle", 1)))
    mode = settings.get("selection_mode", "transcript")
    if mode not in ("transcript", "most_replayed"):
        raise ValueError("selection_mode must be transcript or most_replayed")
    missing_policy = settings.get("missing_heatmap", "skip")
    custom_missing_policy = custom_settings.get("missing_heatmap", "transcript")
    if missing_policy not in ("skip", "transcript") or custom_missing_policy not in ("skip", "transcript"):
        raise ValueError("missing_heatmap must be 'skip' or 'transcript'")
    if mode == "most_replayed":
        heatmap_fetcher = heatmap_fetcher or fetch_youtube_heatmap

    if not dry_run and publisher is None:
        issues = publishing_preflight(config)
        if issues:
            raise RuntimeError("Publishing setup incomplete; no videos processed:\n- " + "\n- ".join(issues))
        if publishing.get("auto_publish") and "instagram" in publishing.get("platforms", []):
            from clipforge.instagram_auth import instagram_credentials
            instagram_credentials(auto_refresh=True)

    state = State(workspace_path(root, settings.get("state_db", "clipforge.sqlite3")))
    try:
        # Already-rendered clips keep their existing priority for completing a
        # previously started publication. This does not generate new sources.
        budget = max(0, int(publishing.get("max_clips_per_cycle", 2)))
        if not dry_run and publishing.get("auto_publish", False):
            for vid, _title, status, path, _error in state.list_sources():
                if budget == 0:
                    break
                if status == "processed" and path and Path(path).is_file():
                    # A creator may revoke a standing license between cycles.
                    # Never publish an old manifest when its permission is gone.
                    try:
                        old_doc = json.loads(Path(path).read_text(encoding='utf-8'))
                        from types import SimpleNamespace
                        source_identity = SimpleNamespace(
                            video_id=old_doc.get('source_youtube_video_id', ''),
                            channel_id=old_doc.get('source_channel_id', ''))
                        permitted = (old_doc.get('rights_verified_from_config') is True
                                     and bool(permission_for(source_identity, rights)))
                    except (OSError, ValueError, TypeError):
                        permitted = False
                    if not permitted:
                        print(f"  SKIPPED pending source {vid}: source permission removed or manifest invalid")
                        continue
                    attempts, successes = publish_manifest(vid, Path(path), state, publishing,
                                                           remaining_clips=budget, publisher=publisher)
                    budget -= attempts
                    summary["uploads"] += successes

        # Explicit links don't depend on public search recency/views or ranking.
        # Metadata remains necessary to validate the URL and source permissions.
        pending_entries = [entry for entry in custom_entries if state.source_available(
            entry["video_id"], retry_after_hours=retry_after)]
        summary["custom_available"] = len(pending_entries)
        custom_limit = max(1, min(500, int(custom_settings.get("max_lookups_per_cycle", 20))))
        # Rotate metadata batches when many queued entries are currently invalid,
        # so the same first batch cannot permanently starve later custom URLs.
        custom_cursor_key = "custom_links_cursor:" + str(custom_queue_path(config).resolve())
        if len(pending_entries) > custom_limit:
            start_at = int(state.get_setting(custom_cursor_key, "0")) % len(pending_entries)
            custom_lookup = (pending_entries[start_at:] + pending_entries[:start_at])[:custom_limit]
            if not dry_run:
                state.set_setting(custom_cursor_key, str((start_at + custom_limit) % len(pending_entries)))
        else:
            custom_lookup = pending_entries
        custom_videos = {}
        if custom_lookup:
            if not hasattr(discoverer, "lookup"):
                raise RuntimeError("Custom links need YouTubeDiscovery.lookup(video_ids) to obtain video metadata")
            found = discoverer.lookup([entry["video_id"] for entry in custom_lookup])
            custom_videos = {v.video_id: v for v in found}
        if dry_run:
            for entry in custom_lookup:
                video = custom_videos.get(entry["video_id"])
                grant = permission_for(video, rights) if video else None
                eligibility = "eligible (priority)" if grant else ("no metadata" if not video else "not in rights allowlist")
                print(f"  CUSTOM {entry['url']} -> {eligibility}")
            # In dry-run, inspect general search only when no priority links can be processed.
            if any(video and permission_for(video, rights) for video in custom_videos.values()):
                return summary

        acquirer = acquirer or acquire_authorized
        if processor is None:
            from clipforge.core import process_video
            processor = process_video
        attempted_sources = 0
        processing_limit = max(1, int(settings.get("max_processing_attempts_per_cycle", max(2, maximum * 2))))

        def process_one(video: Candidate, grant: dict, heatmap: object = None,
                        selection_report: dict | None = None, *, missing: str = "skip",
                        is_custom: bool = False) -> bool:
            nonlocal attempted_sources, budget
            if not state.claim_source(video.video_id, video.title, retry_after_hours=retry_after):
                return False
            try:
                # Replay metadata is preferred for *both* custom and discovered links.
                if mode == "most_replayed" and heatmap is None:
                    try:
                        heatmap = heatmap_fetcher(video.url)
                    except Exception as exc:
                        print(f"  Replay lookup error {video.video_id}: {type(exc).__name__}: {exc}")
                        heatmap = []
                    summary["heatmaps_checked"] += 1
                if mode == "most_replayed" and missing == "skip" and not any(
                        point.value > 0 for point in normalize_heatmap(heatmap)):
                    state.skip_source(video.video_id, "YouTube Most Replayed heatmap not available")
                    summary["skipped_no_heatmap"] += 1
                    return False
                attempted_sources += 1
                source = acquirer(video, grant, root, workspace_path(root, settings.get("downloads", "downloads")))
                extra = ({"selection_mode": mode, "missing_heatmap": missing, "heatmap": heatmap}
                         if mode == "most_replayed" else {})
                manifest = Path(processor(
                    source, workspace_path(root, settings.get("output", "output")),
                    count=int(settings.get("clips_per_video", 2)),
                    min_seconds=float(settings.get("min_seconds", 20)),
                    max_seconds=float(settings.get("max_seconds", 45)),
                    model=settings.get("model", "small"), language=settings.get("language"),
                    style=settings.get("style", "blur"),
                    width=int(settings.get("width", 720)), height=int(settings.get("height", 1280)), **extra,
                ))
                report = dict(selection_report or {})
                report["source_priority"] = "custom_link" if is_custom else "automatic_discovery"
                attach_credit(manifest, video, grant, selection_report=report)
                enrich_gemini_metadata(manifest, video, grant, config.get("metadata", {}))
                state.finish_source(video.video_id, manifest)
                summary["selected_sources"].append(video.video_id)
                summary["processed"] += 1
                if is_custom:
                    summary["custom_processed"] += 1
                if budget and publishing.get("auto_publish", False):
                    attempts, successes = publish_manifest(video.video_id, manifest, state, publishing,
                                                           remaining_clips=budget, publisher=publisher)
                    budget -= attempts
                    summary["uploads"] += successes
                return True
            except Exception as exc:
                summary["errors"] += 1
                state.fail_source(video.video_id, exc)
                print(f"  FAILED source {video.video_id}: {exc}")
                return False

        for entry in custom_lookup:
            if dry_run:
                break
            if summary["processed"] >= maximum or attempted_sources >= processing_limit:
                break
            video = custom_videos.get(entry["video_id"])
            if video is None:
                summary["custom_missing_metadata"] += 1
                print(f"  SKIPPED custom link {entry['url']}: metadata unavailable/private/deleted")
                continue
            grant = permission_for(video, rights)
            if grant is None:
                summary["custom_rejected_rights"] += 1
                print(f"  SKIPPED custom link {entry['url']}: permission not configured in rights file")
                continue
            process_one(video, grant, missing=custom_missing_policy, is_custom=True)

        # A partially inspected priority queue takes precedence next cycle.
        remaining_custom = len(pending_entries) > len(custom_lookup) or (
            attempted_sources >= processing_limit and summary["processed"] < maximum)
        if not dry_run and (summary["processed"] >= maximum or remaining_custom):
            record_cycle(state, summary, max_upload_attempts=int(
                publishing.get('max_safe_upload_attempts', 3)))
            print("Cycle result:", json.dumps(summary))
            return summary

        # Fallback to ordinary discovery only when the custom queue has no
        # processable work left within this cycle.
        summary["discovery_used"] = True
        discovery_settings = _discovery_settings(config.get("discovery", {}), rights,
                                                 config.get("video_selection", {}))
        candidates = discoverer.discover(discovery_settings)
        eligible = [(v, permission_for(v, rights)) for v in candidates]
        eligible = [(v, grant) for v, grant in eligible if grant is not None]
        summary["discovered"] = len(candidates)
        summary["authorized"] = len(eligible)
        print(f"Discovered {len(candidates)} videos; {len(eligible)} have permission configured.")
        if dry_run:
            for v, grant in eligible[:15]:
                print(f"  GENERAL {v.video_id} | {v.title[:70]} | {v.views:,} views")
            return summary

        selection = config.get("video_selection", {})
        use_ranking = bool(selection.get("enabled", False)) and mode == "most_replayed"
        queue: list[tuple[Candidate, dict, object | None, dict | None]]
        if use_ranking:
            available = [(v, g) for v, g in eligible if state.source_available(
                v.video_id, retry_after_hours=retry_after)]
            def on_reject(v: Candidate, reason: str):
                if state.claim_source(v.video_id, v.title, retry_after_hours=retry_after):
                    low = reason.startswith("Replay quality")
                    state.skip_source(v.video_id, reason,
                                      status="deferred_low_quality" if low else "skipped_no_heatmap")
            ranked, stats = rank_sources(available, settings=selection, fetcher=heatmap_fetcher,
                                         max_checks=max(1, int(settings.get("max_heatmap_checks_per_cycle", 8))),
                                         on_reject=on_reject)
            summary["heatmaps_checked"] += stats["heatmaps_checked"]
            summary["skipped_no_heatmap"] += stats["rejected_no_heatmap"]
            summary["rejected_low_replay"] += stats["rejected_low_replay"]
            if selection.get("diversify_channels", True):
                ranked = diversify(ranked, channel_penalty=float(selection.get("channel_repeat_penalty", 12)))
            queue = [(r.video, r.grant, r.heatmap, r.report()) for r in ranked]
            print(f"Inspected {stats['heatmaps_checked']} discovery heatmaps; {len(queue)} qualified.")
        else:
            queue = [(v, grant, None, None) for v, grant in eligible]

        for video, grant, heatmap, report in queue:
            if summary["processed"] >= maximum or attempted_sources >= processing_limit:
                break
            if not state.source_available(video.video_id, retry_after_hours=retry_after):
                continue
            process_one(video, grant, heatmap, report, missing=missing_policy)
        if not dry_run:
            record_cycle(state, summary, max_upload_attempts=int(
                publishing.get('max_safe_upload_attempts', 3)))
        print("Cycle result:", json.dumps(summary))
        return summary
    finally:
        state.close()

@contextmanager
def exclusive_worker(config: dict):
    """Refuse overlapping workers: a crash cannot leave a stale lock held."""
    try:
        import fcntl
    except ImportError:
        # This package targets Linux workers, but keep local non-Linux testing usable.
        yield
        return
    root = Path(config['_root'])
    lockfile = workspace_path(root, config.get('automation', {}).get('state_db', 'clipforge.sqlite3'))
    lockfile.parent.mkdir(parents=True, exist_ok=True)
    with lockfile.with_suffix('.lock').open('a+b') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('ClipForge cycle already running for this workspace; refusing duplicate worker') from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def run_cycle(config: dict, *, dry_run: bool = False,
              discoverer=None, acquirer: Callable | None = None,
              processor: Callable | None = None, publisher: Callable | None = None,
              heatmap_fetcher: Callable | None = None) -> dict:
    """One atomic cycle: custom URLs -> authorized discovery -> clips -> posts."""
    with exclusive_worker(config):
        return _run_cycle_unlocked(
            config, dry_run=dry_run, discoverer=discoverer,
            acquirer=acquirer, processor=processor, publisher=publisher,
            heatmap_fetcher=heatmap_fetcher)


def record_cycle(state: State, summary: dict, *, max_upload_attempts: int = 3) -> None:
    """Persist and optionally alert on run outcomes (no private media or tokens)."""
    status = state.post_overview()
    required = state.manual_post_incidents(max_attempts=max_upload_attempts)
    summary['posts_awaiting_manual_verification'] = sum(
        kind in ('uncertain', 'stale_inflight') for _, _, _, kind in required)
    summary['safe_retry_pending'] = status['retryable']
    summary['manual_action_required'] = len(required)
    state.set_setting('last_cycle_summary', json.dumps({
        'at': datetime.now(timezone.utc).isoformat(), 'summary': summary,
    }))
    if summary.get('errors') or summary['posts_awaiting_manual_verification']:
        from clipforge.operations import notify_operator
        try:
            notify_operator('Automatic cycle needs attention',
                            f"Processing errors: {summary.get('errors',0)}; "
                            f"ambiguous/unfinished posts: {summary['posts_awaiting_manual_verification']}. "
                            'Run clipforge health and verify the remote platform before retrying.')
        except ValueError as exc:
            print(f'Alert configuration invalid: {exc}')
    # Only notify by email when actual human intervention is necessary.
    # Safe retries and ordinary processing errors are not emailed.
    from clipforge.email_alerts import alert_manual_posts, alert_repeated_source_failures
    summary['manual_email_notifications'] = {
        'publishing': alert_manual_posts(state, max_attempts=max_upload_attempts),
        'processing': alert_repeated_source_failures(state),
    }


def publishing_preflight(config: dict) -> list[str]:
    """Detect local setup errors BEFORE claiming a post in persistent SQLite state.

    This deliberately checks file existence, not remote API permissions, which
    still need to be validated with a real Instagram account and test upload.
    """
    root = Path(config['_root'])
    publishing = config.get('publishing', {})
    if not publishing.get('auto_publish', False):
        return []
    errors: list[str] = []
    metadata = config.get('metadata', {})
    if metadata.get('enabled', False) and metadata.get('provider', 'gemini') == 'gemini':
        if metadata.get('on_error', 'fallback') == 'stop' and not os.getenv('GEMINI_API_KEY', '').strip():
            errors.append('GEMINI_API_KEY is required: create a key in Google AI Studio and add it to .env')
    platforms = publishing.get('platforms', [])
    if 'youtube' in platforms:
        if not os.getenv('YOUTUBE_TARGET_CHANNEL_ID', '').strip():
            errors.append('Set YOUTUBE_TARGET_CHANNEL_ID to the actual clipper channel ID (run clipforge youtube-check)')
        token_path = workspace_path(root, os.getenv('YOUTUBE_TOKEN_FILE', '.youtube_token.json'))
        if not token_path.is_file():
            errors.append(f'YouTube OAuth token missing ({token_path}); run clipforge youtube-auth')
    if 'instagram' in platforms:
        if not os.getenv('INSTAGRAM_TARGET_USER_ID', '').strip():
            errors.append('Set INSTAGRAM_TARGET_USER_ID to the connected clipper Creator account ID (run clipforge instagram-check)')
        from clipforge.instagram_auth import read_token_file, token_file_path
        target = token_file_path()
        if not target.is_absolute():
            target = root / target
        try:
            token_record = read_token_file(target)
        except (ValueError, RuntimeError, OSError) as exc:
            errors.append(f'Instagram token file invalid: {exc}')
            token_record = None
        if not token_record and not (os.getenv('INSTAGRAM_USER_ID') and os.getenv('INSTAGRAM_ACCESS_TOKEN')):
            errors.append('Instagram token missing; run clipforge instagram-connect')
        configured_target = os.getenv('INSTAGRAM_TARGET_USER_ID', '').strip()
        local_uid = (token_record or {}).get('user_id') or os.getenv('INSTAGRAM_USER_ID')
        if configured_target and local_uid and configured_target != str(local_uid):
            errors.append('INSTAGRAM_TARGET_USER_ID does not match the saved Instagram token account')
        if not publishing.get('instagram_upload_s3', False):
            errors.append('Instagram auto-post needs instagram_upload_s3=true')
        if not os.getenv('S3_BUCKET'):
            errors.append('S3_BUCKET is required for Instagram hosting')
        if not os.getenv('S3_PUBLIC_BASE_URL', '').startswith('https://'):
            errors.append('S3_PUBLIC_BASE_URL must be a public HTTPS URL (not the S3 API endpoint)')
    return errors


def diagnose(config: dict):
    root = Path(config["_root"])
    discovery = config.get("discovery", {})
    publishing = config.get("publishing", {})
    path = workspace_path(root, config.get("rights_file", "authorized_sources.json"))
    if path.is_file():
        rights = load_rights_index(path)
    else:
        rights = {'videos': {}, 'channels': {}}
        print(f"SETUP REQUIRED: authorized sources file missing ({path}); copy authorized_sources.example.json")
    print("Discovery API key:", "SET" if os.getenv("YOUTUBE_API_KEY") else "MISSING")
    print("Search topics:", discovery.get("queries", []))
    print("Authorized video entries:", len(rights.get("videos", {})))
    print("Authorized channels:", len(rights.get("channels", {})))
    print("Clip selection:", config.get("automation", {}).get("selection_mode", "transcript"))
    print("Automatic source ranking:", config.get('video_selection', {}).get('enabled', False))
    print("No-heatmap policy:", config.get("automation", {}).get("missing_heatmap", "skip"))
    from clipforge.custom_links import load_links, custom_queue_path
    custom = load_links(custom_queue_path(config)) if config.get("custom_links", {}).get("enabled", True) else []
    print("Priority custom YouTube links:", len(custom))
    print("Custom links file:", custom_queue_path(config))
    print("Auto publish:", publishing.get("auto_publish", False))
    print("Publishing platforms:", publishing.get("platforms", []))
    metadata = config.get('metadata', {})
    print("Gemini AI caption generator:", "ENABLED" if metadata.get('enabled', False) else "DISABLED")
    if metadata.get('enabled', False):
        print("Gemini API key:", "SET" if os.getenv('GEMINI_API_KEY') else "MISSING")
        print("Gemini model:", os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite'))
        print("Gemini API failure policy:", metadata.get('on_error', 'fallback'))
    from clipforge.instagram_auth import instagram_status
    print("Instagram publishing connection:", instagram_status())
    # Show readiness even when auto_publish is off during initial setup.
    check = dict(config)
    check['publishing'] = {**publishing, 'auto_publish': True}
    issues = publishing_preflight(check)
    if issues:
        for msg in issues:
            print("SETUP REQUIRED:", msg)
    else:
        print("Local publishing preflight: OK (remote permissions and bucket accessibility not checked)")


def loop(config: dict, *, interval_minutes: int, dry_run: bool = False):
    while True:
        print("\n-- ClipForge cycle", datetime.now(timezone.utc).isoformat(), "--")
        try:
            run_cycle(config, dry_run=dry_run)
        except Exception as exc:
            print(f"Cycle failed (will retry on the next scheduled cycle): {type(exc).__name__}: {exc}")
            from clipforge.operations import notify_operator
            try:
                notify_operator('Cycle failed', f'Error type: {type(exc).__name__}; check worker logs and clipforge health.')
            except ValueError as alert_exc:
                print(f'Alert configuration invalid: {alert_exc}')
            from clipforge.email_alerts import alert_fatal_setup_failure
            alert_fatal_setup_failure(config, exc)
        time.sleep(max(1, interval_minutes) * 60)
