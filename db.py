"""SQLite dedup store.

The ``seen_jobs`` table is the single source of truth that prevents duplicate
toast notifications, even across restarts. ``job_id`` is a deterministic
SHA-256 of ``source|title|company|url`` so the same posting always hashes the
same way.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_jobs (
    job_id   TEXT PRIMARY KEY,
    title    TEXT,
    company  TEXT,
    url      TEXT,
    source   TEXT,
    seen_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def compute_job_id(source: str, title: str, company: str, url: str) -> str:
    """Deterministic SHA-256 id for a posting. Must match across runs."""
    raw = f"{source}|{title}|{company}|{url}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | Path) -> None:
    """Create the seen_jobs table if it doesn't exist."""
    with _connect(db_path) as conn:
        conn.execute(_SCHEMA)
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
    source: str,
) -> None:
    """Insert a job record. Idempotent: a repeat job_id is ignored."""
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen_jobs (job_id, title, company, url, source) "
            "VALUES (?, ?, ?, ?, ?)",
            (job_id, title, company, url, source),
        )


def get_recent_jobs(
    db_path: str | Path, limit: int = 50, hours: int | None = None
) -> list[dict]:
    """Return recently seen jobs, newest first.

    By default returns the most recent ``limit`` rows. If ``hours`` is given,
    instead returns every job seen within that many hours (used by the morning
    recap to summarise overnight finds).
    """
    with _connect(db_path) as conn:
        if hours is not None:
            rows = conn.execute(
                "SELECT title, company, url, source, seen_at FROM seen_jobs "
                "WHERE seen_at >= datetime('now', ?) "
                "ORDER BY seen_at DESC, rowid DESC",
                (f"-{int(hours)} hours",),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT title, company, url, source, seen_at FROM seen_jobs "
                "ORDER BY seen_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [dict(row) for row in rows]


def cleanup_old(db_path: str | Path, days: int = 7) -> int:
    """Delete rows older than ``days``. Returns the number removed.

    Keeps the dedup store lean. Run once on startup. Note: pruning a job means
    it can re-notify if it is still live and re-scraped, which is acceptable for
    rows this old.
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM seen_jobs WHERE seen_at < datetime('now', ?)",
            (f"-{int(days)} days",),
        )
        removed = cur.rowcount
    if removed:
        logger.info("Pruned %d job(s) older than %d days from the dedup store.", removed, days)
    return removed
