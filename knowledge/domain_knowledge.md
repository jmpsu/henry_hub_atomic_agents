# LNG Domain Knowledge Base

This corpus is the retrieval source for trader drilldowns. It records physical
operating envelopes, commercial identities, and risk formulas. It does not carry
market prices; every price is read from a point-in-time observation.

## Cryogenic containment and boil-off

LNG is stored at approximately -162°C at atmospheric pressure.
A membrane or Moss containment system limits heat ingress; the resulting boil-off
gas is either burned in the ship's engines, reliquefied, or returned to the
cargo. The cargo energy available at discharge is the loaded energy minus the
boil-off energy lost on the voyage.

The boil-off identity used by the desk is:

    BOG_lost = cargo_mmbtu * (1 - (1 - bog_rate_per_day) ** voyage_days_laden)
    delivered_mmbtu = cargo_mmbtu - BOG_lost

A cargo loaded beyond the tank filling limit is not a valid cargo. The loading
limit and the nominal tank volume are observed inputs, never assumed.

## Cargo and netback identity

One cubic metre of LNG converts to MMBtu using the observed gross heating value
and density. The desk never substitutes a default calorific value.

    cargo_mmbtu = cargo_nominal_m3 * loading_pct * mmbtu_per_m3
    feedgas_mmbtu = cargo_mmbtu * feedgas_multiplier
    FOB_USGC = feedgas_multiplier * HH + tolling
    DES = FOB_USGC + total_freight / delivered_mmbtu
    netback = destination_price - DES - regas

Freight is bottom-up:

    charter = charter_rate_usd_day * (ballast_days + laden_days)
    bunker = bunker_burn_mt_day * bunker_price_usd_mt * voyage_days
    canal = canal_fee_roundtrip_usd
    port = port_charges_roundtrip_usd
    total_freight = charter + bunker + canal + port + BOG_lost * FOB_USGC

The BOG term values lost cargo at the FOB price because the lost molecules would
otherwise have been sold at the loading port.

## Liquefaction and upstream interfaces

Feed gas is pre-treated before liquefaction. Acid-gas removal strips carbon
dioxide and hydrogen sulphide, dehydration removes water vapour, mercury guard
beds remove trace mercury, and heavier hydrocarbons are fractionated out. A
mercury slip is not a minor impurity: it can amalgamate with aluminium plate-fin
exchangers, while a cold carbon-steel surface exposed to mercury can suffer
liquid metal embrittlement (LME). Water or CO2 carry-over can freeze and plug
cold boxes, and H2S carry-over poisons catalysts and creates toxic exposure.


A liquefaction train earns a tolling fee for converting feedgas into LNG. The
commercial boundary is the tolling fee, not an allocated liquefaction margin.
Upstream basin economics belong to the upstream contract: associated gas from
the Permian is valued from basin production, pipeline egress, and tariff data.
When those inputs are absent the Waha fundamental is PIT_MISSING; the market
basis is displayed but is never relabeled as a bottom-up cost.

The Henry Hub contract fundamental requires a CONUS dry-gas supply stack matched
to power burn, industrial demand, residential/commercial demand, storage, and
net exports. A forward quote is a market input. It is not a substitute for that
stack.

## Chokepoints and voyage feasibility

The voyage model uses observed distance, laden days, ballast days, canal fees,
port charges, and canal draft or slot constraints. A route is feasible only if
the observed vessel and canal constraints are satisfied. Draft restrictions,
lock outages, and congestion change the effective voyage time and therefore the
freight unit. The map module must show the constraint status rather than a
synthetic transit time.

## Cross-market basis and curve mechanics

The same molecule has different locations and units:

    TTF_EUR_MWh = DES_USD_MMBtu * 3.41214 / EURUSD
    NBP_GBP_therm = DES_USD_MMBtu / 10 / GBPUSD
    JKM_USD_MMBtu = DES_USD_MMBtu

A location spread is the destination price minus the delivered cost. A calendar
spread is the winter price minus the summer price. Contango exists when the
winter price exceeds summer; backwardation exists when summer exceeds winter.
The regime label is computed from the fundamental curve, not from a fixed text
template.

## Point-in-time discipline

Every observation carries published_at, available_at, retrieved_at, source_url,
and an artifact SHA-256. A valuation may use only observations whose
available_at is less than or equal to the valuation timestamp. A later revision
is a new observation, never an overwrite. When a required field is absent, the
desk records ACCESS_CONSTRAINT or PIT_MISSING and renders a badge. It never
backfills a value from a vendor proxy.

## EBOR, ETRM, and enterprise risk

The enterprise risk grid separates:

1. Market risk: mark-to-market, curve shifts, basis, and FX.
2. Credit risk: counterparty exposure, collateral, and settlement limits.
3. Liquidity risk: margin calls, collateral headroom, and cargo financing.
4. Operational risk: terminal outage, vessel delay, canal restriction, and
   cargo quality.
5. Model risk: PIT gaps, stale inputs, solver version drift, and ungrounded
   inference.
6. Portfolio risk: concentration by basin, destination, counterparty, and
   tenor.

The Value-at-Risk identity is a loss quantile of the portfolio P&L
distribution. Expected Shortfall is the mean loss conditional on exceeding that
quantile. Both are computed from observed return or scenario data. When the
history is insufficient, the panel reports DATA_INSUFFICIENT rather than a
fabricated VaR.

Hedge effectiveness compares the change in the hedged position with the change
in the exposure. A hedge ratio is the regression slope of exposure returns on
hedge returns; it is not a fixed assumption.

## Inference guardrails

Tooltips are inference, not measurement. Every tooltip names its archetype,
cites retrieved evidence, and separates numeric claims from retrieved values.
An unsupported numeric claim raises hallucination risk. A missing telemetry
field is marked RUNTIME_API_CONSTRAINT, never filled with a placeholder. The
five archetypes are:

A. Physical bottleneck: feedgas, terminal utilization, loading queue.
B. Commercial arbitrage: SRMC, LRMC, FOB, DES, netback.
C. Upstream basin: production, rigs, associated gas, Waha egress.
D. Shipping and storage: charter, floating storage, contango, boil-off.
E. PIT and revisions: vintage, revision, stale data, backtest attribution.

## Global liquefaction and fleet scale

Global liquefaction capacity exceeds 490 MTPA, with roughly 210 MTPA of
additional capacity under construction or commissioning through 2026. The
active LNG carrier fleet exceeds 740 vessels, with more than 300 vessels on
order or under construction. Those totals matter because a single 174,000 m3
cargo is about 3.87 trillion Btu: a 1 MTPA train is roughly 48 cargoes a year,
and a 300-vessel orderbook is a multi-year shipyard and charter-market
constraint, not a spot availability signal. Capacity, utilization, and
orderbook data must be read together; nameplate MTPA is not send-out.

## Containment materials and structural integrity

Cryogenic containment is a damage-mechanism problem before it is a price
problem. A membrane tank uses a stainless-steel primary barrier (304L/316L or a
GTT Mark III corrugated membrane), a secondary barrier, and insulation. A NO96
system uses Invar strakes and plywood/perlite boxes. A Moss tank is a
self-supporting aluminium sphere with a partial secondary barrier. 9% nickel steel
(ASTM A553 Type I) is used for land tanks and some ship structures because its
toughness remains adequate at LNG temperature; austenitic stainless steel is used
where thermal cycling demands retained ductility; 36-percent nickel
Invar is used where a very low expansion coefficient is required. Aluminium
5083 remains common for Moss spheres and secondary structures.

Every containment design has a cooldown and warm-up envelope. Exceeding the
design gradient causes thermal stress, restraint loads, and fatigue at
penetrations, pump columns, and dome penetrations. Sloshing loads matter at
partial fill; the loading limit and filling-limit envelope are therefore
operational constraints, not commercial preferences. Structural integrity is
verified through design review, weld qualification, non-destructive examination,
leak testing, commissioning, and in-service inspection.

## Cryogenic equipment and asset integrity

Cryogenic pumps, BOG compressors, reliquefaction units, heat exchangers, valves,
instrumentation, relief systems, fire-and-gas detection, emergency shutdown
(ESD) systems, and hazardous-area electrical equipment form the availability
chain. Damage mechanisms include corrosion under insulation, Chloride Stress Corrosion Cracking (SCC)
of austenitic stainless steel above 60C in chloride-rich service, erosion,
vibration, cavitation, seal failure, bearing wear, thermal
fatigue, microbiologically influenced corrosion (MIC), and Brittle fracture below
the ductile-to-brittle transition temperature. A cryogenic spill can embrittle
structural steel and contract the
foundation; a release inside an enclosed space can displace oxygen and create an
asphyxiation hazard. Trace mercury in feed gas can attack aluminium heat
exchangers and cause Liquid Metal Embrittlement (LME) of carbon steel, so mercury
guard beds and post-bed monitoring are integrity controls, not optional
polishing.

Integrity management uses corrosion loops, damage-mechanism reviews,
Risk-Based Inspection (RBI) per API 580/581, Reliability-Centred Maintenance (RCM),
corrosion management, thickness monitoring, non-destructive inspection,
hydrostatic or pneumatic testing, fitness-for-service assessment (API 579),
remaining-life calculation, repair design (ASME PCC-2), management of change
(MOC), and ageing-asset/OEM obsolescence planning. Integrity Operating Windows (IOWs)
define the operating envelope for tank pressure, annular-space nitrogen pressure, vacuum,
cargo density stratification, BOG compressor suction, relief-valve availability,
cooldown rate, warm-up rate, heel, chemical concentration (chloride, mercury,
H2S, CO2), and flow velocity. An IOW excursion is an operational risk event even
when no immediate leak is visible.

## LNG hazard scenarios and process safety

The credible hazard set includes rapid phase transition (RPT), vapour-cloud
dispersion, cryogenic spill, pool fire, jet fire, flash fire, confined-space
asphyxiation, rollover and stratification, overpressure, BLEVE of a pressurized
vessel, and toxic exposure from mercury or hydrogen sulphide in feed gas. LNG
itself is not corrosive or toxic, but its cold, its vapour, and its asphyxiation
potential are the hazards. Inert gas, purging, gas-freeing, cooldown, and
warm-up procedures are safety-critical.

Process-safety management uses HAZID, HAZOP, LOPA, SIL assignment under
IEC 61511, cause-and-effect matrices, alarm rationalization, relief and flare
sizing, overpressure protection, safety instrumented functions, permit-to-work,
isolation, confined-space entry, hot-work control, simultaneous operations
(SIMOPS), and emergency response. A terminal outage or ESD is a supply event:
the commercial model must show the lost feedgas and the cargo delay rather than
smooth them away.

## Codes, standards, and regulatory envelopes

The operating envelope is set by NFPA 59A and 49 CFR Part 193 in the United
States, EN 1473 and ISO 16903 internationally, API 620/625 and ASME BPVC for
storage and pressure equipment, BS EN 14620 for land tanks, and 33 CFR Part 127
for US waterfront facilities. Shipboard practice follows the IGC and IGF Codes,
SOLAS, MARPOL, the ISM and ISPS Codes, SIGTTO guidance, and OCIMF SIRE/TSG
vetting. A permit, certificate, or class notation is a hard constraint: a cargo
that cannot be discharged at a compliant terminal is not deliverable.

## Enterprise risk architecture

EBOR (enterprise business operating risk) is the top-level risk view. In a
BlackRock Aladdin IBOR topology, positions and valuations are mastered in
the investment book of record, then published to an Azure EBOR that joins
SCADA/historian operating state, CMMS maintenance and inspection records, GIS
and chokepoint data, market-data curves, and treasury FX and collateral. The
same topology is implemented commercially in OpenLink Endur: front-office deal
capture, middle-office valuation and risk, and back-office settlement share one
effective-dated contract identity. It
consumes ETRM positions and valuations, ERP contract and credit data, SCADA and
historian operating data, CMMS maintenance and inspection records, GIS and
chokepoint data, market-data curves, and treasury FX and collateral. The
architecture must preserve one identity for each contract, cargo, vessel,
terminal, counterparty, and limit. ETRM is the system of record for trades and
mark-to-market; ERP is the system of record for invoices, counterparties, and
collateral; SCADA is the system of record for physical operating state; the
historian is the append-only time-series record. A risk number that cannot be
traced to these systems is a model output, not a fact.

Risk domains are market, credit, liquidity, operational, model, and portfolio
risk. Cyber risk crosses all six: unauthorised ETRM changes, spoofed market data,
SCADA manipulation, ransomware, and third-party data compromise. Controls
include segregation of duties, limit hierarchies, kill switches, immutable
audit logs, reconciliation, model validation, and independent backtesting.

Market instruments include exchange-traded NYMEX/CME futures cleared through a
central counterparty, OTC bilateral ICE or voice-brokered deals under the NAESB
Base Contract, physical deals such as 30,000 MMBtu/day at FGT Zone 3, and
embedded derivatives: caps, floors, collars, and swaptions. An online gas
chromatograph measures BTU/scf and composition (CH4, C2H6, C3H8, CO2, N2); the
heating value and component limits are contract-quality terms, not optional
metadata. The normalized model keeps ASSET_NODE_MASTER, VIRTUAL_PORTFOLIO,
CONTRACT_LEDGER, and NET_LOAD_LIABILITY_LEDGER as effective-dated entities,
with CONTRACT effective-dated and SCHEDULED_FLOW/ALLOCATION append-only.

## Quantitative risk and weather

Parametric Value-at-Risk is VaR_alpha = Z_alpha * sigma_portfolio * V_0, where
Z_alpha is the standard-normal quantile, sigma_portfolio is the portfolio
return volatility, and V_0 is position value. Monte Carlo VaR simulates the
joint risk-factor distribution and revalues the portfolio on every path;
filtered historical simulation combines historical residuals with a volatility
filter. Physical Utility Earnings-at-Risk is EaR = Expected Fuel Cost -
f(Delta Commodity Price, Delta Volume Demand), so it is a cash-flow quantile,
not a trading-P&L quantile. Value-at-Risk is a loss quantile of the portfolio
P&L distribution; Expected
Shortfall (CVaR) is the mean loss beyond that quantile. Earnings-at-Risk applies
the same logic to cash flow. Historical simulation, variance-covariance, Monte
Carlo, and filtered historical simulation are different estimators, not
different truths. Extreme Value Theory (EVT) fits a Generalized Pareto Distribution (GPD)
to threshold exceedances; block maxima use the Generalized Extreme Value (GEV)
distribution with Gumbel, Frechet, or Weibull families. For threshold u, excess y = x - u > 0, scale beta > 0, and shape xi,
the GPD survival function is

    P(X > u + y | X > u) = (1 + xi * y / beta)^(-1/xi),  1 + xi * y / beta > 0.

The GEV distribution for block maxima z with location mu, scale sigma > 0, and
shape xi is

    F(z) = exp(-(1 + xi * (z - mu) / sigma)^(-1/xi)),  1 + xi * (z - mu) / sigma > 0.

A tail quantile at probability p is obtained by inverting the fitted survival
function; the expected shortfall is the mean of the fitted tail beyond that
quantile. Copulas model tail dependence between gas, power, freight, FX, and
weather. Mean-reverting prices use the Ornstein-Uhlenbeck process

    dX_t = theta * (mu - X_t) * dt + sigma * dW_t,

whose exact discrete step is

    X_(t+dt) = mu + (X_t - mu) * exp(-theta * dt)
               + sigma * sqrt((1 - exp(-2 * theta * dt)) / (2 * theta)) * Z,

with Z standard normal. Seasonal curves use deterministic seasonality plus
stochastic residuals.

Weather derivatives settle on HDD and CDD indices:

    HDD_t = max(0, 65F - T_t),  CDD_t = max(0, T_t - 65F),
    Payout = notional * max(0, sum(CDD_t) - strike) * tick_size,
and a capped contract pays min(Cap, Tick_Size * max(0, Cumulative_CDD -
Strike_CDD)). The cap is a contractual maximum, not a model assumption; the
strike, tick, notional, cap, and settlement station must all be named before a
payout is calculated.

A gas position is exposed to weather through power burn, residential/commercial
demand, and storage. Spark spread is power price minus gas price times heat
rate; clean spark adds carbon cost; dark spread is the coal equivalent. Basis
risk is the residual between a hedge instrument and the physical exposure.
Backtests use Kupiec and Christoffersen tests; a model that fails coverage or
independence is rejected, not recalibrated to pass. Value-at-Risk is the loss
quantile of trading P&L; Earnings-at-Risk applies the same quantile to cash
flow, so a VaR number cannot be substituted for an EaR number without restating
the underlying distribution.

## Gas scheduling and settlement mechanics

NAESB WGQ standards define the NAESB 5-cycle nomination schedule: Timely,
Evening, Intraday 1 (ID1), Intraday 2 (ID2), and Intraday 3 (ID3). Each cycle has a
nomination deadline, a confirmation deadline, and an scheduled-quantity
publication. A nomination is not a delivery: the pipeline confirms it, schedules
it, and then measures actual flow.

Electronic data interchange uses EDI 807 (Request for Service), EDI 997
(Functional Acknowledgment), EDI 873 (Response to Request for Service), EDI 874
(Nomination), and EDI 861 (Invoice). AS2 is the secure transport used by many
pipeline electronic bulletin boards. FERC Order 587 requires interstate
pipelines to post capacity, scheduled quantities, and curtailment information on
their EBBs. FT-1 is a firm transportation rate schedule; firm shippers have a
contract demand, a reservation charge, a commodity charge, and a fuel-retention
percentage, while interruptible shippers bear curtailment risk. Capacity
allocation is MIN(MDQ, point sub-limit, remaining hydraulic capacity), with
pro-rata cuts to firm shippers when nominations exceed available capacity;
MDQ is maximum daily quantity, not a guarantee of gas supply.

Meter data passes through validation, editing, and estimation (VEE). A common
settlement calendar validates daily meters by T+3 and estimated or edited
volumes by T+5, with later corrections posted as revision events rather than
overwriting the original vintage. An imbalance is the difference between
scheduled and actual quantity; cash-out settles it at a published index or a
penalty rate, and the cash-out tier must be cited before it is used in a P&L.

## Contracts, shipping, and commercial mechanics

An SPA fixes delivery basis (FOB, DES, or delivered-ex-ship), quantity tolerance,
quality, laytime, demurrage, force majeure, destination restrictions, diversion
rights, price review, governing law, and arbitration. A master SPA or MSPA
provides the umbrella terms; a confirmation supplies the cargo-specific terms.
A tolling agreement (TOA) fixes capacity, feedgas, and fee. Incoterms allocate
transport, risk, and cost but do not override the SPA.

Voyage economics use charterparty or COA terms, laycan, notice of readiness,
load and discharge rates, demurrage, heel, boil-off, reliquefaction, and
weather routing. Vessel vetting includes SIRE, TSG compatibility, crew
competence, and port-state control history. Fuel choices include VLSFO, MGO,
LNG dual-fuel, and methanol; methane slip, EEXI, CII, EU ETS, and FuelEU
obligations change the effective voyage cost. Floating storage is a contango
trade only when the forward spread exceeds the charter, boil-off, and
re-delivery cost.

## Environmental and geopolitical constraints

Environmental constraints include GHG and methane emissions, CO2 from
combustion, NOx and SOx, ballast-water management, produced-water and spill
risk, and permit conditions. Methane slip from dual-fuel and Otto-cycle engines
is a material emissions source. Geopolitical constraints include chokepoints,
sanctions, export licences, tariffs, destination restrictions, price caps, and
security-of-supply policy. A sanctioned cargo or a blocked chokepoint is a
physical and legal constraint, not a price assumption.

## Integrity lifecycle visual

    design -> procurement -> fabrication -> commissioning -> cooldown
      -> operations (IOW monitoring) -> inspection / NDT -> fitness-for-service
      -> repair or turnaround -> life extension or decommissioning

At each stage the evidence record must name the asset, the damage mechanism, the
inspection or test, the acceptance criterion, the result, and the accountable
role. A missing inspection is an open risk item; it is never rendered as a pass.
