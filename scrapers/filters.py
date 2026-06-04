"""Shared filtering logic used by every scraper.

Defined once here so the keyword lists never drift out of sync between sources.
Three gates live here:
  * passes_filter() -- title is an entry-level technical role
  * is_canada()     -- location is Canada (or Canada-eligible remote)
  * is_recent()     -- posting is within the last 24 hours

All matching is case-insensitive. Re-exported from ``scrapers/__init__.py`` so
callers can do ``from scrapers import is_canada, is_recent``.
"""

from __future__ import annotations

import calendar
import email.utils
import time as _time
from datetime import datetime, timedelta, timezone

EXCLUDE_KEYWORDS = [
    "senior", "staff", "principal", "lead", "manager", "director",
    "sr.", "sr ", "vp", "head of", "architect",
]

INCLUDE_KEYWORDS = [
    "software", "developer", "engineer", "ml", "machine learning", "backend",
    "fullstack", "full-stack", "full stack", "python", "java", "typescript",
    "new grad", "junior", "entry",
]


def passes_filter(title: str) -> bool:
    """True if the title looks like an entry-level technical role.

    Rejects anything matching an exclude keyword (seniority signals), then
    requires at least one include keyword (technical / new-grad signals).
    """
    t = (title or "").lower()
    if any(kw in t for kw in EXCLUDE_KEYWORDS):
        return False
    return any(kw in t for kw in INCLUDE_KEYWORDS)


# Explicit Canadian signals -- presence of any of these means "keep".
CANADA_LOCATIONS = [
    "canada", "montreal", "montréal", "toronto", "vancouver", "ottawa",
    "calgary", "edmonton", "quebec", "québec", "ontario", "waterloo",
    "kitchener", "kanata", "mississauga", "hamilton", "winnipeg", "halifax",
    "victoria", "burnaby", "markham", "laval", "gatineau",
]

# Non-Canadian geographies. If a location names one of these but no Canadian
# signal, it's rejected -- even when it also says "remote" (e.g. "Remote - India",
# "US-Remote", "Remote (Seattle, WA only)"). Worldwide/anywhere count as foreign
# here because "Canada roles only" excludes global-remote postings.
_FOREIGN_MARKERS = [
    "united states", "u.s.", " usa", "usa ", "us only", "us-based", "us based",
    "us-remote", "us remote", " us,", " us ", "(us", "india", "united kingdom",
    " uk", "(uk", "europe", "emea", "apac", "latam", "australia", "brazil",
    "germany", "france", "poland", "ukraine", "philippines", "pakistan",
    "nigeria", "singapore", "mexico", "argentina", "new york", "san francisco",
    "seattle", "los angeles", "chicago", "austin", "boston", "denver",
    "worldwide", "anywhere", "global",
]


def is_canada(location: str) -> bool:
    """True if the location is Canadian (or a bare, Canada-eligible remote).

    Order matters:
      1. An explicit Canadian signal always wins (even in a multi-region string
         like "New York, or Remote (US/Canada)").
      2. Otherwise any foreign marker rejects it -- this is what stops
         "Remote - India" / "US-Remote" from slipping through on the word remote.
      3. A bare/unqualified "remote" with no foreign marker is Canada-eligible.

    Fail-closed: an empty/unknown location returns False.
    """
    loc = (location or "").lower()
    if any(kw in loc for kw in CANADA_LOCATIONS):
        return True
    if any(marker in loc for marker in _FOREIGN_MARKERS):
        return False
    return "remote" in loc


def is_recent(published, fmt: str | None = None, max_age_hours: int = 24) -> bool:
    """True if a posting is within ``max_age_hours``.

    Accepts a variety of inputs so each scraper can pass whatever its feed
    gives it: a ``time.struct_time`` (feedparser), a unix timestamp int/float
    (HN ``created_at_i``), or an ISO-8601 / RFC-822 string (Remotive, LinkedIn).

    Fails *open* (returns True) on missing or unparseable input -- we'd rather
    show a possibly-old job than silently drop a real one on a parse hiccup.
    """
    if published in (None, "", "Unknown"):
        return True

    try:
        dt: datetime | None = None
        if isinstance(published, _time.struct_time):
            dt = datetime.fromtimestamp(calendar.timegm(published), tz=timezone.utc)
        elif isinstance(published, (int, float)):
            dt = datetime.fromtimestamp(float(published), tz=timezone.utc)
        elif isinstance(published, str):
            s = published.strip()
            if fmt:
                dt = datetime.strptime(s, fmt)
            else:
                try:
                    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                except ValueError:
                    dt = email.utils.parsedate_to_datetime(s)

        if dt is None:
            return True
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - dt <= timedelta(hours=max_age_hours)
    except Exception:
        return True
