"""Collector foundation for the free-source LNG PIT ingestion pipeline.

Every collector archives the exact bytes it parsed, emits point-in-time
observations with publication/availability timestamps, and records an
explicit ACCESS_CONSTRAINT instead of inventing a value when a free source
is unavailable or omits a required field.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import httpx

from db import store
from engine.contracts import SPEC_LOCAL_URL

BASE_DIR = Path(__file__).resolve().parents[1]

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 embiz-lng-dss/1.0"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json,text/html,application/xml,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class CollectorReport:
    input_id: str
    status: str
    observations: int = 0
    artifacts: int = 0
    constraints: list[dict[str, Any]] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "input_id": self.input_id,
            "status": self.status,
            "observations": self.observations,
            "artifacts": self.artifacts,
            "constraints": self.constraints,
            "detail": self.detail,
        }


class BaseCollector:
    """One collector per mandatory input in the ingestion matrix."""

    INPUT_ID = ""
    SOURCE_URL = ""
    SOURCE_NAME = ""
    MAX_ATTEMPTS = 3
    TIMEOUT_SECONDS = 45.0

    def __init__(self) -> None:
        self.report = CollectorReport(self.INPUT_ID, "pending")
        self._spec_artifact_id: str | None = None
        self._client = httpx.Client(
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            timeout=self.TIMEOUT_SECONDS,
        )

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """GET with bounded exponential backoff and no silent fallback."""
        last: Exception | None = None
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            try:
                response = self._client.get(url, **kwargs)
                if response.status_code in {429, 500, 502, 503, 504}:
                    if attempt < self.MAX_ATTEMPTS:
                        time.sleep(1.5 * attempt)
                        continue
                return response
            except httpx.HTTPError as exc:
                last = exc
                if attempt < self.MAX_ATTEMPTS:
                    time.sleep(1.5 * attempt)
        raise RuntimeError(f"GET {url} failed after {self.MAX_ATTEMPTS} attempts: {last}")

    def archive(
        self,
        conn: Any,
        *,
        content: bytes,
        source_url: str,
        content_type: str | None,
        published_at: str | None = None,
        available_at: str | None = None,
        http_status: int | None = 200,
        headers: dict[str, str] | None = None,
    ) -> str:
        artifact = store.archive_bytes(
            conn,
            input_id=self.INPUT_ID,
            source_url=source_url,
            content=content,
            content_type=content_type,
            published_at=published_at,
            available_at=available_at or store.utc_now(),
            http_status=http_status,
            headers=headers,
        )
        self.report.artifacts += 1
        return artifact["artifact_id"]

    def emit(
        self,
        conn: Any,
        *,
        metric_name: str,
        value_numeric: float | None = None,
        value_text: str | None = None,
        unit: str,
        entity_key: str | None = None,
        delivery_period: str | None = None,
        period_start: str | None = None,
        period_end: str | None = None,
        published_at: str | None = None,
        available_at: str | None = None,
        source_url: str | None = None,
        artifact_id: str | None = None,
        quality_flags: Iterable[str] = (),
        lineage: dict[str, Any] | None = None,
    ) -> str:
        flags = tuple(quality_flags)
        if "SPEC_REFERENCE" in flags or "REFERENCE_ANCHOR" in flags:
            source_url = SPEC_LOCAL_URL
            artifact_id = self._spec_artifact(conn)
        obs_id = store.record_observation(
            conn,
            input_id=self.INPUT_ID,
            metric_name=metric_name,
            value_numeric=value_numeric,
            value_text=value_text,
            unit=unit,
            entity_key=entity_key,
            delivery_period=delivery_period,
            period_start=period_start,
            period_end=period_end,
            published_at=published_at,
            available_at=available_at or store.utc_now(),
            source_id=self.SOURCE_NAME or self.INPUT_ID,
            source_url=source_url or self.SOURCE_URL,
            artifact_id=artifact_id,
            quality_flags=flags,
            lineage=lineage,
        )
        self.report.observations += 1
        return obs_id

    def _spec_artifact(self, conn: Any) -> str:
        if self._spec_artifact_id is None:
            self._spec_artifact_id = self.archive(
                conn,
                content=(BASE_DIR / "PROJECT_REQUIREMENTS.md").read_bytes(),
                source_url=SPEC_LOCAL_URL,
                content_type="text/markdown",
                available_at=store.utc_now(),
                http_status=None,
                headers={},
            )
        return self._spec_artifact_id

    def constrain(
        self,
        conn: Any,
        *,
        source_url: str,
        error_code: str,
        detail: str,
        attempted_at: str | None = None,
    ) -> None:
        store.record_constraint(
            conn,
            input_id=self.INPUT_ID,
            source_url=source_url,
            error_code=error_code,
            detail=detail,
            attempted_at=attempted_at,
        )
        self.report.constraints.append(
            {"error_code": error_code, "source_url": source_url, "detail": detail}
        )

    def run(self, conn: Any, as_of_utc: str) -> CollectorReport:
        self.report = CollectorReport(self.INPUT_ID, "pending")
        try:
            self.collect(conn, as_of_utc)
        except Exception as exc:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="COLLECTOR_EXCEPTION",
                detail=f"{type(exc).__name__}: {exc}",
            )
            self.report.status = "constrained"
            self.report.detail["exception"] = f"{type(exc).__name__}: {exc}"
        finally:
            self.close()
        if self.report.status == "pending":
            if self.report.observations and self.report.constraints:
                self.report.status = "partial"
            elif self.report.observations:
                self.report.status = "ok"
            else:
                self.report.status = "constrained"
        return self.report

    def collect(self, conn: Any, as_of_utc: str) -> None:
        raise RuntimeError(f"{type(self).__name__} must implement collect()")

    @staticmethod
    def parse_iso(value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m", "%m/%d/%Y"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def digest(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def host(url: str) -> str:
        return urlparse(url).netloc


def days_in_period(period: str) -> int:
    """Calendar days for an EIA monthly period such as 202609."""
    year = int(period[:4])
    month = int(period[4:6])
    if month == 12:
        nxt = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        nxt = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    cur = datetime(year, month, 1, tzinfo=timezone.utc)
    return (nxt - cur).days


def monthly_bounds(period: str) -> tuple[str, str]:
    year = int(period[:4])
    month = int(period[4:6])
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        nxt = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        nxt = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    end = nxt - timedelta(days=1)
    return start.date().isoformat(), end.date().isoformat()


def weekly_bounds(period: str) -> tuple[str, str]:
    dt = datetime.strptime(period, "%Y%m%d").replace(tzinfo=timezone.utc)
    end = dt + timedelta(days=6)
    return dt.date().isoformat(), end.date().isoformat()


def daily_bounds(period: str) -> tuple[str, str]:
    dt = datetime.strptime(period, "%Y%m%d").date().isoformat()
    return dt, dt
