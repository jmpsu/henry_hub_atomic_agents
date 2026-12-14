"""Exchange, forward-curve, SEC contract and FX collectors."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine.contracts import CONTRACTS, REFERENCE_ANCHORS, REFERENCE_AS_OF, SPEC_LOCAL_URL, SPEC_URL
from pipeline.base import BaseCollector

FRED_SERIES = {
    "DEXUSEU": ("fx_eur_usd", "USD/EUR", "ECB"),
    "DEXUSUK": ("fx_gbp_usd", "USD/GBP", "BoE"),
    "DCOILWTICO": ("wti_spot_usd_bbl", "USD/bbl", "WTI"),
    "DCOILBRENTEU": ("brent_spot_usd_bbl", "USD/bbl", "Brent"),
    "DHHNGSP": ("henry_hub_spot_usd_mmbtu", "USD/MMBtu", "HenryHub"),
}


def _anchor_metric(root: str, month: str) -> str:
    spec = CONTRACTS[root]
    return spec.market_metric


class ContractSpecCollector(BaseCollector):
    INPUT_ID = "INP-01"
    SOURCE_URL = "https://www.cmegroup.com/markets/energy/natural-gas.html"

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL)
        artifact_id = self.archive(
            conn,
            content=response.content,
            source_url=self.SOURCE_URL,
            content_type=response.headers.get("content-type"),
            published_at=None,
            available_at=as_of_utc,
            http_status=response.status_code,
            headers=dict(response.headers),
        )
        if response.status_code != 200:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"CME product page returned HTTP {response.status_code}",
            )
        for root, spec in CONTRACTS.items():
            for month in (spec.contract_month, spec.winter_month):
                self.emit(
                    conn,
                    metric_name="contract_size",
                    value_numeric=spec.contract_size,
                    unit=spec.contract_size_unit,
                    entity_key=f"{root}:{month}",
                    delivery_period=month,
                    published_at=None,
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("SPEC_REFERENCE",),
                    lineage={
                        "root": root,
                        "symbol": spec.symbol,
                        "source_doc": spec.source_doc,
                        "exchange_page_status": response.status_code,
                    },
                )
                self.emit(
                    conn,
                    metric_name="tick_size",
                    value_numeric=spec.tick_size,
                    unit=spec.quote_unit,
                    entity_key=f"{root}:{month}",
                    delivery_period=month,
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("SPEC_REFERENCE",),
                    lineage={"root": root, "source_doc": spec.source_doc},
                )
                self.emit(
                    conn,
                    metric_name="last_trade_date",
                    value_text=spec.last_trade,
                    unit="date",
                    entity_key=f"{root}:{month}",
                    delivery_period=month,
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("SPEC_REFERENCE",),
                    lineage={"root": root, "source_doc": spec.source_doc},
                )
                self.emit(
                    conn,
                    metric_name="delivery_point",
                    value_text=spec.delivery_point,
                    unit="text",
                    entity_key=f"{root}:{month}",
                    delivery_period=month,
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("SPEC_REFERENCE",),
                    lineage={"root": root, "source_doc": spec.source_doc},
                )


class ForwardCurveCollector(BaseCollector):
    INPUT_ID = "INP-14"
    SOURCE_URL = "https://www.cmegroup.com/markets/energy/natural-gas/natural-gas.settlements.html"

    def _fred(self, conn: Any, series: str) -> tuple[str, float, str] | None:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
        response = self.get(url, timeout=15.0)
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
                detail=f"FRED CSV HTTP {response.status_code} for {series}",
            )
            return None
        rows = [line.split(",") for line in response.text.strip().splitlines()[1:] if "," in line]
        for row in reversed(rows):
            if len(row) >= 2 and row[1] not in {"", "."}:
                try:
                    return row[0], float(row[1]), artifact_id
                except ValueError:
                    continue
        return None

    def collect(self, conn: Any, as_of_utc: str) -> None:
        spec_path = Path(__file__).resolve().parents[1] / "PROJECT_REQUIREMENTS.md"
        try:
            spec_response = self.get(SPEC_URL)
        except RuntimeError as exc:
            self.constrain(
                conn,
                source_url=SPEC_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"SPEC_REFERENCE fetch failed; local PROJECT_REQUIREMENTS.md is archived as local provenance: {exc}",
            )
        else:
            if spec_response.status_code != 200:
                self.constrain(
                    conn,
                    source_url=SPEC_URL,
                    error_code="ACCESS_CONSTRAINT",
                    detail=(
                        f"SPEC_REFERENCE HTTP {spec_response.status_code}; local PROJECT_REQUIREMENTS.md "
                        "is archived as local provenance"
                    ),
                )
        spec_artifact_id = self.archive(
            conn,
            content=spec_path.read_bytes(),
            source_url=SPEC_LOCAL_URL,
            content_type="text/markdown",
            available_at=as_of_utc,
            http_status=None,
            headers={},
        )
        for series, (metric, unit, entity) in FRED_SERIES.items():
            try:
                point = self._fred(conn, series)
            except RuntimeError as exc:
                self.constrain(
                    conn,
                    source_url=f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}",
                    error_code="ACCESS_CONSTRAINT",
                    detail=str(exc),
                )
                continue
            if point:
                period, value, artifact_id = point
                self.emit(
                    conn,
                    metric_name=metric,
                    value_numeric=value,
                    unit=unit,
                    entity_key=entity,
                    delivery_period=period,
                    period_start=period,
                    period_end=period,
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={"series": series, "source": "FRED CSV"},
                )
        for anchor in REFERENCE_ANCHORS:
            if anchor.contract_root == "ALL":
                continue
            self.emit(
                conn,
                metric_name=anchor.metric_name,
                value_numeric=anchor.value_numeric,
                unit=anchor.unit,
                entity_key=anchor.contract_root,
                delivery_period=anchor.contract_month,
                period_end=anchor.period_end,
                published_at=anchor.available_at,
                available_at=anchor.available_at,
                source_url=SPEC_LOCAL_URL,
                artifact_id=spec_artifact_id,
                quality_flags=("REFERENCE_ANCHOR",),
                lineage={
                    "anchor_id": anchor.anchor_id,
                    "source_doc": anchor.source_doc,
                    "detail": anchor.detail,
                },
            )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="ACCESS_CONSTRAINT",
            detail="No free unauthenticated CME/ICE settlement endpoint is reachable; Section 2 requirement benchmarks are ingested as labelled REFERENCE_ANCHOR observations",
        )


class SpaCollector(BaseCollector):
    INPUT_ID = "INP-15"
    SOURCE_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000003570.json"
    TEN_K_URL = "https://www.sec.gov/Archives/edgar/data/3570/000000357026000005/lng-20251231.htm"

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL, headers={"User-Agent": "embiz-lng-dss research contact@embiz.local"})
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
                detail=f"SEC companyfacts HTTP {response.status_code}",
            )
        else:
            payload = response.json()
            hits = []
            for taxonomy, concepts in payload.get("facts", {}).items():
                for concept, body in concepts.items():
                    label = f"{concept} {body.get('label', '')}".lower()
                    if "fuel" in label and "gas" in label:
                        units = body.get("units", {})
                        for unit, points in units.items():
                            if points:
                                hits.append((taxonomy, concept, unit, points[-1]))
            if hits:
                taxonomy, concept, unit, point = hits[-1]
                self.emit(
                    conn,
                    metric_name="fuel_gas_pct",
                    value_numeric=float(point.get("val", 0.0)),
                    unit=unit,
                    entity_key="Cheniere",
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={"taxonomy": taxonomy, "concept": concept, "filed": point.get("filed")},
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail="SEC companyfacts has no XBRL concept whose label combines fuel and gas",
                )
        tenk = self.get(self.TEN_K_URL, headers={"User-Agent": "embiz-lng-dss research contact@embiz.local"})
        tenk_id = self.archive(
            conn,
            content=tenk.content,
            source_url=self.TEN_K_URL,
            content_type=tenk.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=tenk.status_code,
            headers=dict(tenk.headers),
        )
        text = re.sub(r"<[^>]+>", " ", tenk.text)
        text = re.sub(r"\s+", " ", text)
        match = re.search(r"115(?:\.0+)?\s*%\s*(?:of\s*)?(?:the\s*)?(?:Henry Hub|HH)", text, re.I)
        if match:
            self.emit(
                conn,
                metric_name="feedgas_multiplier",
                value_numeric=1.15,
                unit="ratio",
                entity_key="Cheniere",
                available_at=as_of_utc,
                artifact_id=tenk_id,
                quality_flags=("OBSERVED",),
                lineage={"quote": text[max(0, match.start() - 160) : match.end() + 160], "url": self.TEN_K_URL},
            )
        else:
            self.constrain(
                conn,
                source_url=self.TEN_K_URL,
                error_code="PIT_MISSING",
                detail="10-K text did not contain an explicit 115% Henry Hub formula sentence",
            )


class TollingCollector(BaseCollector):
    INPUT_ID = "INP-16"
    SOURCE_URL = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000003570"
    TEN_K_URL = SpaCollector.TEN_K_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.TEN_K_URL, headers={"User-Agent": "embiz-lng-dss research contact@embiz.local"})
        artifact_id = self.archive(
            conn,
            content=response.content,
            source_url=self.TEN_K_URL,
            content_type=response.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=response.status_code,
            headers=dict(response.headers),
        )
        text = re.sub(r"<[^>]+>", " ", response.text)
        text = re.sub(r"\s+", " ", text)
        patterns = [
            r"\$\s*2\.50\s*(?:per|/)\s*(?:MMBtu|million British thermal units)",
            r"2\.50\s*(?:per|/)\s*(?:MMBtu|million British thermal units)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                self.emit(
                    conn,
                    metric_name="tolling_usd_mmbtu",
                    value_numeric=2.50,
                    unit="USD/MMBtu",
                    entity_key="Cheniere",
                    available_at=as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={"quote": text[max(0, match.start() - 180) : match.end() + 180]},
                )
                return
        self.constrain(
            conn,
            source_url=self.TEN_K_URL,
            error_code="PIT_MISSING",
            detail="10-K text did not expose a $2.50/MMBtu liquefaction fee sentence; dated reference anchor remains the source of record",
        )
