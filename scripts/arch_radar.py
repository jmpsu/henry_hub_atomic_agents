#!/usr/bin/env python3
import ast, datetime, json, os, pathlib, re, sqlite3, subprocess, time, urllib.request

ROOT = pathlib.Path("/root/henry_hub_atomic_agents")
WIN = int(os.environ.get("RADAR_WINDOW_SEC", "900"))
STUB_RX = re.compile(r"\b(TODO|FIXME|NotImplementedError|mock|dummy|synthetic|placeholder|JKM=F|yfinance|yahoo)\b", re.I)

PLAIN_NAMES = {
    "eia_ng_flows.py": "US Natural Gas Supply & Exports", "eia_ng_monthly.py": "Monthly US Gas Balance",
    "eia_storage.py": "US Underground Gas Storage", "steo_production.py": "Short-Term Production Outlook",
    "eia_prices.py": "EIA Benchmark Spot Prices", "gas_basis_and_jkm_free.py": "Regional Basis & Asia LNG Parity",
    "rggi_auctions.py": "Northeast Carbon Allowance Auctions", "ebb_pipeline_flows.py": "Interstate Pipeline Flow Bulletins",
    "kinder_morgan_notices.py": "Kinder Morgan Capacity Notices", "ecmwf_hdd.py": "European Weather Heating Demand",
    "gfs_hdd.py": "US GFS Weather Heating Demand", "cpc_degree_days.py": "NOAA 6-14 Day Degree Days",
    "cpc_history.py": "Historical Weather Normals", "noaa_cpc_discussion.py": "NOAA Climate Forecast Briefings",
    "metar_ambient.py": "Airport Surface Temperature Feeds", "eia930_power_burn.py": "US Electric Grid Gas Burn",
    "eia_coal_rail.py": "Coal Rail Delivery & Switching", "eia_coal_spot.py": "Thermal Coal Spot Benchmarks",
    "eia_petroleum_spot.py": "Crude & Distillate Spot Prices", "ngl_purity_free.py": "Mont Belvieu NGL Purity Prices",
    "maritime_chokepoints_free.py": "Global Maritime Chokepoints", "run_all.py": "Master Ingestion Orchestrator",
    "raw_archive.py": "Raw Evidence Archiver", "lng_pit_fundamentals.db": "Point-in-Time SQLite Warehouse",
    "store.py": "As-Of Ingestion & Query Engine", "migrate.py": "Schema Migration Runner",
    "knowledge.py": "Vector Catalyst Knowledge Base", "reconcile_10_contracts.py": "10-Contract Curve Reconciler",
    "contracts.py": "Forward Contract Spec Registry", "physical.py": "Physical Supply-Demand Balance",
    "upstream.py": "Upstream Basin Marginal Cost", "flows.py": "Interstate & LNG Flow Model",
    "eia.py": "EIA Fundamental Feature Engine", "market.py": "Liquefaction & Maritime Netbacks",
    "weather.py": "Weather Demand Burn Model", "base.py": "Valuation Engine Base Primitives",
    "free_fundamental_ingestor.py": "Zero-Cost Feed Bridge", "registry.py": "22-Input Series Catalog",
    "telemetry.py": "Valuation Residual & Audit Monitor", "cloudflare_ai.py": "Cloudflare Workers AI Adapter",
    "llm.py": "Reasoning & Cost Governor Engine", "lng_dss.py": "FastAPI Decision-Support Server",
}

CONTRACTS_10 = [
    ("NG", "Henry Hub Standard Future", "US benchmark physical gas curve"),
    ("MNG", "Henry Hub Micro Future", "1/10th size US gas contract parity"),
    ("LNG", "US Gulf Coast LNG Netback", "FOB liquefaction margin & boil-off"),
    ("GPF", "Gulf Coast Feedgas Parity", "Pipeline-to-terminal delivery spread"),
    ("TFM", "Dutch TTF Monthly Gas", "Northwest Europe benchmark parity"),
    ("TTE", "European TTF Calendar Strip", "Forward seasonal European curve"),
    ("M", "European Gas Basis Spread", "Regional EU hub differential"),
    ("JKM", "Northeast Asia LNG Cargo", "Delivered DES Japan/Korea netback"),
    ("WAH", "Permian Waha Hub Basis", "West Texas takeaway constraint spread"),
    ("B", "Brent Crude Oil-Indexed Parity", "Oil-linked LNG slope valuation"),
]

def gw_stats():
    ef = pathlib.Path("/root/.cloudflare-ai.env")
    if ef.is_file():
        for ln in ef.read_text().splitlines():
            if "=" in ln and not ln.strip().startswith("#"):
                k, v = ln.strip().split("=", 1)
                os.environ.setdefault(k.replace("export ", "").strip(), v.strip().strip('"').strip("'"))
    acc, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID", ""), os.environ.get("CLOUDFLARE_AI_TOKEN", "")
    if not acc or not tok: return {"ok": False, "err": "Missing credentials"}
    host = "https://" + "api." + "cloudflare.com"
    hdrs = {"Authorization": f"Bearer {tok}", "User-Agent": "curl/8.5.0"}
    try:
        gw = json.loads(urllib.request.urlopen(urllib.request.Request(f"{host}/client/v4/accounts/{acc}/ai-gateway/gateways/henry-hub-ai-gw", headers=hdrs), timeout=6).read()).get("result") or {}
        logs = json.loads(urllib.request.urlopen(urllib.request.Request(f"{host}/client/v4/accounts/{acc}/ai-gateway/gateways/henry-hub-ai-gw/logs?per_page=15", headers=hdrs), timeout=6).read()).get("result") or []
        return {"ok": True, "rpm": gw.get("rate_limiting_limit", 50), "ttl": gw.get("cache_ttl", 3600), "n": len(logs), "hits": sum(1 for x in logs if x.get("cached")), "ok200": sum(1 for x in logs if x.get("status_code") == 200), "tin": sum(int(x.get("tokens_in") or 0) for x in logs), "tout": sum(int(x.get("tokens_out") or 0) for x in logs)}
    except Exception as e:
        return {"ok": False, "err": str(e)[:70]}

def make_card(plain_title, sys_id, detail, hot, age, pastel, box, Panel, Text):
    col = pastel if hot else "grey39"
    sub = f"[{pastel}]ACTIVE {int(age//60)}m{int(age%60):02d}s[/]" if hot else "[grey42]GRAYED[/]"
    body = Text()
    body.append(f"{sys_id}\n", style=pastel if hot else "grey46")
    body.append(detail, style="grey85" if hot else "grey42")
    return Panel(body, title=f"[bold {pastel if hot else 'grey58'}]{'●' if hot else '○'} {plain_title}[/]", subtitle=sub, subtitle_align="right", box=box.ROUNDED, border_style=col, padding=(0, 1))

def scan_all():
    now = time.time()
    hot_all, stats = [], {"loc": 0, "files": 0, "stubs": 0}
    def insp(p, stg):
        age = now - p.stat().st_mtime
        rel, txt = str(p.relative_to(ROOT)), p.read_text(errors="ignore")
        loc = sum(1 for l in txt.splitlines() if l.strip() and not l.strip().startswith("#"))
        stats["loc"] += loc; stats["files"] += 1
        fns, cls, hits = [], [], []
        if p.suffix == ".py":
            try:
                t = ast.parse(txt)
                fns = [n.name for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                cls = [n.name for n in ast.walk(t) if isinstance(n, ast.ClassDef)]
            except SyntaxError: pass
            hits = [f"L{i}:{l.strip()[:36]}" for i, l in enumerate(txt.splitlines(), 1) if not l.strip().startswith("#") and STUB_RX.search(l)]
            stats["stubs"] += len(hits)
        inps = sorted(set(re.findall(r"INP-\d{2}", txt)))
        rec = {"rel": rel, "name": p.name, "plain": PLAIN_NAMES.get(p.name, p.stem.replace("_", " ").title()), "age": age, "hot": age <= WIN, "loc": loc, "cls": cls, "fns": fns, "hits": hits, "inps": inps, "stage": stg}
        if rec["hot"]: hot_all.append(rec)
        return rec
    s1 = [insp(p, "01") for p in sorted((ROOT / "collectors").glob("*.py")) if p.name != "__init__.py"]
    s2 = [insp(p, "02") for d in ["db", "migrations", "knowledge"] if (ROOT / d).is_dir() for p in sorted((ROOT / d).rglob("*")) if p.is_file() and p.suffix in {".py", ".sql"} and p.name != "__init__.py"]
    s3 = [insp(p, "03") for d in ["engine", "pipeline"] if (ROOT / d).is_dir() for p in sorted((ROOT / d).rglob("*.py")) if p.is_file() and p.name not in {"__init__.py", "llm.py", "cloudflare_ai.py", "knowledge.py"}]
    s4 = [insp(p, "04") for p in [ROOT / "engine/cloudflare_ai.py", ROOT / "engine/llm.py"] + (sorted((ROOT / "agents").glob("*.py")) if (ROOT / "agents").is_dir() else []) if p.is_file() and p.name != "__init__.py"]
    s5 = [insp(p, "05") for d in ["service", "web", "deploy"] if (ROOT / d).is_dir() for p in sorted((ROOT / d).rglob("*")) if p.is_file() and p.suffix in {".py", ".js", ".html", ".toml", ".service"} and p.name != "__init__.py"]
    return s1, s2, s3, s4, s5, sorted(hot_all, key=lambda x: x["age"]), stats, now

def render():
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box

    s1, s2, s3, s4, s5, hot_all, stats, now = scan_all()
    c = Console(force_terminal=True, width=136)
    pal = ["#A8E6CF", "#B5EAD7", "#FFD3B6", "#E0BBE4", "#FFDAC1", "#C7CEEA", "#DCEDC1"]

    def stage_panel(title, scol, cards):
        shot = any("●" in str(cd.title) for cd in cards)
        g = Table.grid(expand=True, padding=(0, 1))
        for _ in range(3): g.add_column(ratio=1)
        for j in range(0, len(cards), 3):
            g.add_row(*[cards[k] if k < len(cards) else Text("") for k in range(j, j + 3)])
        c.print(Panel(g, title=f"[bold {scol if shot else 'grey54'}]{title}[/]", subtitle=f"[{scol if shot else 'grey42'}]{'◆ STAGE ACTIVE' if shot else '◇ STAGE UNCHANGED'}[/]", subtitle_align="right", box=box.ROUNDED, border_style=scol if shot else "grey39", padding=(0, 1)))
        c.print(f"                                                         [{scol if shot else 'grey42'}]▼ DATA & LINEAGE FLOW ▼[/]")

    dbp, wal, dbt, dbr, db_age = ROOT / "data/lng_pit_fundamentals.db", ROOT / "data/lng_pit_fundamentals.db-wal", 0, 0, 999999
    if dbp.is_file():
        db_age = now - (wal.stat().st_mtime if wal.is_file() else dbp.stat().st_mtime)
        con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
        for (tn,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            dbt += 1; dbr += con.execute(f'SELECT COUNT(*) FROM "{tn}"').fetchone()[0]
        con.close()
    ev_dir = ROOT / "artifacts/raw_evidence"
    ev_tot = sum(1 for d in ev_dir.iterdir() if d.is_dir()) if ev_dir.is_dir() else 0
    ev_f = sum(1 for f in ev_dir.rglob("*") if f.is_file()) if ev_dir.is_dir() else 0

    hdr = Text()
    hdr.append("HENRY HUB & GLOBAL LNG VALUATION ARCHITECTURE  |  GRANULAR ELEMENT TOPOLOGY  |  ", style="bold white")
    hdr.append(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") + "\n", style="grey62")
    hdr.append(f"Executable LOC: {stats['loc']:,} ({stats['files']} files)  •  Active (<={WIN//60}m): {len(hot_all) + (1 if db_age<=WIN else 0)}  •  Stubs: {stats['stubs']}  •  PIT DB: {dbr:,} rows ({dbt} tbls)  •  Evidence: {ev_tot}/22 ({ev_f} files)", style="#A8E6CF")
    c.print(Panel(hdr, box=box.DOUBLE_EDGE, border_style="#B5EAD7"))

    stage_panel("01 // PHYSICAL DATA INGESTION (INDIVIDUAL SOURCE COLLECTORS)", "#A8E6CF", [make_card(r["plain"], r["rel"], f"{r['loc']} LOC • {len(r['fns'])} funcs" + (f" • {','.join(r['inps'])}" if r["inps"] else ""), r["hot"], r["age"], pal[i % len(pal)], box, Panel, Text) for i, r in enumerate(s1)])

    s2_cards = [make_card("Point-in-Time SQLite Warehouse", "data/lng_pit_fundamentals.db", f"{dbr:,} verified rows across {dbt} PIT tables (WAL mode)", db_age <= WIN, db_age, "#B5EAD7", box, Panel, Text)]
    s2_cards += [make_card(r["plain"], r["rel"], f"{r['loc']} LOC • {len(r['cls'])} classes / {len(r['fns'])} funcs", r["hot"], r["age"], pal[(i + 1) % len(pal)], box, Panel, Text) for i, r in enumerate(s2) if not r["rel"].startswith("migrations/")]
    migs = [r for r in s2 if r["rel"].startswith("migrations/")]
    if migs: s2_cards.append(make_card("Versioned PIT Schema Migrations", f"migrations/0001..{len(migs):04d}_*.sql", f"{len(migs)} SQL DDL schema & revision audit scripts", any(r["hot"] for r in migs), min(r["age"] for r in migs), "#DCEDC1", box, Panel, Text))
    s2_cards.append(make_card("SHA-256 Raw Evidence Archive", "artifacts/raw_evidence/INP-01..22", f"{ev_tot}/22 feeds archived ({ev_f} hashed source files)", db_age <= WIN, db_age, "#A8E6CF", box, Panel, Text))
    stage_panel("02 // POINT-IN-TIME (PIT) WAREHOUSE, MIGRATIONS & EVIDENCE", "#B5EAD7", s2_cards)

    c10_mods = [r for r in s3 if r["name"] in {"reconcile_10_contracts.py", "contracts.py"}]
    c10_hot = any(r["hot"] for r in c10_mods)
    c10_age = min([r["age"] for r in c10_mods] or [999999])
    stage_panel("03A // 10-CONTRACT CURVE & PARITY RECONCILERS (INDIVIDUAL HUB MODELS)", "#FFD3B6", [make_card(f"{cn} ({sym})", f"engine/reconcile_10_contracts.py [{sym}]", cd, c10_hot, c10_age, pal[i % len(pal)], box, Panel, Text) for i, (sym, cn, cd) in enumerate(CONTRACTS_10)])
    stage_panel("03B // SUPPLY-STACK, NETBACK & PHYSICAL VALUATION ENGINES", "#FFDAC1", [make_card(r["plain"], r["rel"], f"{r['loc']} LOC • {len(r['cls'])} classes / {len(r['fns'])} funcs", r["hot"], r["age"], pal[i % len(pal)], box, Panel, Text) for i, r in enumerate(s3)])
    stage_panel("04 // CLOUDFLARE WORKERS AI REASONING & AGENT LAYER", "#E0BBE4", [make_card(r["plain"], r["rel"], f"{r['loc']} LOC • {len(r['fns'])} funcs (0% VPS RAM)", r["hot"], r["age"], pal[(i + 3) % len(pal)], box, Panel, Text) for i, r in enumerate(s4)])

    s5_cards = [make_card(r["plain"], r["rel"], f"{r['loc']} lines • DSS & Edge Delivery", r["hot"], r["age"], pal[(i + 4) % len(pal)], box, Panel, Text) for i, r in enumerate(s5[:6])]
    gw = gw_stats(); ghot = gw.get("ok") and gw.get("n", 0) > 0
    s5_cards.append(make_card("Cloudflare AI Gateway (50 RPM)", "gateway.ai / henry-hub-ai-gw", f"HTTP 200: {gw.get('ok200',0)}/{gw.get('n',0)} • Tokens: {gw.get('tin',0):,}->{gw.get('tout',0):,}" if gw.get("ok") else str(gw.get("err")), ghot, 0, "#A8E6CF", box, Panel, Text))
    stage_panel("05 // FASTAPI DSS, WEB VISUALS & CLOUDFLARE AI GATEWAY", "#C7CEEA", s5_cards)

    if hot_all:
        tb = Table(title="[bold #A8E6CF]LIVE AST & GIT DIFF PROOF FOR ACTIVE PASTEL CARDS[/]", box=box.SIMPLE_HEAVY, border_style="#A8E6CF", expand=True)
        tb.add_column("Plain-English Element", width=32); tb.add_column("System File ID", width=34); tb.add_column("Age", width=8); tb.add_column("Verified Symbols / Code Delta", ratio=1)
        for f in hot_all[:12]:
            d = [l[1:].strip() for l in subprocess.run(["git", "diff", "-U0", "--", f["rel"]], cwd=ROOT, capture_output=True, text=True).stdout.splitlines() if l.startswith("+") and not l.startswith("+++") and l[1:].strip()][:2]
            proof = ("Diff: " + " ; ".join(d)) if d else ("AST: " + ", ".join((f["cls"][:2] + f["fns"][:4]) or [f"{f['loc']}L asset"]))
            tb.add_row(f"[bold #A8E6CF]● {f['plain']}[/]", f"[#FFD3B6]{f['rel']}[/]", f"[#B5EAD7]{int(f['age']//60)}m{int(f['age']%60):02d}s[/]", f"[grey85]{proof[:85]}[/]")
        c.print(tb)
    c.print(Panel(Text("ATTRIBUTION: ● Soft Pastel Cards = Active/Modified within window (Plain-English Title + System File ID)  |  ○ Gray Cards = Unchanged structural baseline", style="grey62"), box=box.MINIMAL))

render()
