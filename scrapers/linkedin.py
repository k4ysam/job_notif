"""LinkedIn scraper via the public guest job-search fragment endpoint.

LinkedIn has no job RSS feed, but the guest "see more jobs" endpoint returns a
chunk of HTML cards we can parse with BeautifulSoup. This is best-effort:
LinkedIn aggressively rate-limits and may redirect to an auth wall. When that
happens we log and return [] rather than retrying or crashing.
"""

from __future__ import annotations

import logging
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

from .filters import is_recent, passes_filter

logger = logging.getLogger(__name__)

_BASE = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
_SLEEP_SECONDS = 3
_MAX_REQUESTS = 10  # hard cap per session to stay polite
_SOURCE = "LinkedIn"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}


def _text(card, selector: str) -> str:
    el = card.select_one(selector)
    return el.get_text(strip=True) if el and el.get_text(strip=True) else "Unknown"


def _canonical_url(href: str) -> str:
    """Strip LinkedIn's volatile query string so dedup is stable.

    Guest-search hrefs carry per-request ``refId``/``trackingId`` params that
    change on every fetch. Since the job_id hashes the URL, leaving them in
    makes the same posting look new each cycle. The canonical posting id lives
    in the path (``…-software-engineer-at-trulioo-4423091449``), so we drop the
    query and any trailing slash.
    """
    if not href or href == "Unknown":
        return "Unknown"
    return href.split("?", 1)[0].rstrip("/")


def _fetch_one(session: requests.Session, query: str, location: str) -> list[dict]:
    params = urllib.parse.urlencode(
        {
            "keywords": query,
            "location": location,
            "geoId": "101174742",  # LinkedIn geoId for Canada -- restrict at source
            "f_E": "2",            # entry level
            "f_TPR": "r86400",      # posted in last 24h
            "start": "0",
        }
    )
    url = f"{_BASE}?{params}"
    resp = session.get(url, headers=_HEADERS, timeout=15, allow_redirects=True)

    # Auth wall / throttle detection — bail immediately, no retries.
    if resp.status_code == 429 or "authwall" in resp.url:
        logger.warning("LinkedIn throttled/authwalled (status=%s) — skipping session.", resp.status_code)
        raise _AuthWall()
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    jobs: list[dict] = []
    for card in soup.select("li"):
        title = _text(card, ".base-search-card__title")
        if title == "Unknown" or not passes_filter(title):
            continue
        # Best-effort recency: the card's <time datetime="..."> if present.
        # is_recent() fails open when the timestamp is missing.
        time_el = card.select_one("time")
        posted = time_el.get("datetime") if time_el and time_el.has_attr("datetime") else None
        if not is_recent(posted):
            continue
        link = card.select_one("a.base-card__full-link")
        url_href = _canonical_url(link["href"].strip()) if link and link.has_attr("href") else "Unknown"
        jobs.append(
            {
                "title": title,
                "company": _text(card, ".base-search-card__subtitle"),
                "url": url_href or "Unknown",
                "location": _text(card, ".job-search-card__location"),
                "source": _SOURCE,
            }
        )
    return jobs


class _AuthWall(Exception):
    """Raised internally to abort the whole LinkedIn session on a wall/429."""


def fetch(queries: list[str], locations: list[str]) -> list[dict]:
    """Best-effort LinkedIn entry-level postings. Returns [] on any wall/error."""
    results: list[dict] = []
    requests_made = 0
    combos = [(q, l) for q in queries for l in locations]

    with requests.Session() as session:
        for query, location in combos:
            if requests_made >= _MAX_REQUESTS:
                logger.info("LinkedIn: hit per-session request cap (%d).", _MAX_REQUESTS)
                break
            try:
                found = _fetch_one(session, query, location)
                logger.info("LinkedIn: %d hits for %r in %r", len(found), query, location)
                results.extend(found)
            except _AuthWall:
                return results  # stop the whole session, keep what we have
            except Exception as exc:
                logger.error("LinkedIn failed for %r/%r: %s", query, location, exc)
            requests_made += 1
            time.sleep(_SLEEP_SECONDS)
    return results
