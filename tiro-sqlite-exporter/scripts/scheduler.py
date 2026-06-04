#!/usr/bin/env python3
"""
Foreground scheduler for the Tiro SQLite exporter.

Schedule, in Asia/Seoul local time:
- Business days 10:00-17:00: hourly business refreshes.
- Business days 21:00: close-of-day refresh.
- Every day 03:00: dawn safety check, including weekends.
"""

import datetime as dt
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from business_calendar import KoreanHolidayCalendar


@dataclass(frozen=True)
class Job:
    name: str
    since: str
    limit: str
    scheduled_for: dt.datetime


def log(message: str) -> None:
    log_path = Path(os.environ.get("LOG_PATH", "/logs/tiro-sqlite-export.log"))
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"[{now}] {message}\n")
    except OSError:
        pass
    print(message, flush=True)


HOLIDAYS = KoreanHolidayCalendar(logger=log)


def job_at(day: dt.datetime, hour: int, name: str, since: str, limit: str) -> Job:
    scheduled_for = day.replace(hour=hour, minute=0, second=0, microsecond=0)
    return Job(name=name, since=since, limit=limit, scheduled_for=scheduled_for)


def jobs_for_day(day: dt.datetime) -> list[Job]:
    jobs = [
        job_at(
            day,
            3,
            "dawn-check",
            os.environ.get("DAWN_SINCE", "2d"),
            os.environ.get("DAWN_LIMIT", "200"),
        )
    ]

    if HOLIDAYS.is_business_day(day):
        business_since = os.environ.get("BUSINESS_SINCE", "2h")
        business_limit = os.environ.get("BUSINESS_LIMIT", "100")
        for hour in range(10, 18):
            jobs.append(job_at(day, hour, "business-hourly", business_since, business_limit))

        jobs.append(
            job_at(
                day,
                21,
                "business-close",
                os.environ.get("CLOSE_SINCE", "24h"),
                os.environ.get("CLOSE_LIMIT", "200"),
            )
        )

    return sorted(jobs, key=lambda job: job.scheduled_for)


def next_job(now: dt.datetime) -> Job:
    for day_offset in range(8):
        day = now + dt.timedelta(days=day_offset)
        for job in jobs_for_day(day):
            if job.scheduled_for > now:
                return job
    raise RuntimeError("no future schedule found")


def sleep_until(target: dt.datetime) -> None:
    while True:
        remaining = (target - dt.datetime.now().astimezone()).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 60))


def run_export(job: Job) -> int:
    return subprocess.call(["/app/scripts/run-export.sh", job.since, job.limit, job.name])


def render_calendar(force_refresh: bool = False, reason: str = "scheduled") -> int:
    output_path = os.environ.get("CALENDAR_OUTPUT_PATH", "/calendar/index.html")
    script_path = Path(__file__).with_name("render-business-calendar.py")
    cmd = [sys.executable, str(script_path), "--output", output_path]
    if force_refresh:
        cmd.append("--force-refresh")

    try:
        status = subprocess.call(cmd)
    except Exception as exc:
        log(f"calendar render warning reason={reason} error={exc}")
        return 1

    if status == 0:
        log(f"calendar render ok reason={reason} output={output_path}")
    else:
        log(f"calendar render warning reason={reason} status={status} output={output_path}")
    return status


def schedule_summary() -> str:
    return (
        "business-day hourly 10:00-17:00 "
        f"(since={os.environ.get('BUSINESS_SINCE', '2h')}, limit={os.environ.get('BUSINESS_LIMIT', '100')}), "
        "business-day close 21:00 "
        f"(since={os.environ.get('CLOSE_SINCE', '24h')}, limit={os.environ.get('CLOSE_LIMIT', '200')}), "
        "daily dawn 03:00 "
        f"(since={os.environ.get('DAWN_SINCE', '2d')}, limit={os.environ.get('DAWN_LIMIT', '200')}), "
        f"holiday_api={'enabled' if HOLIDAYS.service_key else 'disabled'}"
    )


def main() -> int:
    render_calendar(reason="startup")

    if not os.environ.get("TIRO_TOKEN"):
        log("fatal: TIRO_TOKEN is not set")
        return 2

    log(f"scheduler started; {schedule_summary()}")

    while True:
        job = next_job(dt.datetime.now().astimezone())
        log(
            "next run "
            f"name={job.name} at={job.scheduled_for.isoformat(timespec='seconds')} "
            f"since={job.since} limit={job.limit}"
        )
        sleep_until(job.scheduled_for)
        if job.name == "dawn-check":
            render_calendar(force_refresh=True, reason="pre-dawn-check")
        status = run_export(job)
        log(f"export exited name={job.name} status={status}")
        render_calendar(reason=f"post-{job.name}")


if __name__ == "__main__":
    raise SystemExit(main())
