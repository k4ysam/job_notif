"""Windows toast notifications via winotify.

winotify only exists on Windows. The import is guarded so the rest of the
codebase (scrapers, db, scheduler logic) can be exercised on any OS — when
winotify is unavailable we fall back to a logged line instead of a toast.
"""

from __future__ import annotations

import logging
import urllib.parse

logger = logging.getLogger(__name__)

try:
    from winotify import Notification, audio

    WINOTIFY_AVAILABLE = True
except ImportError:  # non-Windows, or winotify not installed
    WINOTIFY_AVAILABLE = False
    logger.warning("winotify unavailable — notifications will be logged, not shown.")

# App id shown as the toast's attribution line.
_APP_ID = "Job Alert System"

# winotify launches the URL via the shell; keep URL-significant chars intact.
_URL_SAFE = "/:?=&%#@+,;~"


def _safe_url(url: str) -> str:
    """URL-encode just enough that winotify's launch action stays valid."""
    return urllib.parse.quote(url, safe=_URL_SAFE)


def notify_job(title: str, company: str, location: str, url: str, source: str) -> None:
    """Show (or log) a toast for a single new job posting."""
    body = f"{title}\n{location} - via {source}"

    if not WINOTIFY_AVAILABLE:
        logger.info("[toast:job] %s | %s | %s | %s", company, title, location, url)
        return

    try:
        toast = Notification(
            app_id=_APP_ID,
            title=f"New: {company}",
            msg=body,
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
        if url:
            toast.add_actions(label="Open Job", launch=_safe_url(url))
        toast.show()
    except Exception as exc:  # never let a toast failure bubble into the loop
        logger.error("Failed to show job toast for %s @ %s: %s", title, company, exc)


def notify_recap(count: int, top_jobs: list[dict]) -> None:
    """Show (or log) a morning recap of jobs seen overnight.

    ``top_jobs`` is the (already truncated) list of jobs to name in the body;
    the "Open Log" button opens the log file with its default handler.
    """
    lines = []
    for job in top_jobs:
        title = (job.get("title") or "Unknown")[:60]
        company = (job.get("company") or "Unknown")[:40]
        lines.append(f"- {title} ({company})")
    body = "\n".join(lines)[:200] or "See the log for details."

    if not WINOTIFY_AVAILABLE:
        logger.info("[toast:recap] %d new jobs overnight | %s", count, body.replace("\n", " | "))
        return

    try:
        from config import config  # local import to avoid a circular dependency

        toast = Notification(
            app_id=_APP_ID,
            title=f"{count} new jobs overnight",
            msg=body,
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
        toast.add_actions(label="Open Log", launch=str(config.log_file))
        toast.show()
    except Exception as exc:
        logger.error("Failed to show recap toast: %s", exc)


def notify_reminder() -> None:
    """Show (or log) the daily 'go apply to jobs' reminder toast."""
    if not WINOTIFY_AVAILABLE:
        logger.info("[toast:reminder] Time to Apply! Send out applications today.")
        return

    try:
        toast = Notification(
            app_id=_APP_ID,
            title="Time to Apply!",
            msg="Check your tracker and send out applications today.",
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
        toast.show()
    except Exception as exc:
        logger.error("Failed to show reminder toast: %s", exc)
