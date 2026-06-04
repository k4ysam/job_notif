# Next Steps — Revised Architecture

## What Changed

The notification model is completely different from `PLAN.md`. Instead of a Windows toast per job:

- **A persistent UI app** shows all scraped jobs, grouped by hour.
- **One periodic toast** fires every 30 minutes (during working hours) saying "X new jobs — check the app." No per-job toasts.
- **Scraping stops at 5 PM** — no point running overnight since jobs aren't posted then.
- **Next-morning recap** — when you open the app after 9 AM, it surfaces yesterday's jobs you didn't look at.

---

## New File Structure

Replace the structure in `PLAN.md` with this:

```
job_notif/
├── job_monitor.py          # Background scheduler (scraper + periodic nudge toast)
├── app.py                  # UI app entry point (run this to open the window)
├── ui/
│   ├── __init__.py
│   ├── main_window.py      # Main tkinter window
│   ├── job_card.py         # Single job card widget
│   └── styles.py           # Colours, fonts, layout constants
├── scrapers/
│   ├── __init__.py         # Shared helpers: passes_filter, is_canada, is_recent
│   ├── indeed.py
│   ├── linkedin.py
│   └── remotive.py
├── notifier.py             # Only used for the periodic "check the app" nudge toast
├── db.py                   # SQLite helpers
├── config.py               # Loads .env
├── .env
├── requirements.txt
├── start_monitor.bat       # Starts job_monitor.py silently in background (pythonw)
├── open_app.bat            # Opens the UI app (python app.py)
└── README.md
```

---

## Tech Stack Additions

Add to `requirements.txt` (on top of what `PLAN.md` specifies):

```
# UI — tkinter is stdlib on Windows, no install needed
# No extra UI deps required for basic version
```

tkinter is the right call here: ships with Python on Windows, no install, no browser dependency, looks native enough. If the UI needs to feel more modern later, swap to `customtkinter` (same API, rounded corners, dark mode).

---

## Implementation Checklist

### Phase 1 — Data Layer (same as PLAN.md, with additions)

- [ ] **`db.py`** — implement as specced in `PLAN.md`, plus:
  - `get_jobs_for_hour(db_path, dt) -> list[dict]` — jobs where `seen_at` falls within the same clock-hour as `dt`
  - `get_jobs_since(db_path, since_dt) -> list[dict]` — jobs seen after a given datetime
  - `get_yesterdays_jobs(db_path) -> list[dict]` — jobs from yesterday (midnight to midnight local time)
  - `get_unseen_by_user(db_path) -> list[dict]` — jobs where `user_viewed = 0` (add this boolean column)
  - `mark_viewed(db_path, job_id)` — sets `user_viewed = 1`
  - 7-day cleanup on startup: `DELETE FROM seen_jobs WHERE seen_at < datetime('now', '-7 days')`

  Updated schema:
  ```sql
  CREATE TABLE IF NOT EXISTS seen_jobs (
      job_id     TEXT PRIMARY KEY,
      title      TEXT,
      company    TEXT,
      url        TEXT,
      location   TEXT,
      source     TEXT,
      seen_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      user_viewed INTEGER DEFAULT 0
  );
  ```

- [ ] **`config.py`** — add:
  - `scrape_peak_start: int = 8`      (peak scraping starts at 8 AM)
  - `scrape_peak_stop: int = 17`       (peak scraping ends at 5 PM)
  - `scrape_offpeak_hours: list = [17, 20, 23]`  (off-peak scrape times: 5 PM, 8 PM, 11 PM)
  - `nudge_interval_minutes: int = 30` (peak nudge cadence)
  - `scrape_weekdays_only: bool = True`

- [ ] **`scrapers/__init__.py`** — shared helpers:
  ```python
  CANADA_LOCATIONS = ["canada", "montreal", "toronto", "vancouver", "ottawa",
                      "calgary", "edmonton", "remote", "québec", "quebec", "bc", "ontario"]

  EXCLUDE_KEYWORDS = ["senior", "staff", "principal", "lead", "manager",
                      "director", "sr.", "sr ", "vp", "head of", "architect"]
  INCLUDE_KEYWORDS = ["software", "developer", "engineer", "ml", "machine learning",
                      "backend", "fullstack", "full-stack", "full stack", "python",
                      "java", "typescript", "new grad", "junior", "entry"]

  def passes_filter(title: str) -> bool: ...
  def is_canada(location: str) -> bool: ...
  def is_recent(published_dt: datetime) -> bool:
      """True if published within the last 24 hours."""
  ```

---

### Phase 2 — Scrapers (same as PLAN.md, with Canada + recency fixes)

- [ ] **`scrapers/indeed.py`**
  - Add `&l=Canada&co=ca` to every RSS URL
  - Drop jobs where `is_recent()` is False
  - Drop jobs where `is_canada()` is False
  - Drop jobs where `passes_filter()` is False

- [ ] **`scrapers/linkedin.py`**
  - Add `&geoId=101174742` (Canada geoId) to search URL
  - Add `&f_TPR=r86400` (last 24 hours filter)
  - Drop jobs where `is_canada()` is False (secondary gate)
  - On 429 or authwall redirect: log warning, return `[]`, do not retry

- [ ] **`scrapers/remotive.py`**
  - Existing Canada location filter is sufficient
  - Drop jobs where `is_recent()` is False

---

### Phase 3 — Background Scheduler (`job_monitor.py`)

- [ ] **Scrape loop** — two intervals managed by APScheduler:
  - **8 AM – 5 PM**: runs every 30 minutes (peak posting hours)
  - **5 PM – midnight**: runs every 3 hours (jobs rarely posted, low-frequency check)
  - **Midnight – 8 AM**: no scraping at all

  Implement with two separate APScheduler jobs rather than one job with an `if` check, so the intervals are correct:
  ```python
  def run_scrape_cycle():
      # ... run scrapers, dedup, write to DB silently ...

  # Peak hours: every 30 min, 8:00–17:00
  scheduler.add_job(run_scrape_cycle, 'cron', hour='8-16', minute='*/30')

  # Off-peak: every 3 hours, 17:00–23:59
  scheduler.add_job(run_scrape_cycle, 'cron', hour='17,20,23')
  ```
  Do NOT notify per job. Just write new jobs to the DB silently.

- [ ] **Nudge toast** — fires after every scrape cycle (both peak and off-peak), only if count > 0 after 5 PM:
  - Query: count of jobs added to DB since the last nudge (track `last_nudge_time` in memory).
  - **During peak hours (8 AM–5 PM)**: always fire the toast, even if count == 0 (keeps you in the habit of checking).
    - Toast: `"🔔 {count} new jobs this half-hour — open the app"` (or `"No new jobs — keep applying"`)
  - **During off-peak hours (5 PM–midnight)**: only fire if count > 0 (no point nudging for nothing at 8 PM).
    - Toast: `"🌙 {count} late jobs just posted — open the app"`
  - Button: `"Open App"` → runs `python app.py` via `subprocess.Popen`
  - Use `winotify` with the same fallback pattern from `CLAUDE.md`

- [ ] **Morning recap nudge** — fires once at `MORNING_REMINDER_TIME` (9 AM):
  - Query: `get_unseen_by_user()` for yesterday's jobs.
  - If count > 0: toast saying `"📋 {count} jobs from yesterday you haven't checked"` with `"Open App"` button.
  - If count == 0: skip.

- [ ] **No scraping on weekends** (optional, add to `.env` as `SCRAPE_WEEKDAYS_ONLY=true`):
  ```python
  if config.scrape_weekdays_only and datetime.now().weekday() >= 5:
      return
  ```
  Weekend behaviour if enabled: off-peak 3-hour schedule only (no 30-min peak loop since companies aren't posting on weekends).

---

### Phase 4 — UI App (`app.py` + `ui/`)

The UI is a single tkinter window. It does not run the scraper — it only reads from the DB.

#### Layout

```
┌─────────────────────────────────────────────────────┐
│  Job Board                          [Refresh] [✕]   │
├─────────────────────────────────────────────────────┤
│  📋 Yesterday's unread (3)                          │  ← only shown if user_viewed=0 jobs exist
│  ┌──────────────────────────────────────────────┐   │
│  │ Stripe          Software Engineer, New Grad  │   │
│  │ Toronto, ON  •  Indeed  •  yesterday 4:12 PM │   │
│  │ [Open →]                                     │   │
│  └──────────────────────────────────────────────┘   │
│  ... more yesterday cards ...                        │
├─────────────────────────────────────────────────────┤
│  🕐 Today's jobs                                    │
│  ── 4:00 PM ──────────────────────────────────────  │
│  ┌──────────────────────────────────────────────┐   │
│  │ Shopify         Junior Backend Engineer      │   │
│  │ Remote, Canada  •  LinkedIn  •  4:23 PM      │   │
│  │ [Open →]                                     │   │
│  └──────────────────────────────────────────────┘   │
│  ── 3:30 PM ──────────────────────────────────────  │
│  ...                                                 │
└─────────────────────────────────────────────────────┘
```

#### `ui/main_window.py`

- On open: call `db.mark_viewed()` for all jobs being displayed (so they won't appear in tomorrow's "yesterday unread" section).
- `[Refresh]` button: re-reads DB and redraws the job list without reopening the window.
- Jobs are grouped under hour-divider labels: `── 3:30 PM ──────`
- Yesterday's unread section is pinned to the top, collapsible.
- Clicking `[Open →]` on a job card: `webbrowser.open(url)` and calls `db.mark_viewed(job_id)`.
- Window starts at a fixed size (e.g. 700×800), scrollable vertically (`tkinter.Canvas` + scrollbar).
- Always-on-top: `window.attributes('-topmost', True)` — toggleable via a pin button `[📌]`.

#### `ui/job_card.py`

A single job card as a tkinter `Frame`:
- Fields displayed: company (bold), title, location, source badge, relative time (`"2 hours ago"`, `"just now"`)
- `[Open →]` button right-aligned
- Light background with a 1px border, 8px corner radius if using `customtkinter` (or flat if plain tkinter)
- Unread jobs (from yesterday) get a subtle left accent colour (e.g. `#4A90E2` blue stripe)

#### `ui/styles.py`

```python
BG = "#1e1e2e"          # dark background
CARD_BG = "#2a2a3e"
ACCENT = "#4A90E2"
TEXT_PRIMARY = "#e0e0e0"
TEXT_SECONDARY = "#888888"
FONT_TITLE = ("Segoe UI", 11, "bold")
FONT_BODY = ("Segoe UI", 10)
FONT_SMALL = ("Segoe UI", 9)
```

Dark theme — easier on the eyes during a job hunt.

---

### Phase 5 — Launch Files

- [ ] **`start_monitor.bat`** — starts `job_monitor.py` silently:
  ```bat
  @echo off
  cd /d "%~dp0"
  start "" /B pythonw job_monitor.py
  ```

- [ ] **`open_app.bat`** — opens the UI:
  ```bat
  @echo off
  cd /d "%~dp0"
  python app.py
  ```

- [ ] **`README.md`** — update to explain the two-process model:
  - `start_monitor.bat` runs once on startup (add to Windows Startup folder)
  - `open_app.bat` is what you click when you get the toast nudge

---

## Validation Checklist

- [ ] `python job_monitor.py --scrape-now` writes jobs to DB silently (no per-job toasts)
- [ ] `python job_monitor.py --nudge-now` fires a single "X new jobs — check the app" toast
- [ ] Running `--scrape-now` twice does NOT write duplicate rows to DB
- [ ] Scraping at 6 PM logs "Outside scraping hours, skipping" and does nothing
- [ ] `python app.py` opens the window and shows today's jobs grouped by hour
- [ ] Jobs from yesterday with `user_viewed=0` appear in the "Yesterday's unread" section
- [ ] Clicking `[Open →]` opens the URL in the browser and marks the job as viewed
- [ ] After clicking all yesterday jobs, the "Yesterday's unread" section disappears on next refresh
- [ ] Only Canadian jobs appear (no US, UK, or international locations)
- [ ] Jobs older than 24 hours are not scraped or shown
- [ ] DB rows older than 7 days are deleted on startup
- [ ] Window is scrollable when there are many jobs
