"""Job Board — background scraper + periodic nudge scheduler.

This is the *headless* half of the two-process design. It scrapes job boards
on a schedule, writes new postings to SQLite **silently**, and fires a single
"check the app" toast per cycle. The UI half (``app.py``) reads the same DB.

Usage:
  python job_monitor.py                  # Run the scheduler forever
  python job_monitor.py --scrape-now     # One-shot silent scrape, then exit
  python job_monitor.py --nudge-now      # Scrape + fire one nudge toast, exit
  python job_monitor.py --reminder-now   # Fire the morning recap toast, exit
  python job_monitor.py --list-recent    # Print last 20 seen jobs, then exit
  python job_monitor.py --install-startup# Copy start_monitor.bat to Startup
  python job_monitor.py --install-morning-launch  # Daily task: open the window each morning

Design invariant: a failure in any single scraper or notification must never
take down the scheduler. Every external call is wrapped in try/except.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import db
import notifier
from config import config
from scrapers import ats, hackernews, indeed, is_canada, linkedin, remotive

logger = logging.getLogger("job_monitor")

# Order matters only cosmetically; dedup makes overlaps harmless.
SCRAPERS = [
    ("Indeed", indeed),
    ("LinkedIn", linkedin),
    ("Remotive", remotive),
    ("HN/Startup", hackernews),
    ("ATS/Startup", ats),
]

_BAT_NAME = "start_monitor.bat"
_APP_BAT_NAME = "open_app.bat"
# Name of the Windows Scheduled Task that opens the Job Board each morning.
_MORNING_TASK_NAME = "JobBoardMorning"

# Single-instance guard. Two schedulers running at once double-scrape, fire
# duplicate toasts, and interleave duplicate lines into the shared log file.
# Binding a loopback socket is an atomic, OS-level lock that the kernel frees
# automatically when the process dies — no stale lock file to clean up.
_SINGLE_INSTANCE_PORT = 49222
_instance_lock: socket.socket | None = None


def acquire_single_instance_lock() -> bool:
    """Bind a loopback port as a process-wide lock.

    Returns True if this process is the sole instance, False if another
    scheduler already holds the lock. The socket is held in a module global
    for the process lifetime so the lock is never garbage-collected early.
    """
    global _instance_lock
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", _SINGLE_INSTANCE_PORT))
    except OSError:
        sock.close()
        return False
    sock.listen(1)
    _instance_lock = sock
    return True


def setup_logging() -> None:
    """Log to both a rotating file and stdout."""
    handler_file = RotatingFileHandler(
        config.log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler_stream = logging.StreamHandler(sys.stdout)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler_file.setFormatter(fmt)
    handler_stream.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(handler_file)
    root.addHandler(handler_stream)


def run_scrape_cycle() -> int:
    """Run every scraper and write unseen Canadian jobs to the DB silently.

    No notifications here — this only persists new rows. Returns the number of
    genuinely-new jobs written this cycle, which the nudge uses as its count.
    """
    queries = config.search_queries
    locations = config.locations
    new_count = 0

    for name, scraper in SCRAPERS:
        try:
            jobs = scraper.fetch(queries, locations)
        except Exception as exc:
            logger.error("%s scraper crashed: %s", name, exc)
            jobs = []

        for job in jobs:
            try:
                # Canada-only gate: second filter after the per-scraper title
                # filter. Drop silently if the location isn't Canadian.
                if not is_canada(job.get("location", "")):
                    continue
                job_id = db.compute_job_id(
                    job["source"], job["title"], job["company"], job["url"]
                )
                is_new = db.mark_seen(
                    config.db_file,
                    job_id,
                    job["title"],
                    job["company"],
                    job["url"],
                    job["location"],
                    job["source"],
                )
                if is_new:
                    new_count += 1
            except Exception as exc:
                logger.error("Failed handling a %s job (%r): %s", name, job.get("title"), exc)

    logger.info("Scrape cycle complete — %d new job(s) written.", new_count)
    # Signal any open UI to redraw. Advances every cycle (even at 0 new) so the
    # window's "updated" stamp tracks the scraper without direct IPC.
    try:
        db.set_meta(config.db_file, "last_cycle_at", datetime.utcnow().isoformat(timespec="seconds"))
    except Exception as exc:
        logger.error("Failed to record cycle signal: %s", exc)
    return new_count


def _is_scrape_hour(hour: int) -> bool:
    """True if ``hour`` is a peak hour or one of the discrete off-peak hours."""
    return config.is_peak_hour(hour) or hour in config.scrape_offpeak_hours


def run_cycle() -> None:
    """Scheduled unit of work: guard → scrape → nudge.

    Fired by both the peak (every N min, 8–17) and off-peak (17/20/23) cron
    jobs. The nudge wording and the fire/skip decision depend on whether the
    current hour is peak.
    """
    now = datetime.now()
    if config.scrape_weekdays_only and now.weekday() >= 5:
        logger.info("Weekend and SCRAPE_WEEKDAYS_ONLY is set — skipping cycle.")
        return
    if not _is_scrape_hour(now.hour):
        logger.info("Outside scraping hours (%02d:00), skipping.", now.hour)
        return

    new_count = run_scrape_cycle()
    peak = config.is_peak_hour(now.hour)

    # Peak: always nudge (keeps the check-the-app habit, even at 0). Off-peak:
    # only nudge when something actually arrived.
    if peak or new_count > 0:
        try:
            notifier.notify_nudge(new_count, peak=peak)
        except Exception as exc:
            logger.error("Failed to fire nudge: %s", exc)
    else:
        logger.info("Off-peak with 0 new jobs — no nudge.")


def send_morning_recap() -> None:
    """Fire the 9 AM recap for yesterday's jobs the user never opened.

    Skipped entirely when everything was already viewed (no empty toast).
    """
    try:
        unread = [j for j in db.get_yesterdays_jobs(config.db_file) if not j["user_viewed"]]
        if not unread:
            logger.info("Morning recap: no unread jobs from yesterday — skipping toast.")
            return
        notifier.notify_morning_recap(len(unread))
        logger.info("Morning recap fired (%d unread from yesterday).", len(unread))
    except Exception as exc:
        logger.error("Failed to send morning recap: %s", exc)


def list_recent(limit: int = 20) -> None:
    """Print the most recently seen jobs as a simple table."""
    rows = db.get_recent_jobs(config.db_file, limit=limit)
    if not rows:
        print("No jobs seen yet. Run `python job_monitor.py --scrape-now` first.")
        return

    print(f"\n{'SEEN AT':<20} {'SOURCE':<12} {'COMPANY':<24} TITLE")
    print("-" * 90)
    for r in rows:
        seen = str(r.get("seen_at", ""))[:19]
        source = (r.get("source") or "")[:11]
        company = (r.get("company") or "")[:23]
        title = (r.get("title") or "")[:40]
        print(f"{seen:<20} {source:<12} {company:<24} {title}")
    print()


def install_startup() -> None:
    """Copy the launcher .bat into the Windows Startup folder."""
    src = Path(__file__).resolve().parent / _BAT_NAME
    if not src.exists():
        logger.error("Launcher %s not found next to job_monitor.py.", _BAT_NAME)
        print(f"ERROR: {_BAT_NAME} not found. Cannot install to startup.")
        return

    startup_dir = Path(
        os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup")
    )
    try:
        startup_dir.mkdir(parents=True, exist_ok=True)
        dest = startup_dir / _BAT_NAME
        shutil.copy2(src, dest)
        logger.info("Installed launcher to %s", dest)
        print(f"Installed. The monitor will auto-start on login:\n  {dest}")
    except Exception as exc:
        logger.error("Failed to install to startup: %s", exc)
        print(f"ERROR: could not install to startup: {exc}")


def install_morning_launch() -> None:
    """Register a Windows daily task that opens the Job Board window each morning.

    Unlike the Startup folder (which only fires at login), a Scheduled Task runs
    at a fixed wall-clock time every day, so the window opens on its own. The
    task runs ``open_app.bat`` as the current user in the interactive session,
    so the window appears normally. Idempotent: ``/F`` overwrites an existing
    task of the same name, so re-running just updates the time.
    """
    bat = Path(__file__).resolve().parent / _APP_BAT_NAME
    if not bat.exists():
        logger.error("Launcher %s not found next to job_monitor.py.", _APP_BAT_NAME)
        print(f"ERROR: {_APP_BAT_NAME} not found. Cannot install morning launch.")
        return

    start_time = config.morning_reminder_time  # "HH:MM", 24-hour local clock
    try:
        result = subprocess.run(
            [
                "schtasks", "/Create",
                "/SC", "DAILY",
                "/TN", _MORNING_TASK_NAME,
                "/TR", f'"{bat}"',
                "/ST", start_time,
                "/F",
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        logger.error("schtasks not found — morning launch needs Windows.")
        print("ERROR: schtasks is only available on Windows.")
        return
    except Exception as exc:
        logger.error("Failed to install morning launch: %s", exc)
        print(f"ERROR: could not install morning launch: {exc}")
        return

    if result.returncode == 0:
        logger.info("Installed morning launch task %r at %s.", _MORNING_TASK_NAME, start_time)
        print(
            f"Installed. The Job Board will open daily at {start_time}.\n"
            f"  Task name : {_MORNING_TASK_NAME}\n"
            f"  Change time: re-run after editing MORNING_REMINDER_TIME in .env\n"
            f"  Run now    : schtasks /Run /TN {_MORNING_TASK_NAME}\n"
            f"  Remove     : schtasks /Delete /TN {_MORNING_TASK_NAME} /F"
        )
    else:
        msg = (result.stderr or result.stdout or "").strip()
        logger.error("schtasks failed (code %d): %s", result.returncode, msg)
        print(f"ERROR: could not create the task:\n{msg}")


def run_forever() -> None:
    """Start the scheduled jobs and block.

    Three jobs: a peak loop (every nudge_interval minutes, peak window), an
    off-peak loop (discrete evening hours), and the morning recap.
    """
    from apscheduler.schedulers.blocking import BlockingScheduler

    if not acquire_single_instance_lock():
        logger.warning(
            "Another job_monitor scheduler is already running — exiting so we "
            "don't double-scrape or duplicate log lines."
        )
        return

    scheduler = BlockingScheduler()

    peak_hours = f"{config.scrape_peak_start}-{config.scrape_peak_stop - 1}"
    scheduler.add_job(
        run_cycle,
        trigger="cron",
        hour=peak_hours,
        minute=f"*/{config.nudge_interval_minutes}",
        id="peak_cycle",
    )

    offpeak_hours = ",".join(str(h) for h in config.scrape_offpeak_hours)
    if offpeak_hours:
        scheduler.add_job(
            run_cycle,
            trigger="cron",
            hour=offpeak_hours,
            minute=0,
            id="offpeak_cycle",
        )

    scheduler.add_job(
        send_morning_recap,
        trigger="cron",
        hour=config.reminder_hour,
        minute=config.reminder_minute,
        id="morning_recap",
    )

    logger.info(
        "Scheduler starting — peak %s every %dm, off-peak at %s, recap at %s. Ctrl+C to stop.",
        peak_hours,
        config.nudge_interval_minutes,
        offpeak_hours or "(none)",
        config.morning_reminder_time,
    )
    # Kick off one cycle now so the user isn't waiting a full interval (guards
    # inside run_cycle keep it quiet outside scraping hours / on weekends).
    run_cycle()
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Personal job-board background service.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--scrape-now", action="store_true", help="One-shot silent scrape, then exit.")
    group.add_argument("--nudge-now", action="store_true", help="Scrape + fire one nudge toast, then exit.")
    group.add_argument("--reminder-now", action="store_true", help="Fire the morning recap toast, then exit.")
    group.add_argument("--list-recent", action="store_true", help="Print the last 20 seen jobs, then exit.")
    group.add_argument("--install-startup", action="store_true", help="Install the launcher to Startup, then exit.")
    group.add_argument("--install-morning-launch", action="store_true", help="Install a daily Windows task that opens the Job Board window each morning, then exit.")
    args = parser.parse_args()

    setup_logging()
    db.init_db(config.db_file)
    db.cleanup_old(config.db_file, days=7)  # keep the store lean

    if args.scrape_now:
        run_scrape_cycle()
    elif args.nudge_now:
        new_count = run_scrape_cycle()
        notifier.notify_nudge(new_count, peak=True)
    elif args.reminder_now:
        send_morning_recap()
    elif args.list_recent:
        list_recent()
    elif args.install_startup:
        install_startup()
    elif args.install_morning_launch:
        install_morning_launch()
    else:
        run_forever()


if __name__ == "__main__":
    main()
