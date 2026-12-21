# riftbound-market

Data pipeline for a Riftbound EU market dashboard.

- `scripts/snapshot.py` runs every night (GitHub Actions). It downloads Cardmarket's free public price guides,
  saves the full Riftbound guide and catalogue in `data/riftbound/YYYY-MM-DD.json.gz`, and appends one
  chain-linked index step per game to `data/benchmark.jsonl` for the cross-TCG benchmark.
- `scripts/build_dash.py` runs after it and writes the small CSVs the dashboard reads to `data/dash/`.
- `scripts/backfill_openrift.py` runs once (Actions > Nightly Cardmarket snapshot > Run workflow > backfill).
  It saves each priced printing's history from OpenRift's free API in `data/backfill/openrift/`:
  Cardmarket EUR since 2026-03-06, TCGplayer USD since 2025-11-01. It is deliberately slow, as OpenRift asks.

Prices belong to Cardmarket, TCGplayer and CardTrader. Personal, non-commercial use.
