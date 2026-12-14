"""Physical LNG fleet, port, canal, bunker and terminal collectors."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from engine.contracts import REFERENCE_ANCHORS
from pipeline.base import BaseCollector

PANAMA_TARIFF = "https://pancanal.com/wp-content/uploads/2024/01/Nuevas-tarifas-serie-1010-INGLES_efectivas-1Ene2025-V2.pdf"
PANAMA_STATS = "https://www.pancanal.com/en/maritime-services/transit-statistics/"
SABINE_PILOTS = "https://www.sabinepilots.com/"
SHIP_AND_BUNKER = "https://shipandbunker.com/prices"
HELLENIC_LNG = "https://www.hellenicshippingnews.com/category/lng-shipping/"
GTT = "https://www.gtt.fr/"
GIIGNL = "https://www.giignl.org/"
IGU = "https://www.igu.org/"
PHYSICAL_METRICS = {
    "cargo_nominal_m3",
    "cargo_max_loading_pct",
    "lng_mmbtu_per_m3",
    "lng_density_kg_m3",
    "lng_gcv_mj_kg",
    "voyage_days_laden",
    "voyage_days_ballast",
    "voyage_distance_nm",
    "charter_rate_usd_day",
    "bunker_burn_mt_day",
    "canal_fee_roundtrip_usd",
    "port_charges_roundtrip_usd",
    "bog_rate_per_day",
    "regas_usd_mmbtu",
}


def _pdf_text(content: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(content)
        path = handle.name
    try:
        result = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=60)
        return result.stdout if result.returncode == 0 else ""
    finally:
        Path(path).unlink(missing_ok=True)


class FleetSpecCollector(BaseCollector):
    INPUT_ID = "INP-02"
    SOURCE_URL = GIIGNL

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
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="ACCESS_CONSTRAINT",
            detail=f"GIIGNL publication index HTTP {response.status_code}; direct annual-report PDF path is not published",
        )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name in {"cargo_nominal_m3", "cargo_max_loading_pct"}:
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="MEGI-XDF",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )
        for metric in ("vessel_count", "orderbook_count"):
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail=f"GIIGNL/IGU do not publish a free machine-readable {metric}; no number is synthesized",
            )


class LngPropertyCollector(BaseCollector):
    INPUT_ID = "INP-03"
    SOURCE_URL = "https://www.giignl.org/sites/default/files/PUBLIC_AREA/Publications/giignl_annual_report_2024.pdf"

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
                detail=f"GIIGNL LNG properties PDF HTTP {response.status_code}; custody-transfer constants use the dated project-spec anchor",
            )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name in {"lng_mmbtu_per_m3", "lng_density_kg_m3", "lng_gcv_mj_kg"}:
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="custody-transfer",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="ACCESS_CONSTRAINT",
            detail="GIIGNL annual report PDF path returns HTTP 404 from this network; custody-transfer properties remain dated reference anchors",
        )


class CanalCollector(BaseCollector):
    INPUT_ID = "INP-21"
    SOURCE_URL = PANAMA_TARIFF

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
        if response.status_code == 200:
            text = _pdf_text(response.content)
            rate = None
            match = re.search(r"1010\.LN01.{0,160}?\$(\d+\.\d+)", text, re.S)
            if match:
                rate = float(match.group(1))
            if rate is not None:
                self.emit(
                    conn,
                    metric_name="canal_toll_rate_usd_m3",
                    value_numeric=rate,
                    unit="USD/m3",
                    entity_key="Neopanamax-LNG",
                    delivery_period="2025-01-01",
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={"tariff_item": "1010.LN01", "source": "Panama Canal Maritime Tariffs Item 1010"},
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail="Panama tariff PDF did not expose item 1010.LN01 in extracted text",
                )
        else:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"Panama tariff PDF HTTP {response.status_code}",
            )
        stats = self.get(PANAMA_STATS)
        self.archive(
            conn,
            content=stats.content,
            source_url=PANAMA_STATS,
            content_type=stats.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=stats.status_code,
            headers=dict(stats.headers),
        )
        self.constrain(
            conn,
            source_url=PANAMA_STATS,
            error_code="PIT_MISSING",
            detail="Panama transit statistics are rendered by client-side scripts; no daily Neopanamax LNG transit count is present in the HTML",
        )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "canal_fee_roundtrip_usd":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="Neopanamax-LNG",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )


class PortCollector(BaseCollector):
    INPUT_ID = "INP-22"
    SOURCE_URL = SABINE_PILOTS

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
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="Sabine Pilots publishes procedures and a pilotage tariff schedule but no dollar-denominated port charge table in HTML",
        )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "port_charges_roundtrip_usd":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="Sabine-Nederland",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )


class BunkerCollector(BaseCollector):
    INPUT_ID = "INP-20"
    SOURCE_URL = SHIP_AND_BUNKER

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
        if response.status_code == 200:
            match = re.search(
                r'hl-name">Houston</span>.*?hl-date">([^<]+)</span>.*?hl-price">\$([\d,.]+)',
                response.text,
                re.S,
            )
            if match:
                self.emit(
                    conn,
                    metric_name="bunker_vlsfo_usd_mt",
                    value_numeric=float(match.group(2).replace(",", "")),
                    unit="USD/MT",
                    entity_key="Houston",
                    delivery_period=match.group(1).strip(),
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={"quote": match.group(0)[:400], "port": "Houston", "grade": "VLSFO"},
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail="Ship & Bunker prices page did not expose the Houston VLSFO tile",
                )
        else:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"Ship & Bunker prices HTTP {response.status_code}",
            )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "bunker_burn_mt_day":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="X-DF",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )


class CharterCollector(BaseCollector):
    INPUT_ID = "INP-18"
    SOURCE_URL = HELLENIC_LNG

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
                detail=f"Hellenic Shipping News LNG category HTTP {response.status_code}",
            )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "charter_rate_usd_day":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="174k-2-stroke",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="Hellenic Shipping News does not publish a structured weekly charter assessment feed; Fearnleys/Baltic BLNG assessments are subscription-only",
        )


class VoyageCollector(BaseCollector):
    INPUT_ID = "INP-17"
    SOURCE_URL = "https://msi.nga.mil/Publications/NGAPublications"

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
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name in {"voyage_days_laden", "voyage_days_ballast", "voyage_distance_nm"}:
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="Sabine-Futtsu",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="NGA Pub 151 is distributed as a navigable publication; no free route-distance API returns Sabine Pass to Futtsu sea-lane miles",
        )


class BogCollector(BaseCollector):
    INPUT_ID = "INP-19"
    SOURCE_URL = GTT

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
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="ACCESS_CONSTRAINT",
            detail=f"GTT public site HTTP {response.status_code}; Mark III Flex boil-off guarantee is not published as machine-readable data",
        )
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "bog_rate_per_day":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="MarkIII-Flex",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )


class RegasCollector(BaseCollector):
    INPUT_ID = "INP-13"
    SOURCE_URL = "https://www.gie.eu/publications/"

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
        for anchor in REFERENCE_ANCHORS:
            if anchor.metric_name == "regas_usd_mmbtu":
                self.emit(
                    conn,
                    metric_name=anchor.metric_name,
                    value_numeric=anchor.value_numeric,
                    unit=anchor.unit,
                    entity_key="NW-Europe",
                    delivery_period="2027",
                    available_at=anchor.available_at,
                    source_url=anchor.source_url,
                    artifact_id=artifact_id,
                    quality_flags=("REFERENCE_ANCHOR",),
                    lineage={"anchor_id": anchor.anchor_id, "source_doc": anchor.source_doc},
                )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="GIE does not publish a free terminal-level regasification tariff dataset",
        )
