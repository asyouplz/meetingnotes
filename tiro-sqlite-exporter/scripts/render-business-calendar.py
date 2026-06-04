#!/usr/bin/env python3
"""
Render a self-contained local business-day calendar HTML file.

Default output in Docker:
  /calendar/index.html

Manual refresh:
  python3 /app/scripts/render-business-calendar.py --force-refresh

The generated HTML embeds calendar data and CSS only. It never writes secret
environment values or secret environment variable names into the output.
"""

import argparse
import calendar as py_calendar
import datetime as dt
import html
import json
import os
from pathlib import Path
from typing import Iterable

from business_calendar import KoreanHolidayCalendar

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python 3.8 fallback.
    ZoneInfo = None


WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"]
MONTH_NAMES = [
    "",
    "1월",
    "2월",
    "3월",
    "4월",
    "5월",
    "6월",
    "7월",
    "8월",
    "9월",
    "10월",
    "11월",
    "12월",
]


def local_now() -> dt.datetime:
    if ZoneInfo:
        return dt.datetime.now(ZoneInfo("Asia/Seoul"))
    return dt.datetime.now().astimezone()


def months_for_years(start_year: int, years: int) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    for year in range(start_year, start_year + years):
        for month in range(1, 13):
            months.append((year, month))
    return months


def iso_month_label(month_key: str) -> str:
    year, month = month_key.split("-")
    return f"{year}.{month}"


def compact_month_keys(month_keys: list[str]) -> str:
    if not month_keys:
        return "없음"
    if len(month_keys) <= 30:
        return ", ".join(iso_month_label(key) for key in month_keys)
    return f"{iso_month_label(month_keys[0])} - {iso_month_label(month_keys[-1])} ({len(month_keys)}개월)"


def schedule_candidates(calendar: KoreanHolidayCalendar, now: dt.datetime, count: int = 6) -> list[str]:
    candidates: list[tuple[dt.datetime, str]] = []
    for day_offset in range(14):
        day = now + dt.timedelta(days=day_offset)
        dawn = day.replace(hour=3, minute=0, second=0, microsecond=0)
        candidates.append((dawn, f"{dawn:%Y-%m-%d %H:%M} dawn-check"))

        if calendar.is_business_day(day.date()):
            for hour in range(10, 18):
                run_at = day.replace(hour=hour, minute=0, second=0, microsecond=0)
                candidates.append((run_at, f"{run_at:%Y-%m-%d %H:%M} business-hourly"))

            close = day.replace(hour=21, minute=0, second=0, microsecond=0)
            candidates.append((close, f"{close:%Y-%m-%d %H:%M} business-close"))

    return [label for run_at, label in sorted(candidates) if run_at > now][:count]


def build_calendar_data(
    calendar: KoreanHolidayCalendar,
    months: Iterable[tuple[int, int]],
    today: dt.date,
) -> list[dict[str, object]]:
    month_data: list[dict[str, object]] = []
    for year, month in months:
        _, day_count = py_calendar.monthrange(year, month)
        days: list[dict[str, object]] = []
        for day_num in range(1, day_count + 1):
            current = dt.date(year, month, day_num)
            holiday_name = calendar.holiday_name(current)
            is_weekend = current.weekday() >= 5
            is_holiday = bool(holiday_name)
            is_business_day = not is_weekend and not is_holiday
            if is_holiday:
                status = "공휴일"
            elif is_weekend:
                status = "주말"
            else:
                status = "영업일"

            days.append(
                {
                    "date": current.isoformat(),
                    "day": day_num,
                    "weekday": WEEKDAYS[(current.weekday() + 1) % 7],
                    "status": status,
                    "holiday": holiday_name or "",
                    "is_today": current == today,
                    "is_weekend": is_weekend,
                    "is_holiday": is_holiday,
                    "is_business_day": is_business_day,
                }
            )

        month_data.append(
            {
                "year": year,
                "month": month,
                "label": f"{year}년 {MONTH_NAMES[month]}",
                "first_weekday_offset": (dt.date(year, month, 1).weekday() + 1) % 7,
                "days": days,
            }
        )
    return month_data


def css() -> str:
    return """
:root {
  color-scheme: light;
  --bg: #f7f8fb;
  --panel: #ffffff;
  --ink: #1f2937;
  --muted: #697386;
  --line: #dde3ea;
  --business: #eef8f0;
  --business-ink: #1f6b3a;
  --weekend: #f3f4f6;
  --weekend-ink: #6b7280;
  --holiday: #fff0f0;
  --holiday-ink: #a73535;
  --today: #1d4ed8;
  --shadow: 0 8px 26px rgba(25, 35, 55, 0.08);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.45;
}
.page {
  width: min(1440px, calc(100% - 32px));
  margin: 0 auto;
  padding: 28px 0 40px;
}
.topbar {
  display: grid;
  grid-template-columns: 1fr;
  gap: 16px;
  margin-bottom: 22px;
}
h1 {
  margin: 0 0 8px;
  font-size: clamp(28px, 3vw, 44px);
  font-weight: 760;
  letter-spacing: 0;
}
.lede {
  margin: 0;
  color: var(--muted);
  font-size: 15px;
}
.meta {
  display: grid;
  grid-template-columns: repeat(5, minmax(160px, 1fr));
  gap: 10px;
}
.meta-item {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px;
  min-width: 0;
}
.meta-label {
  display: block;
  color: var(--muted);
  font-size: 12px;
  margin-bottom: 4px;
}
.meta-value {
  display: block;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 18px 0 22px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 9px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--muted);
  font-size: 13px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  display: inline-block;
}
.dot.business { background: var(--business-ink); }
.dot.weekend { background: var(--weekend-ink); }
.dot.holiday { background: var(--holiday-ink); }
.dot.today { background: var(--today); }
.schedule {
  margin: 0 0 24px;
  padding: 0;
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.schedule li {
  background: #eef2ff;
  color: #334155;
  border: 1px solid #d7def8;
  border-radius: 999px;
  padding: 7px 10px;
  font-size: 13px;
}
.months {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(322px, 1fr));
  gap: 14px;
}
.month {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  box-shadow: var(--shadow);
  overflow: hidden;
}
.month h2 {
  margin: 0;
  padding: 14px 14px 10px;
  font-size: 18px;
  font-weight: 730;
  letter-spacing: 0;
}
.weekdays,
.days {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
}
.weekdays span {
  padding: 7px 5px;
  color: var(--muted);
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  font-size: 12px;
  text-align: center;
}
.day,
.blank {
  min-height: 76px;
  border-right: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.day:nth-child(7n),
.blank:nth-child(7n) {
  border-right: 0;
}
.blank {
  background: #fafbfc;
}
.day {
  padding: 7px;
  display: grid;
  grid-template-rows: auto 1fr auto;
  gap: 4px;
}
.day.business {
  background: var(--business);
  color: var(--business-ink);
}
.day.weekend {
  background: var(--weekend);
  color: var(--weekend-ink);
}
.day.holiday {
  background: var(--holiday);
  color: var(--holiday-ink);
}
.day.today {
  outline: 3px solid var(--today);
  outline-offset: -3px;
}
.date-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 4px;
}
.date-num {
  font-weight: 760;
  font-size: 15px;
}
.status {
  font-size: 10px;
  color: currentColor;
  opacity: 0.9;
  white-space: nowrap;
}
.holiday-name {
  align-self: end;
  font-size: 11px;
  font-weight: 650;
  overflow-wrap: anywhere;
}
.today-label {
  font-size: 10px;
  color: var(--today);
  font-weight: 760;
}
@media (max-width: 900px) {
  .meta { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  .page { width: min(100% - 20px, 1440px); padding-top: 20px; }
  .meta { grid-template-columns: 1fr; }
  .months { grid-template-columns: 1fr; }
  .day, .blank { min-height: 66px; }
}
"""


def render_month(month: dict[str, object]) -> str:
    blanks = int(month["first_weekday_offset"])
    blank_html = "".join('<div class="blank" aria-hidden="true"></div>' for _ in range(blanks))
    day_html: list[str] = []
    for day in month["days"]:
        assert isinstance(day, dict)
        classes = ["day"]
        if day["is_business_day"]:
            classes.append("business")
        if day["is_weekend"]:
            classes.append("weekend")
        if day["is_holiday"]:
            classes.append("holiday")
        if day["is_today"]:
            classes.append("today")

        holiday_name = html.escape(str(day["holiday"]))
        today_label = '<span class="today-label">오늘</span>' if day["is_today"] else ""
        holiday_html = f'<div class="holiday-name">{holiday_name}</div>' if holiday_name else "<div></div>"
        day_html.append(
            f'<div class="{" ".join(classes)}" data-date="{html.escape(str(day["date"]))}">'
            '<div class="date-row">'
            f'<span class="date-num">{day["day"]}</span>'
            f'<span class="status">{html.escape(str(day["status"]))}</span>'
            "</div>"
            f"{today_label}"
            f"{holiday_html}"
            "</div>"
        )

    weekdays = "".join(f"<span>{day}</span>" for day in WEEKDAYS)
    return (
        '<section class="month">'
        f"<h2>{html.escape(str(month['label']))}</h2>"
        f'<div class="weekdays">{weekdays}</div>'
        f'<div class="days">{blank_html}{"".join(day_html)}</div>'
        "</section>"
    )


def render_html(
    calendar: KoreanHolidayCalendar,
    month_data: list[dict[str, object]],
    generated_at: dt.datetime,
    display_start: str,
    display_end: str,
    next_runs: list[str],
) -> str:
    cache_months = compact_month_keys(calendar.cache_month_keys())
    api_status = "enabled" if calendar.api_enabled else "disabled"
    embedded_data = {
        "generated_at": generated_at.isoformat(timespec="seconds"),
        "display_start": display_start,
        "display_end": display_end,
        "holiday_api": api_status,
        "cache_months": calendar.cache_month_keys(),
        "next_runs": next_runs,
        "months": month_data,
    }
    embedded_json = (
        json.dumps(embedded_data, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    month_html = "\n".join(render_month(month) for month in month_data)
    next_run_html = "".join(f"<li>{html.escape(item)}</li>" for item in next_runs)
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>로컬 영업일 캘린더</title>
  <style>{css()}</style>
</head>
<body>
  <main class="page">
    <header class="topbar">
      <div>
        <h1>로컬 영업일 캘린더</h1>
        <p class="lede">Tiro SQLite export 스케줄과 같은 기준으로 생성된 정적 캘린더입니다.</p>
      </div>
      <dl class="meta">
        <div class="meta-item">
          <dt class="meta-label">생성 시각</dt>
          <dd class="meta-value">{html.escape(generated_at.strftime("%Y-%m-%d %H:%M:%S %Z"))}</dd>
        </div>
        <div class="meta-item">
          <dt class="meta-label">표시 기간</dt>
          <dd class="meta-value">{html.escape(display_start)} - {html.escape(display_end)}</dd>
        </div>
        <div class="meta-item">
          <dt class="meta-label">공휴일 API</dt>
          <dd class="meta-value">{api_status}</dd>
        </div>
        <div class="meta-item">
          <dt class="meta-label">cache 월</dt>
          <dd class="meta-value">{html.escape(cache_months)}</dd>
        </div>
        <div class="meta-item">
          <dt class="meta-label">캘린더 파일</dt>
          <dd class="meta-value">정적 HTML</dd>
        </div>
      </dl>
    </header>
    <div class="legend" aria-label="범례">
      <span class="chip"><span class="dot business"></span>영업일</span>
      <span class="chip"><span class="dot weekend"></span>주말</span>
      <span class="chip"><span class="dot holiday"></span>공휴일</span>
      <span class="chip"><span class="dot today"></span>오늘</span>
    </div>
    <ul class="schedule" aria-label="다음 scheduler 실행 후보">{next_run_html}</ul>
    <section class="months">{month_html}</section>
  </main>
  <script id="calendar-data" type="application/json">{embedded_json}</script>
</body>
</html>
"""


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def parse_args() -> argparse.Namespace:
    now = local_now()
    parser = argparse.ArgumentParser(description="Render a local static business-day calendar HTML file.")
    parser.add_argument("--output", default=os.environ.get("CALENDAR_OUTPUT_PATH", "/calendar/index.html"))
    parser.add_argument("--year", type=int, default=now.year)
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--force-refresh", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.years < 1:
        raise SystemExit("--years must be at least 1")

    now = local_now()
    months = months_for_years(args.year, args.years)
    calendar = KoreanHolidayCalendar(logger=print)
    calendar.ensure_months(months, force_refresh=args.force_refresh)

    today = now.date()
    month_data = build_calendar_data(calendar, months, today)
    display_start = f"{args.year:04d}-01-01"
    display_end = f"{args.year + args.years - 1:04d}-12-31"
    next_runs = schedule_candidates(calendar, now)
    output_path = Path(args.output)

    atomic_write(
        output_path,
        render_html(calendar, month_data, now, display_start, display_end, next_runs),
    )
    print(
        "calendar rendered "
        f"output={output_path} holiday_api={'enabled' if calendar.api_enabled else 'disabled'} "
        f"months={len(months)} force_refresh={args.force_refresh}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
