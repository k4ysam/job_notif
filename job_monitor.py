"""Job Alert System — main entry point and scheduler.

Usage:
  python job_monitor.py                  # Run both loops forever
  python job_monitor.py --scrape-now     # One-shot scrape + notify, then exit
  python job_monitor.py --reminder-now   # Fire the morning reminder, then exit
  python job_monitor.py --list-recent    # Print last 20 seen jobs, then exit
  python job_monitor.py --install-startup# Copy the .bat to the Startup folder

Design invariant: a failure in any single scraper or notification must never
take down the scheduler. Every external call is wrapped in try/except.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import time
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

_BAT_NAME = "start_job_monitor.bat"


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
    """Run every scraper, notify on unseen jobs, dedup via SQLite.

    Returns the number of new jobs notified this cycle.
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
                if db.is_seen(config.db_file, job_id):
                    continue
                notifier.notify_job(
                    job["title"], job["company"], job["location"], job["url"], job["source"]
                )
                db.mark_seen(
                    config.db_file,
                    job_id,
                    job["title"],
                    job["company"],
                    job["url"],
                    job["source"],
                )
                new_count += 1
                time.sleep(0.5)  # don't machine-gun the notification center
            except Exception as exc:
                logger.error("Failed handling a %s job (%r): %s", name, job.get("title"), exc)

    logger.info("Scrape cycle complete — %d new job(s) notified.", new_count)
    return new_count


def send_morning_recap() -> None:
    """Summarise jobs seen in the last 12 hours as a single toast.

    Skipped entirely when nothing was seen overnight (no empty toast).
    """
    try:
        jobs = db.get_recent_jobs(config.db_file, hours=12)
        if not jobs:
            logger.info("Morning recap: nothing seen in the last 12h — skipping toast.")
            return
        notifier.notify_recap(len(jobs), jobs[:3])
        logger.info("Morning recap fired (%d jobs in last 12h).", len(jobs))
    except Exception as exc:
        logger.error("Failed to send morning recap: %s", exc)


def send_morning_reminder() -> None:
    """Fire the daily 'go apply' reminder toast."""
    try:
        notifier.notify_reminder()
        logger.info("Morning reminder fired.")
    except Exception as exc:
        logger.error("Failed to send morning reminder: %s", exc)


def run_morning_jobs() -> None:
    """Fire the morning toasts in sequence: recap first, then the reminder."""
    send_morning_recap()
    send_morning_reminder()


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


def run_forever() -> None:
    """Start both scheduled jobs and block."""
    from apscheduler.schedulers.blocking import BlockingScheduler

    scheduler = BlockingScheduler()
    scheduler.add_job(
        run_morning_jobs,
        trigger="cron",
        hour=config.reminder_hour,
        minute=config.reminder_minute,
        id="morning_jobs",
    )
    scheduler.add_job(
        run_scrape_cycle,
        trigger="interval",
        minutes=config.scrape_interval_minutes,
        id="scrape_cycle",
        next_run_time=None,  # first run happens after one interval
    )

    logger.info(
        "Scheduler starting — reminder at %s, scraping every %d min. Ctrl+C to stop.",
        config.morning_reminder_time,
        config.scrape_interval_minutes,
    )
    # Kick off an immediate scrape so the user isn't waiting a full interval.
    run_scrape_cycle()
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Personal job-alert background service.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--scrape-now", action="store_true", help="One-shot scrape + notify, then exit.")
    group.add_argument("--reminder-now", action="store_true", help="Fire the recap + reminder toasts, then exit.")
    group.add_argument("--list-recent", action="store_true", help="Print the last 20 seen jobs, then exit.")
    group.add_argument("--install-startup", action="store_true", help="Install the launcher to Startup, then exit.")
    args = parser.parse_args()

    setup_logging()
    db.init_db(config.db_file)
    db.cleanup_old(config.db_file, days=7)  # keep the dedup store lean

    if args.scrape_now:
        run_scrape_cycle()
    elif args.reminder_now:
        run_morning_jobs()
    elif args.list_recent:
        list_recent()
    elif args.install_startup:
        install_startup()
    else:
        run_forever()


if __name__ == "__main__":
    main()
