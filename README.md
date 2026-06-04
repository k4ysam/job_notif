# Job Alert System

A personal Windows background service that:

1. **Every morning** (default 9:00 AM) fires two toasts in sequence: a **recap** of jobs found overnight (skipped if there were none), then a **reminder** to go apply.
2. **Scrapes job boards every 30 minutes** for new entry-level / new-grad SWE & ML roles — including **startups** — and fires a Windows toast for each new posting it hasn't shown before.

**Canada roles only.** Every posting must clear two gates before it can notify:
a title filter (entry-level + technical) and a **location filter** that keeps
only Canadian locations (Montreal, Toronto, Vancouver, Ottawa, Calgary,
Edmonton, Québec) plus bare **Remote**. Postings are also dropped if they're
**older than 24 hours** (ATS startup boards excepted — see below).

Sources: **Indeed** (RSS), **LinkedIn** (guest search), **Remotive** (remote API), **Hacker News "Who is hiring?"** (startups), and **Lever/Greenhouse** company boards (startups).

---

## 1. Setup

```powershell
pip install -r requirements.txt
```

Requires Python 3.10+ on Windows. (The code runs on macOS/Linux too, but toasts
are replaced by log lines since `winotify` is Windows-only.)

## 2. Configure — edit `.env`

| Key | Meaning |
|-----|---------|
| `SEARCH_QUERIES` | Comma-separated search phrases (no locations baked in). |
| `LOCATION` | Comma-separated locations for Indeed/LinkedIn (e.g. `Montreal,Toronto,Canada,Remote`). |
| `STARTUP_BOARDS` | Startup ATS boards as `platform:slug` pairs. `platform` is `lever` or `greenhouse`. |
| `MORNING_REMINDER_TIME` | Daily reminder time, 24h `HH:MM`. |
| `SCRAPE_INTERVAL_MINUTES` | How often to scrape. |
| `LOG_FILE` / `DB_FILE` | Output filenames (created next to the scripts). |

### Adding a startup to `STARTUP_BOARDS`

Find the company's careers page and copy the slug from the URL:

- `https://jobs.lever.co/`**`cohere`** → `lever:cohere`
- `https://boards.greenhouse.io/`**`notion`** → `greenhouse:notion`

Append it to the comma-separated list. Unknown/invalid slugs are simply skipped
(logged as a warning), so a typo never breaks anything.

> **Not supported:** Wellfound (AngelList) and YC's *Work at a Startup* both sit
> behind login/anti-bot walls and can't be scraped reliably without an account,
> so they're intentionally excluded.

## 3. Test

```powershell
python job_monitor.py --scrape-now      # scrape all sources once + notify
python job_monitor.py --reminder-now    # fire the recap + reminder toasts immediately
python job_monitor.py --list-recent     # print the last 20 jobs seen
```

Run `--scrape-now` twice — the second run should produce **no** duplicate toasts
(the SQLite dedup store remembers everything it has shown).

## 4. Run forever

```powershell
python job_monitor.py
```

Runs an immediate scrape, then schedules: the morning reminder (cron) and the
scrape cycle (every `SCRAPE_INTERVAL_MINUTES`). `Ctrl+C` to stop.

## 5. Auto-start on login

```powershell
python job_monitor.py --install-startup
```

Copies `start_job_monitor.bat` into your Windows Startup folder. It launches via
`pythonw` (no console window) on every login. To stop auto-starting, delete the
`.bat` from:
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`

## 6. View recent jobs

```powershell
python job_monitor.py --list-recent
```

## 7. Troubleshooting

- **No toasts appear?** Check Windows **Focus Assist / Do Not Disturb** — it
  silently suppresses toasts. Also confirm `winotify` installed cleanly.
- **Nothing from Indeed?** Indeed has been restricting public RSS; the feed may
  return zero results. The other sources still work — check `job_monitor.log`.
- **LinkedIn warnings about authwall/429?** Expected occasionally — LinkedIn
  rate-limits guest scraping. The run skips LinkedIn for that cycle and carries
  on; it'll try again next cycle.
- **Everything is logged** to `job_monitor.log` (rotating, 5 MB × 3 backups).
  Start there for any diagnosis.

---

## How it works

```
job_monitor.py  ── APScheduler ─┬─ cron 09:00      → notify_reminder()
                                └─ interval 30 min → run_scrape_cycle()
                                                       │
        ┌──────────────────────────────────────────────┘
        ▼
   for each scraper (Indeed, LinkedIn, Remotive, HN, ATS):
       fetch() ─ try/except → []        # never crashes the loop
       for each job:
           job_id = sha256(source|title|company|url)
           if not db.is_seen(job_id):   # dedup = source of truth
               notify + mark_seen
```

Every scraper returns the same dict shape
(`title, company, url, location, source`) and shares the filters in
`scrapers/filters.py`:

- **`passes_filter(title)`** — excludes senior roles, requires a technical/new-grad keyword.
- **`is_canada(location)`** — Canada-only gate, applied centrally in `run_scrape_cycle()`. Fail-closed: unknown locations are dropped.
- **`is_recent(published)`** — drops postings older than 24h. Fail-open on unparseable timestamps. Applied in Indeed, Remotive, LinkedIn (best-effort), and HN. **Not** applied to Lever/Greenhouse boards — a startup opening from last week you haven't seen is still worth one toast, and dedup prevents repeats.

Indeed restricts to Canada at the source via `co=ca`; LinkedIn via Canada's
`geoId=101174742`. The DB prunes rows older than 7 days on every startup.
