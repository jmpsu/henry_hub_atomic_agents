# Migration layout

`0008_init_pit_tables.sql` is the canonical `001_init_pit_tables.sql` migration named in
`PROJECT_REQUIREMENTS.md` Section 3. It was added after the legacy warehouse migrations
`0001` through `0007`, so it keeps its global sequence number; renaming it would break the
checksum ledger already applied to `data/lng_pit_fundamentals.db`.

The runner selects the correct set automatically:

| Database | Detected schema | Verified files |
| --- | --- | --- |
| `data/lng_pit_fundamentals.db` | `contract_valuations` present, `pit_market_data` absent | `0008_init_pit_tables.sql` |
| Legacy `henry_hub_pit.db` | `pit_market_data` present | `0001` through `0008` |

```bash
.venv/bin/python migrations/migrate.py --db data/lng_pit_fundamentals.db --check
# Migration scope: lng_dss (1 file(s))
# Migrations OK (1 verified, integrity=ok)
```

Use `--scope full` or `--scope lng_dss` to override detection explicitly.
