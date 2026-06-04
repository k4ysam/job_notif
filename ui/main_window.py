"""The main job-board window.

A single scrollable tkinter window that reads the SQLite store and renders:
  * a pinned "Yesterday's unread" section (only when such jobs exist), and
  * "Today's jobs" grouped under clock-hour dividers.

The window never scrapes — it is a read/mark view over the DB the background
monitor writes. Opening a job (or simply displaying it) marks it viewed so it
stops surfacing in tomorrow's unread section.
"""

from __future__ import annotations

import logging
import tkinter as tk
from collections import OrderedDict
from datetime import datetime, timezone

import db
from config import config

from . import styles
from .job_card import JobCard

logger = logging.getLogger(__name__)


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._topmost = True

        root.title("Job Board")
        root.geometry(styles.WINDOW_SIZE)
        root.minsize(*styles.WINDOW_MIN)
        root.configure(bg=styles.BG)
        root.attributes("-topmost", self._topmost)

        self._build_header()
        self._build_scroll_area()
        self.refresh()

    # ─── Chrome ───────────────────────────────────────────────────────────
    def _build_header(self) -> None:
        bar = tk.Frame(self.root, bg=styles.BG)
        bar.pack(fill="x", padx=styles.PAD, pady=(styles.PAD, 6))

        tk.Label(
            bar, text="Job Board", font=styles.FONT_HEADER,
            fg=styles.TEXT_PRIMARY, bg=styles.BG,
        ).pack(side="left")

        for text, cmd in (("✕", self.root.destroy), ("Refresh", self.refresh)):
            tk.Button(
                bar, text=text, font=styles.FONT_SMALL, fg=styles.TEXT_PRIMARY,
                bg=styles.SOURCE_BADGE_BG, activebackground=styles.DIVIDER,
                activeforeground=styles.TEXT_PRIMARY, relief="flat", bd=0,
                padx=12, pady=3, cursor="hand2", command=cmd,
            ).pack(side="right", padx=(6, 0))

        self._pin_btn = tk.Button(
            bar, text="📌", font=styles.FONT_SMALL, fg=styles.TEXT_PRIMARY,
            bg=styles.ACCENT if self._topmost else styles.SOURCE_BADGE_BG,
            activebackground=styles.DIVIDER, relief="flat", bd=0,
            padx=10, pady=3, cursor="hand2", command=self._toggle_pin,
        )
        self._pin_btn.pack(side="right", padx=(6, 0))

    def _build_scroll_area(self) -> None:
        container = tk.Frame(self.root, bg=styles.BG)
        container.pack(fill="both", expand=True, padx=styles.PAD, pady=(0, styles.PAD))

        self._canvas = tk.Canvas(container, bg=styles.BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(container, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self._list = tk.Frame(self._canvas, bg=styles.BG)
        self._window_id = self._canvas.create_window((0, 0), window=self._list, anchor="nw")

        self._list.bind(
            "<Configure>",
            lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(self._window_id, width=e.width),
        )
        # Mouse-wheel scrolling (Windows delta is in multiples of 120).
        self._canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _on_mousewheel(self, event: tk.Event) -> None:
        self._canvas.yview_scroll(int(-event.delta / 120), "units")

    def _toggle_pin(self) -> None:
        self._topmost = not self._topmost
        self.root.attributes("-topmost", self._topmost)
        self._pin_btn.configure(bg=styles.ACCENT if self._topmost else styles.SOURCE_BADGE_BG)

    # ─── Rendering ────────────────────────────────────────────────────────
    def refresh(self) -> None:
        """Re-read the DB and redraw the whole list."""
        for child in self._list.winfo_children():
            child.destroy()

        try:
            yesterday_unread = [
                j for j in db.get_yesterdays_jobs(config.db_file) if not j["user_viewed"]
            ]
            today = db.get_todays_jobs(config.db_file)
        except Exception as exc:
            logger.error("Failed to load jobs: %s", exc)
            self._empty(f"Could not load jobs: {exc}")
            return

        if not yesterday_unread and not today:
            self._empty("No jobs yet. The monitor will fill this in as it scrapes.")
            return

        if yesterday_unread:
            self._section(f"📋 Yesterday's unread ({len(yesterday_unread)})")
            for job in yesterday_unread:
                self._card(job, unread=True)

        if today:
            self._section("🕐 Today's jobs")
            self._render_grouped_by_hour(today)

        # Displaying a job counts as surfacing it — mark everything shown viewed
        # so it won't reappear in tomorrow's unread section.
        self._mark_all_viewed(yesterday_unread + today)
        self._canvas.yview_moveto(0.0)

    def _render_grouped_by_hour(self, jobs: list[dict]) -> None:
        """Group today's jobs under '── 3:30 PM ──' style dividers.

        Bucket key is the local half-hour the job was seen, matching the
        scraper's 30-minute cadence. Buckets are emitted newest-first.
        """
        buckets: "OrderedDict[str, list[dict]]" = OrderedDict()
        for job in jobs:  # already newest-first from the query
            label = self._hour_label(job.get("seen_at", ""))
            buckets.setdefault(label, []).append(job)

        for label, group in buckets.items():
            self._divider(label)
            for job in group:
                self._card(job, unread=False)

    @staticmethod
    def _hour_label(seen_at: str) -> str:
        try:
            dt = datetime.fromisoformat(str(seen_at).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            local = dt.astimezone()
            half = 0 if local.minute < 30 else 30
            return local.replace(minute=half).strftime("%I:%M %p").lstrip("0")
        except (ValueError, TypeError):
            return "Earlier"

    # ─── Small builders ───────────────────────────────────────────────────
    def _section(self, text: str) -> None:
        tk.Label(
            self._list, text=text, font=styles.FONT_SECTION,
            fg=styles.TEXT_PRIMARY, bg=styles.BG, anchor="w",
        ).pack(fill="x", pady=(14, 6))

    def _divider(self, text: str) -> None:
        row = tk.Frame(self._list, bg=styles.BG)
        row.pack(fill="x", pady=(10, 4))
        tk.Label(
            row, text=f"── {text} ", font=styles.FONT_SMALL,
            fg=styles.TEXT_SECONDARY, bg=styles.BG,
        ).pack(side="left")
        tk.Frame(row, bg=styles.DIVIDER, height=1).pack(side="left", fill="x", expand=True, pady=8)

    def _card(self, job: dict, *, unread: bool) -> None:
        JobCard(self._list, job, self._on_open, unread=unread).pack(fill="x", pady=4)

    def _empty(self, message: str) -> None:
        tk.Label(
            self._list, text=message, font=styles.FONT_BODY,
            fg=styles.TEXT_SECONDARY, bg=styles.BG, wraplength=600, justify="center",
        ).pack(pady=60)

    # ─── Callbacks ────────────────────────────────────────────────────────
    def _on_open(self, job_id: str) -> None:
        try:
            db.mark_viewed(config.db_file, job_id)
        except Exception as exc:
            logger.error("Failed to mark job viewed: %s", exc)

    def _mark_all_viewed(self, jobs: list[dict]) -> None:
        for job in jobs:
            job_id = job.get("job_id")
            if job_id and not job.get("user_viewed"):
                try:
                    db.mark_viewed(config.db_file, job_id)
                except Exception as exc:
                    logger.error("Failed to mark job viewed: %s", exc)
