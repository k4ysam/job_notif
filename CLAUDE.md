# CLAUDE.md — Job Alert System

## What This Project Is

A personal Python background service for **Samaksh Khandelwal** (McGill CS 2026, Montreal) that:
1. Sends a daily 9 AM Windows toast notification to remind him to apply to jobs.
2. Scrapes job boards every 30 minutes for new **entry-level / new-grad SWE / ML Engineer** roles across **Canada (Montreal, Toronto, Remote)** and delivers Windows toast notifications for unseen postings.

This is a **personal local tool** — no web server, no auth, no multi-user concerns.

---

## Implement From: `PLAN.md`

The full implementation spec lives in `PLAN.md`. Always read it before starting work. It contains:
- Exact file structure
- Function signatures for every module
- SQL schema
- Scraper URL patterns
- Filter rules
- Validation checklist

---

## Tech Stack

| Purpose | Library |
|---------|---------|
| Scheduling | `apscheduler` |
| HTTP | `requests` |
| HTML parsing | `beautifulsoup4` |
| RSS parsing | `feedparser` |
| Windows toasts | `winotify` |
| Config | `python-dotenv` |
| DB | `sqlite3` (stdlib) |
| Hashing | `hashlib` (stdlib) |

Install everything: `pip install -r requirements.txt`

---

## Project Structure

```
job_notif/
├── job_monitor.py          # Main entry point + APScheduler setup
├── scrapers/
│   ├── __init__.py
│   ├── indeed.py
│   ├── linkedin.py
│   └── remotive.py
├── notifier.py
├── db.py
├── config.py
├── .env                    # User config — never commit this
├── requirements.txt
├── start_job_monitor.bat
└── README.md
```

---

## Coding Rules

### Never Crash the Main Loop
Every scraper call and notification call must be wrapped in `try/except Exception`. Log the error, then `continue`. The scheduler loops must survive any individual scraper failing.

```python
# CORRECT
try:
    jobs = indeed.fetch(queries, locations)
except Exception as e:
    logger.error(f"Indeed scraper failed: {e}")
    jobs = []

# WRONG — unhandled exception kills the scheduler
jobs = indeed.fetch(queries, locations)
```

### Dedup Is Sacred
Always check `db.is_seen(job_id)` before firing any toast. The `job_id` is always:
```python
import hashlib
job_id = hashlib.sha256(f"{source}|{title}|{company}|{url}".encode()).hexdigest()
```
Never notify without checking. Never mark seen without notifying (they must stay in sync).

### Rate Limiting
- `time.sleep(2)` between each HTTP request within a scraper.
- `time.sleep(0.5)` between consecutive toast notifications.
- LinkedIn specifically: if response status is 429 or the URL redirects to `/authwall`, log a warning and return `[]` immediately — do not retry.

### Title Filters (Case-Insensitive)
Apply to every job from every source before returning from any scraper:

**Skip if title contains any of:**
`senior`, `staff`, `principal`, `lead`, `manager`, `director`, `sr.`, `sr `, `vp`, `head of`, `architect`

**Only return if title contains at least one of:**
`software`, `developer`, `engineer`, `ml`, `machine learning`, `backend`, `fullstack`, `full-stack`, `full stack`, `python`, `java`, `typescript`, `new grad`, `junior`, `entry`

```python
EXCLUDE_KEYWORDS = ["senior", "staff", "principal", "lead", "manager", "director", "sr.", "sr ", "vp", "head of", "architect"]
INCLUDE_KEYWORDS = ["software", "developer", "engineer", "ml", "machine learning", "backend", "fullstack", "full-stack", "full stack", "python", "java", "typescript", "new grad", "junior", "entry"]

def passes_filter(title: str) -> bool:
    t = title.lower()
    if any(kw in t for kw in EXCLUDE_KEYWORDS):
        return False
    return any(kw in t for kw in INCLUDE_KEYWORDS)
```

### Config Always via `.env`
No hardcoded strings for queries, locations, times, or file paths. All come from `config.py` which reads `.env`.

### Logging
Use Python's `logging` module with a `RotatingFileHandler`. Every module gets its own logger via `logging.getLogger(__name__)`. Never use bare `print()` for operational output.

```python
import logging
logger = logging.getLogger(__name__)
```

### Windows Compatibility
- Use `os.path.expandvars()` and `pathlib.Path` for all file paths — never hardcode backslashes.
- `winotify` only works on Windows. Wrap the import:
  ```python
  try:
      from winotify import Notification, audio
      WINOTIFY_AVAILABLE = True
  except ImportError:
      WINOTIFY_AVAILABLE = False
  ```
  If unavailable, fall back to `print()` so scrapers can be tested on any OS.

---

## CLI Interface

`job_monitor.py` must support these arguments via `argparse`:

| Flag | Behavior |
|------|----------|
| *(no flag)* | Run both scheduler loops forever |
| `--scrape-now` | One-shot scrape all sources, notify new jobs, then exit |
| `--reminder-now` | Fire the morning reminder toast immediately, then exit |
| `--list-recent` | Print last 20 seen jobs as a formatted table, then exit |
| `--install-startup` | Copy `start_job_monitor.bat` to `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`, then exit |

---

## Scraper Return Format

Every scraper's `fetch()` function must return a `list[dict]` where each dict has exactly these keys:

```python
{
    "title": str,       # Job title as scraped
    "company": str,     # Company name
    "url": str,         # Direct link to job posting
    "location": str,    # Location string (e.g. "Montreal, QC" or "Remote")
    "source": str,      # One of: "Indeed", "LinkedIn", "Remotive"
}
```

Never return partial dicts. If a field cannot be extracted, use `"Unknown"` as the fallback string.

---

## Validation Checklist

Run these checks before considering any implementation complete:

- [ ] `python job_monitor.py --scrape-now` fires at least one toast (or logs found jobs if no new ones)
- [ ] `python job_monitor.py --reminder-now` fires the reminder toast
- [ ] Running `--scrape-now` twice does NOT produce duplicate toasts
- [ ] `job_monitor.log` exists and has timestamped entries after a run
- [ ] `seen_jobs.db` exists and has rows after a scrape
- [ ] `python job_monitor.py --list-recent` prints a readable table
- [ ] `python job_monitor.py --install-startup` places the `.bat` in the Startup folder
- [ ] A scraper returning 0 results does not crash the main loop
- [ ] A network timeout (simulate with a bad URL) does not crash the main loop

---

## What NOT to Build (v1 Scope)

- No web UI or dashboard
- No Telegram / Discord notifications (stretch goal)
- No Claude API relevance scoring (stretch goal)
- No salary filtering (stretch goal)
- No Docker / cloud deployment
- No unit tests required for v1 (but don't break testability — keep functions pure where possible)
