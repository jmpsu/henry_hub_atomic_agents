"""Baker Hughes rotary rig counts by state and basin proxy."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Any

from pipeline.base import BaseCollector

RIG_PAGE = "https://rigcount.bakerhughes.com/na-rig-count"
DPR_URL = "https://www.eia.gov/petroleum/drilling/xls/dpr-data.xlsx"
DPR_SHEETS = (
    (1, "Anadarko"),
    (2, "Appalachia"),
    (3, "Bakken"),
    (4, "Eagle Ford"),
    (5, "Haynesville"),
    (6, "Niobrara"),
    (7, "Permian"),
)
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    values = []
    for item in root.findall("m:si", NS):
        values.append("".join(node.text or "" for node in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
    return values


def _rows(archive: zipfile.ZipFile, sheet: str, strings: list[str]) -> list[list[str]]:
    root = ET.fromstring(archive.read(sheet))
    rows = []
    for row in root.findall(".//m:row", NS):
        cells = []
        for cell in row.findall("m:c", NS):
            value = cell.find("m:v", NS)
            text = ""
            if value is not None:
                text = value.text or ""
                if cell.get("t") == "s":
                    text = strings[int(text)]
            cells.append(text)
        rows.append(cells)
    return rows


def _serial_month(value: str) -> str | None:
    try:
        serial = int(float(value))
    except (TypeError, ValueError):
        return None
    if serial < 20000 or serial > 80000:
        return None
    return (datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=serial)).strftime("%Y-%m")


def _workbook_modified(archive: zipfile.ZipFile) -> str | None:
    if "docProps/core.xml" not in archive.namelist():
        return None
    root = ET.fromstring(archive.read("docProps/core.xml"))
    for node in root.iter():
        if node.tag.endswith("modified") and node.text:
            return node.text.replace("+00:00", "Z")
    return None


class DprBasinCollector(BaseCollector):
    """EIA Drilling Productivity Report basin rigs, output and productivity."""

    INPUT_ID = "INP-05"
    SOURCE_URL = DPR_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL)
        artifact_id = self.archive(
            conn,
            content=response.content,
            source_url=self.SOURCE_URL,
            content_type=response.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=response.status_code,
            headers=dict(response.headers),
        )
        if response.status_code != 200:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"EIA Drilling Productivity Report HTTP {response.status_code}",
            )
            return
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            strings = _shared_strings(archive)
            modified = _workbook_modified(archive)
            for sheet, basin in DPR_SHEETS:
                rows = _rows(archive, f"xl/worksheets/sheet{sheet}.xml", strings)
                numeric_rows = [row for row in rows[2:] if row and _serial_month(row[0])]
                if not numeric_rows:
                    continue
                latest = numeric_rows[-1]
                month = _serial_month(latest[0])
                if not month:
                    continue
                if len(latest) >= 8 and latest[4] and latest[7]:
                    self.emit(
                        conn,
                        metric_name="basin_gas_production_mmcfd",
                        value_numeric=float(latest[7]) / 1000.0,
                        unit="MMcf/d",
                        entity_key=f"US:{basin}",
                        delivery_period=month,
                        published_at=modified,
                        available_at=modified or as_of_utc,
                        artifact_id=artifact_id,
                        quality_flags=("FORECAST", "REVISABLE", "DERIVED"),
                        lineage={
                            "source": "EIA Drilling Productivity Report",
                            "sheet": basin,
                            "column": "Natural gas total production (Mcf/d)",
                            "raw_mcfd": latest[7],
                            "workbook_modified": modified,
                        },
                    )
                    self.emit(
                        conn,
                        metric_name="basin_gas_production_per_rig_mcfd",
                        value_numeric=float(latest[5]),
                        unit="Mcf/d/rig",
                        entity_key=f"US:{basin}",
                        delivery_period=month,
                        published_at=modified,
                        available_at=modified or as_of_utc,
                        artifact_id=artifact_id,
                        quality_flags=("FORECAST", "REVISABLE"),
                        lineage={"source": "EIA Drilling Productivity Report", "sheet": basin, "column": "Natural gas production per rig"},
                    )
                rig_row = next(
                    (row for row in reversed(numeric_rows) if len(row) > 1 and row[1] not in {"", "None"}),
                    None,
                )
                if rig_row:
                    rig_month = _serial_month(rig_row[0])
                    self.emit(
                        conn,
                        metric_name="rig_count",
                        value_numeric=float(rig_row[1]),
                        unit="count",
                        entity_key=f"US:{basin}",
                        delivery_period=rig_month,
                        published_at=modified,
                        available_at=modified or as_of_utc,
                        artifact_id=artifact_id,
                        quality_flags=("OBSERVED", "REVISABLE"),
                        lineage={"source": "EIA Drilling Productivity Report", "sheet": basin, "column": "Rig count"},
                    )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="EIA DPR publishes basin rigs and output but no completion count or breakeven-cost series",
        )


class RigCountCollector(BaseCollector):
    INPUT_ID = "INP-05"
    SOURCE_URL = RIG_PAGE
    STATES = ("Texas", "Louisiana", "Oklahoma", "New Mexico", "North Dakota", "Pennsylvania", "West Virginia", "Colorado", "Utah", "Wyoming", "Arkansas", "California", "Alaska")

    def collect(self, conn: Any, as_of_utc: str) -> None:
        page = self.get(self.SOURCE_URL)
        page_artifact = self.archive(
            conn,
            content=page.content,
            source_url=self.SOURCE_URL,
            content_type=page.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=page.status_code,
            headers=dict(page.headers),
        )
        if page.status_code != 200:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"Baker Hughes rig-count page HTTP {page.status_code}",
            )
            return
        links = re.findall(r'href="(/static-files/[^"]+)"[^>]+type="application/vnd\.openxmlformats-officedocument\.spreadsheetml\.sheet"', page.text)
        if not links:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="Baker Hughes page contains no current XLSX report link",
            )
            return
        url = "https://rigcount.bakerhughes.com" + links[0]
        report = self.get(url)
        artifact = self.archive(
            conn,
            content=report.content,
            source_url=url,
            content_type=report.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=report.status_code,
            headers=dict(report.headers),
        )
        if report.status_code != 200:
            self.constrain(
                conn,
                source_url=url,
                error_code="ACCESS_CONSTRAINT",
                detail=f"Baker Hughes XLSX HTTP {report.status_code}",
            )
            return
        with zipfile.ZipFile(io.BytesIO(report.content)) as archive:
            strings = _shared_strings(archive)
            rows = _rows(archive, "xl/worksheets/sheet1.xml", strings)
        week = ""
        for row in rows[:6]:
            for cell in row:
                if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", cell.strip()):
                    week = cell.strip()
        block = None
        us_gas = None
        state_counts: dict[str, tuple[str, str, str]] = {}
        for row in rows:
            if row and row[0].strip() == "U.S. Breakout Information":
                block = "us"
                continue
            if row and row[0].strip() == "Canada Breakout Information":
                block = "canada"
                continue
            if row and row[0].strip() == "Major State Variances":
                block = "states"
                continue
            if block == "us" and row and row[0].strip() == "Gas":
                us_gas = (row[1], row[2], row[5])
            if block == "states" and row and row[0].strip() in self.STATES:
                state_counts[row[0].strip()] = (row[1], row[2], row[5])
        if us_gas:
            self.emit(
                conn,
                metric_name="rig_count",
                value_numeric=float(us_gas[0]),
                unit="count",
                entity_key="US:gas",
                delivery_period=week,
                available_at=as_of_utc,
                artifact_id=artifact,
                quality_flags=("OBSERVED",),
                lineage={"source": "Baker Hughes NAM Summary", "week": week, "change": us_gas[1], "year_ago": us_gas[2], "page_artifact": page_artifact},
            )
        else:
            self.constrain(
                conn,
                source_url=url,
                error_code="PIT_MISSING",
                detail="NAM Summary sheet did not expose a U.S. Gas breakout row",
            )
        for state, values in state_counts.items():
            self.emit(
                conn,
                metric_name="rig_count",
                value_numeric=float(values[0]),
                unit="count",
                entity_key=f"US:{state}",
                delivery_period=week,
                available_at=as_of_utc,
                artifact_id=artifact,
                quality_flags=("OBSERVED",),
                lineage={"source": "Baker Hughes NAM Summary", "week": week, "change": values[1], "year_ago": values[2]},
            )
        self.constrain(
            conn,
            source_url="https://www.rrc.texas.gov/",
            error_code="PIT_MISSING",
            detail="Texas RRC production queries are HTML form endpoints with no free stable JSON API; state production comes from EIA NG bulk instead",
        )
