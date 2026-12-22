"""Crash-aware, persistent SQLite state for automated processing and posting.

A network failure after attempting a post is ambiguous: to avoid duplicates, it
remains 'uncertain' and requires manual reconciliation, not automatic re-upload.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sqlite3


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class State:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(path), timeout=30)
        self.connection.execute("PRAGMA busy_timeout=30000")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS sources (
                video_id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL,
                manifest TEXT, error TEXT, updated_at TEXT NOT NULL,
                failures INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS alert_deliveries (
                alert_key TEXT PRIMARY KEY, last_sent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS posts (
                video_id TEXT NOT NULL, clip_index INTEGER NOT NULL,
                platform TEXT NOT NULL, status TEXT NOT NULL, remote_id TEXT,
                error TEXT, updated_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY(video_id, clip_index, platform)
            );
        """)
        # Non-destructive migration for existing state databases.
        source_cols = {r[1] for r in self.connection.execute("PRAGMA table_info(sources)")}
        if "failures" not in source_cols:
            self.connection.execute("ALTER TABLE sources ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
        cols = {r[1] for r in self.connection.execute("PRAGMA table_info(posts)")}
        if "attempts" not in cols:
            self.connection.execute("ALTER TABLE posts ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1")
        self.connection.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.connection.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str):
        with self.connection:
            self.connection.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def close(self):
        self.connection.close()

    def source_available(self, video_id: str, *, retry_after_hours: float = 24.0) -> bool:
        """Read-only queue check: do not spend heatmap lookups on completed jobs.

        Retry errors and quality skips after a cooldown. In-progress jobs are
        also retried after a cooldown so a crash cannot block them forever.
        """
        row = self.connection.execute(
            "SELECT status,updated_at FROM sources WHERE video_id=?", (video_id,)
        ).fetchone()
        if not row:
            return True
        status, updated_at = row
        if status not in ("failed", "processing", "skipped_no_heatmap", "deferred_low_quality"):
            return False
        try:
            elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(updated_at)
        except (TypeError, ValueError):
            return False
        return elapsed >= timedelta(hours=max(1, retry_after_hours))

    def claim_source(self, video_id: str, title: str, *, retry_after_hours: float = 24.0) -> bool:
        """Reserve a source once, retrying failed/stale jobs only after cooldown."""
        with self.connection:
            row = self.connection.execute(
                "SELECT status,updated_at FROM sources WHERE video_id=?", (video_id,)
            ).fetchone()
            if row:
                status, updated_at = row
                if status not in ("failed", "processing", "skipped_no_heatmap", "deferred_low_quality"):
                    return False
                try:
                    elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(updated_at)
                except (ValueError, TypeError):
                    return False
                if elapsed < timedelta(hours=max(1, retry_after_hours)):
                    return False
                self.connection.execute(
                    "UPDATE sources SET title=?, status='processing', error=NULL, updated_at=? WHERE video_id=?",
                    (title, now(), video_id),
                )
                return True
            self.connection.execute("INSERT INTO sources (video_id,title,status,updated_at) VALUES (?,?,?,?)",
                                    (video_id, title, "processing", now()))
            return True

    def finish_source(self, video_id: str, manifest: Path):
        with self.connection:
            self.connection.execute("UPDATE sources SET status='processed',manifest=?,error=NULL,failures=0,updated_at=? WHERE video_id=?",
                                    (str(manifest.resolve()), now(), video_id))

    def skip_source(self, video_id: str, reason: str, *, status: str = "skipped_no_heatmap"):
        """Retry unavailable or low-quality replay candidates after a cooldown."""
        if status not in ('skipped_no_heatmap', 'deferred_low_quality'):
            raise ValueError('Invalid skip status')
        with self.connection:
            self.connection.execute(
                "UPDATE sources SET status=?,error=?,updated_at=? WHERE video_id=?",
                (status, reason[:1000], now(), video_id),
            )

    def fail_source(self, video_id: str, exc: Exception):
        with self.connection:
            self.connection.execute("UPDATE sources SET status='failed',failures=failures+1,error=?,updated_at=? WHERE video_id=?",
                                    (str(exc)[:1000], now(), video_id))

    def claim_post(self, video_id: str, clip_index: int, platform: str, *,
                   retry_after_minutes: int = 60, max_attempts: int = 3) -> bool:
        """Claim a first attempt or a *provably pre-publication* retry.

        Inflight, uncertain and published posts NEVER retry automatically:
        an unknown API outcome might already have created a public post.
        """
        with self.connection:
            row = self.connection.execute(
                "SELECT status,updated_at,attempts FROM posts WHERE video_id=? AND clip_index=? AND platform=?",
                (video_id, clip_index, platform)).fetchone()
            if row is not None:
                status, updated_at, attempts = row
                if status != 'retryable' or attempts >= max(1, max_attempts):
                    return False
                try:
                    age = datetime.now(timezone.utc) - datetime.fromisoformat(updated_at)
                except (TypeError, ValueError):
                    return False
                if age < timedelta(minutes=max(1, retry_after_minutes)):
                    return False
                self.connection.execute(
                    "UPDATE posts SET status='inflight', attempts=attempts+1, error=NULL, updated_at=? "
                    "WHERE video_id=? AND clip_index=? AND platform=?",
                    (now(), video_id, clip_index, platform))
                return True
            self.connection.execute(
                "INSERT INTO posts (video_id,clip_index,platform,status,updated_at,attempts) "
                "VALUES (?,?,?,?,?,1)",
                (video_id, clip_index, platform, "inflight", now()))
            return True

    def retryable_post(self, video_id: str, clip_index: int, platform: str, exc: Exception):
        """Only for errors positively known to occur before platform publication began."""
        with self.connection:
            self.connection.execute(
                "UPDATE posts SET status='retryable',error=?,updated_at=? "
                "WHERE video_id=? AND clip_index=? AND platform=?",
                (str(exc)[:1000], now(), video_id, clip_index, platform))

    def post_overview(self, *, max_attempts: int = 3) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT status, attempts, COUNT(*) FROM posts GROUP BY status, attempts").fetchall()
        result = {'published': 0, 'uncertain': 0, 'inflight': 0,
                  'retryable': 0, 'retry_exhausted': 0}
        for status, attempts, count in rows:
            if status == 'retryable' and attempts >= max_attempts:
                result['retry_exhausted'] += count
            else:
                result[status] = result.get(status, 0) + count
        return result

    def finish_post(self, video_id: str, clip_index: int, platform: str, remote_id: str):
        with self.connection:
            self.connection.execute("UPDATE posts SET status='published',remote_id=?,error=NULL,updated_at=? "
                                    "WHERE video_id=? AND clip_index=? AND platform=?",
                                    (remote_id, now(), video_id, clip_index, platform))

    def uncertain_post(self, video_id: str, clip_index: int, platform: str, exc: Exception):
        with self.connection:
            self.connection.execute("UPDATE posts SET status='uncertain',error=?,updated_at=? "
                                    "WHERE video_id=? AND clip_index=? AND platform=?",
                                    (str(exc)[:1000], now(), video_id, clip_index, platform))

    def list_sources(self):
        return self.connection.execute("SELECT video_id,title,status,manifest,error FROM sources ORDER BY updated_at DESC").fetchall()

    def list_posts(self):
        return self.connection.execute("SELECT video_id,clip_index,platform,status,remote_id,error FROM posts ORDER BY updated_at DESC").fetchall()

    def alert_due(self, key: str, *, cooldown_hours: float = 24.0) -> bool:
        """Rate-limit repeated emails for one unresolved condition across restarts."""
        row = self.connection.execute(
            "SELECT last_sent_at FROM alert_deliveries WHERE alert_key=?", (key,)).fetchone()
        if not row:
            return True
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(row[0])
            return age >= timedelta(hours=max(1.0, cooldown_hours))
        except (TypeError, ValueError):
            return True

    def mark_alert_sent(self, key: str) -> None:
        """Only mark *after* a successful SMTP send."""
        with self.connection:
            self.connection.execute(
                "INSERT INTO alert_deliveries (alert_key,last_sent_at) VALUES (?,?) "
                "ON CONFLICT(alert_key) DO UPDATE SET last_sent_at=excluded.last_sent_at",
                (key, now()))

    def manual_post_incidents(self, *, max_attempts: int = 3,
                              stale_minutes: float = 30.0) -> list[tuple[str,int,str,str]]:
        """Only issues that cannot be safely retried without human intervention."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(5, stale_minutes))
        rows = self.connection.execute(
            "SELECT video_id,clip_index,platform,status,attempts,updated_at FROM posts "
            "WHERE status IN ('uncertain','inflight','retryable')"
        ).fetchall()
        result = []
        for video_id, index, platform, status, attempts, updated_at in rows:
            if status == 'uncertain':
                kind = 'uncertain'
            elif status == 'retryable' and attempts >= max(1, max_attempts):
                kind = 'retry_exhausted'
            elif status == 'inflight':
                try:
                    if datetime.fromisoformat(updated_at) > cutoff:
                        continue
                except (TypeError, ValueError):
                    continue
                kind = 'stale_inflight'
            else:
                continue
            result.append((video_id, index, platform, kind))
        return result

    def manual_source_incidents(self, *, failures_after: int = 3) -> list[str]:
        """Sources whose repeated processing failures need debugging by a human."""
        rows = self.connection.execute(
            "SELECT video_id FROM sources WHERE status='failed' AND failures >= ?",
            (max(1, failures_after),)).fetchall()
        return [row[0] for row in rows]
