# Next Steps Checklist

## Before Starting Implementation

- [ ] Run `pip install -r requirements.txt` to install all dependencies
- [ ] Edit `.env` — confirm location, queries, and schedule times look right

---

## Corrections to Apply During Implementation

These override or add to the spec in `PLAN.md`:

### Canada-Only Filter
- Every scraper must drop any job where `location` does not contain at least one of: `Canada`, `Montreal`, `Toronto`, `Vancouver`, `Ottawa`, `Calgary`, `Edmonton`, `Remote` (treat bare "Remote" as Canada-eligible since the `.env` targets Canada-based remote roles)
- Add this as a shared helper in `scrapers/__init__.py`:
  ```python
  CANADA_LOCATIONS = ["canada", "montreal", "toronto", "vancouver", "ottawa", "calgary", "edmonton", "remote", "québec", "quebec"]

  def is_canada(location: str) -> bool:
      loc = location.lower()
      return any(kw in loc for kw in CANADA_LOCATIONS)
  ```
- Call `is_canada(job["location"])` in `run_scrape_cycle()` as a second gate after the title filter — drop silently if it fails, do not notify.
- For Indeed: append `&l=Canada` to every RSS URL and set `co=ca` param to restrict to Canadian postings at the source.
- For Remotive: the existing `candidate_required_location` filter already covers this — keep it.
- For LinkedIn: add `&geoId=101174742` to the URL (LinkedIn's geoId for Canada).

### Max Age: 24 Hours
- Every scraper must drop jobs older than 24 hours before returning results.
- Add a shared helper in `scrapers/__init__.py`:
  ```python
  from datetime import datetime, timezone, timedelta

  def is_recent(published_str: str, fmt: str = None) -> bool:
      """Return True if the job was posted within the last 24 hours."""
  ```
- **Indeed**: `feedparser` gives `entry.published_parsed` as a `time.struct_time` — convert to UTC datetime and compare.
- **LinkedIn**: LinkedIn doesn't reliably expose post time in the guest API response. Use the `data-job-search-card-updated-at` attribute if present; otherwise default to keeping the job (fail open, not closed).
- **Remotive**: `published_date` is an ISO 8601 string — parse with `datetime.fromisoformat()`.
- In `db.py`, also add a cleanup job: `DELETE FROM seen_jobs WHERE seen_at < datetime('now', '-7 days')` — run once on startup to keep the DB lean.

### Morning Recap Notification (New Feature)
- Add a second daily scheduled job at **9:00 AM** (separate from the existing reminder).
- The existing `notify_reminder()` stays as the "apply to jobs" nudge — keep it.
- Add `send_morning_recap()` in `job_monitor.py`:
  - Query `db.get_recent_jobs(hours=12)` — jobs seen in the last 12 hours (overnight scrapes the user may have slept through).
  - If count == 0: skip (no toast).
  - If count > 0: fire a single toast:
    - Title: `"📬 {count} new jobs overnight"`
    - Body: Top 3 job titles + companies, truncated to fit toast limits (~200 chars total body).
    - Button: `"Open Log"` → opens `job_monitor.log` in Notepad.
- Add `get_recent_jobs(db_path, hours=12)` overload to `db.py`:
  ```sql
  SELECT * FROM seen_jobs WHERE seen_at >= datetime('now', '-12 hours') ORDER BY seen_at DESC
  ```
- Schedule: same cron time as the reminder (`MORNING_REMINDER_TIME` from `.env`) — fire both in sequence, recap first then reminder.

---

## Implementation Order

- [ ] **Task 1** — Bootstrap: dirs, `__init__.py`, `requirements.txt`, `.env`
- [ ] **Task 2** — `db.py` + add `get_recent_jobs(hours=N)` overload + 7-day cleanup query
- [ ] **Task 3** — `config.py`
- [ ] **Task 4** — `notifier.py` + add `notify_recap(count, top_jobs)` function
- [ ] **Task 5** — `scrapers/__init__.py` with `passes_filter()`, `is_canada()`, `is_recent()` helpers
- [ ] **Task 6** — `scrapers/indeed.py` (add `&l=Canada&co=ca` params, apply `is_recent`)
- [ ] **Task 7** — `scrapers/linkedin.py` (add `&geoId=101174742`, apply `is_recent` best-effort)
- [ ] **Task 8** — `scrapers/remotive.py` (existing Canada filter already there, add `is_recent`)
- [ ] **Task 9** — `job_monitor.py` (add `send_morning_recap()`, schedule both morning jobs)
- [ ] **Task 10** — `start_job_monitor.bat` + `README.md`

---

## Validation Before Done

- [ ] `--scrape-now` only returns jobs from Canadian locations
- [ ] `--scrape-now` returns 0 results for a query with `fromage=0` (today only) if nothing new posted
- [ ] Jobs posted 2+ days ago do not appear in notifications
- [ ] At 9 AM (or `--reminder-now`), both the recap toast AND the reminder toast fire in sequence
- [ ] Recap toast is skipped entirely when no jobs were seen in the last 12 hours
- [ ] `--list-recent` shows `seen_at` timestamps so you can manually verify recency
- [ ] DB does not grow unboundedly — rows older than 7 days are pruned on startup
