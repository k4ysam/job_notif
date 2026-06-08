"""SQLite job store.

The ``seen_jobs`` table is the single source of truth that prevents duplicate
work, even across restarts. ``job_id`` is a deterministic SHA-256 of
``source|title|company|url`` so the same posting always hashes the same way.

Two responsibilities beyond dedup:
  * The background scraper writes new rows silently (no notification).
  * The UI app reads rows to render today's jobs / yesterday's unread, and
    marks them ``user_viewed`` once the user has looked at them.

Timestamps are stored by SQLite as UTC (``CURRENT_TIMESTAMP``). Any query that
reasons about "today" / "yesterday" / a clock-hour converts to local time with
the ``localtime`` modifier so grouping matches the user's wall clock.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_jobs (
    job_id       TEXT PRIMARY KEY,
    title        TEXT,
    company      TEXT,
    url          TEXT,
    location     TEXT,
    source       TEXT,
    seen_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_viewed  INTEGER DEFAULT 0,
    user_clicked INTEGER DEFAULT 0
);
"""

# Columns added after the original schema shipped. Applied idempotently on
# init so an existing seen_jobs.db upgrades in place without losing rows.
# ``user_viewed`` means the job was surfaced in the window; ``user_clicked``
# means the user actually opened the posting via [Open →] — a stronger signal
# the Today tab shows as a per-job flag.
_MIGRATIONS = {
    "location": "ALTER TABLE seen_jobs ADD COLUMN location TEXT",
    "user_viewed": "ALTER TABLE seen_jobs ADD COLUMN user_viewed INTEGER DEFAULT 0",
    "user_clicked": "ALTER TABLE seen_jobs ADD COLUMN user_clicked INTEGER DEFAULT 0",
}

# Small key/value side table used as a cross-process signal channel. The
# scraper and the UI run as separate processes; the UI watches keys here (e.g.
# ``last_cycle_at``) to know when to redraw, without any direct IPC.
_META_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

# Columns selected for rows handed to the UI / recap consumers.
_ROW_COLS = (
    "job_id, title, company, url, location, source, seen_at, "
    "user_viewed, user_clicked"
)


def compute_job_id(source: str, title: str, company: str, url: str) -> str:
    """Deterministic SHA-256 id for a posting. Must match across runs."""
    raw = f"{source}|{title}|{company}|{url}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _existing_columns(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("PRAGMA table_info(seen_jobs)").fetchall()
    return {row["name"] for row in rows}


def init_db(db_path: str | Path) -> None:
    """Create the seen_jobs table and apply any additive column migrations."""
    with _connect(db_path) as conn:
        conn.execute(_SCHEMA)
        conn.execute(_META_SCHEMA)
        present = _existing_columns(conn)
        for column, ddl in _MIGRATIONS.items():
            if column not in present:
                conn.execute(ddl)
                logger.info("Migrated seen_jobs: added column %r", column)
    logger.debug("DB initialised at %s", db_path)


def is_seen(db_path: str | Path, job_id: str) -> bool:
    """Return True if job_id is already recorded."""
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM seen_jobs WHERE job_id = ? LIMIT 1", (job_id,)
        ).fetchone()
    return row is not None


def mark_seen(
    db_path: str | Path,
    job_id: str,
    title: str,
    company: str,
    url: str,
    location: str,
    source: str,
) -> bool:
    """Insert a job record. Idempotent: a repeat job_id is ignored.

    Returns True if the row was newly inserted, False if it was already known.
    Callers use this to count genuinely-new jobs without a separate is_seen
    round-trip.
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO seen_jobs "
            "(job_id, title, company, url, location, source) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, title, company, url, location, source),
        )
        return cur.rowcount > 0


def set_meta(db_path: str | Path, key: str, value: str) -> None:
    """Upsert a key/value pair into the meta side table."""
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, str(value)),
        )


def get_meta(db_path: str | Path, key: str, default: str | None = None) -> str | None:
    """Return the value for ``key``, or ``default`` if it is not set."""
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = ? LIMIT 1", (key,)
        ).fetchone()
    return row["value"] if row else default


def get_recent_jobs(db_path: str | Path, limit: int = 50) -> list[dict]:
    """Return the most recently seen jobs, newest first (used by --list-recent)."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_ROW_COLS} FROM seen_jobs "
            "ORDER BY seen_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_jobs_since(db_path: str | Path, since_iso: str) -> list[dict]:
    """Return jobs whose ``seen_at`` is strictly after ``since_iso`` (UTC).

    ``since_iso`` is compared as a UTC timestamp string ("YYYY-MM-DD HH:MM:SS"),
    matching SQLite's CURRENT_TIMESTAMP storage. Used by the nudge to count what
    arrived since the previous nudge.
    """
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_ROW_COLS} FROM seen_jobs "
            "WHERE seen_at > ? ORDER BY seen_at DESC, rowid DESC",
            (since_iso,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_todays_jobs(db_path: str | Path) -> list[dict]:
    """Return jobs seen today (local time), newest first.

    Drives the UI's "Today's jobs" list, which the window groups by clock-hour.
    """
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_ROW_COLS} FROM seen_jobs "
            "WHERE date(seen_at, 'localtime') = date('now', 'localtime') "
            "ORDER BY seen_at DESC, rowid DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_yesterdays_jobs(db_path: str | Path) -> list[dict]:
    """Return jobs seen yesterday (local midnight-to-midnight), newest first."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_ROW_COLS} FROM seen_jobs "
            "WHERE date(seen_at, 'localtime') = "
            "date('now', 'localtime', '-1 day') "
            "ORDER BY seen_at DESC, rowid DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_unseen_by_user(db_path: str | Path) -> list[dict]:
    """Return jobs the user has not yet opened (``user_viewed = 0``).

    The morning recap intersects this with yesterday's jobs; the UI uses it to
    populate the pinned "Yesterday's unread" section.
    """
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {_ROW_COLS} FROM seen_jobs "
            "WHERE user_viewed = 0 ORDER BY seen_at DESC, rowid DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def mark_viewed(db_path: str | Path, job_id: str) -> None:
    """Flag a job as surfaced so it stops appearing in unread sections."""
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE seen_jobs SET user_viewed = 1 WHERE job_id = ?", (job_id,)
        )


def mark_clicked(db_path: str | Path, job_id: str) -> None:
    """Flag a job as opened by the user via [Open →].

    Clicking implies surfacing, so ``user_viewed`` is set too — that keeps the
    two flags consistent (a clicked job is always also viewed).
    """
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE seen_jobs SET user_clicked = 1, user_viewed = 1 "
            "WHERE job_id = ?",
            (job_id,),
        )


def cleanup_old(db_path: str | Path, days: int = 7) -> int:
    """Delete rows older than ``days``. Returns the number removed.

    Keeps the store lean. Run once on startup. Note: pruning a job means it can
    re-surface if it is still live and re-scraped, which is acceptable for rows
    this old.
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM seen_jobs WHERE seen_at < datetime('now', ?)",
            (f"-{int(days)} days",),
        )
        removed = cur.rowcount
    if removed:
        logger.info("Pruned %d job(s) older than %d days from the store.", removed, days)
    return removed
