"""Remotive.io scraper via its free public JSON API (no key required).

Best source for fully-remote roles, including remote-first startups. We pull
the software-dev category and keep only Canada/Worldwide/Remote-eligible
postings that pass the title filter.
"""

from __future__ import annotations

import logging

import requests

from .filters import is_canada, is_recent, passes_filter

logger = logging.getLogger(__name__)

_API = "https://remotive.com/api/remote-jobs"
_SOURCE = "Remotive"

_HEADERS = {"User-Agent": "JobAlertSystem/1.0 (personal use)"}


def fetch(queries: list[str], locations: list[str]) -> list[dict]:
    """Fetch remote software-dev postings. queries/locations are unused here
    (the API filters by category), but the signature stays uniform with the
    other scrapers so the orchestrator can call them all the same way."""
    try:
        resp = requests.get(
            _API,
            params={"category": "software-dev", "limit": 50},
            headers=_HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.error("Remotive API failed: %s", exc)
        return []

    jobs: list[dict] = []
    for item in payload.get("jobs", []):
        title = (item.get("title") or "").strip()
        if not passes_filter(title):
            continue
        if not is_recent(item.get("published_date")):
            continue
        location = (item.get("candidate_required_location") or "").strip()
        if not is_canada(location):
            continue
        jobs.append(
            {
                "title": title or "Unknown",
                "company": (item.get("company_name") or "Unknown").strip() or "Unknown",
                "url": (item.get("url") or "Unknown").strip() or "Unknown",
                "location": location or "Remote",
                "source": _SOURCE,
            }
        )

    logger.info("Remotive: %d matching remote postings", len(jobs))
    return jobs
