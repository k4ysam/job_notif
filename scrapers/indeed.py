"""Indeed scraper via the public RSS endpoint.

Indeed exposes per-search RSS feeds: each entry is a posting, with the company
name embedded in the summary HTML. We parse with feedparser + BeautifulSoup.

Note: Indeed has been progressively restricting public RSS. If a feed returns
nothing the function simply yields an empty list — the other sources carry on.
"""

from __future__ import annotations

import logging
import time
import urllib.parse

import feedparser
from bs4 import BeautifulSoup

from .filters import is_recent, passes_filter

logger = logging.getLogger(__name__)

_BASE = "https://www.indeed.com/rss"
_SLEEP_SECONDS = 2
_SOURCE = "Indeed"


def _extract_company(summary: str) -> str:
    """Company is usually the first <b>...</b> inside the RSS summary."""
    if not summary:
        return "Unknown"
    soup = BeautifulSoup(summary, "html.parser")
    bold = soup.find("b")
    if bold and bold.get_text(strip=True):
        return bold.get_text(strip=True)
    return "Unknown"


def _fetch_one(query: str, location: str) -> list[dict]:
    # co=ca restricts results to Canadian postings at the source.
    params = urllib.parse.urlencode(
        {"q": query, "l": location, "co": "ca", "sort": "date", "fromage": 1}
    )
    url = f"{_BASE}?{params}"
    feed = feedparser.parse(url)

    jobs: list[dict] = []
    for entry in feed.entries:
        title = getattr(entry, "title", "").strip()
        if not passes_filter(title):
            continue
        if not is_recent(getattr(entry, "published_parsed", None)):
            continue
        jobs.append(
            {
                "title": title or "Unknown",
                "company": _extract_company(getattr(entry, "summary", "")),
                "url": getattr(entry, "link", "").strip() or "Unknown",
                "location": location or "Unknown",
                "source": _SOURCE,
            }
        )
    return jobs


def fetch(queries: list[str], locations: list[str]) -> list[dict]:
    """Fetch entry-level postings across all query x location combos."""
    results: list[dict] = []
    combos = [(q, l) for q in queries for l in locations]
    for query, location in combos:
        try:
            found = _fetch_one(query, location)
            logger.info("Indeed: %d hits for %r in %r", len(found), query, location)
            results.extend(found)
        except Exception as exc:
            logger.error("Indeed feed failed for %r/%r: %s", query, location, exc)
        time.sleep(_SLEEP_SECONDS)
    return results
