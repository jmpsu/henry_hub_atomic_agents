# LNG DSS VPS Runbook

Production for `https://markets.joeysvault.app` runs entirely on the VPS. The
Dell laptop is not a runtime dependency: it is not required to be powered on,
connected, running a collector, serving an API, or holding a tunnel.

## Production topology

```text
browser
  -> Cloudflare edge / Worker (markets.joeysvault.app)
  -> Cloudflare Tunnel (cloudflared-ollama-coding.service)
  -> 127.0.0.1:8099 (lng_dss.service, uvicorn)
  -> data/lng_pit_fundamentals.db (PIT observations, artifacts, valuations)
```

A systemd timer refreshes the PIT database and the API cache every six hours.
Cloudflare Workers AI supplies optional narrative/tooltip inference through the
existing AI Gateway; the quantitative solve is deterministic Python and does not
depend on a model call.

## Installed units

| Unit | Role |
| --- | --- |
| `lng_dss.service` | FastAPI/uvicorn API on `127.0.0.1:8099` |
| `lng_dss_refresh.timer` | Runs `lng_dss_refresh.service` at `00,06,12,18:05 UTC` |
| `lng_dss_refresh.service` | One-shot collect, archive, solve, cache, publish |
| `cloudflared-ollama-coding.service` | Existing Cloudflare Tunnel ingress |

Both LNG units are enabled at boot. The refresh service is `Type=oneshot`,
`Persistent=true`, and retries nothing by itself; a failed run leaves the last
successful API payload in place and is visible in the journal.

## Health and status

```bash
systemctl status lng_dss.service --no-pager
systemctl status lng_dss_refresh.timer --no-pager
systemctl list-timers lng_dss_refresh.timer --no-pager
curl -fsS http://127.0.0.1:8099/healthz | python3 -m json.tool
journalctl -u lng_dss.service -n 100 --no-pager
journalctl -u lng_dss_refresh.service -n 100 --no-pager
```

`/healthz` reports the database valuation count, knowledge chunk count, and the
Workers AI monthly cost governor. The governor must remain `within_target` and
`within_hard_cap` (hard cap `$4.99/month`).

## Manual refresh

```bash
cd /root/henry_hub_atomic_agents
.venv/bin/python scripts/run_scheduled_refresh.py --base-url http://127.0.0.1:8099
```

The script runs the 22-input free-source collector, writes SHA-256 artifacts,
reconciles the ten contract roots, persists valuations, warms tooltips, and
publishes the API cache. Exit code `0` means the refresh reached `complete`; the
payload and `ingestion_report.json` still surface any inputs documented as
missing. A non-zero exit code is a failed or timed-out refresh.

The latest successful run is identified by `run_id` and `as_of_utc` in
`/api/v1/alpha-visuals/latest`. Never edit `data/lng_pit_fundamentals.db`,
`ingestion_report.json`, `valuation_report.json`, or `publish_manifest.json` by
hand.

## Verification

```bash
cd /root/henry_hub_atomic_agents
.venv/bin/pytest tests/ -q
.venv/bin/python scripts/verify_lng_dss_ui.py \
  https://markets.joeysvault.app --timeout 30 --max-age-minutes 60 \
  --shots runtime/evidence/live
```

The headless verifier must print `RESULT PASS` with `failed=0`. It checks all
eight visualization modules, all five tooltip archetypes, the provenance drawer,
the published PIT payload, and browser console/exception cleanliness.

Minimum public API gate:

```bash
curl -fsS https://markets.joeysvault.app/api/v1/alpha-visuals/latest \
  | python3 -c 'import json,sys; p=json.load(sys.stdin); print(p["run_id"], p["as_of_utc"], len(p["contracts"]), len(p["inputs"]))'
```

Expected: a `run_<32 hex>` id, a non-null `as_of_utc`, `20` contract rows
(two seasons for each of ten roots), and `22` inputs.

## Point-in-time and missing-data policy

Every observation carries `available_at`; a solve only uses rows where
`available_at <= as_of_utc`. Market quotes are inputs to the alpha calculation
and are never relabelled as a bottom-up fundamental.

The ten roots are always reconciled into the payload. Seven currently produce a
numeric bottom-up fundamental (`MNG`, `LNG`, `GPF`, `TFM`, `TTE`, `M`, `JKM`).
Three roots are explicitly `PIT_MISSING` because the free-source set does not
contain the inputs their documented fundamental requires:

- `NG`: no free CONUS basin breakeven-cost or completion series, so the
  power/storage balance cannot be converted into a marginal-cost stack.
- `WAH`: no free Permian associated-gas ratio or interstate feedgas tariff, so
  the basin netback cannot be built.
- `B`: no free observed oil-indexed LNG slope or crude-quality/freight netback.

These are not stubs and not synthetic proxies. Each row carries a
`missing_inputs` reason and the UI displays it. The market price remains visible;
`alpha_spread_mmbtu` stays `null` rather than being fabricated.

## Recovery

1. If `/healthz` fails, inspect `journalctl -u lng_dss.service` and restart with
   `systemctl restart lng_dss.service`.
2. If the timer is inactive, run `systemctl enable --now lng_dss_refresh.timer`.
3. If a refresh fails, keep the service running and re-run the manual refresh
   after fixing the upstream source. The previous published payload remains
   served until a new run succeeds.
4. If the public URL fails while local health passes, inspect
   `systemctl status cloudflared-ollama-coding.service` and the tunnel ingress.
   The origin must remain `http://127.0.0.1:8099`.
5. Never restore the laptop as the origin to work around a VPS problem. Fix the
   VPS unit or tunnel instead.

## Optional laptop client

`RUN_ON_LAPTOP.sh` is now an optional administration and verification client.
Its default `verify` mode only reads the public API and HTML; it installs no
service, starts no collector, and creates no tunnel. `dev` mode creates a local
checkout and virtual environment for development only; it is never the
production origin.
