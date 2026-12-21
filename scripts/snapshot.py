"""Nightly snapshot of Cardmarket's free public price guides.

Riftbound (game 22): full price guide + catalogue, gzipped, one file per day.
Every other game: one aggregate row per day for the cross-TCG benchmark,
chain-linked so cards entering or leaving the market don't move the index.
Usage: python scripts/snapshot.py
"""
import gzip, json, sys, time, urllib.request
from pathlib import Path

CM = "https://downloads.s3.cardmarket.com/productCatalog"
RIFTBOUND = 22
MAX_GAME = 30  # shortcut: probes ids 1..30; raise if Cardmarket adds games past it
MIN_EUR = 1.0  # cards under 1 € are noise for an investor index
ROOT = Path(__file__).resolve().parent.parent / "data"
UA = {"User-Agent": "riftbound-market-dashboard/1.0 (personal, non-commercial)"}


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None  # game id not published
            err = e
        except Exception as e:  # network hiccup: retry with backoff
            err = e
        time.sleep(5 * 2 ** attempt)
    raise err


def write_gz(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"))


def read_gz(path, default):
    if not path.exists():
        return default
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def price(g):
    v = g.get("trend") or g.get("trend-foil")  # foil-only rarities have only a foil price
    return v if isinstance(v, (int, float)) and v > 0 else None


def aggregate(game, guide, catalogue):
    """Chain-linked index step + summary for one game's guide."""
    kind = {p["idProduct"]: p["categoryName"] for p in catalogue}
    today = {}
    for g in guide["priceGuides"]:
        p = price(g)
        if p and p >= MIN_EUR:
            today[str(g["idProduct"])] = p
    state_file = ROOT / "state" / f"game_{game}.json.gz"
    prev = read_gz(state_file, {})
    common = [k for k in today if k in prev]
    step = sum(today[k] for k in common) / sum(prev[k] for k in common) if common else 1.0
    write_gz(state_file, today)
    name = next((c.split(" Single")[0] for c in kind.values() if c.endswith(" Single")), f"game {game}")
    return {"game": game, "name": name, "step": round(step, 6), "n": len(today),
            "basket_eur": round(sum(today.values()), 2), "matched": len(common)}


def main():
    day = None
    rows = []
    for game in range(1, MAX_GAME + 1):
        guide = get(f"{CM}/priceGuide/price_guide_{game}.json")
        if not guide:
            continue
        day = day or guide["createdAt"][:10]
        singles = get(f"{CM}/productList/products_singles_{game}.json") or {"products": []}
        sealed = get(f"{CM}/productList/products_nonsingles_{game}.json") or {"products": []}
        if game == RIFTBOUND:
            write_gz(ROOT / "riftbound" / f"{guide['createdAt'][:10]}.json.gz",
                     {"guide": guide, "singles": singles, "sealed": sealed})
        rows.append({"date": guide["createdAt"][:10], **aggregate(game, guide, singles["products"] + sealed["products"])})

    # benchmark: one JSON line per game per day; index = running product of steps
    bench = ROOT / "benchmark.jsonl"
    seen = {(r["date"], r["game"]) for r in map(json.loads, bench.read_text().splitlines())} if bench.exists() else set()
    with bench.open("a") as f:
        for r in rows:
            if (r["date"], r["game"]) not in seen:
                f.write(json.dumps(r) + "\n")
    print(f"{day}: {len(rows)} games, Riftbound saved" if rows else "no guides fetched")
    if not any(r["game"] == RIFTBOUND for r in rows):
        sys.exit("Riftbound guide missing")


if __name__ == "__main__":
    main()
