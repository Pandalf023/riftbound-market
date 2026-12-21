"""English-only Riftbound prices from CardTrader (cheapest Near Mint-or-better English copy per card).

Needs CARDTRADER_TOKEN (CardTrader profile > settings > API). Without it, exits quietly.
Writes data/cardtrader/YYYY-MM-DD.json.gz: {cardmarket_id: {"min": eur, "n": copies}}.
"""
import gzip, json, os, sys, time, urllib.request
from datetime import date, timezone, datetime
from pathlib import Path

API = "https://api.cardtrader.com/api/v2"
ROOT = Path(__file__).resolve().parent.parent / "data"
GOOD = {"Mint", "Near Mint"}


def get(path):
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + os.environ["CARDTRADER_TOKEN"]})
    for _ in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503):
                raise
            time.sleep(int(e.headers.get("Retry-After") or 5))
    raise RuntimeError("CardTrader busy: " + path)


def cheapest(listings):
    """Lowest EUR price among English, ungraded, Near Mint-or-better single copies."""
    ok = [p["price"]["cents"] / 100 for p in listings
          if p["price"]["currency"] == "EUR" and not p.get("graded") and (p.get("bundle_size") or 1) == 1
          and any(k.endswith("language") and v == "en" for k, v in p["properties_hash"].items())
          and p["properties_hash"].get("condition") in GOOD]
    return (min(ok), len(ok)) if ok else (None, 0)


def main():
    if not os.environ.get("CARDTRADER_TOKEN"):
        print("CARDTRADER_TOKEN not set: skipping CardTrader")
        return
    games = get("/games")
    games = games.get("array", []) if isinstance(games, dict) else games  # docs say a list; live API has wrapped it
    game = next(g for g in games if "riftbound" in (g["name"] + g.get("display_name", "")).lower())
    out = {}
    for exp in (e for e in get("/expansions") if e["game_id"] == game["id"]):
        cm_ids = {b["id"]: b.get("card_market_ids") or [] for b in get(f"/blueprints/export?expansion_id={exp['id']}")}
        for bp, listings in get(f"/marketplace/products?expansion_id={exp['id']}&language=en").items():
            low, n = cheapest(listings)
            for cm in cm_ids.get(int(bp), []):
                if low is not None and (str(cm) not in out or low < out[str(cm)]["min"]):
                    out[str(cm)] = {"min": low, "n": n}
        time.sleep(0.2)
    d = ROOT / "cardtrader"
    d.mkdir(parents=True, exist_ok=True)
    with gzip.open(d / f"{datetime.now(timezone.utc).date()}.json.gz", "wt") as f:
        json.dump(out, f)
    print(f"CardTrader: {len(out)} Cardmarket products with an English Near Mint price")


if __name__ == "__main__":
    assert cheapest([{"price": {"cents": 500, "currency": "EUR"}, "properties_hash": {"condition": "Near Mint", "riftbound_language": "en"}},
                     {"price": {"cents": 300, "currency": "EUR"}, "properties_hash": {"condition": "Played", "riftbound_language": "en"}},
                     {"price": {"cents": 200, "currency": "EUR"}, "properties_hash": {"condition": "Near Mint", "riftbound_language": "fr"}}]) == (5.0, 1)
    main()
