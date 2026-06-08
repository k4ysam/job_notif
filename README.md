# Job Board

A personal Windows tool for finding entry-level / new-grad SWE & ML roles in
**Canada**. It runs as **two processes**:

1. **`job_monitor.py`** — a headless background scraper. It checks job boards on
   a schedule, writes new postings to a local SQLite DB **silently**, and fires
   a single *"X new jobs — open the app"* toast per cycle. No per-job toasts.
2. **`app.py`** — a tkinter window you open when you get a nudge. It shows
   **today's jobs grouped by the half-hour** they were found, plus a pinned
   **"Yesterday's unread"** section for anything you didn't look at.

**Canada roles only.** Every posting clears two gates before it is stored: a
title filter (entry-level + technical) and a **location filter** that keeps only
Canadian locations (Montreal, Toronto, Vancouver, Ottawa, Calgary, Edmonton,
Québec…) plus bare **Remote**. Postings older than **24 hours** are dropped
(Lever/Greenhouse startup boards excepted — see below).

Sources: **Indeed** (RSS), **LinkedIn** (guest search), **Remotive** (remote
API), **Hacker News "Who is hiring?"** (startups), and **Lever/Greenhouse**
company boards (startups).

---

## Schedule

| Window | Behaviour |
|--------|-----------|
| **8 AM – 5 PM** (peak) | Scrape every 30 min. Always nudge — even at 0 new jobs — to keep the check-the-app habit. |
| **5 PM – midnight** (off-peak) | Scrape at 5/8/11 PM. Nudge **only** if something new arrived. |
| **Midnight – 8 AM** | No scraping. |
| **9 AM** | Morning recap toast for yesterday's jobs you never opened (skipped if none). |
| **Weekends** | Skipped entirely when `SCRAPE_WEEKDAYS_ONLY=true`. |

---

## 1. Setup

```powershell
pip install -r requirements.txt
```

Requires Python 3.10+ on Windows. `tkinter` ships with Python — no extra install.
(The code runs on macOS/Linux too, but toasts become log lines since `winotify`
is Windows-only.)

## 2. Configure — edit `.env`

| Key | Meaning |
|-----|---------|
| `SEARCH_QUERIES` | Comma-separated search phrases (no locations baked in). |
| `LOCATION` | Comma-separated locations for Indeed/LinkedIn (e.g. `Montreal,Toronto,Canada,Remote`). |
| `STARTUP_BOARDS` | Startup ATS boards as `platform:slug` pairs. `platform` is `lever` or `greenhouse`. |
| `MORNING_REMINDER_TIME` | Morning recap time, 24h `HH:MM`. |
| `SCRAPE_PEAK_START` / `SCRAPE_PEAK_STOP` | Peak scraping window (24h hours, stop exclusive). |
| `SCRAPE_OFFPEAK_HOURS` | Comma-separated evening hours to scrape (e.g. `17,20,23`). |
| `NUDGE_INTERVAL_MINUTES` | Peak scrape/nudge cadence. |
| `SCRAPE_WEEKDAYS_ONLY` | `true` to skip Saturday/Sunday. |
| `LOG_FILE` / `DB_FILE` | Output filenames (created next to the scripts). |

### Adding a startup to `STARTUP_BOARDS`

Copy the slug from the company's careers URL:

- `https://jobs.lever.co/`**`cohere`** → `lever:cohere`
- `https://boards.greenhouse.io/`**`notion`** → `greenhouse:notion`

Unknown/invalid slugs are skipped (logged as a warning), so a typo never breaks
anything.

> **Not supported:** Wellfound (AngelList) and YC's *Work at a Startup* sit
> behind login/anti-bot walls and can't be scraped reliably, so they're excluded.

## 3. Test

```powershell
python job_monitor.py --scrape-now      # scrape all sources once, write to DB silently
python job_monitor.py --nudge-now       # scrape + fire one "X new jobs" toast
python job_monitor.py --reminder-now    # fire the morning recap toast
python job_monitor.py --list-recent     # print the last 20 jobs seen
python app.py                           # open the UI window
```

Run `--scrape-now` twice — the second run writes **no** duplicate rows (the
SQLite store dedups on a SHA-256 of `source|title|company|url`).

## 4. Run it for real

Two processes:

```powershell
start_monitor.bat     # background scraper (silent, via pythonw)
open_app.bat          # open the job board window
```

- **`start_monitor.bat`** is the one to auto-start on login. Run it once and
  leave it; it schedules everything above.
- **`open_app.bat`** is what you click (or the toast's **Open App** button runs)
  whenever you want to look at jobs.

## 5. Auto-start on login

```powershell
python job_monitor.py --install-startup
```

Copies `start_monitor.bat` into your Windows Startup folder (launches via
`pythonw`, no console window). To stop, delete it from:
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`

### Open the window every morning

```powershell
python job_monitor.py --install-morning-launch
```

Registers a Windows **Scheduled Task** (`JobBoardMorning`) that opens the Job
Board window daily at `MORNING_REMINDER_TIME` (default 09:00). Unlike the
Startup folder, this fires at a fixed time every day, not just at login. Re-run
it after changing `MORNING_REMINDER_TIME` to update the time. Manage it with:

```powershell
schtasks /Run    /TN JobBoardMorning        # open it now
schtasks /Delete /TN JobBoardMorning /F     # remove the morning launch
```

## 6. Using the window

Two tabs:

- **Feed** — **Yesterday's unread** pinned to the top (disappears once you've
  looked), then **Today's jobs** grouped under `── 3:30 PM ──` dividers.
- **Today** — every job scanned today, newest first, each showing its exact
  scan time and a **`✓ Clicked` / `○ Not clicked`** flag. The flag flips to
  clicked the moment you press `[Open →]`, and the tab header counts how many
  you've opened (`Today (15)`).

Notes:

- Opening the window marks the displayed jobs as *viewed*; pressing `[Open →]`
  additionally marks them *clicked* and opens the posting in your browser.
- **`Refresh`** runs a real scrape in the background (takes ~1 min) and redraws
  when it finishes; the window also self-scrapes every `SCRAPE_INTERVAL_MINUTES`
  (default 30) so it stays current even if `job_monitor.py` isn't running.
  **📌** toggles always-on-top.

## 7. Troubleshooting

- **No toasts?** Check Windows **Focus Assist / Do Not Disturb**; confirm
  `winotify` installed.
- **Nothing from Indeed?** Indeed restricts public RSS; the feed may return zero.
  Other sources still work — check `job_monitor.log`.
- **LinkedIn authwall/429 warnings?** Expected occasionally; the run skips
  LinkedIn that cycle and carries on.
- **Everything is logged** to `job_monitor.log` (rotating, 5 MB × 3 backups).

---

## How it works

```
job_monitor.py  ── APScheduler ─┬─ cron 8–16 every 30m ┐
                                ├─ cron 17,20,23        ├→ run_cycle()
                                │                        │     │ guard (hours/weekday)
                                │                        │     ▼
                                │                        │  run_scrape_cycle()  → writes new rows
                                │                        │     ▼
                                │                        │  notify_nudge(count, peak)
                                └─ cron 09:00 ───────────┴→ send_morning_recap()

app.py  ── reads the same DB ── MainWindow: yesterday-unread + today-by-hour
```

Every scraper returns the same dict shape
(`title, company, url, location, source`) and shares the filters in
`scrapers/filters.py`:

- **`passes_filter(title)`** — excludes senior roles, requires a technical/new-grad keyword.
- **`is_canada(location)`** — Canada-only gate, applied centrally in `run_scrape_cycle()`. Fail-closed: unknown locations are dropped.
- **`is_recent(published)`** — drops postings older than 24h. Fail-open on unparseable timestamps. Applied in Indeed, Remotive, LinkedIn (best-effort), and HN. **Not** applied to Lever/Greenhouse boards — a startup opening from last week you haven't seen is still worth showing once, and dedup prevents repeats.

Indeed restricts to Canada at the source via `co=ca`; LinkedIn via Canada's
`geoId=101174742` + `f_TPR=r86400` (last 24h). The DB prunes rows older than
7 days on every startup.
