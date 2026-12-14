# OFFICIAL PROJECT REQUIREMENTS: LNG SUPPLY-SIDE ECONOMICS ALPHA-SEEK DECISION-SUPPORT SYSTEM (`markets.joeysvault.app`)

> **IMMUTABLE ORCHESTRATOR & WORKER DIRECTIVE (ZERO-CHEAT / ZERO-STUB ENFORCEMENT):**
> This document is the single authoritative specification for the active Git branch. Any orchestrator (`omo` / OpenCode) or worker sub-agent operating on this repository MUST treat every section, formula, data point, visual module, and telemetry check below as mandatory.
> - **Branch Lock:** Commit all changes directly to the **currently active Git branch** (`quant-hub-build` or active working branch). Do **NOT** create new Git branches.
> - **Zero Stubs, Placeholders, or Synthetic Proxies:** Never use `pass`, `...`, `TODO`, `FIXME`, `NotImplementedError`, mock/dummy data, hardcoded estimates, or paid/vendor proxies (e.g., no Yahoo Finance `JKM=F`, no S&P/Platts/Argus/WoodMac paid APIs). If an upstream free endpoint returns HTTP 403/404 or lacks a field, log `ACCESS_CONSTRAINT` / `PIT_MISSING` in SQLite and render a `PIT_MISSING` badge in the UI—never fabricate values.
> - **Zero Truncation or Deflection:** Do not omit modules, skip contracts, or leave features "as an exercise." Resolve all technical, schema, and runtime obstacles autonomously until every verification gate passes.

---

## 1. SYSTEM ARCHITECTURE & DEPLOYMENT TARGET

1. **Deployment Target (`markets.joeysvault.app`):**
   - Inspect existing HTML/web source documentation in the repository to review current contents of `markets.joeysvault.app` and identify every missing source input on the landing and reporting pages.
   - Build a Cloudflare-hosted HTML/web-based **hybrid live + static active Decision-Support System (DSS)** utilizing the paid Cloudflare Workers AI account (`CLOUDFLARE_ACCOUNT_ID`: `21fb1c8806d878917a486f564b8df305`, model `@cf/deepseek-ai/deepseek-v4.1-flash-1017`).
   - **End-to-End Refresh Pipeline Button:** Provide a UI refresh trigger button that executes a complete end-to-end cycle: **Fetch free raw data -> Archive SHA-256 artifacts -> Run deterministic bottom-up valuation solver -> Populate SQLite PIT tables & pre-compute KV/semantic tooltip cache -> Update reports & publish**.
   - **Cloudflare Workers AI Cost Governor (<$5.00/month):** Enforce a hard monthly spend ceiling strictly below **$5.00/month** (target cap `$4.50/month`) via token metering, rate limiting, and pre-computed semantic caching keyed by `(metric_id, timestamp_bucket)` so hover latency stays `<50ms` without redundant live LLM calls.
2. **Parallelization & Point-in-Time (PIT) Guardrails:**
   - Execute data extraction, vector retrieval, and canvas/SVG/WebGL rendering pipelines concurrently across available CPU cores (`multiprocessing` / Web Workers).
   - Every visual element, edge, node, and annotation MUST dynamically ingest the dashboard's **most recent forward-pricing solver run** (`MAX(as_of_utc)`) and cite verified facts retrieved from the local **Graphical Vector Knowledge Library** (`energy_market_intelligence` / LlamaIndex).
   - Attach a structured `citation_payload` to every rendered data point:
     ```json
     {
       "metric_id": "string",
       "as_of_utc": "ISO-8601",
       "alpha_spread_mmbtu": "float",
       "regime": "SRMC | LRMC | BOTTLENECK",
       "vector_source_doc": "string (filename/chunk_id)",
       "dss_fact": "string (<= 35 words causal explanation)"
     }
     ```
   - Backend API endpoint `/api/v1/alpha-visuals/latest` (FastAPI/Python) must read the latest `as_of_utc` solver state, run parallel vector similarity lookups against `energy_market_intelligence`, and emit the unified JSON payload feeding all 8 visualization modules.

---

## 2. TARGET FORWARD CONTRACTS (10 MANDATORY CONTRACTS)

Build the automated, deterministic Python ingestion pipeline (`pipeline/free_fundamental_ingestor.py`) and bottom-up valuation reconciliation engine (`engine/reconcile_10_contracts.py`) across all **10 target forward contracts** (`NG`, `MNG`, `LNG`, `GPF`, `TFM`, `TTE`, `M`, `JKM`, `WAH`, `B`):

### Live Market Reference Curve & Valuation Anchor (As of Friday, Dec 11, 2026 Close: Summer 2027 vs. Winter 2027/28)

| # | Contract Name | Exchange | Root / Jul27 | Contract Unit | Tick Size | Settle | Market Price: Sum27 vs Win27 | Bottom-Up Fundamental Anchor |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | CME Henry Hub Nat Gas | NYMEX | `NG` / `NGN27` | 10,000 MMBtu | $0.001/MMBtu | Physical | `$2.782` (Jul `$2.926`) vs `$3.695` | CONUS dry gas stack vs. power/storage |
| **2** | CME Micro Henry Hub | NYMEX | `MNG` / `MNGN27` | 1,000 MMBtu | $0.001/MMBtu | Physical | `$2.782` (Jul `$2.926`) vs `$3.695` | 1/10th Henry Hub marginal clearing |
| **3** | CME Gulf Coast LNG FOB | NYMEX | `LNG` / `LNG1N7` | 10,000 MMBtu | $0.001/MMBtu | Physical | `~$5.699*` (Jul `$5.865`) vs `$6.75` | `(1.15 x HH) + Sabine/USGC tolling` |
| **4** | ICE Gulf Coast LNG 1st | ICE IFED | `GPF` / `GPFN27` | 10,000 MMBtu | $0.001/MMBtu | Financial | `~$5.699*` (Jul `$5.865`) vs `$6.75` | USGC FOB netback vs. Platts FOB |
| **5** | ICE Dutch TTF Nat Gas | ICE NDEX | `TFM` / `TFMN27` | 1 MW x hrs/mo | EUR 0.005/MWh | Physical | `EUR 59.60` (Jul `58.51`) vs `54.46` | EU storage + pipeline + LNG regas |
| **6** | CME Dutch TTF (USD) | NYMEX | `TTE` / `TTEN7` | 10,000 MMBtu | $0.001/MMBtu | Financial | `$18.839` (Jul `$18.495`) vs `$17.21` | TTF MWh converted via FX & `3.41214` |
| **7** | ICE UK NBP Nat Gas | ICE IFEU | `M` / `MN27` | 1,000 thm/day | 0.01p/therm | Physical | `144.00p/thm` vs `136.75p/thm` | UK beach supply + Interconnector/LNG |
| **8** | ICE JKM LNG (Platts) | ICE IFED | `JKM` / `JKMN27` | 10,000 MMBtu | $0.005/MMBtu | Financial | `~$19.900` (Jul27) vs `$18.760*` | USGC FOB + Panama freight + BOG loss |
| **9** | ICE Waha Basis Future | ICE IFED | `WAH` / `WAHN27` | 2,500 MMBtu | $0.0001/MMBtu | Financial | `-$1.600/MMBtu` vs `-$2.110/MMBtu` | Permian associated gas - pipe tariff |
| **10** | ICE Brent Crude Oil | ICE IFEU | `B` / `BN27` | 1,000 bbl | $0.01/bbl | EFP/Cash | `$78.39` (Jul27) vs `$73.71` (Jan28) | `11.5%-14.5%` oil-indexed LNG slope |

### Structural Curve Mechanics & Arbitrage Rules
- **US Domestic Contango vs. Global Backwardation:** CME Henry Hub trades in normal seasonal contango—Summer 2027 averages `$2.782/MMBtu` (`NGN27` July 2027 settled at `$2.926`) versus Winter 2027/28 at `$3.695/MMBtu` (`NGG28` Feb 2028 at `$4.058`). By contrast, ICE Dutch TTF (`EUR 59.60/MWh` Sum27 vs. `EUR 54.455/MWh` Win27), ICE UK NBP (`144.00p/thm` Sum27 vs. `136.75p/thm` Win27), and ICE Brent Crude (`$78.39/bbl` Jul27 vs. `$73.71/bbl` Jan28) remain inverted (backwardated) due to near-term Middle East maritime risk premiums.
   - Backend API endpoint `/api/v1/alpha-visuals/latest` (FastAPI/Python) must read the latest `as_of_utc` solver state, run parallel vector similarity lookups against `energy_market_intelligence`, and emit the unified JSON payload feeding all 8 visualization modules.

---

## 2. TARGET FORWARD CONTRACTS (10 MANDATORY CONTRACTS)

Build the automated, deterministic Python ingestion pipeline (`pipeline/free_fundamental_ingestor.py`) and bottom-up valuation reconciliation engine (`engine/reconcile_10_contracts.py`) across all **10 target forward contracts** (`NG`, `MNG`, `LNG`, `GPF`, `TFM`, `TTE`, `M`, `JKM`, `WAH`, `B`):

### Live Market Reference Curve & Valuation Anchor (As of Friday, Dec 11, 2026 Close: Summer 2027 vs. Winter 2027/28)

| # | Contract Name | Exchange | Root / Jul27 | Contract Unit | Tick Size | Settle | Market Price: Sum27 vs Win27 | Bottom-Up Fundamental Anchor |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | CME Henry Hub Nat Gas | NYMEX | `NG` / `NGN27` | 10,000 MMBtu | $0.001/MMBtu | Physical | `$2.782` (Jul `$2.926`) vs `$3.695` | CONUS dry gas stack vs. power/storage |
| **2** | CME Micro Henry Hub | NYMEX | `MNG` / `MNGN27` | 1,000 MMBtu | $0.001/MMBtu | Physical | `$2.782` (Jul `$2.926`) vs `$3.695` | 1/10th Henry Hub marginal clearing |
| **3** | CME Gulf Coast LNG FOB | NYMEX | `LNG` / `LNG1N7` | 10,000 MMBtu | $0.001/MMBtu | Physical | `~$5.699*` (Jul `$5.865`) vs `$6.75` | `(1.15 x HH) + Sabine/USGC tolling` |
| **4** | ICE Gulf Coast LNG 1st | ICE IFED | `GPF` / `GPFN27` | 10,000 MMBtu | $0.001/MMBtu | Financial | `~$5.699*` (Jul `$5.865`) vs `$6.75` | USGC FOB netback vs. Platts FOB |
| **5** | ICE Dutch TTF Nat Gas | ICE NDEX | `TFM` / `TFMN27` | 1 MW x hrs/mo | EUR 0.005/MWh | Physical | `EUR 59.60` (Jul `58.51`) vs `54.46` | EU storage + pipeline + LNG regas |
| **6** | CME Dutch TTF (USD) | NYMEX | `TTE` / `TTEN7` | 10,000 MMBtu | $0.001/MMBtu | Financial | `$18.839` (Jul `$18.495`) vs `$17.21` | TTF MWh converted via FX & `3.41214` |
| **7** | ICE UK NBP Nat Gas | ICE IFEU | `M` / `MN27` | 1,000 thm/day | 0.01p/therm | Physical | `144.00p/thm` vs `136.75p/thm` | UK beach supply + Interconnector/LNG |
| **8** | ICE JKM LNG (Platts) | ICE IFED | `JKM` / `JKMN27` | 10,000 MMBtu | $0.005/MMBtu | Financial | `~$19.900` (Jul27) vs `$18.760*` | USGC FOB + Panama freight + BOG loss |
| **9** | ICE Waha Basis Future | ICE IFED | `WAH` / `WAHN27` | 2,500 MMBtu | $0.0001/MMBtu | Financial | `-$1.600/MMBtu` vs `-$2.110/MMBtu` | Permian associated gas - pipe tariff |
| **10** | ICE Brent Crude Oil | ICE IFEU | `B` / `BN27` | 1,000 bbl | $0.01/bbl | EFP/Cash | `$78.39` (Jul27) vs `$73.71` (Jan28) | `11.5%-14.5%` oil-indexed LNG slope |

### Structural Curve Mechanics & Arbitrage Rules
- **US Domestic Contango vs. Global Backwardation:** CME Henry Hub trades in normal seasonal contango—Summer 2027 averages `$2.782/MMBtu` (`NGN27` July 2027 settled at `$2.926`) versus Winter 2027/28 at `$3.695/MMBtu` (`NGG28` Feb 2028 at `$4.058`). By contrast, ICE Dutch TTF (`EUR 59.60/MWh` Sum27 vs. `EUR 54.455/MWh` Win27), ICE UK NBP (`144.00p/thm` Sum27 vs. `136.75p/thm` Win27), and ICE Brent Crude (`$78.39/bbl` Jul27 vs. `$73.71/bbl` Jan28) remain inverted (backwardated) due to near-term Middle East maritime risk premiums.
- **Zero-Volume Illiquid Screen Anchors (`*`):** Deferred 2027/2028 USGC FOB contracts (`CME LNG` and `GPF`) carry zero daily screen volume and clear OTC via fundamental parity: `(1.15 * HH) + $2.50/MMBtu` tolling = `$5.699/MMBtu` (Summer 2027: `1.15 * 2.782 + 2.50 = 5.6993 -> 5.699`; Jul27: `1.15 * 2.926 + 2.50 = 5.8649 -> 5.865`; Win27/28: `1.15 * 3.6952 + 2.50 = 6.74948 -> 6.749`). JKM reflects active screen prints for July 2027 (`$19.900/MMBtu`) and January 2028 (`$18.760/MMBtu`).
- **Trans-Atlantic & Trans-Pacific Arbitrage Conversion:** Converting ICE TTF at `1.07855 EUR/USD` and `3.41214 MMBtu/MWh` (`0.10 MMBtu/therm` for UK NBP) yields `$18.839/MMBtu` for Summer 2027 (`(59.600 * 1.07855) / 3.41214 = 18.839`), `$18.495/MMBtu` for Jul27 (`(58.510 * 1.07855) / 3.41214 = 18.495`), and `$17.213/MMBtu` for Win27/28 (`(54.455 * 1.07855) / 3.41214 = 17.213`), leaving a `+$13.14/MMBtu` gross netback over USGC FOB (`$5.699/MMBtu`).

---

## 3. MANDATORY INGESTION MATRIX (ALL 22 GRANULAR INPUTS)

Implement a dedicated, rate-limited, retry-enabled fetcher class (`BaseCollector`) in `pipeline/free_fundamental_ingestor.py` for **every single one of the 22 inputs below**. Free zero-cost email subscription login is permitted where required; paid subscriptions and vendor proxies are strictly prohibited.

1. **Raw Evidence Archiving:** Write raw unmodified bytes to `artifacts/raw_evidence/<source_id>/<YYYYMMDD_HHMMSS>_<sha256[:12]>.<ext>` before parsing.
2. **SQLite Database (`data/lng_pit_fundamentals.db`, migration `migrations/001_init_pit_tables.sql`):**
   - `raw_artifacts(artifact_id PK, input_id, source_url, retrieved_at, published_at, available_at, sha256 UNIQUE, local_path, http_status)`
   - `source_observations(obs_id PK, artifact_id FK, input_id, metric_name, entity_key, delivery_period, value_numeric, value_text, unit, published_at, available_at)`
   - `access_constraints(constraint_id PK, input_id, source_url, attempted_at, error_code, detail)`
   - `contract_valuations(val_id PK, contract_root, contract_month, calc_timestamp, fundamental_price, market_settle_price, basis_spread, unit, lineage_json)`

| ID | Granular Input Variable | Target Contracts | Free Authoritative Source & Endpoint Strategy | Required Extracted Fields & Units |
| :--- | :--- | :--- | :--- | :--- |
| **INP-01** | CME Contract Specs & Expiry Calendar | `NG`, `MNG`, `LNG`, `TTE` | **CME Group Public Rulebook & Calendar** (`cmegroup.com` HTML/CSV product calendars & NYMEX Ch. 220 specs; e.g., `NGN27` first trade `26 Nov 2014`, last trade `28 Jun 2027`, delivery Sabine Pipe Line Henry Hub Erath LA) | `root_symbol`, `contract_month`, `first_trade`, `last_trade`, `lot_size_mmbtu` (`10000`/`1000`), `tick_size` (`0.001`) |
| **INP-02** | Carrier Capacity & 98.5% Tank Ullage | `LNG`, `GPF`, `JKM`, `TFM` | **SIGTTO / GIIGNL Annual LNG Report** (`giignl.org` free PDF fleet appendix) | `vessel_class` (`174,000 m3 MEGI/X-DF`), `nominal_m3` (`174000`), `max_loading_pct` (`0.985`), `propulsion_type` |
| **INP-03** | LNG Density & Gross Heating Value (GCV) | `LNG`, `GPF`, `JKM`, `TFM` | **GIIGNL Custody Transfer Handbook & Sabine Pass FERC Tariff** (`giignl.org` & `ferc.gov` eLibrary tariff gas quality limits) | `density_kg_m3` (`~450`), `gcv_mj_kg` (`~55.2`), `mmbtu_per_m3` (`22.58`), `wobbe_index` |
| **INP-04** | Dry Shale Production by Basin | `NG`, `MNG`, `WAH` | **US EIA API v2 / Bulk Data** (`api.eia.gov/v2/natural-gas/prod/` — Form EIA-914 Monthly, Drilling Productivity, & STEO tables) | `basin_name` (Permian, Haynesville, Appalachia, Eagle Ford), `dry_gas_bcfd`, `report_month` |
| **INP-05** | State Wellhead Completions & Permian GOR | `NG`, `WAH` | **Texas RRC PDQ Public Dumps & LA DNR SONRIS** (`rrc.texas.gov` & `sonris.com` monthly production CSVs) | `district_or_parish`, `oil_bbl_d`, `casinghead_gas_mcfd`, `gor_mcf_per_bbl` |
| **INP-06** | WTI & Brent Crude Forward Curves | `B`, `JKM`, `TFM` | **CME Delayed Settlements & ICE Public Market Data / Barchart Free** (`cmegroup.com` `CL` & `ice.com` `B` daily settle tables) | `contract_code`, `delivery_month`, `settle_price_usd_bbl`, `volume`, `open_interest` |
| **INP-07** | Mont Belvieu NGL Spot & Frac Spread | `NG`, `WAH` | **US EIA API v2 Petroleum/Propane & STEO** (`api.eia.gov/v2/petroleum/pri/spt/` Mont Belvieu spot & heat-rate series) | `product` (Ethane, Propane), `price_usd_gal`, `btu_parity_usd_mmbtu`, `frac_spread` |
| **INP-08** | CONUS & EU Power Burn + Heat Rates | `NG`, `TFM`, `M` | **US EIA-923 & ISO OASIS + ENTSO-E Transparency** (`eia.gov` Form 923, ERCOT/PJM/MISO public load dashboards, `transparency.entsoe.eu` free API) | `region`, `gas_generation_mwh`, `implied_gas_burn_bcfd`, `avg_ccgt_heat_rate` (`~7200 Btu/kWh`) |
| **INP-09** | Population-Weighted CDDs / HDDs & Normals | `NG`, `TFM`, `M` | **NOAA Climate Prediction Center (CPC)** (`ftp.cpc.ncep.noaa.gov/htdocs/degree_days/` weekly/monthly ASCII/CSV degree day files & 30-yr normals) | `region_code`, `actual_cdd`, `actual_hdd`, `normal_30yr_cdd`, `normal_30yr_hdd` |
| **INP-10** | Industrial & ResComm Gas Demand | `NG`, `TFM`, `M` | **US EIA Natural Gas Monthly, FRED & Eurostat** (`api.eia.gov/v2/natural-gas/cons/` NGM Table 2, `fred.stlouisfed.org` IPG, `ec.europa.eu/eurostat` `nrg_cb_gasm`) | `sector` (Industrial, Residential, Commercial), `consumption_bcfd_or_mcm`, `period` |
| **INP-11** | Cross-Border Pipeline Flows (MX/CA/EU) | `NG`, `WAH`, `TFM`, `M` | **CER Open Data, CENAGAS Boletín & ENTSO-G Transparency** (`cer-rec.gc.ca`, `cenagas.gob.mx`, `transparency.entsog.eu` free API) | `interconnection_point`, `direction`, `scheduled_flow_mmcfd_or_gwh`, `gas_day` |
| **INP-12** | US LNG Terminal Feedgas Nominations | `NG`, `LNG`, `GPF` | **FERC Interstate Pipeline EBBs (Informational Postings)** (Creole Trail, Gillis, Kinder Morgan KMLP, Cheniere Corpus Christi CSV/HTML operationally available capacity across all 39+ trains) | `terminal_name`, `pipeline_name`, `nomination_dth_d`, `design_capacity_dth_d`, `gas_day` |
| **INP-13** | US & EU Working Gas Underground Storage | `NG`, `TFM`, `M` | **US EIA Form 912 Weekly Storage & GIE AGSI+ Free API** (`api.eia.gov/v2/natural-gas/stor/wkly/` Thursday 10:30 AM ET & `agsi.gie.eu/api`) | `region` (L48, South Central Salt/Non-Salt, EU Country), `working_gas_bcf_or_twh`, `net_change`, `full_pct` |
| **INP-14** | Exchange Forward Settlement Strips | All 10 Contracts | **CME Group & ICE Public Delayed Settlement Feeds** (`cmegroup.com` `NGJ27-NGV27` & `ice.com` daily settlement pages/downloads) | `exchange`, `symbol`, `strip_month`, `settle_price`, `currency_unit`, `trade_date` |
| **INP-15** | Liquefaction Variable Fuel & Shrinkage (`1.15x`) | `LNG`, `GPF` | **SEC EDGAR Full-Text / XBRL API** (`data.sec.gov/api/xbrl/` — Cheniere Energy `CIK 0000003570` & `CQP` 10-K Exhibit 10 SPA disclosures: `115% HH` formula covering ~9% turbine/compression fuel, ~2% flare/BOG, ~4% intrastate pipe) | `terminal`, `feedgas_multiplier` (`1.15`), `fuel_shrinkage_pct` (`13.04%` raw feedgas / `15%` uplift), `filing_accession_no` |
| **INP-16** | Fixed Liquefaction Tolling Fee (`$/MMBtu`) | `LNG`, `GPF` | **SEC EDGAR 10-K / S-1 SPA Abstracts** (`data.sec.gov` — Cheniere, Venture Global, NextDecade 10-K weighted-avg take-or-pay SPA fee text) | `terminal`, `fixed_tolling_usd_mmbtu` (`$2.50`), `contracted_mtpa`, `filing_date` |
| **INP-17** | Maritime Route Distance & Transit Days | `JKM`, `TFM`, `TTE` | **US NGA Pub. 151 (Distances Between Ports) & Sea-Distances / Free AIS** (`msi.nga.mil` free downloadable PDF/CSV port distance matrix) | `origin_port` (Sabine Pass), `dest_port` (Futtsu/Tokyo Bay, Milford Haven, Gate), `nautical_miles` (`9,210 nm`), `days_at_15_5kn` (`25.0 laden + 25.0 ballast`) |
| **INP-18** | LNG Carrier Spot/Term Charter Rate | `JKM`, `TFM`, `TTE` | **Hellenic Shipping News / Fearnleys Weekly Public Briefs** (`hellenicshippingnews.com` weekly LNG shipping market report parser) | `vessel_propulsion` (MEGI/X-DF, TFDE), `basin_route` (USGC-FE, USGC-NWE), `rate_usd_day` (`$68,000/day`), `report_date` |
| **INP-19** | Containment Boil-Off Gas (BOG) Rate | `JKM`, `TFM`, `TTE` | **GTT (Gaztransport & Technigaz) Public Spec Brochures** (`gtt.fr` Mark III Flex / NO96 membrane containment datasheets) | `containment_system`, `bog_pct_per_day` (`0.00085` / `0.085%/day`), `heel_pct` |
| **INP-20** | VLSFO Bunker Fuel Price (`$/MT`) | `JKM`, `TFM`, `TTE` | **Ship & Bunker Public Regional Port Averages** (`shipandbunker.com` Houston, Balboa, Rotterdam, Tokyo public daily tables) | `port_name`, `fuel_grade` (`VLSFO`, `MGO`), `price_usd_mt` (`$580/MT`), `quote_date` |
| **INP-21** | Panama & Suez Canal LNG Transit Tariffs | `JKM`, `TFM`, `TTE` | **Autoridad del Canal de Panamá (ACP) & Suez Canal Authority** (`pancanal.com` & `suezcanal.gov.eg` official maritime tariff schedules) | `canal_name`, `vessel_beam_class` (`Neopanamax`), `laden_toll_usd`, `ballast_toll_usd`, `roundtrip_usd` (`$920,000`), `effective_date` |
| **INP-22** | Origin/Destination Port & Tug Dues | `LNG`, `JKM`, `TFM` | **Sabine Pilots Tariff & Port Authority Schedules** (`sabinepilots.com`, Port of Rotterdam, Tokyo Port Bureau `kouwan.metro.tokyo.lg.jp` public tariffs) | `port_name`, `pilotage_tug_berth_usd`, `port_dues_usd`, `total_port_usd` (`$180,000`), `currency` |


---

## 4. DETERMINISTIC BOTTOM-UP VALUATION FORMULAS & REFERENCE BENCHMARK

The solver (`engine/reconcile_10_contracts.py`) must execute strictly from `source_observations` filtered by `available_at <= as_of_utc` without circularity or double-counting:

1. **Cargo & Strip Equations:**
   - `vol_m3 = nominal_m3 * max_loading_pct` (Benchmark: `174,000 * 0.985 = 171,390.0 m3`)
   - `cargo_mmbtu = round(vol_m3 * mmbtu_per_m3)` (Benchmark: `round(171,390.0 * 22.58) = 3,869,986 MMBtu` = `387.0` CME NG contracts; raw feedgas flange requirement = `4,450,500 MMBtu` before `13.04%` liquefaction fuel/shrinkage)
   - `avg_hh_sum27 = mean(NGJ27, NGK27, NGM27, NGN27, NGQ27, NGU27, NGV27)` (Example: `(3.420 + 3.485 + 3.590 + 3.715 + 3.740 + 3.680 + 3.760) / 7 = $3.627/MMBtu`)
2. **Liquefaction & USGC FOB Equations (`LNG`, `GPF`):**
   - `fob_usgc_unit = (feedgas_multiplier * HH_fundamental) + fixed_tolling_fee`
   - Example (`NGN27 = $3.715/MMBtu`, `1.15x`, `$2.50/MMBtu` tolling): `(1.15 * 3.715) + 2.50 = $6.77225/MMBtu` (`$6.772/MMBtu`)
   - `total_fob_usd = fob_usgc_unit * cargo_mmbtu` (`$6.77225 * 3,869,986 = $26,208,512.69`)
   - Strip Average FOB USGC (`$3.627/MMBtu` HH): `(1.15 * 3.627) + 2.50 = $6.671/MMBtu` (`$180,717,390` across 7 cargoes / `27,090,000 MMBtu` / `2,709` contracts)
3. **Maritime Freight, Boil-Off Gas (BOG) & DES Netback Equations (`JKM`, `TFM`, `TTE`, `M`):**
   - `delivered_mmbtu = cargo_mmbtu * (1 - bog_rate_day) ** voyage_days_laden` (`3,869,986 * (1 - 0.00085)^25 = 3,788,582.18 MMBtu`)
   - `bog_lost_mmbtu = cargo_mmbtu - delivered_mmbtu` (`81,403.82 MMBtu`, `2.10%` loss)
   - `charter_cost_total = (voyage_days_laden + voyage_days_ballast) * charter_rate_day` (`50 * $68,000 = $3,400,000.00`)
   - `bunker_cost_total = (voyage_days_laden + voyage_days_ballast) * bunker_vlsfo_mt_day * bunker_price_mt` (`50 * 35 * $580 = $1,015,000.00`)
   - `bog_opportunity_cost = bog_lost_mmbtu * fob_usgc_unit` (`81,403.82 * $6.77225 = $551,287.05`)
   - `total_freight_usd = charter_cost_total + bunker_cost_total + canal_fee_roundtrip + port_charges + bog_opportunity_cost` (`$3,400,000 + $1,015,000 + $920,000 + $180,000 + $551,287.05 = $6,066,287.05`)
   - `freight_unit = total_freight_usd / delivered_mmbtu` (`$6,066,287.05 / 3,788,582.18 = $1.601202/MMBtu` -> `$1.601/MMBtu`)
   - `des_japan_unit = fob_usgc_unit + freight_unit` (`$6.77225 + $1.601202 = $8.373452/MMBtu` -> `$8.373/MMBtu`; `total_des_usd = $31,723,512.69`)
   - **Unit Conversions:** `USD/MMBtu (TTF) = (EUR/MWh * EUR_USD) / 3.41214`; `USD/MMBtu (NBP) = (pence/therm / 100 * GBP_USD) / 0.10`.

---

## 5. INFERENCE-BASED AI TOOLTIP ARCHITECTURE & 5 ARCHETYPES

When a user glides their mouse over any metric, chart node, edge, or terminal icon where a calculation drilldown exists, display a rich inference-based AI tooltip synthesizing real-time physical telemetry, breaking events, economic spreads, and historical regimes, backed by pre-computed Cloudflare Workers AI caching (`<$5.00/mo` cap, `<50ms` hover latency):

### 5 Mandatory Tooltip Archetypes
1. **Archetype A — Physical Bottleneck & Feedgas Divergence Tooltips:**
   - *Hover Target:* Terminal-level feedgas volume or utilization rate (e.g., Sabine Pass Train 6 flow drop).
   - *Contextual Inputs:* Interstate EBB scheduled nominations, local METAR ambient temperature, and AIS vessel draft/berth occupancy.
   - *LLM Inference Output:* (1) **Root-Cause Attribution** (planned maintenance vs. ambient temperature turbine derating vs. upstream pipeline constraint); (2) **Downstream Balance Impact** (exact Bcf of unliquefied gas backing up into Henry Hub or Katy over 48–72 hours).
2. **Archetype B — Marginal Cost & Merit-Order Switching Tooltips:**
   - *Hover Target:* Basin-level FOB/DES breakeven bars or supply-stack clearing curves (USGC vs. Qatar vs. West Africa).
   - *Contextual Inputs:* Henry Hub forward curve, Brent-linked slope formulas, Baltic LNG freight rates (BLNG), and BOG economics.
   - *LLM Inference Output:* (1) **Regime Identification** (`SRMC`—sunk liquefaction, covering feedgas + shipping—vs. `LRMC`); (2) **Arbitrage Closure Threshold** (exact spread compression in `$/MMBtu` required to shut in US spot cargoes or trigger Cape of Good Hope vs. Panama Canal diversions).
3. **Archetype C — Upstream Basin Elasticity & Associated Gas Tooltips:**
   - *Hover Target:* Dry gas production by basin (Permian, Haynesville, Appalachia) or rig/completion counts.
   - *Contextual Inputs:* WTI crude prices, regional basis differentials (Waha, Eastern Gas South), and NGL fractionation/ethane rejection spreads.
   - *LLM Inference Output:* (1) **Price Elasticity Signal** (price-insensitive Permian associated gas vs. price-elastic Haynesville dry gas sub-`$2.50/MMBtu` shut-in triggers); (2) **Ethane Rejection Alert** (hidden Bcf/d supply surges when weak ethane prices force processors to leave ethane in the dry gas stream).
4. **Archetype D — Maritime & Floating Storage Contango Tooltips:**
   - *Hover Target:* Global LNG waterborne volume, laden/ballast vessel counts, or floating storage days.
   - *Contextual Inputs:* Time-spread contango (`JKM M1–M3` spread), daily charter rates, and regional regasification storage levels (European AGSI+).
   - *LLM Inference Output:* (1) **Floating Storage Economics** (profitability of slow-steaming or idling laden vessels after daily charter + BOG); (2) **Arrival Wave Warning** (14-to-21-day physical supply overhang hitting specific regasification hubs from AIS speeds/destinations).
5. **Archetype E — Point-in-Time (PIT) Revision & Anomaly Tooltips:**
   - *Hover Target:* Historical or recent EIA monthly export figures, storage injections/withdrawals, or pipeline border flows.
   - *Contextual Inputs:* Prior vintage releases vs. latest revision alongside independent physical proxies (satellite flare intensity, power burn telemetry).
   - *LLM Inference Output:* **Data Drift & Surprise Context** (distinguishing true physical demand shifts from retroactive reporting revisions to prevent false model recalibration).

### Mandatory Tooltip Design Guardrails
- **Strict Anti-Hallucination:** Bind LLM strictly to the injected JSON context slice; output `"Insufficient physical telemetry"` rather than extrapolating missing meter data.
- **Pre-Computed Semantic Caching:** Trigger inference asynchronously on data ingest updates, storing tooltip payloads in Cloudflare KV / SQLite by `(metric_id, timestamp_bucket)`.
- **Scannable 3-Line Micro-Format (<45 words total):** `1) Regime/Status`, `2) Causal Driver`, `3) Quantified Balance/Spread Impact`.
- **Provenance Anchoring:** Inline badge citing exact PIT cutoff timestamp and source doc (e.g., `PIT: 14:00 UTC | SRC: EIA_LNG_SPEC_V4`).


---

## 6. VISUALIZATION SUITE SPECIFICATIONS (ALL 8 REQUIRED MODULES)

Mount all 8 interactive modules in a responsive CSS Grid layout with shared hover/click cross-filtering, drilldown panels, breaking event context, and a persistent **Provenance Citation Drawer**:

1. **Module 1: End-to-End LNG Value-Chain & Margin Leakage Flow (`#F8FAFC` light executive header):**
   - Two-tier horizontal schematic: Top row left-to-right (`Upstream Basin Extraction` -> `Interstate Feedgas Pipeline` -> `Liquefaction & Storage` -> `Laden Tanker Transit` Moss-type carrier) wrapping via dashed S-curve over wave lines to bottom row right-to-left (`Berth Unloading` -> `Regasification Terminal` -> `Regional Distribution Grid` -> `Downstream Power/Industrial Burn`).
   - Dynamic heat-gauge coloring: Emerald (`#10B981`) for positive netback, slate (`#64748B`) for breakeven, pulsing coral-red (`#EF4444`) for compressed/bottlenecked stages.
   - Margin waterfall pills beneath each stage showing `Cost: $/MMBtu`, `Loss/BOG: %`, and `Cumulative Netback`.
2. **Module 2: Interactive Maritime Route & Floating Storage Triangle Map (`#12151A` MapLibre GL JS / Mapbox dark canvas):**
   - Pinned origin/chokepoint nodes in magenta (`#F43F5E`, `Click to free me` pill, e.g., `Sabine Pass FOB: $9.42`, Panama, Suez, Hormuz) and draggable destination/arbitrage nodes in emerald (`#10B981`, `Drag to move me` pill, e.g., `Milford Haven DES`, Rotterdam, Futtsu) connected by 2px crisp white (`#FFFFFF`) geodesic/sea-lane vectors.
   - Dragging a green node dynamically recalculates sea-lane distance, voyage days, charter cost, bunker burn, BOG loss, and `JKM-TTF` arbitrage alpha in real time.
3. **Module 3: Multi-Terminal Cargo Loading, Outage & Diversion Swimlane Timeline (`#1E242B` dark-slate Gantt swimlane):**
   - Fixed Y-axis lanes for individual liquefaction trains and LNG carriers (AIS); sticky X-axis time intervals (`08:00 AM`, `10:00 AM`, etc., or daily/weekly).
   - 8px rounded horizontal duration bars (amber `#FBBF24` for nominal nominations/loadings; coral-red `#F87171` for unplanned train trips, ambient heat deratings, or distressed cargo diversions) with 18px circular terminal icons and vertical solid causal arrows linking upstream feedgas drops to downstream cargo diversions.
4. **Module 4: Basin Supply-Stack & Arbitrage Warning Matrix (`#1F262E` dark-slate block matrix):**
   - Y-axis: `Permian / Waha`, `Haynesville`, `USGC FOB`, `Qatar Ras Laffan`, `TTF`, `JKM`; X-axis: forward contract months (`Jan`, `Mar`, `May`, `Jul`, `Sep` / `M+1`..`M+12`).
   - `14px x 24px` vertical state blocks: Electric cyan-blue (`#0EA5E9`) for normal clearing, coral-red (`#F87171`) for shut-in territory, negative basis blowouts, or ethane-rejection surges.
   - Dashed white rounded-rectangle bounding boxes enclosing displaced source/target blocks with vertical yellow directional arrows (`#FACC15`) and a floating dark-gray warning callout card (`#374151`, dashed `#38BDF8` border) connected via white dashed leader lines.
5. **Module 5: High-Density Telemetry & Feedgas Micro-Bar Heatmap (`#1E242B` spectrogram matrix):**
   - Swimlane groups (`Upstream EBB Meters`, `Terminal Grid Power & Flare`, `AIS Maritime Draft & Floating Storage`) with mirrored top/bottom timeline axes, footer live event counter (`12,351 Physical Events Currently Loaded`), and sampling resolution/latency filter dropdown.
   - WebGL/Canvas-batched 2px high stacked micro-ticks (1px vertical spacing) in teal-green (`#10B981`, bullish feedgas draw), burnt orange-amber (`#D97706`, congestion/curtailment), and muted gold (`#B49A5A`, floating storage build).
6. **Module 6: Point-in-Time (PIT) Cargo Flow & Revision Lineage DAG (`#1B2128` timeline DAG):**
   - Left-hand hierarchical legend: Green (`Export Terminals & Supply Sources`), Coral-Red (`Chokepoints & EIA/EBB Revision Anomalies`), Blue (`Regasification Hubs & Storage Balances`).
   - Multi-tier vertical/orthogonal flow lines with directional arrowheads quantifying exact Bcf divergences between preliminary physical proxies (satellite thermal flare + AIS draft) and official agency releases.
7. **Module 7: Interactive Anomaly Callout & JSON Provenance Inspector (`65%` `#1B2128` canvas / `35%` `#262D35` inspector):**
   - Left canvas: Stacked filter pills (`HENRY_HUB`, `TTF_ARB`, `BOG_REGIME`, `ETHANE_REJ`, `AIS_DRAFT` in `#CBD5E1`/`#F97316`), amber area sparkline (`#92400E` fill / `#F59E0B` stroke), micro-scatter matrix, and interactive 2px white pill lasso with leader line to floating summary card.
   - Right inspector: `EVENT DETAILS` and `PIT HISTORY` tabs displaying syntax-highlighted JSON provenance (`as_of_utc`, solver inputs, `vector_source_doc`, `dss_fact`) and vintage diffs.
8. **Module 8: Quantitative Alpha Risk & Tail-Probability Multi-Panel Grid (`#F4F5F7` background, `#FFFFFF` cards, `#E2E8F0` borders):**
   - **Panel 1 (Top-Left):** Cumulative Alpha Trajectory line chart (`$/MMBtu`) with glowing coral-pink terminal dot and callout pill (`+2.1779 $/MMBtu`).
   - **Panel 2 (Top-Right):** Live chronological Alpha Trigger & Exit Ledger (`03:20 SABINE_T6 | pullback / invalidation marked`, `03:44 JKM_ARB | depth / slippage / size checked`).
   - **Panel 3 (Middle):** 2.5D Tail Probability Ridge density plot (`-2σ` to `+2σ`) highlighting right-tail strike mass (`P(>STRIKE) 1.81% | IMPLIED x40.1`) with KPI metrics (`SESSIONS`, `TAIL MASS`, `IMPLIED MULT`, `AVG ENTRY`, `BEST HIT`).
   - **Panel 4 (Bottom-Left):** Circular Handoff Chord diagram connecting `SABINE`, `QATAR`, `TTF`, `JKM`, `NIGERIA`, `GORGON` with translucent inter-basin flow ribbons.
   - **Panel 5 (Bottom-Center):** 5D Strategy Lattice wireframe hypercube (`32 VERTICES`, `80 EDGES`, `115° ROTATION`) mapping `Feedgas`, `Freight`, `Weather HDD/CDD`, `Storage`, and `Frac Spread`.
   - **Panel 6 (Bottom-Right):** Force-directed Relationship Graph Simulation (`BEAR CLUSTER` -> `APPROVED / FLOW` -> `CATALYST RING`) with directional probabilities (`P(UP) 0.59`, `P(DOWN) 0.41`, `EDGE +24¢`, `CONFIDENCE 97.0%`).


---

## 7. CRYOGENIC MECHANICAL INTEGRITY, IOWs & ENTERPRISE EBOR/ETRM/RISK ARCHITECTURE

Embed rich domain knowledge, vector-indexed rules, visual representations, and trader risk drilldowns covering every operational and quantitative topic below:

1. **Cryogenic Process Extremes & Mechanical Integrity Lifecycle:**
   - **Operating Envelope:** Liquefaction operates near **`-162°C`** under high pressure; minor parameter deviations risk loss of containment, catastrophic safety/environmental impact, prolonged unplanned downtime, and severe financial loss.
   - **Supply Chain Integrity Stages:** Gas pre-treatment (removal of `H2S`, `CO2`, mercury, and water vapor to prevent cryogenic corrosion/freezing) -> thermodynamic liquefaction unit (refrigeration compressors, heat exchangers, cryogenic piping) -> storage & double-hulled LNG carriers constructed from **`9% nickel steel`** and **austenitic stainless steels** to retain ductility under thermal cycling, pressure variation, and vibration.
   - **Global Scale Context:** Global liquefaction capacity exceeds `490 MTPA` (+`210 MTPA` expansion through 2026), active carrier fleet exceeds `740` vessels (+`300` under construction), requiring standardized lifecycle integrity from concept/design -> commissioning (baseline inspections, Risk-Based Inspection `RBI`, Reliability-Centred Maintenance `RCM`, corrosion management) -> live operations -> ageing asset/OEM obsolescence management.
   - **Materials & Degradation Mechanisms:**
     - *Age-related (gradual):* `CO2` corrosion, `H2S` corrosion, microbiologically influenced corrosion (MIC).
     - *Non-age-related (sudden/insidious):* **Brittle fracture** (below ductile-to-brittle transition temperature), **Liquid Metal Embrittlement (LME)** (trace mercury attacking aluminum heat exchangers or carbon steel), and **Chloride Stress Corrosion Cracking (SCC)** (austenitic stainless steel above `60°C` in chloride-rich environments).
   - **Integrity Operating Windows (IOWs):** Continuous real-time tracking of temperature, pressure, chemical concentration, and flow velocity linked to RBI/IMS maintenance triggers to prevent unplanned train trips before they impact feedgas nominations.
2. **Enterprise Gas-to-Power & Risk Architecture (Aladdin IBOR -> Azure EBOR / SCADA / ETRM Topology):**
   - **Market Clearing & Instruments:** Exchange-traded (`NYMEX/CME` central counterparty) vs. OTC bilateral (`ICE` / voice brokers under `NAESB Base Contract`), physical deals (`30,000 MMBtu/day` at `FGT Zone 3`), embedded derivatives (`Cap`, `Floor`, `Collar`, `Swaption`), and online gas chromatograph BTU/scf composition tracking (`CH4`, `C2H6`, `C3H8`, `CO2`, `N2`).
   - **ETRM & Pipeline Scheduling Protocols:** Front/back-office ETRM (`OpenLink Endur`), Firm Transportation (`FT-1`) reservation vs. usage charges & fuel retention %, NAESB 5-cycle nominations (`Timely`, `Evening`, `Intraday 1/2/3`) via `EDI 807/997/873/874/861` and `AS2` over FERC Order 587 EBBs, capacity allocation logic (`MIN(MDQ, point sub-limit, remaining hydraulic capacity)` with pro-rata firm cuts), VEE metering (`T+3 to T+5` final allocation vs. preliminary SCADA), and imbalance cash-out tiers.
   - **Unified Data Model & Quantitative Risk Models:**
     - Normalized EBOR / PIT entities (`ASSET_NODE_MASTER`, `VIRTUAL_PORTFOLIO`, `CONTRACT_LEDGER`, `NET_LOAD_LIABILITY_LEDGER`, effective-dated `CONTRACT`, append-only `SCHEDULED_FLOW/ALLOCATION`).
     - Parametric/Monte Carlo VaR (`VaR_alpha = Z_alpha * sigma_portfolio * V_0`) vs. Physical Utility Earnings-at-Risk (`EaR = Expected Fuel Cost - f(Delta Commodity Price, Delta Volume Demand)`).
     - **Extreme Value Theory (EVT)** for hurricane tail-risk modeling: Block Maxima via Generalized Extreme Value (`F(x; mu, sigma, xi) = exp{-[1 + xi((x - mu)/sigma)]^(-1/xi)}`) and Peaks Over Threshold (POT) via Generalized Pareto Distribution (`W(y; sigma, xi) = 1 - (1 + xi*y/sigma)^(-1/xi)`).
     - **Weather Derivative Pricing:** Daily `CDD = max(0, T_avg - 65F)`, Ornstein-Uhlenbeck temperature simulation (`dX_t = kappa*(theta_t - X_t)*dt + sigma_t*dW_t`), and capped payout (`Payout = min(Cap, Tick_Size * max(0, Cumulative_CDD - Strike_CDD))`).


---

## 8. RECURSIVE INFERENCE TELEMETRY, OBSERVABILITY & HALLUCINATION BAROMETER

Build recursive runtime checks and autonomous self-healing/diagnostic instrumentation across the inference pipeline to capture, log (in append-only telemetry), and audit all **49 technical inference variables & derived indicators**:

### A. Execution Path, Logits & Sampling Telemetry (Items 1–12)
1. **Live Autoregressive Inference Execution Path:** Runtime hooks, forward-pass invocation records, prefill events, iterative decoding events, execution timestamps.
2. **Complete Per-Step Output-Logit Vectors:** Full vocabulary-sized logits before sampling/decoding, tensor dimensions, token-step IDs (where exposed by runtime; log explicit `RUNTIME_API_CONSTRAINT` if hosted API restricts raw logits and capture all available logprobs/metadata).
3. **Raw Logits & Probability Distributions:** Raw logits, log-softmax probabilities, normalized token probability vectors.
4. **Top-k and Top-p Candidate Sets:** Candidate token IDs, decoded token strings, probability scores, rank positions.
5. **Token Ranks & Log-Probabilities:** Per-token rank, log-probability, selected-token probability.
6. **Sampling Temperature:** Configured temperature, effective sampling temperature, temperature-adjusted probability distributions.
7. **Predictive Entropy:** Shannon entropy of next-token probability distribution (`H = -sum(p_i * log(p_i))`).
8. **Perplexity:** Per-token negative log-likelihood and aggregate perplexity over defined sequences.
9. **Maximum-Probability Confidence:** Top-1 probability, top-1 token identity, probability concentration.
10. **Top-1 / Top-2 Probability Margins:** Highest probability, second-highest probability, absolute and relative margin.
11. **Probability Mass Concentration:** Cumulative top-k probability mass, effective candidate count, distribution concentration.
12. **Candidate-Ranking Permutations:** Token ranking sequences, rank changes, rank reversals, Kendall/Spearman rank correlations.

### B. Internal Layer, Attention, MLP & KV-Cache Telemetry (Items 13–27)
13. **Per-Token Embedding Vectors:** Input embedding tensors, token IDs, embedding dimensions, positional association.
14. **Positional Encoding / RoPE State:** Position IDs, rotary embeddings, cosine/sine components, positional offsets.
15. **Per-Layer Residual-Stream Activations:** Residual tensors before/after attention and MLP sublayers, layer indices.
16. **Pre- and Post-Normalization Hidden States:** LayerNorm / RMSNorm input/output tensors, normalization statistics, tensor shapes.
17. **Attention Query Projections:** `Q` tensors, head dimensions, layer and head indices.
18. **Attention Key Projections:** `K` tensors, sequence positions, head dimensions.
19. **Attention Value Projections:** `V` tensors, head dimensions, token positions.
20. **Per-Head Attention Score Matrices:** Raw attention scores, scaling factors, masking state, score tensor dimensions.
21. **Normalized Attention Weights:** Softmax-normalized weights, layer/head/token indexing.
22. **Attention Output Projections:** Attention output tensors, output projection weights or intermediate results.
23. **MLP Intermediate Activations:** Intermediate feed-forward tensors, neuron dimensions, activation outputs.
24. **Gated Activation Values:** Gate tensors, up-projection tensors, down-projection inputs, activation functions.
25. **Residual Contributions:** Attention residual updates, MLP residual updates, activation deltas.
26. **Final-Layer Hidden Representations:** Final hidden-state tensors, sequence positions, token alignment.
27. **Evolving Key-Value Cache Tensors:** `K/V` tensors, cache indices, sequence positions, dimensions, data types, append/update events.

### C. Hardware, Precision, Sequence & Trace Synchronization (Items 28–37)
28. **Computational Graph Execution Metadata:** Layer IDs, forward-pass IDs, operation names, tensor input/output shapes.
29. **Device Placement:** CPU/GPU device identifiers, tensor residency, transfer events.
30. **Numerical Precision & Quantization:** FP32, FP16, BF16, integer quantization formats, quantization metadata.
31. **Batch & Sequence Dimensions:** Batch size, prompt length, generated-token count, sequence offsets.
32. **Context-Window Occupancy:** Total context tokens, available context capacity, token positions, truncation events.
33. **Token IDs & Tokenizer Mappings:** Input/output token IDs, token strings, tokenizer version, vocabulary mapping.
34. **Prompt-to-Generation Boundaries:** Prompt token range, generation start index, generated-token sequence.
35. **Stop Conditions:** EOS token, stop sequences, maximum token limit, cancellation events.
36. **Inference Timestamps:** Forward-pass timestamps, layer timestamps, token-generation times.
37. **Append-Only Telemetry Preservation & Sync:** Immutable trace IDs, serialized tensor/metadata records, synchronized per-token and per-layer trace IDs.

### D. Derived Drift Indicators, Grounding Alignment & Hallucination Barometer (Items 38–49)
38. **Hidden-State Trajectories:** Layer-wise activation sequences, token-aligned hidden-state vectors.
39. **Representation Drift:** Hidden-state differences, cosine similarity, Euclidean distance, normalized layer-wise deltas.
40. **Attention Redistribution:** Attention-weight differences, per-head entropy, token-level attention shifts.
41. **Logit-Space Directional Changes:** Logit deltas, probability-vector deltas, distribution distances, candidate rank changes.
42. **Competing Candidate Trajectories:** Candidate identities, probabilities, ranks, temporal sequences.
43. **Uncertainty Dynamics:** Entropy sequences, confidence-margin sequences, probability concentration changes.
44. **Prediction-Distribution Divergence:** KL divergence, Jensen-Shannon divergence, total variation distance between successive distributions.
45. **Predictive Entropy & Confidence-Margin Indicators:** Normalized entropy, entropy trend, top-1/top-2 margin change, token-distribution instability, candidate-ranking reversals.
46. **Hidden-Representation & Attention-Pattern Variation Indicators:** Layer-wise cosine distance, vector norms, activation displacement, head-wise entropy changes.
47. **Context-Evidence Alignment & Factual-Grounding Consistency:** Token-level context correspondence, retrieved evidence relevance, citation alignment, claim extraction, contradiction detection, external verification labels.
48. **Controlled Prompt-Perturbation Sensitivity:** Prediction changes under paraphrase, evidence removal, context reordering, controlled substitutions.
49. **Provenance Separation & Observable Directional Hallucination Barometer:** Strictly separate raw runtime measurements from calculated statistics and heuristic scores; do NOT treat internal confidence/activations as proof of factual correctness; emit temporally resolved inference-state representations and interpretable directional indicators (`uncertainty trends`, `prediction instability`, `unsupported-inference indicators`, `representation drift`, `evidence divergence`) into an **Observable Directional Hallucination Barometer** panel.

---

## 9. MANDATORY VERIFICATION GATES

Before declaring completion, the agent MUST execute and pass all checks with exit code `0`:
1. **Zero-Stub & Anti-Hedge Lint:** Scan all modified/created files to confirm zero banned stub tokens (`TODO`, `FIXME`, `NotImplementedError`, dummy returns, or fake numbers).
2. **Ingestion & Reconciliation Proof:** Run `pipeline/free_fundamental_ingestor.py` and `engine/reconcile_10_contracts.py --as-of <UTC_NOW>`, proving raw SHA-256 artifacts on disk and reconciled fundamental valuations across all 10 contracts (`NG`, `MNG`, `LNG`, `GPF`, `TFM`, `TTE`, `M`, `JKM`, `WAH`, `B`).
3. **API & Frontend Verification:** Verify `/api/v1/alpha-visuals/latest` returns valid JSON with non-null `as_of_utc` and `vector_source_doc` citations, verify the Cloudflare Workers AI cost governor enforces the `<$5.00/mo` budget ceiling, and run `.venv/bin/pytest tests/ -q` plus headless browser checks across all 8 visualization modules and 5 tooltip archetypes.
