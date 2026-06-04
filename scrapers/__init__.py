"""Scrapers package.

Shared filter helpers live in ``filters.py`` and are re-exported here so the
rest of the app can import them straight off the package, e.g.
``from scrapers import is_canada, is_recent, passes_filter``.
"""

from .filters import CANADA_LOCATIONS, is_canada, is_recent, passes_filter

__all__ = ["CANADA_LOCATIONS", "is_canada", "is_recent", "passes_filter"]
