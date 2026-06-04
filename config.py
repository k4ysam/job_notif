"""Configuration loader.

Reads ``.env`` once at import time via python-dotenv and exposes a frozen
``Config`` dataclass. Every other module pulls its settings from here so that
queries, locations, times, and file paths are never hard-coded.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

from dotenv import load_dotenv
import os

logger = logging.getLogger(__name__)

# Project root = directory this file lives in. Output paths resolve against it
# so the tool behaves the same regardless of the current working directory.
ROOT = Path(__file__).resolve().parent

# Load .env from the project root (no-op if the file is absent).
load_dotenv(ROOT / ".env")

# Cap on query x location combinations, to avoid hammering feeds.
MAX_COMBINATIONS = 20


def _split_csv(raw: str) -> list[str]:
    """Split a comma-separated env value into a clean list of non-empty items."""
    return [item.strip() for item in raw.split(",") if item.strip()]


def _split_int_csv(raw: str) -> list[int]:
    """Split a comma-separated env value into ints, skipping non-numeric items."""
    out: list[int] = []
    for item in _split_csv(raw):
        try:
            out.append(int(item))
        except ValueError:
            logger.warning("Ignoring non-integer value %r in an int CSV setting", item)
    return out


def _parse_bool(raw: str, default: bool = False) -> bool:
    """Parse a truthy env string ('true'/'1'/'yes') into a bool."""
    return raw.strip().lower() in {"1", "true", "yes", "on"} if raw else default


@dataclass(frozen=True)
class Config:
    search_queries: list[str]
    locations: list[str]
    startup_boards: list[tuple[str, str]]  # (platform, slug)
    morning_reminder_time: str             # "HH:MM"
    scrape_interval_minutes: int
    log_file: Path
    db_file: Path
    # Scheduling windows (24h local clock).
    scrape_peak_start: int                 # peak scraping starts at this hour
    scrape_peak_stop: int                  # peak scraping ends at this hour (exclusive)
    scrape_offpeak_hours: list[int]        # discrete off-peak scrape hours
    nudge_interval_minutes: int            # peak nudge cadence
    scrape_weekdays_only: bool             # skip Saturday/Sunday scraping

    def is_peak_hour(self, hour: int) -> bool:
        """True if ``hour`` is within the peak scraping window [start, stop)."""
        return self.scrape_peak_start <= hour < self.scrape_peak_stop

    def get_search_combinations(self) -> list[tuple[str, str]]:
        """Return the query x location cartesian product, capped at MAX_COMBINATIONS."""
        combos = list(product(self.search_queries, self.locations))
        if len(combos) > MAX_COMBINATIONS:
            logger.debug(
                "Capping %d search combinations down to %d",
                len(combos),
                MAX_COMBINATIONS,
            )
        return combos[:MAX_COMBINATIONS]

    @property
    def reminder_hour(self) -> int:
        return int(self.morning_reminder_time.split(":")[0])

    @property
    def reminder_minute(self) -> int:
        return int(self.morning_reminder_time.split(":")[1])


def _parse_startup_boards(raw: str) -> list[tuple[str, str]]:
    """Parse STARTUP_BOARDS like 'lever:cohere,greenhouse:notion' into tuples.

    Unknown platforms or malformed entries are logged and skipped rather than
    raising, so a typo in .env never takes down the service.
    """
    valid_platforms = {"lever", "greenhouse"}
    boards: list[tuple[str, str]] = []
    for entry in _split_csv(raw):
        if ":" not in entry:
            logger.warning("Skipping malformed STARTUP_BOARDS entry (no ':'): %r", entry)
            continue
        platform, slug = entry.split(":", 1)
        platform, slug = platform.strip().lower(), slug.strip()
        if platform not in valid_platforms:
            logger.warning("Skipping unknown ATS platform %r in STARTUP_BOARDS", platform)
            continue
        if not slug:
            logger.warning("Skipping STARTUP_BOARDS entry with empty slug: %r", entry)
            continue
        boards.append((platform, slug))
    return boards


def load_config() -> Config:
    """Build a Config from the current environment (.env already loaded)."""
    return Config(
        search_queries=_split_csv(os.getenv("SEARCH_QUERIES", "")),
        locations=_split_csv(os.getenv("LOCATION", "")),
        startup_boards=_parse_startup_boards(os.getenv("STARTUP_BOARDS", "")),
        morning_reminder_time=os.getenv("MORNING_REMINDER_TIME", "09:00").strip(),
        scrape_interval_minutes=int(os.getenv("SCRAPE_INTERVAL_MINUTES", "30")),
        log_file=ROOT / os.getenv("LOG_FILE", "job_monitor.log").strip(),
        db_file=ROOT / os.getenv("DB_FILE", "seen_jobs.db").strip(),
        scrape_peak_start=int(os.getenv("SCRAPE_PEAK_START", "8")),
        scrape_peak_stop=int(os.getenv("SCRAPE_PEAK_STOP", "17")),
        scrape_offpeak_hours=_split_int_csv(os.getenv("SCRAPE_OFFPEAK_HOURS", "17,20,23")),
        nudge_interval_minutes=int(os.getenv("NUDGE_INTERVAL_MINUTES", "30")),
        scrape_weekdays_only=_parse_bool(os.getenv("SCRAPE_WEEKDAYS_ONLY", "true"), True),
    )


# Module-level singleton — import this everywhere.
config = load_config()
