"""EIA bulk collectors: production, demand, LNG exports, storage and prices."""

from __future__ import annotations

import json
import threading
import zipfile
from pathlib import Path
from typing import Any

from db import store
from pipeline.base import (
    BaseCollector,
    daily_bounds,
    days_in_period,
    monthly_bounds,
    weekly_bounds,
)

CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "cache"
BULK_URLS = {
    "NG": "https://www.eia.gov/opendata/bulk/NG.zip",
    "PET": "https://www.eia.gov/opendata/bulk/PET.zip",
}
_BULK_CACHE: dict[str, dict[str, dict[str, Any]]] = {}
_BULK_LOCK = threading.Lock()


def _series_index(collector: BaseCollector, conn: Any, dataset: str, wanted: set[str]) -> dict[str, dict[str, Any]]:
    key = f"{dataset}:{','.join(sorted(wanted))}"
    with _BULK_LOCK:
        return _series_index_locked(collector, conn, dataset, wanted, key)


def _series_index_locked(
    collector: BaseCollector, conn: Any, dataset: str, wanted: set[str], key: str
) -> dict[str, dict[str, Any]]:
    if key in _BULK_CACHE:
        return _BULK_CACHE[key]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{dataset}.zip"
    if path.exists():
        content = path.read_bytes()
        status = 200
    else:
        response = collector.get(BULK_URLS[dataset])
        if response.status_code != 200:
            collector.constrain(
                conn,
                source_url=BULK_URLS[dataset],
                error_code="ACCESS_CONSTRAINT",
                detail=f"HTTP {response.status_code} for EIA bulk {dataset}",
            )
            return {}
        content = response.content
        path.write_bytes(content)
        status = response.status_code
    artifact_id = collector.archive(
        conn,
        content=content,
        source_url=BULK_URLS[dataset],
        content_type="application/zip",
        published_at=None,
        available_at=None,
        http_status=status,
        headers={},
    )
    index: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(path) as archive:
        member = archive.namelist()[0]
        with archive.open(member) as handle:
            for raw in handle:
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if record.get("series_id") in wanted:
                    record["_artifact_id"] = artifact_id
                    index[record["series_id"]] = record
    _BULK_CACHE[key] = index
    return index


def _latest(record: dict[str, Any] | None) -> tuple[str, float] | None:
    if not record:
        return None
    for period, value in record.get("data", []):
        if value is not None:
            try:
                return str(period), float(value)
            except (TypeError, ValueError):
                continue
    return None


def _stamp(record: dict[str, Any] | None) -> str | None:
    if not record:
        return None
    return BaseCollector.parse_iso(record.get("last_updated"))


class _EiaCollector(BaseCollector):
    SOURCE_NAME = "U.S. Energy Information Administration"

    def _emit_series(
        self,
        conn: Any,
        record: dict[str, Any],
        *,
        metric_name: str,
        unit: str,
        entity_key: str | None,
        cadence: str,
        transform: float = 1.0,
        quality_flags: tuple[str, ...] = ("REVISABLE",),
        lineage_extra: dict[str, Any] | None = None,
    ) -> None:
        latest = _latest(record)
        if latest is None:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail=f"{record.get('series_id')} has no non-null observation",
            )
            return
        period, raw = latest
        if cadence == "M":
            start, end = monthly_bounds(period)
            delivery = f"{period[:4]}-{period[4:6]}"
            divisor = days_in_period(period) if unit.endswith("/d") else 1.0
        elif cadence == "W":
            start, end = weekly_bounds(period)
            delivery = period
            divisor = 7.0 if unit.endswith("/d") else 1.0
        else:
            start, end = daily_bounds(period)
            delivery = period
            divisor = 1.0
        value = raw / divisor * transform
        lineage = {
            "series_id": record.get("series_id"),
            "series_name": record.get("name"),
            "source_units": record.get("units"),
            "frequency": record.get("f"),
            "last_updated": record.get("last_updated"),
            "artifact_id": record.get("_artifact_id"),
        }
        if lineage_extra:
            lineage.update(lineage_extra)
        self.emit(
            conn,
            metric_name=metric_name,
            value_numeric=value,
            unit=unit,
            entity_key=entity_key,
            delivery_period=delivery,
            period_start=start,
            period_end=end,
            published_at=_stamp(record),
            available_at=_stamp(record),
            artifact_id=record.get("_artifact_id"),
            quality_flags=quality_flags,
            lineage=lineage,
        )


class ProductionCollector(_EiaCollector):
    INPUT_ID = "INP-04"
    SOURCE_URL = BULK_URLS["NG"]
    STATES = ("TX", "LA", "PA", "WV", "OK", "ND", "NM", "CO", "UT", "WY", "AR", "CA", "AK")

    def collect(self, conn: Any, as_of_utc: str) -> None:
        wanted = {
            "NG.N9050US1.M",
            "NG.N9060US1.M",
            "NG.N9160US2.M",
            *{f"NG.NGM_EPG0_FGW_S{state}_MMCFD.M" for state in self.STATES},
        }
        index = _series_index(self, conn, "NG", wanted)
        marketed = index.get("NG.N9050US1.M")
        liquids = index.get("NG.N9060US1.M")
        fuel = index.get("NG.N9160US2.M")
        m = _latest(marketed)
        liq = _latest(liquids)
        fl = _latest(fuel)
        if m and liq and fl:
            period = m[0]
            days = days_in_period(period)
            dry_bcfd = ((m[1] - liq[1]) - fl[1] / 1000.0) / days
            start, end = monthly_bounds(period)
            prior = store.pit_latest(
                conn, "dry_gas_production_bcfd", store.utc_now(), entity_key="US"
            )
            corrected = prior is not None and abs(float(prior["value_numeric"]) - dry_bcfd) > 1e-9
            self.emit(
                conn,
                metric_name="dry_gas_production_bcfd",
                value_numeric=dry_bcfd,
                unit="Bcf/d",
                entity_key="US",
                delivery_period=f"{period[:4]}-{period[4:6]}",
                period_start=start,
                period_end=end,
                published_at=_stamp(marketed),
                available_at=store.utc_now() if corrected else _stamp(marketed),
                artifact_id=marketed.get("_artifact_id"),
                quality_flags=("DERIVED", "REVISABLE", "CORRECTION") if corrected else ("DERIVED", "REVISABLE"),
                lineage={
                    "prior_obs_id": prior["obs_id"] if corrected else None,
                    "prior_value": prior["value_numeric"] if corrected else None,
                    "formula": "((marketed_bcf - plant_liquids_bcf) - lease_plant_fuel_mmcf / 1000) / days",
                    "marketed": m[1],
                    "plant_liquids": liq[1],
                    "lease_plant_fuel_mmcf": fl[1],
                    "days": days,
                    "series_ids": ["NG.N9050US1.M", "NG.N9060US1.M", "NG.N9160US2.M"],
                },
            )
        else:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA marketed production, plant liquids or lease/plant fuel series missing",
            )
        for state in self.STATES:
            record = index.get(f"NG.NGM_EPG0_FGW_S{state}_MMCFD.M")
            if record:
                self._emit_series(
                    conn,
                    record,
                    metric_name="state_gas_production_mmcfd",
                    unit="MMcf/d",
                    entity_key=state,
                    cadence="M",
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail=f"EIA state production series absent for {state}",
                )


class DemandCollector(_EiaCollector):
    INPUT_ID = "INP-10"
    SOURCE_URL = BULK_URLS["NG"]
    SERIES = {
        "NG.N3010US2.M": ("residential_demand_bcfd", "residential"),
        "NG.N3020US2.M": ("commercial_demand_bcfd", "commercial"),
        "NG.N3035US2.M": ("industrial_demand_bcfd", "industrial"),
        "NG.N9140US2.M": ("total_consumption_bcfd", "US"),
    }

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "NG", set(self.SERIES))
        for series_id, (metric, entity) in self.SERIES.items():
            record = index.get(series_id)
            if record:
                self._emit_series(
                    conn,
                    record,
                    metric_name=metric,
                    unit="Bcf/d",
                    entity_key=entity,
                    cadence="M",
                    transform=1.0 / 1000.0,
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail=f"EIA demand series absent: {series_id}",
                )
        res = _latest(index.get("NG.N3010US2.M"))
        com = _latest(index.get("NG.N3020US2.M"))
        if res and com:
            period = res[0]
            days = days_in_period(period)
            start, end = monthly_bounds(period)
            self.emit(
                conn,
                metric_name="residential_commercial_bcfd",
                value_numeric=(res[1] + com[1]) / days / 1000.0,
                unit="Bcf/d",
                entity_key="US",
                delivery_period=f"{period[:4]}-{period[4:6]}",
                period_start=start,
                period_end=end,
                published_at=_stamp(index.get("NG.N3010US2.M")),
                available_at=_stamp(index.get("NG.N3010US2.M")),
                artifact_id=index.get("NG.N3010US2.M", {}).get("_artifact_id"),
                quality_flags=("DERIVED", "REVISABLE"),
                lineage={"series_ids": ["NG.N3010US2.M", "NG.N3020US2.M"], "days": days},
            )


class PowerBurnCollector(_EiaCollector):
    INPUT_ID = "INP-08"
    SOURCE_URL = BULK_URLS["NG"]

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "NG", {"NG.N3045US2.M"})
        record = index.get("NG.N3045US2.M")
        if not record:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA electric power gas deliveries series absent",
            )
            return
        self._emit_series(
            conn,
            record,
            metric_name="power_burn_bcfd",
            unit="Bcf/d",
            entity_key="US",
            cadence="M",
            transform=1.0 / 1000.0,
        )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="EIA NG bulk has no hourly electricity generation series; power burn is the direct gas-delivery measure",
        )


class LngExportsCollector(_EiaCollector):
    INPUT_ID = "INP-12"
    SOURCE_URL = BULK_URLS["NG"]

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "NG", {"NG.NGM_EPG0_EVE_NUS-Z00_MMCF.M"})
        record = index.get("NG.NGM_EPG0_EVE_NUS-Z00_MMCF.M")
        if not record:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA LNG exports by vessel series absent",
            )
            return
        latest = _latest(record)
        if latest is None:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA LNG exports series has no observation",
            )
            return
        period, mmcf = latest
        start, end = monthly_bounds(period)
        days = days_in_period(period)
        self.emit(
            conn,
            metric_name="lng_exports_mmcf",
            value_numeric=mmcf,
            unit="MMcf",
            entity_key="US",
            delivery_period=f"{period[:4]}-{period[4:6]}",
            period_start=start,
            period_end=end,
            published_at=_stamp(record),
            available_at=_stamp(record),
            artifact_id=record.get("_artifact_id"),
            quality_flags=("REVISABLE",),
            lineage={"series_id": record.get("series_id"), "days": days},
        )
        feedgas = mmcf / days / 0.8696 / 1000.0
        self.emit(
            conn,
            metric_name="lng_feedgas_bcfd",
            value_numeric=feedgas,
            unit="Bcf/d",
            entity_key="US",
            delivery_period=f"{period[:4]}-{period[4:6]}",
            period_start=start,
            period_end=end,
            published_at=_stamp(record),
            available_at=_stamp(record),
            artifact_id=record.get("_artifact_id"),
            quality_flags=("DERIVED", "REVISABLE"),
            lineage={
                "formula": "exports_mmcf / days / 0.8696 / 1000",
                "exports_mmcf": mmcf,
                "days": days,
                "feedgas_multiplier": 0.8696,
            },
        )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="EIA NG bulk does not publish nameplate terminal capacity in MTPA; utilization requires DOE/FECM capacity data",
        )


class StorageCollector(_EiaCollector):
    INPUT_ID = "INP-04"
    SOURCE_URL = BULK_URLS["NG"]

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "NG", {"NG.NW2_EPG0_SWO_R48_BCF.W"})
        record = index.get("NG.NW2_EPG0_SWO_R48_BCF.W")
        if not record:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA Lower-48 working gas storage series absent",
            )
            return
        self._emit_series(
            conn,
            record,
            metric_name="storage_lower48_bcf",
            unit="Bcf",
            entity_key="US",
            cadence="W",
        )
        points = [(str(p), float(v)) for p, v in record.get("data", []) if v is not None][:2]
        if len(points) == 2:
            latest_period, latest_value = points[0]
            prior_period, prior_value = points[1]
            start, end = weekly_bounds(latest_period)
            self.emit(
                conn,
                metric_name="storage_net_change_bcf",
                value_numeric=latest_value - prior_value,
                unit="Bcf",
                entity_key="US",
                delivery_period=latest_period,
                period_start=start,
                period_end=end,
                published_at=_stamp(record),
                available_at=_stamp(record),
                artifact_id=record.get("_artifact_id"),
                quality_flags=("DERIVED", "REVISABLE"),
                lineage={
                    "formula": "latest_week - prior_week",
                    "latest_period": latest_period,
                    "prior_period": prior_period,
                    "latest_value": latest_value,
                    "prior_value": prior_value,
                },
            )


class SpotPriceCollector(_EiaCollector):
    INPUT_ID = "INP-06"
    SOURCE_URL = BULK_URLS["NG"]

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "NG", {"NG.RNGWHHD.D"})
        record = index.get("NG.RNGWHHD.D")
        if not record:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA Henry Hub daily spot series absent",
            )
            return
        self._emit_series(
            conn,
            record,
            metric_name="henry_hub_spot_usd_mmbtu",
            unit="USD/MMBtu",
            entity_key="HenryHub",
            cadence="D",
            quality_flags=("REVISABLE",),
        )


class CrudeCollector(_EiaCollector):
    INPUT_ID = "INP-06"
    SOURCE_URL = BULK_URLS["PET"]
    SERIES = {"PET.RWTC.D": ("wti_spot_usd_bbl", "WTI"), "PET.RBRTE.D": ("brent_spot_usd_bbl", "Brent")}

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "PET", set(self.SERIES))
        for series_id, (metric, entity) in self.SERIES.items():
            record = index.get(series_id)
            if record:
                self._emit_series(
                    conn,
                    record,
                    metric_name=metric,
                    unit="USD/bbl",
                    entity_key=entity,
                    cadence="D",
                )
            else:
                self.constrain(
                    conn,
                    source_url=self.SOURCE_URL,
                    error_code="PIT_MISSING",
                    detail=f"EIA petroleum series absent: {series_id}",
                )
        wti = _latest(index.get("PET.RWTC.D"))
        hh_index = _series_index(self, conn, "NG", {"NG.RNGWHHD.D"})
        hh = _latest(hh_index.get("NG.RNGWHHD.D"))
        if wti and hh and hh[1] > 0:
            period = wti[0]
            start, end = daily_bounds(period)
            self.emit(
                conn,
                metric_name="gas_oil_ratio_bbl_per_mmbtu",
                value_numeric=wti[1] / hh[1],
                unit="bbl/MMBtu",
                entity_key="US",
                delivery_period=period,
                period_start=start,
                period_end=end,
                published_at=_stamp(index.get("PET.RWTC.D")),
                available_at=_stamp(index.get("PET.RWTC.D")),
                artifact_id=index.get("PET.RWTC.D", {}).get("_artifact_id"),
                quality_flags=("DERIVED",),
                lineage={"formula": "WTI / Henry Hub", "wti": wti[1], "henry_hub": hh[1]},
            )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="EIA PET bulk has no Permian associated-gas ratio series; basin-level ratio requires state lease data",
        )


class NglCollector(_EiaCollector):
    INPUT_ID = "INP-07"
    SOURCE_URL = BULK_URLS["PET"]

    def collect(self, conn: Any, as_of_utc: str) -> None:
        index = _series_index(self, conn, "PET", {"PET.EER_EPLLPA_PF4_Y44MB_DPG.D"})
        record = index.get("PET.EER_EPLLPA_PF4_Y44MB_DPG.D")
        if record:
            self._emit_series(
                conn,
                record,
                metric_name="ngl_mont_belvieu_usd_gal",
                unit="USD/gal",
                entity_key="propane",
                cadence="D",
            )
        else:
            self.constrain(
                conn,
                source_url=self.SOURCE_URL,
                error_code="PIT_MISSING",
                detail="EIA petroleum bulk does not expose the Mont Belvieu propane spot series",
            )
        self.constrain(
            conn,
            source_url=self.SOURCE_URL,
            error_code="PIT_MISSING",
            detail="EIA petroleum bulk does not expose a Mont Belvieu ethane spot series; ethane rejection cannot be priced from this source",
        )
