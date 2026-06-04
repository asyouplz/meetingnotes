#!/usr/bin/env python3
"""
Korean public holiday backed business-day calendar.

This module intentionally owns only date classification and holiday cache I/O.
Schedulers, renderers, and one-off checks should use this class so they make
the same business-day decision.
"""

import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

Logger = Callable[[str], None]


class KoreanHolidayCalendar:
    def __init__(self, logger: Optional[Logger] = None) -> None:
        self.service_key = os.environ.get("PUBLIC_DATA_SERVICE_KEY") or os.environ.get("KOREAN_HOLIDAY_SERVICE_KEY")
        self.endpoint = os.environ.get(
            "KOREAN_HOLIDAY_ENDPOINT",
            "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService",
        )
        self.operation = os.environ.get("KOREAN_HOLIDAY_OPERATION", "getRestDeInfo").strip("/")
        self.api_url = os.environ.get("KOREAN_HOLIDAY_API_URL") or f"{self.endpoint.rstrip('/')}/{self.operation}"
        self.cache_path = Path(os.environ.get("KOREAN_HOLIDAY_CACHE_PATH", "/state/korean-holidays.json"))
        self.cache_ttl_hours = int(os.environ.get("KOREAN_HOLIDAY_CACHE_TTL_HOURS", "168"))
        self.cache = self.load_cache()
        self.warned_no_key = False
        self.logger = logger

    @property
    def api_enabled(self) -> bool:
        return bool(self.service_key)

    def log(self, message: str) -> None:
        if self.logger:
            self.logger(message)

    def load_cache(self) -> dict[str, Any]:
        try:
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {"months": {}}

    def save_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(f"{self.cache_path.suffix}.tmp")
        tmp.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.cache_path)

    def is_business_day(self, day: dt.date) -> bool:
        actual_day = day.date() if isinstance(day, dt.datetime) else day
        if actual_day.weekday() >= 5:
            return False

        holiday_name = self.holiday_name(actual_day)
        if holiday_name:
            return False

        return True

    def holiday_name(self, day: dt.date) -> Optional[str]:
        holidays = self.holidays_for_month(day.year, day.month)
        return holidays.get(day.isoformat())

    def holidays_for_month(self, year: int, month: int, force_refresh: bool = False) -> dict[str, str]:
        month_key = f"{year:04d}-{month:02d}"
        cached = self.cache.get("months", {}).get(month_key)
        if cached and not force_refresh and not self.is_expired(cached.get("fetched_at")):
            return dict(cached.get("holidays") or {})

        if not self.service_key:
            if not self.warned_no_key:
                self.log("holiday api disabled: PUBLIC_DATA_SERVICE_KEY is not set; using Monday-Friday business days")
                self.warned_no_key = True
            return dict((cached or {}).get("holidays") or {})

        try:
            holidays = self.fetch_holidays_for_month(year, month)
        except Exception as exc:
            self.log(f"holiday api warning: failed to fetch {month_key}: {exc}; using cached/fallback weekday rules")
            return dict((cached or {}).get("holidays") or {})

        self.cache.setdefault("months", {})[month_key] = {
            "fetched_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
            "holidays": holidays,
        }
        self.save_cache()
        return holidays

    def ensure_months(self, months: Iterable[tuple[int, int]], force_refresh: bool = False) -> dict[str, dict[str, str]]:
        loaded: dict[str, dict[str, str]] = {}
        for year, month in months:
            month_key = f"{year:04d}-{month:02d}"
            loaded[month_key] = self.holidays_for_month(year, month, force_refresh=force_refresh)
        return loaded

    def cache_month_keys(self) -> list[str]:
        return sorted(self.cache.get("months", {}).keys())

    def is_expired(self, fetched_at: Optional[str]) -> bool:
        if not fetched_at:
            return True
        try:
            fetched = dt.datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        except ValueError:
            return True
        return dt.datetime.now(dt.timezone.utc) - fetched > dt.timedelta(hours=self.cache_ttl_hours)

    def fetch_holidays_for_month(self, year: int, month: int) -> dict[str, str]:
        query = urllib.parse.urlencode(
            {
                "pageNo": 1,
                "numOfRows": 100,
                "solYear": f"{year:04d}",
                "solMonth": f"{month:02d}",
            }
        )
        url = f"{self.api_url}?ServiceKey={self.encoded_service_key()}&{query}"
        req = urllib.request.Request(url, headers={"Accept": "application/xml"})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {body[:300]}") from exc

        root = ET.fromstring(raw)
        result_code = root.findtext(".//resultCode")
        result_message = root.findtext(".//resultMsg")
        if result_code and result_code != "00":
            raise RuntimeError(f"resultCode={result_code} resultMsg={result_message}")

        holidays: dict[str, str] = {}
        for item in root.findall(".//item"):
            if (item.findtext("isHoliday") or "").upper() != "Y":
                continue
            raw_date = item.findtext("locdate") or ""
            if len(raw_date) != 8:
                continue
            date_key = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
            holidays[date_key] = item.findtext("dateName") or "Holiday"

        return holidays

    def encoded_service_key(self) -> str:
        key = self.service_key or ""
        if "%" in key:
            return key
        return urllib.parse.quote(key, safe="")
