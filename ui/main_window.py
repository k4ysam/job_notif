"""The main job-board window.

A single scrollable tkinter window that reads the SQLite store and renders:
  * a pinned "Yesterday's unread" section (only when such jobs exist), and
  * "Today's jobs" grouped under clock-hour dividers.

It is primarily a read/mark view over the DB the background monitor writes,
but it can also scrape on its own: the Refresh button and a timer fire a real
scrape (off the main thread) every ``scrape_interval_minutes`` so the window
stays current even when the background monitor process isn't running. Opening
a job (or simply displaying it) marks it viewed so it stops surfacing in
tomorrow's unread section.
"""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from collections import OrderedDict
from datetime import datetime, timezone

import db
import job_monitor
from config import config

from . import styles
from .job_card import JobCard

logger = logging.getLogger(__name__)

# How often the window checks the DB for a completed scrape cycle. A single
# indexed read of the meta table, so a tight interval is cheap.
_UPDATE_POLL_MS = 5000

# How often the window kicks off its own scrape so it stays fresh on its own,
# without depending on the background monitor process being alive.
_PERIODIC_SCRAPE_MS = max(1, config.scrape_interval_minutes) * 60 * 1000


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._topmost = True
        # Guards against overlapping scrapes (button-mashing or a periodic tick
        # landing while a manual refresh is still running).
        self._scraping = False

        root.title("Job Board")
        root.geometry(styles.WINDOW_SIZE)
        root.minsize(*styles.WINDOW_MIN)
        root.configure(bg=styles.BG)
        root.attributes("-topmost", self._topmost)

        self._build_header()
        self._build_scroll_area()
        self.refresh()

        # Auto-refresh: watch the scraper's per-cycle signal and redraw when it
        # advances, so the window stays live without a manual Refresh click.
        self._last_cycle_signal = db.get_meta(config.db_file, "last_cycle_at")
        self._schedule_update_check()

        # Self-scraping: the window fetches fresh jobs on its own every
        # ``scrape_interval_minutes`` so it stays current even when the
        # background monitor process isn't running.
        self._schedule_periodic_scrape()

    # ─── Chrome ───────────────────────────────────────────────────────────
    def _build_header(self) -> None:
        bar = tk.Frame(self.root, bg=styles.BG)
        bar.pack(fill="x", padx=styles.PAD, pady=(styles.PAD, 6))

        tk.Label(
            bar, text="Job Board", font=styles.FONT_HEADER,
            fg=styles.TEXT_PRIMARY, bg=styles.BG,
        ).pack(side="left")

        self._status = tk.Label(
            bar, text="", font=styles.FONT_SMALL,
            fg=styles.TEXT_SECONDARY, bg=styles.BG,
        )
        self._status.pack(side="left", padx=(10, 0), pady=(6, 0))

        for text, cmd in (("✕", self.root.destroy), ("Refresh", self._start_scrape)):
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
    def refresh(self, *, reset_scroll: bool = True) -> None:
        """Re-read the DB and redraw the whole list.

        ``reset_scroll`` is True for the initial load and the manual Refresh
        button. Auto-refresh passes False so a background redraw keeps the
        user's current scroll position instead of yanking back to the top.
        """
        prev_top = self._canvas.yview()[0]
        self._status.configure(text=f"updated {self._now_label()}")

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

        if reset_scroll:
            self._canvas.yview_moveto(0.0)
        else:
            # Restore after the list re-lays out and scrollregion updates.
            self.root.after_idle(lambda: self._canvas.yview_moveto(prev_top))

    @staticmethod
    def _now_label() -> str:
        return datetime.now().strftime("%I:%M %p").lstrip("0")

    # ─── Auto-refresh ─────────────────────────────────────────────────────
    def _schedule_update_check(self) -> None:
        self.root.after(_UPDATE_POLL_MS, self._check_for_updates)

    def _check_for_updates(self) -> None:
        """Redraw when the scraper signals a completed cycle (new ``last_cycle_at``)."""
        try:
            signal = db.get_meta(config.db_file, "last_cycle_at")
            if signal and signal != self._last_cycle_signal:
                self._last_cycle_signal = signal
                self.refresh(reset_scroll=False)
        except Exception as exc:
            logger.error("Auto-refresh check failed: %s", exc)
        finally:
            self._schedule_update_check()

    # ─── Self-scraping ────────────────────────────────────────────────────
    def _schedule_periodic_scrape(self) -> None:
        self.root.after(_PERIODIC_SCRAPE_MS, self._periodic_scrape)

    def _periodic_scrape(self) -> None:
        """Kick off a scrape on the timer, then reschedule the next tick."""
        self._start_scrape()
        self._schedule_periodic_scrape()

    def _start_scrape(self) -> None:
        """Trigger a real scrape in the background.

        Scraping all sources takes ~100s and does blocking HTTP, so it must run
        off the tkinter main thread or the window would freeze. The worker only
        touches the DB (tkinter isn't thread-safe); the main thread polls the
        ``_scraping`` flag via ``_watch_scrape`` to animate the status and to
        redraw exactly once the scrape has actually finished.
        """
        if self._scraping:
            logger.info("Scrape already in progress — ignoring refresh request.")
            return
        self._scraping = True
        self._scrape_started = self._now_label()
        self._scrape_dots = 0
        self._render_scraping_status()
        threading.Thread(target=self._scrape_worker, daemon=True).start()
        self._watch_scrape()

    def _scrape_worker(self) -> None:
        try:
            job_monitor.run_scrape_cycle()
        except Exception as exc:
            logger.error("UI-triggered scrape failed: %s", exc)
        finally:
            # Flips on the worker thread; the main-thread _watch_scrape poll
            # observes it and does the (thread-safe) redraw.
            self._scraping = False

    def _render_scraping_status(self) -> None:
        dots = "." * (self._scrape_dots % 4)
        self._status.configure(text=f"Scraping{dots}  (started {self._scrape_started})")

    def _watch_scrape(self) -> None:
        """Animate while scraping; redraw with the real time when it finishes."""
        if self._scraping:
            self._scrape_dots += 1
            self._render_scraping_status()
            self.root.after(500, self._watch_scrape)
            return
        # Done: redraw now so "updated HH:MM" reflects the actual finish time.
        self.refresh(reset_scroll=False)
        # Keep the cycle signal in sync so the 5s poll doesn't redraw again for
        # the same cycle we just rendered.
        self._last_cycle_signal = db.get_meta(config.db_file, "last_cycle_at")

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
