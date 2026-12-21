"""One-time backfill of Riftbound price history from OpenRift's free API.

OpenRift asks clients not to crawl the per-card endpoint, so this runs once,
slowly (one request every DELAY seconds), only for printings whose
current Cardmarket price is at least MIN_EUR, and skips printings already saved.
History: Cardmarket EUR since 2026-03-06, TCGplayer USD since 2025-11-01 (prices in cents).
Usage: python scripts/backfill_openrift.py [max_printings]
"""
import gzip, json, sys, time, urllib.request
from pathlib import Path

API = "https://openrift.app/api/v1"
UA = {"User-Agent": "riftbound-market-dashboard/1.0 (personal one-time backfill; github.com/Pandalf023)",
      "Accept": "application/json"}
MIN_EUR = 1.0
DELAY = 3
OUT = Path(__file__).resolve().parent.parent / "data" / "backfill" / "openrift"


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(10 * 2 ** attempt)
    raise err


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000
    OUT.mkdir(parents=True, exist_ok=True)
    current = get(f"{API}/prices")
    (OUT.parent / "openrift_prices_now.json").write_text(json.dumps(current))
    # shape check rather than guess: print one entry so a format change fails loudly
    entries = current.get("prices", current) if isinstance(current, dict) else current
    sample = next(iter(entries.items())) if isinstance(entries, dict) else entries[0]
    print("sample price entry:", str(sample)[:300])

    def cm_eur(v):
        cents = (v or {}).get("cardmarket") if isinstance(v, dict) else None
        return cents / 100 if isinstance(cents, (int, float)) else 0

    targets = [pid for pid, v in entries.items() if cm_eur(v) >= MIN_EUR] if isinstance(entries, dict) else []
    if not targets:
        sys.exit("No targets: the /prices format differs from what this script expects; inspect the sample above.")
    todo = [p for p in targets if not (OUT / f"{p}.json.gz").exists()][:limit]
    print(f"{len(targets)} printings >= {MIN_EUR} EUR, {len(todo)} to fetch (~{len(todo) * DELAY // 60} min)")
    for i, pid in enumerate(todo, 1):
        data = get(f"{API}/prices/{pid}?range=all")
        with gzip.open(OUT / f"{pid}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        if i % 50 == 0:
            print(f"{i}/{len(todo)}")
        time.sleep(DELAY)


if __name__ == "__main__":
    main()
