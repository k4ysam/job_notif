"""Startup ATS scraper for Lever and Greenhouse public board APIs.

Most startups host their careers page on Lever or Greenhouse, both of which
expose a free, key-less JSON endpoint per company "board". The boards to poll
come from the STARTUP_BOARDS key in .env (parsed in config.py as a list of
``(platform, slug)`` tuples).

  Lever:      https://api.lever.co/v0/postings/{slug}?mode=json
  Greenhouse: https://boards-api.greenhouse.io/v1/boards/{slug}/jobs

Unknown slugs return 404 -> logged and skipped. Nothing here can crash the loop.
"""

from __future__ import annotations

import logging
import time

import requests

from config import config
from .filters import is_canada, passes_filter

logger = logging.getLogger(__name__)

_SLEEP_SECONDS = 2
_HEADERS = {"User-Agent": "JobAlertSystem/1.0 (personal use)"}

# These are curated startups, many US-based, so we keep only Canada/Remote roles
# via the shared is_canada() gate. Recency is intentionally NOT enforced here: a
# startup opening from last week you haven't seen is still worth a one-time toast
# (dedup prevents repeats).


def _company_from_slug(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").title()


def _fetch_lever(slug: str) -> list[dict]:
    url = f"https://api.lever.co/v0/postings/{slug}"
    resp = requests.get(url, params={"mode": "json"}, headers=_HEADERS, timeout=15)
    resp.raise_for_status()
    company = _company_from_slug(slug)

    jobs: list[dict] = []
    for post in resp.json():
        title = (post.get("text") or "").strip()
        if not passes_filter(title):
            continue
        location = ((post.get("categories") or {}).get("location") or "").strip()
        if not is_canada(location):
            continue
        jobs.append(
            {
                "title": title or "Unknown",
                "company": company,
                "url": (post.get("hostedUrl") or "Unknown").strip() or "Unknown",
                "location": location or "Unknown",
                "source": "Lever",
            }
        )
    return jobs


def _fetch_greenhouse(slug: str) -> list[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    resp = requests.get(url, headers=_HEADERS, timeout=15)
    resp.raise_for_status()
    company = _company_from_slug(slug)

    jobs: list[dict] = []
    for post in resp.json().get("jobs", []):
        title = (post.get("title") or "").strip()
        if not passes_filter(title):
            continue
        location = ((post.get("location") or {}).get("name") or "").strip()
        if not is_canada(location):
            continue
        jobs.append(
            {
                "title": title or "Unknown",
                "company": company,
                "url": (post.get("absolute_url") or "Unknown").strip() or "Unknown",
                "location": location or "Unknown",
                "source": "Greenhouse",
            }
        )
    return jobs


_DISPATCH = {"lever": _fetch_lever, "greenhouse": _fetch_greenhouse}


def fetch(queries: list[str], locations: list[str]) -> list[dict]:
    """Poll every configured startup board. queries/locations unused (boards
    come from config.startup_boards) — signature kept uniform with peers."""
    results: list[dict] = []
    for platform, slug in config.startup_boards:
        handler = _DISPATCH.get(platform)
        if handler is None:  # defensive; config already validated platforms
            continue
        try:
            found = handler(slug)
            logger.info("%s/%s: %d matching postings", platform, slug, len(found))
            results.extend(found)
        except requests.HTTPError as exc:
            logger.warning("%s board %r returned HTTP error (%s) — skipping.",
                           platform, slug, exc.response.status_code if exc.response else "?")
        except Exception as exc:
            logger.error("%s board %r failed: %s", platform, slug, exc)
        time.sleep(_SLEEP_SECONDS)
    return results
