"""Hacker News "Ask HN: Who is hiring?" scraper via the free Algolia API.

The monthly "Who is hiring?" thread (posted by user ``whoishiring``) is one of
the richest zero-curation sources of startup roles. We:
  1. Find the most recent "Who is hiring?" story.
  2. Pull its top-level comments (each comment == one job posting).
  3. Keep Canada/Remote postings whose role passes the title filter.

No API key required. All failures degrade to an empty list.
"""

from __future__ import annotations

import logging
import re

import requests
from bs4 import BeautifulSoup

from .filters import CANADA_LOCATIONS, is_canada, is_recent, passes_filter

logger = logging.getLogger(__name__)

_SEARCH = "http://hn.algolia.com/api/v1/search_by_date"
_ITEM = "http://hn.algolia.com/api/v1/items/{id}"
_SOURCE = "HN/Startup"
_HEADERS = {"User-Agent": "JobAlertSystem/1.0 (personal use)"}

def _latest_thread_id() -> int | None:
    """Return the story id of the newest 'Who is hiring?' thread, or None."""
    resp = requests.get(
        _SEARCH,
        params={
            "tags": "story,author_whoishiring",
            "query": "hiring",
            "hitsPerPage": 5,
        },
        headers=_HEADERS,
        timeout=15,
    )
    resp.raise_for_status()
    for hit in resp.json().get("hits", []):
        title = (hit.get("title") or "").lower()
        if "who is hiring" in title:
            return int(hit["objectID"])
    return None


def _display_location(text: str) -> str:
    """Pick a human-readable Canadian location token for display, else 'Remote'.

    Used only for the toast body; the keep/drop decision is is_canada() on the
    full first line, which also rejects foreign-qualified remote postings.
    """
    low = text.lower()
    for token in CANADA_LOCATIONS:
        if token in low:
            return token.title()
    return "Remote"


def _parse_comment(child: dict) -> dict | None:
    """Turn one top-level HN comment into a job dict, or None if not a match."""
    raw_html = child.get("text") or ""
    if not raw_html:
        return None

    # Only alert on comments posted in the last 24h (created_at_i is a unix ts).
    # The monthly thread spans weeks; this keeps us to genuinely fresh postings.
    if not is_recent(child.get("created_at_i")):
        return None

    text = BeautifulSoup(raw_html, "html.parser").get_text("\n").strip()
    if not text:
        return None

    # First non-empty line is conventionally "Company | Role | Location | ...".
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    segments = [s.strip() for s in re.split(r"[|–-]", first_line) if s.strip()]

    company = segments[0] if segments else "Unknown"
    title = segments[1] if len(segments) > 1 else first_line

    if not passes_filter(title) and not passes_filter(first_line):
        return None

    # Canada-only gate on the full first line (carries the location context),
    # so "Remote - India" / "US-Remote" postings are rejected.
    if not is_canada(first_line):
        return None
    location = _display_location(first_line)

    comment_id = child.get("id")
    url = f"https://news.ycombinator.com/item?id={comment_id}" if comment_id else "Unknown"

    return {
        "title": (title or "Unknown")[:200],
        "company": (company or "Unknown")[:120],
        "url": url,
        "location": location,
        "source": _SOURCE,
    }


def fetch(queries: list[str], locations: list[str]) -> list[dict]:
    """Fetch Canada/Remote startup postings from the latest HN hiring thread.

    queries/locations are accepted for a uniform scraper signature but unused —
    the thread is global and we filter inline."""
    try:
        thread_id = _latest_thread_id()
        if thread_id is None:
            logger.warning("HN: could not locate a 'Who is hiring?' thread.")
            return []

        resp = requests.get(_ITEM.format(id=thread_id), headers=_HEADERS, timeout=20)
        resp.raise_for_status()
        story = resp.json()
    except Exception as exc:
        logger.error("HN scraper failed: %s", exc)
        return []

    jobs: list[dict] = []
    for child in story.get("children", []) or []:
        try:
            job = _parse_comment(child)
            if job:
                jobs.append(job)
        except Exception as exc:  # one bad comment never kills the batch
            logger.debug("HN: skipped a comment due to parse error: %s", exc)

    logger.info("HN: %d matching startup postings in thread %s", len(jobs), thread_id)
    return jobs
