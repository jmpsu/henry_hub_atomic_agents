"""European, Canadian and pipeline flow transparency collectors."""

from __future__ import annotations

from typing import Any

from pipeline.base import BaseCollector

ENTSOG_URL = "https://transparency.entsog.eu/api/v1/operationaldata"
AGSI_URL = "https://agsi.gie.eu/api?country=EU&size=5"
ALSI_URL = "https://alsi.gie.eu/api?country=EU&size=5"
CER_URL = "https://www.cer-rec.gc.ca/en/data-analysis/energy-commodities/natural-gas/statistics/"
CENAGAS_URL = "https://www.cenagas.gob.mx/"
ENBRIDGE_URL = "https://infopost.enbridge.com/infopost/"


class EuFlowCollector(BaseCollector):
    INPUT_ID = "INP-11"
    SOURCE_URL = ENTSOG_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(
            ENTSOG_URL,
            params={"limit": 2000, "indicator": "Allocation", "periodType": "day"},
        )
        artifact_id = self.archive(
            conn,
            content=response.content,
            source_url=str(response.url),
            content_type=response.headers.get("content-type"),
            available_at=as_of_utc,
            http_status=response.status_code,
            headers=dict(response.headers),
        )
        if response.status_code != 200:
            self.constrain(
                conn,
                source_url=ENTSOG_URL,
                error_code="ACCESS_CONSTRAINT",
                detail=f"ENTSOG transparency API HTTP {response.status_code}",
            )
        else:
            rows = response.json().get("operationaldata") or []
            numeric = [row for row in rows if str(row.get("value", "")).strip() not in {"", "None"}]
            for row in numeric:
                value = float(row["value"])
                period = str(row.get("periodFrom", ""))[:10]
                self.emit(
                    conn,
                    metric_name="eu_pipeline_flow_mwh_d",
                    value_numeric=value,
                    unit=row.get("unit") or "kWh/d",
                    entity_key=row.get("pointLabel") or row.get("pointKey"),
                    delivery_period=period,
                    available_at=row.get("lastUpdateDateTime") or as_of_utc,
                    artifact_id=artifact_id,
                    quality_flags=("OBSERVED",),
                    lineage={
                        "operator": row.get("operatorLabel"),
                        "point": row.get("pointLabel"),
                        "direction": row.get("directionKey"),
                        "indicator": row.get("indicator"),
                    },
                )
            if not numeric:
                self.constrain(
                    conn,
                    source_url=ENTSOG_URL,
                    error_code="PIT_MISSING",
                    detail="ENTSOG allocation endpoint returned records with empty value fields for the requested day",
                )
        for url in (AGSI_URL, ALSI_URL):
            agsi = self.get(url)
            self.archive(
                conn,
                content=agsi.content,
                source_url=url,
                content_type=agsi.headers.get("content-type"),
                available_at=as_of_utc,
                http_status=agsi.status_code,
                headers=dict(agsi.headers),
            )
            self.constrain(
                conn,
                source_url=url,
                error_code="ACCESS_CONSTRAINT",
                detail="GIE AGSI/ALSI API requires a registered API key; unauthenticated requests return access denied",
            )


class CanadaFlowCollector(BaseCollector):
    INPUT_ID = "INP-11"
    SOURCE_URL = CER_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL)
        self.archive(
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
                detail=f"CER statistics page HTTP {response.status_code}",
            )
            return
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="CER statistics landing page exposes Excel workbooks through JavaScript; no stable machine-readable border-flow CSV is linked",
        )


class MexicoFlowCollector(BaseCollector):
    INPUT_ID = "INP-11"
    SOURCE_URL = CENAGAS_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL)
        self.archive(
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
            detail="CENAGAS publishes pipeline SCADA behind an interactive portal with no documented free JSON endpoint",
        )


class EbbCollector(BaseCollector):
    INPUT_ID = "INP-05"
    SOURCE_URL = ENBRIDGE_URL

    def collect(self, conn: Any, as_of_utc: str) -> None:
        response = self.get(self.SOURCE_URL)
        self.archive(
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
                detail=f"Enbridge LINK informational postings HTTP {response.status_code}",
            )
            return
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="Enbridge LINK renders EBB postings client-side; the HTML contains no scheduled nomination table",
        )
        self.constrain(
            conn,
            source_url="https://ebb.energytransfer.com/",
            error_code="ACCESS_CONSTRAINT",
            detail="Energy Transfer EBB hostname does not resolve from this network",
        )
