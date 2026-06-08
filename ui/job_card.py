"""A single job posting rendered as a tkinter card.

The card is purely presentational plus one callback: clicking ``[Open →]``
opens the posting URL in the browser and tells the parent to mark it viewed.
"""

from __future__ import annotations

import tkinter as tk
import webbrowser
from datetime import datetime, timezone
from typing import Callable

from . import styles


def _parse_seen_at(seen_at: str) -> datetime | None:
    """Parse SQLite's UTC ``seen_at`` string into an aware UTC datetime."""
    if not seen_at:
        return None
    try:
        dt = datetime.fromisoformat(str(seen_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def clock_time(seen_at: str) -> str:
    """Exact local clock time like '3:42 PM' for the Today tab."""
    dt = _parse_seen_at(seen_at)
    if dt is None:
        return "unknown time"
    return dt.astimezone().strftime("%I:%M %p").lstrip("0")


def relative_time(seen_at: str) -> str:
    """Human relative time like 'just now', '2 hours ago', 'yesterday 4:12 PM'."""
    dt = _parse_seen_at(seen_at)
    if dt is None:
        return "unknown time"
    now = datetime.now(timezone.utc)
    delta = now - dt
    secs = delta.total_seconds()
    local = dt.astimezone()

    if secs < 0:
        return "just now"
    if secs < 60:
        return "just now"
    if secs < 3600:
        mins = int(secs // 60)
        return f"{mins} minute{'s' if mins != 1 else ''} ago"
    if secs < 86400 and now.astimezone().date() == local.date():
        hrs = int(secs // 3600)
        return f"{hrs} hour{'s' if hrs != 1 else ''} ago"
    if (now.astimezone().date() - local.date()).days == 1:
        return f"yesterday {local.strftime('%I:%M %p').lstrip('0')}"
    return local.strftime("%b %d, %I:%M %p")


class JobCard(tk.Frame):
    """One job posting. ``on_open`` is called with the job_id after launch."""

    def __init__(
        self,
        parent: tk.Widget,
        job: dict,
        on_open: Callable[[str], None],
        *,
        unread: bool = False,
        clicked_badge: bool = False,
        exact_time: bool = False,
    ) -> None:
        bg = styles.CARD_BG_UNREAD if unread else styles.CARD_BG
        super().__init__(parent, bg=bg, highlightthickness=0)
        self._job = job
        self._on_open = on_open
        self._bg = bg
        self._clicked_badge = clicked_badge
        self._badge: tk.Label | None = None

        # Left accent stripe (only for unread/yesterday cards).
        stripe = tk.Frame(
            self,
            bg=styles.ACCENT if unread else bg,
            width=styles.ACCENT_STRIPE_W,
        )
        stripe.pack(side="left", fill="y")

        body = tk.Frame(self, bg=bg)
        body.pack(side="left", fill="both", expand=True, padx=styles.CARD_PAD_X, pady=styles.CARD_PAD_Y)

        # Top row: company (bold) on the left, [Open →] on the right.
        top = tk.Frame(body, bg=bg)
        top.pack(fill="x")
        tk.Label(
            top,
            text=(job.get("company") or "Unknown")[:48],
            font=styles.FONT_TITLE,
            fg=styles.TEXT_PRIMARY,
            bg=bg,
            anchor="w",
        ).pack(side="left")
        open_btn = tk.Button(
            top,
            text="Open →",
            font=styles.FONT_SMALL,
            fg="#ffffff",
            bg=styles.ACCENT,
            activebackground=styles.ACCENT_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=10,
            pady=2,
            cursor="hand2",
            command=self._open,
        )
        open_btn.pack(side="right")

        # Optional clicked/not-clicked flag (Today tab), left of the Open button.
        if clicked_badge:
            self._badge = tk.Label(
                top,
                font=styles.FONT_SMALL,
                bg=bg,
                anchor="e",
            )
            self._badge.pack(side="right", padx=(0, 10))
            self._render_badge(bool(job.get("user_clicked")))

        # Title.
        tk.Label(
            body,
            text=(job.get("title") or "Unknown")[:90],
            font=styles.FONT_BODY,
            fg=styles.TEXT_PRIMARY,
            bg=bg,
            anchor="w",
            justify="left",
            wraplength=560,
        ).pack(fill="x", pady=(2, 4))

        # Meta line: location • source • time. The Today tab shows the exact
        # clock time the job was scanned; elsewhere a friendlier relative time.
        when = clock_time if exact_time else relative_time
        meta = (
            f"{(job.get('location') or 'Unknown')[:40]}  •  "
            f"{job.get('source') or 'Unknown'}  •  "
            f"{when(job.get('seen_at', ''))}"
        )
        tk.Label(
            body,
            text=meta,
            font=styles.FONT_SMALL,
            fg=styles.TEXT_SECONDARY,
            bg=bg,
            anchor="w",
        ).pack(fill="x")

    def _render_badge(self, clicked: bool) -> None:
        """Paint the clicked/not-clicked flag for the Today tab."""
        if self._badge is None:
            return
        if clicked:
            self._badge.configure(text="✓ Clicked", fg=styles.CLICKED_FG, bg=self._bg)
        else:
            self._badge.configure(text="○ Not clicked", fg=styles.UNCLICKED_FG, bg=self._bg)

    def _open(self) -> None:
        url = self._job.get("url") or ""
        if url and url != "Unknown":
            webbrowser.open(url)
        job_id = self._job.get("job_id")
        if job_id:
            self._on_open(job_id)
        # Flip the flag immediately so the Today tab reflects the click without
        # waiting for a full redraw.
        self._job["user_clicked"] = 1
        if self._clicked_badge:
            self._render_badge(True)
