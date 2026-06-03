"""Shared title-filtering logic used by every scraper.

Defined once here so the EXCLUDE/INCLUDE keyword lists never drift out of sync
between sources. All matching is case-insensitive.
"""

from __future__ import annotations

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
