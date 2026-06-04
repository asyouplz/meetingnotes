# Tiro SQLite Exporter

Standalone Docker Compose job that exports Tiro notes into Obsidian Markdown:

`/Users/tslee/Documents/personal/coupang/meetingnote/YYYY-MM-DD-HHMM-KST-title.md`

It also keeps a local SQLite sync ledger at:

`/Users/tslee/Documents/program/tiro-sqlite-exporter/state/tiro.sqlite3`

The SQLite file is intentionally outside the Obsidian vault so Obsidian Sync
only carries the Markdown meeting notes.

The container runs a foreground scheduler in Asia/Seoul time. It is designed
for fast local querying during work hours without hammering the full Tiro
history every run.

## Schedule

- Business days 10:00-17:00: hourly refresh with `--since 2h --limit 100`
- Business days 21:00: close-of-day refresh with `--since 24h --limit 200`
- Every day 03:00: dawn safety check with `--since 2d --limit 200`

Business days are Monday-Friday minus Korean public holidays from the
Korea Astronomy and Space Science Institute special day API. If
`PUBLIC_DATA_SERVICE_KEY` is not set, the scheduler falls back to Monday-Friday.

The public holiday API cache is stored at `/state/korean-holidays.json` inside
the container, backed by the local `state/` folder. The default cache TTL is
168 hours.

The scheduler also renders a local static business-day calendar at startup and
after every scheduled export. The 03:00 dawn check forces a fresh public holiday
API pull before rendering, so the calendar stays current even though it is just
a local HTML file.

## Files

- `docker-compose.yml`: container definition
- `Dockerfile`: portable Python runtime for local or remote Docker hosts
- `calendar/`: generated local calendar folder, ignored by git except `.gitkeep`
- `scripts/business_calendar.py`: shared Korean holiday/business-day logic
- `scripts/scheduler.py`: foreground schedule loop
- `scripts/render-business-calendar.py`: static local calendar renderer
- `scripts/run-export.sh`: lock/log wrapper for one export run
- `scripts/export-tiro-to-sqlite.py`: Tiro API to SQLite and Markdown exporter
- `.env.example`: non-secret environment template
- `logs/`: local runtime logs, ignored by git
- `state/`: local lock files, holiday cache, and SQLite sync ledger, ignored by git

## Holiday API

Apply for a service key at:

`https://www.data.go.kr/data/15012690/openapi.do`

The downloaded OpenAPI guide is kept in `docs/` for local reference.

Then add it to the env file used by Compose:

```bash
PUBLIC_DATA_SERVICE_KEY=your-service-key
```

When deploying on another host, point `MEETINGNOTE_DIR` at that host's local
Obsidian meetingnote folder. The container always sees it as `/meetingnote`.
The SQLite ledger stays under `/state/tiro.sqlite3` and does not need to live
in the Obsidian vault.

The public data portal shows the endpoint as the service base URL. The
scheduler appends the public holiday operation path:

```bash
KOREAN_HOLIDAY_ENDPOINT=https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService
KOREAN_HOLIDAY_OPERATION=getRestDeInfo
```

For compatibility, `KOREAN_HOLIDAY_API_URL` can still be set to a full operation
URL, but the endpoint/operation variables are preferred.

If the API fails, the scheduler uses any cached holidays it already has. If no
cache exists, it falls back to Monday-Friday and writes a warning to the log.

## Local Calendar

Open the generated calendar directly from Finder or Terminal:

```bash
open /Users/tslee/Documents/program/tiro-sqlite-exporter/calendar/index.html
```

The default view shows the current year and next year. It marks business days,
weekends, public holidays, today, holiday names, the generation time, cached
holiday months, and the next scheduler run candidates. The generated
`calendar/index.html` file is a runtime artifact and is not committed to git.

Manual calendar refresh:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose --env-file /Users/tslee/.hermes-openclaw-bridge/.env run --rm exporter python3 /app/scripts/render-business-calendar.py --force-refresh
```

Local non-Docker render for a custom output path:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
CALENDAR_OUTPUT_PATH=calendar/index.html KOREAN_HOLIDAY_CACHE_PATH=state/korean-holidays.json python3 scripts/render-business-calendar.py
```

## Commands

Start or update:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose --env-file /Users/tslee/.hermes-openclaw-bridge/.env up -d
```

Stop:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose down
```

Status:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose ps
docker ps --filter name=tiro-sqlite-exporter
```

Logs:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
tail -100 logs/tiro-sqlite-export.log
docker logs --tail 100 tiro-sqlite-exporter
```

Manual incremental run:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose --env-file /Users/tslee/.hermes-openclaw-bridge/.env run --rm exporter /app/scripts/run-export.sh 2h 100 manual
```

Manual one-time backfill:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose --env-file /Users/tslee/.hermes-openclaw-bridge/.env run --rm exporter /app/scripts/run-export.sh 3650d 1000 backfill
```

Remove:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose down
```

Fully remove local runtime artifacts:

```bash
cd /Users/tslee/Documents/program/tiro-sqlite-exporter
docker compose down
rm -rf logs/* state/*
```

## OpenClaw Monitoring Prompt

```text
Monitor the local Docker Compose project at:
/Users/tslee/Documents/program/tiro-sqlite-exporter

Check:
- `docker ps --filter name=tiro-sqlite-exporter`
- `docker logs --tail 80 tiro-sqlite-exporter`
- `/Users/tslee/Documents/program/tiro-sqlite-exporter/logs/tiro-sqlite-export.log`
- `/Users/tslee/Documents/personal/coupang/meetingnote/*.md`
- `/Users/tslee/Documents/program/tiro-sqlite-exporter/state/tiro.sqlite3`

Expected:
- container `tiro-sqlite-exporter` is Up
- log says next run is one of:
  - business-day hourly 10:00-17:00
  - business-day close 21:00
  - daily dawn 03:00
  or a recent run finished with status=0
- log includes successful calendar rendering; the generated file exists at
  `/Users/tslee/Documents/program/tiro-sqlite-exporter/calendar/index.html`
- Markdown files are named `YYYY-MM-DD-HHMM-KST-title.md`
- SQLite has tables `notes`, `participants`, `documents`
- no duplicate `notes.guid`

If unhealthy, summarize symptoms first. Do not recreate or delete the container unless I approve.
```
