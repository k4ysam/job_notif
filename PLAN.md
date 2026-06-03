# Job Alert System — Implementation Plan for Claude Code

## Context & Goal

Build a Python background service for **Samaksh Khandelwal** (McGill CS 2026, 3.7 GPA, 3× SWE internships) that:
1. Sends a daily 9 AM Windows toast notification reminding him to apply to jobs, **plus a recap of any new jobs posted in the last 24 hours that he may have missed overnight**.
2. Every 30 minutes scrapes job boards for new **entry-level / new-grad SWE** roles across **Canada only (Montreal, Toronto, Remote-Canada)** and delivers Windows toast notifications for new unseen postings.
3. **Never surfaces a job posted more than 24 hours ago** — freshness is enforced at the scraper level before dedup.

This is a personal tool — no auth, no multi-user, no web server needed.

---

## Candidate Profile (used for search tuning)

- **Name:** Samaksh Khandelwal
- **Graduation:** May 2026 (Bachelor's CS, McGill)
- **Target roles:** Software Engineer (New Grad / Junior / Entry-Level), ML Engineer, Backend Engineer
- **Target locations:** Montreal QC, Toronto ON, Remote (Canada)
- **Tech stack:** Python, Java, TypeScript, JavaScript, C++, React, Node.js, Flask, Spring Boot, AWS, GCP, Docker, PyTorch
- **NOT targeting:** internships (already graduated by launch), senior roles, non-technical roles

---

## Final File Structure

```
job_notif/
├── job_monitor.py          # Main entry point + scheduler
├── scrapers/
│   ├── __init__.py
│   ├── indeed.py           # Indeed RSS scraper
│   ├── linkedin.py         # LinkedIn scraper (requests + BS4)
│   └── remotive.py         # Remotive.io API (free, no key needed)
├── notifier.py             # Windows toast wrapper
├── db.py                   # SQLite helpers
├── config.py               # Loads .env and exposes settings
├── .env                    # User-edited config (DO NOT commit secrets)
├── requirements.txt
├── README.md
└── start_job_monitor.bat   # Double-click to launch silently in background
```

---

## Step-by-Step Implementation Tasks

### Task 1 — Project Bootstrap

1. Create all directories and empty `__init__.py` files.
2. Create `requirements.txt` with pinned deps:
   ```
   apscheduler>=3.10.4
   requests>=2.31.0
   beautifulsoup4>=4.12.3
   feedparser>=6.0.11
   winotify>=1.1.0
   python-dotenv>=1.0.1
   ```
   > Use `winotify` (not `win10toast`) — it supports clickable action buttons and URLs natively on Windows 10/11.

3. Create `.env` with these keys (pre-filled with Samaksh's preferences):
   ```
   SEARCH_QUERIES=software engineer new grad,junior software engineer,software developer entry level,ml engineer new grad,backend engineer junior
   LOCATION=Montreal,Toronto,Canada,Remote
   MORNING_REMINDER_TIME=09:00
   SCRAPE_INTERVAL_MINUTES=30
   LOG_FILE=job_monitor.log
   DB_FILE=seen_jobs.db
   ```

---

### Task 2 — `db.py` (SQLite dedup store)

Implement these functions using `sqlite3` (stdlib, no extra deps):

```python
def init_db(db_path: str) -> None:
    """Create the seen_jobs table if it doesn't exist."""

def is_seen(db_path: str, job_id: str) -> bool:
    """Return True if job_id already in DB."""

def mark_seen(db_path: str, job_id: str, title: str, company: str, url: str, source: str) -> None:
    """Insert a job record. job_id is a SHA-256 hash of (source+title+company+url)."""

def get_recent_jobs(db_path: str, limit: int = 50) -> list[dict]:
    """Return the N most recently seen jobs (for --list-recent mode)."""
```

Schema:
```sql
CREATE TABLE IF NOT EXISTS seen_jobs (
    job_id TEXT PRIMARY KEY,
    title TEXT,
    company TEXT,
    url TEXT,
    source TEXT,
    seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

The `job_id` is computed as: `hashlib.sha256(f"{source}|{title}|{company}|{url}".encode()).hexdigest()`

---

### Task 3 — `config.py`

Load `.env` with `python-dotenv`. Expose a `Config` dataclass (or simple namespace) with:
- `search_queries: list[str]` — split on comma
- `locations: list[str]` — split on comma
- `morning_reminder_time: str` — "HH:MM"
- `scrape_interval_minutes: int`
- `log_file: str`
- `db_file: str`

Add a helper `get_search_combinations() -> list[tuple[str, str]]` that returns the cartesian product of queries × locations (capped at 20 combos to avoid hammering feeds).

---

### Task 4 — `notifier.py`

Wrap `winotify` to provide three functions:

```python
def notify_job(title: str, company: str, location: str, url: str, source: str) -> None:
    """
    Show a Windows toast:
      Title: "🆕 {company}"
      Body:  "{title}\n{location} • via {source}"
      Button: "Open Job" → opens url in browser
    """

def notify_reminder() -> None:
    """
    Show daily reminder toast:
      Title: "📋 Time to Apply!"
      Body:  "Check your tracker and send out applications today."
    """

def notify_morning_recap(new_job_count: int, jobs: list[dict]) -> None:
    """
    Show a morning recap toast summarizing overnight new jobs.
      Title: "☀️ Overnight Recap — {N} new jobs"
      Body:  Up to 3 company+title examples, e.g.:
             "• Shopify — Backend Engineer\n• Ubisoft — Junior SWE\n• ..."
      If new_job_count == 0:
             Body: "No new postings since yesterday. Keep applying!"
    Shows a single toast (not one per job). The toast is informational only — no action button needed.
    """
```

Use `winotify.Notification` with `duration="long"` and `add_actions(label="Open Job", launch=url)`.

If `winotify` import fails (non-Windows), fall back to a `print()` log so the code works cross-platform for testing.

---

### Task 5 — `scrapers/indeed.py`

Use `feedparser` to parse Indeed RSS feeds.

```
Base URL: https://www.indeed.com/rss?q={query}&l={location}&sort=date&fromage=1
```

- `fromage=1` restricts to jobs posted in the **last 24 hours** at the API level.
- URL-encode the query and location.
- For each entry: extract `title`, `link`, `summary` (contains company name — parse it out), `published`.
- **Freshness gate:** Parse `entry.published` into a datetime. Skip any job where `(now - published) > 24 hours`. This is a second safety check on top of `fromage=1`.
- Company name is usually in `entry.summary` as `<b>{company}</b>` — use BS4 to extract it.
- **Canada-only gate:** Only return jobs where the location string contains at least one of: `Canada`, `QC`, `ON`, `BC`, `AB`, `Quebec`, `Ontario`, `Montreal`, `Toronto`, `Vancouver`, `Ottawa`, `Remote` (case-insensitive). If location is ambiguous or missing, include it (err on the side of showing more).
- Return a list of dicts: `{title, company, url, location, source: "Indeed"}`.
- Add a `2s` sleep between each feed request.
- Handle HTTP errors gracefully — log and continue, never crash the main loop.

**Seniority filters to apply before returning:**
- Skip if title contains any of: `senior`, `staff`, `principal`, `lead`, `manager`, `director`, `sr.` (case-insensitive)
- Keep if title contains any of: `junior`, `new grad`, `entry`, `software`, `developer`, `engineer`, `ml`, `backend`, `fullstack`, `full-stack`, `full stack`

---

### Task 6 — `scrapers/linkedin.py`

LinkedIn does not have a public RSS feed for job searches, but their job listing pages can be scraped.

Use `requests` + `BeautifulSoup` against this URL pattern:
```
https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={query}&location={location}&f_E=2&start=0
```
- `f_E=2` = Entry Level filter
- `f_TPR=r86400` = posted in last 24h

**Important implementation notes:**
- Set a realistic `User-Agent` header (Chrome/Windows).
- Parse the returned HTML with BS4 — each job is in a `<li>` with class `jobs-search__results-list`.
- Extract: `data-entity-urn` as the ID, `.base-search-card__title` for title, `.base-search-card__subtitle` for company, `.job-search-card__location` for location, `a.base-card__full-link` href for URL, `.job-search-card__listdate` for posted date.
- **Freshness gate:** Parse the `datetime` attribute on `.job-search-card__listdate`. Skip jobs older than 24 hours.
- **Canada-only gate:** Only return jobs where location contains: `Canada`, `QC`, `ON`, `BC`, `AB`, `Quebec`, `Ontario`, `Montreal`, `Toronto`, `Vancouver`, `Ottawa`, `Remote` (case-insensitive).
- Add `3s` sleep between requests.
- If the page returns a 429 or captcha page (check for "auth" in the redirect URL), log a warning and skip — do NOT retry aggressively.
- Return same dict format: `{title, company, url, location, source: "LinkedIn"}`.
- Apply the same seniority title filters as Indeed.

---

### Task 7 — `scrapers/remotive.py`

Remotive.io has a free public JSON API — no key required. Best for remote roles.

```
GET https://remotive.com/api/remote-jobs?category=software-dev&limit=50
```

- Parse `response["jobs"]` list.
- Each job has: `title`, `company_name`, `url`, `candidate_required_location`, `published_date`.
- **Freshness gate:** Parse `published_date` (ISO 8601). Skip jobs where `(now - published_date) > 24 hours`.
- **Canada-only gate:** Only include jobs where `candidate_required_location` contains "Canada", "Worldwide", "Anywhere", or is empty/blank. Exclude jobs explicitly locked to non-Canadian regions (e.g. "USA Only", "Europe Only", "US residents only").
- Apply same seniority title filters.
- Return `{title, company, url, location, source: "Remotive"}`.
- Cache the last-fetched timestamp — only process jobs `published_date` > last run time.

---

### Task 8 — `job_monitor.py` (Main Entry Point)

```python
"""
Usage:
  python job_monitor.py                  # Run both loops forever
  python job_monitor.py --scrape-now     # One-shot scrape and notify (for testing)
  python job_monitor.py --reminder-now   # Fire the morning reminder immediately (test)
  python job_monitor.py --list-recent    # Print last 20 seen jobs to terminal
  python job_monitor.py --install-startup  # Copy bat file to Windows Startup folder
"""
```

**Scheduler setup** using `APScheduler` (`BlockingScheduler`):
- Job 1: `cron` trigger, `hour=HH, minute=MM` from config → calls `send_morning_reminder_and_recap()`
- Job 2: `interval` trigger, `minutes=30` from config → calls `run_scrape_cycle()`

**`run_scrape_cycle()`:**
1. For each scraper (indeed, linkedin, remotive):
   - Call `scraper.fetch(queries, locations)`
   - For each job returned:
     - Compute `job_id = sha256(source|title|company|url)`
     - If `not db.is_seen(job_id)`:
       - Call `notifier.notify_job(...)`
       - Call `db.mark_seen(...)`
       - Sleep `0.5s` between notifications (don't spam)
2. Log total new jobs found for this cycle.

**`--install-startup` mode:**
- Get `shell:startup` folder path via `os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup")`
- Copy `start_job_monitor.bat` there.
- Print confirmation.

**Logging:**
- Use `logging` with `RotatingFileHandler` (max 5MB, 3 backups).
- Log to both file and stdout.
- Format: `%(asctime)s [%(levelname)s] %(message)s`

---

### Task 9 — `start_job_monitor.bat`

```bat
@echo off
cd /d "%~dp0"
start "" /B pythonw job_monitor.py
```

- `pythonw` runs without a console window.
- `/B` backgrounds it.
- `%~dp0` ensures it runs from the script's own directory regardless of where you launch it from.

---

### Task 10 — `README.md`

Include:
1. **Setup** — `pip install -r requirements.txt`
2. **Configure** — edit `.env` (pre-explained per field)
3. **Test** — `python job_monitor.py --scrape-now` and `--reminder-now`
4. **Run forever** — `python job_monitor.py`
5. **Auto-start on boot** — `python job_monitor.py --install-startup`
6. **View recent jobs** — `python job_monitor.py --list-recent`
7. **Troubleshooting** — check `job_monitor.log`

---

## Key Invariants (Enforce Throughout)

| Rule | Detail |
|------|--------|
| **Never crash the main loop** | All scraper calls wrapped in `try/except`, log errors, continue |
| **Dedup is the source of truth** | The SQLite DB prevents duplicate toasts, even across restarts |
| **Rate limit respected** | 2–3s between HTTP requests per scraper; LinkedIn max 10 req/session |
| **Title filters are case-insensitive** | Use `.lower()` before checking |
| **Graceful LinkedIn failure** | 429/captcha → log warning, skip session, don't crash |
| **Winotify URL safe** | Always `urllib.parse.quote(url, safe='/:?=&')` before passing to winotify |
| **No hardcoded credentials** | All config via `.env` only |

---

## Search Queries to Pre-populate in `.env`

These are tuned for Samaksh's background (CS + ML + backend):

```
software engineer new grad canada
junior software engineer montreal
software developer entry level toronto
ml engineer new grad canada
backend engineer junior canada
new grad software developer remote canada
junior python developer canada
software engineer 0-2 years canada
new graduate software engineer
junior full stack developer canada
```

---

## Stretch Goals (Implement Only After Core Works)

- [ ] **Claude API relevance scoring** — POST `{title}\n{description}` to Claude API (`claude-3-haiku` for cost), get JSON `{"score": 7, "reason": "..."}`, only notify if score ≥ 7. Store score in DB.
- [ ] **Telegram fallback** — Send to a personal Telegram bot (`python-telegram-bot`) if toast fails.
- [ ] **Salary filter** — Regex-extract salary from description; skip if < $70K/year.
- [ ] **Textual TUI** — `textual` dashboard showing today's jobs grouped by source.

---

## Validation Checklist (Run Before Considering Done)

- [ ] `python job_monitor.py --scrape-now` fires at least one toast notification
- [ ] `python job_monitor.py --reminder-now` fires the reminder toast
- [ ] Running `--scrape-now` twice in a row does NOT fire duplicate toasts (dedup works)
- [ ] `job_monitor.log` is created and contains timestamped entries
- [ ] `seen_jobs.db` is created and has rows after a scrape
- [ ] `python job_monitor.py --list-recent` prints a formatted table
- [ ] `python job_monitor.py --install-startup` places the `.bat` in the Startup folder
- [ ] The service survives a scraper returning 0 results (no crash)
- [ ] The service survives a network timeout (simulate with a bad URL) (no crash)
