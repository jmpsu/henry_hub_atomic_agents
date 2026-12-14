"""NOAA CPC population-weighted heating and cooling degree-day collectors."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from pipeline.base import BaseCollector

BASE = "https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data"
OUTLOOK_610 = "https://www.cpc.ncep.noaa.gov/products/predictions/610day/"
OUTLOOK_814 = "https://www.cpc.ncep.noaa.gov/products/predictions/814day/"


def _parse_population(text: str) -> tuple[list[str], list[float]]:
    dates: list[str] = []
    values: list[float] = []
    for line in text.splitlines():
        if line.startswith("Region|"):
            dates = line.strip().split("|")[1:]
            continue
        if line.startswith("CONUS|"):
            cells = line.strip().split("|")[1:]
            values = []
            for cell in cells:
                try:
                    values.append(float(cell))
                except ValueError:
                    values.append(float("nan"))
            break
    return dates, values


class DegreeDayCollector(BaseCollector):
    INPUT_ID = "INP-09"
    SOURCE_URL = f"{BASE}/2026/Population.Heating.txt"

    def _fetch(self, conn: Any, product: str) -> tuple[list[str], list[float], str, str]:
        url = f"{BASE}/2026/Population.{product}.txt"
        response = self.get(url)
        artifact_id = self.archive(
            conn,
            content=response.content,
            source_url=url,
            content_type=response.headers.get("content-type"),
            available_at=None,
            http_status=response.status_code,
            headers=dict(response.headers),
        )
        if response.status_code != 200:
            self.constrain(
                conn,
                source_url=url,
                error_code="ACCESS_CONSTRAINT",
                detail=f"NOAA CPC degree-day file HTTP {response.status_code}",
            )
            return [], [], artifact_id, url
        dates, values = _parse_population(response.text)
        return dates, values, artifact_id, url

    def collect(self, conn: Any, as_of_utc: str) -> None:
        for product, metric in (("Heating", "hdd_population_weighted"), ("Cooling", "cdd_population_weighted")):
            dates, values, artifact_id, url = self._fetch(conn, product)
            if not dates or not values:
                self.constrain(
                    conn,
                    source_url=url,
                    error_code="PIT_MISSING",
                    detail=f"NOAA CPC {product} file has no CONUS row",
                )
                continue
            paired = [(d, v) for d, v in zip(dates, values) if v == v]
            for day, value in paired[-21:]:
                available = (datetime.strptime(day, "%Y%m%d") + timedelta(days=1)).replace(tzinfo=timezone.utc).isoformat()
                self.emit(
                    conn,
                    metric_name=metric,
                    value_numeric=value,
                    unit="degree-days",
                    entity_key="CONUS",
                    delivery_period=day,
                    period_start=date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}").isoformat(),
                    period_end=date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}").isoformat(),
                    published_at=available,
                    available_at=available,
                    source_url=url,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED", "REVISABLE"),
                    lineage={"product": product, "region": "CONUS", "weighting": "population"},
                )
            window = paired[-7:]
            if len(window) == 7:
                average = sum(v for _, v in window) / 7.0
                first = window[0][0]
                last = window[-1][0]
                available = (datetime.strptime(last, "%Y%m%d") + timedelta(days=1)).replace(tzinfo=timezone.utc).isoformat()
                self.emit(
                    conn,
                    metric_name=f"{metric}_7d_avg",
                    value_numeric=average,
                    unit="degree-days",
                    entity_key="CONUS",
                    delivery_period=f"{first}-{last}",
                    period_start=date.fromisoformat(f"{first[:4]}-{first[4:6]}-{first[6:]}").isoformat(),
                    period_end=date.fromisoformat(f"{last[:4]}-{last[4:6]}-{last[6:]}").isoformat(),
                    available_at=available,
                    source_url=url,
                    artifact_id=artifact_id,
                    quality_flags=("DERIVED", "REVISABLE"),
                    lineage={"formula": "mean of latest seven daily CONUS observations", "window": [d for d, _ in window]},
                )
        for url in (OUTLOOK_610, OUTLOOK_814):
            response = self.get(url)
            self.archive(
                conn,
                content=response.content,
                source_url=url,
                content_type=response.headers.get("content-type"),
                available_at=as_of_utc,
                http_status=response.status_code,
                headers=dict(response.headers),
            )
            if response.status_code != 200:
                self.constrain(
                    conn,
                    source_url=url,
                    error_code="ACCESS_CONSTRAINT",
                    detail=f"NOAA CPC outlook page HTTP {response.status_code}",
                )
        self.constrain(
            conn,
            source_url=OUTLOOK_610,
            error_code="PIT_MISSING",
            detail="NOAA CPC 6-10 and 8-14 day outlooks are probability maps, not numeric HDD/CDD forecasts; no free numeric CPC degree-day forecast product is published",
        )
