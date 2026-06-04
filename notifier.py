"""Windows toast nudges via winotify.

In the UI+nudge architecture we never toast per job. There are exactly two
toasts, both of which simply point the user at the app:

  * notify_nudge()          -- periodic "X new jobs — open the app"
  * notify_morning_recap()  -- 9 AM "you have N unread jobs from yesterday"

Both carry an "Open App" action that launches ``open_app.bat`` (which starts
the tkinter UI). winotify only exists on Windows; the import is guarded so the
rest of the codebase runs on any OS, falling back to a logged line.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    from winotify import Notification, audio

    WINOTIFY_AVAILABLE = True
except ImportError:  # non-Windows, or winotify not installed
    WINOTIFY_AVAILABLE = False
    logger.warning("winotify unavailable — notifications will be logged, not shown.")

# App id shown as the toast's attribution line.
_APP_ID = "Job Board"

# Launcher the "Open App" button runs. Resolved next to this file so the toast
# action works regardless of the process's current working directory.
_OPEN_APP_BAT = Path(__file__).resolve().parent / "open_app.bat"


def _show(title: str, msg: str, *, with_open_button: bool) -> None:
    """Build and show a toast, attaching the Open App action when asked.

    Centralises the winotify dance so the two public nudges stay tiny. Any
    failure is swallowed and logged — a toast must never break the scheduler.
    """
    if not WINOTIFY_AVAILABLE:
        logger.info("[toast] %s — %s", title, msg.replace("\n", " | "))
        return
    try:
        toast = Notification(app_id=_APP_ID, title=title, msg=msg, duration="long")
        toast.set_audio(audio.Default, loop=False)
        if with_open_button:
            toast.add_actions(label="Open App", launch=str(_OPEN_APP_BAT))
        toast.show()
    except Exception as exc:  # never let a toast failure bubble into the loop
        logger.error("Failed to show toast %r: %s", title, exc)


def notify_nudge(count: int, *, peak: bool) -> None:
    """Fire the periodic "check the app" nudge.

    Caller decides *whether* to call this (peak always; off-peak only when
    count > 0); this function only decides the wording.
    """
    if peak:
        title = "🔔 New jobs this half-hour" if count else "🔔 Keep applying"
        msg = (
            f"{count} new job{'s' if count != 1 else ''} — open the app"
            if count
            else "No new jobs right now — keep sending applications."
        )
    else:
        title = "🌙 Late jobs just posted"
        msg = f"{count} late job{'s' if count != 1 else ''} just posted — open the app"
    _show(title, msg, with_open_button=True)


def notify_morning_recap(count: int) -> None:
    """Fire the 9 AM recap for yesterday's still-unread jobs.

    Caller skips this entirely when count == 0 (no empty toast).
    """
    title = "📋 Unread from yesterday"
    msg = f"{count} job{'s' if count != 1 else ''} from yesterday you haven't checked"
    _show(title, msg, with_open_button=True)
