"""Build the dashboard's datasets from the saved snapshots.

Reads data/riftbound/*.json.gz (our nightly Cardmarket snapshots), data/backfill/openrift/*.json.gz
(one-time history) and data/benchmark.jsonl, and writes small CSVs to data/dash/.
Per product, one price series: our Cardmarket trend from the first snapshot on, and before that
OpenRift's history rescaled to meet it (OpenRift stores a different Cardmarket figure, so only its
day-to-day moves are used). Before OpenRift's Cardmarket history starts (2026-03-06) the Riftbound
index continues on TCGplayer USD moves, flagged as source "usd".
Rarity, treatment and set come from OpenRift's free catalogue.
Usage: python scripts/build_dash.py
"""
import csv, gzip, json, math, re, urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data"
OUT = ROOT / "dash"
MIN_EUR = 1.0
OPENRIFT = "https://openrift.app/api/v1"
UA = {"User-Agent": "riftbound-market-dashboard/1.0 (personal; github.com/Pandalf023)"}


def gz(p):
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
            return r.read()
    except Exception as e:  # an optional source down must not stop the build
        print("skip", url, e)
        return None


def write(name, rows, cols):
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / f"{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def finish(g):
    """Suffix of the guide fields to read: "" for normal, "-foil" for foil.

    Foil-only cards still carry a normal trend, left by a few mislabelled sales (a signed Jayce at 0.10 EUR),
    but no normal average: without that average, the foil is the card on sale.
    """
    return "-foil" if g.get("trend-foil") and not (g.get("trend") and g.get("avg")) else ""


def price(g):
    v = g.get(f"trend{finish(g)}")
    return v if isinstance(v, (int, float)) and v > 0 else None


def finish_avg(g):
    """Cardmarket average of the finish price() uses. OpenRift's history is this figure, one file per finish."""
    f = finish(g)
    return g.get(f"avg{f}") or g.get(f"low{f}")


def same_finish(cands, day, target):
    """Of the (points, usd points, printing id) histories linked to one product, those for the finish we price.

    OpenRift links normal and foil printings to the same Cardmarket product: keep the histories whose price
    on our first day is closest to that finish's average.
    """
    def gap(c):
        v = at_or_before(c[0], day)
        return abs(v - target) if v and target else math.inf
    best = min(map(gap, cands))
    return [c for c in cands if gap(c) == best]


def ago(d, n):
    return (date.fromisoformat(d) - timedelta(days=n)).isoformat()


def at_or_before(series, d):
    """Last value on or before date d in a sorted [(date, value)] list."""
    best = None
    for k, v in series:
        if k > d:
            break
        best = v
    return best


def chg(series, end, n):
    a, b = at_or_before(series, ago(end, n)), at_or_before(series, end)
    return round(b / a - 1, 4) if a and b and series[0][0] <= ago(end, n) else None


def despike(series):
    """Drop one-day spikes that revert next day (thin listings: 40 EUR -> 400 EUR -> 41 EUR)."""
    out = list(series[:1])
    for k in range(1, len(series) - 1):
        a, v, b = out[-1][1], series[k][1], series[k + 1][1]
        if a > 0 and not (1 / 3 <= v / a <= 3) and 2 / 3 <= b / a <= 1.5:
            continue
        out.append(series[k])
    return out + list(series[-1:]) if len(series) > 1 else out


def chain_index(series_by_id, dates, ids):
    """Price-weighted basket, chain-linked: each day's move uses products priced both days."""
    idx, out, prev = 100.0, [], None
    for d in dates:
        cur = {i: at_or_before(series_by_id[i], d) for i in ids}
        if prev:
            # one-day moves beyond 3x either way are listing glitches on thin cards (e.g. 369k -> 9k EUR): skip them
            common = [i for i in ids if cur[i] and prev[i] and 1 / 3 <= cur[i] / prev[i] <= 3]
            if common:
                # price weights, each capped at 2% of the basket so one rare signed card can't drive the index
                cap = 0.02 * sum(prev[i] for i in common)
                w = {i: min(prev[i], cap) for i in common}
                idx *= sum(w[i] * cur[i] / prev[i] for i in common) / sum(w.values())
        out.append((d, idx))
        prev = cur
    return out


def main():
    snaps = sorted(ROOT.glob("riftbound/*.json.gz"))
    assert snaps, "no Riftbound snapshot yet"
    snap_days = [p.name[:10] for p in snaps]
    latest = gz(snaps[-1])
    today = snap_days[-1]

    # catalogue: Cardmarket names + OpenRift rarity, treatment, set and number
    names = {p["idProduct"]: p for p in latest["singles"]["products"] + latest["sealed"]["products"]}
    cat = json.loads(get(f"{OPENRIFT}/catalog?langs=EN") or b'{"sets":{},"printings":{}}')
    links = json.loads(get(f"{OPENRIFT}/prices/links") or b'{"links":{}}')["links"]
    sets = cat["sets"].values() if isinstance(cat["sets"], dict) else cat["sets"]
    set_slug = {x["id"]: x["slug"] for x in sets}
    set_name = {x["slug"]: x["name"] for x in sets}
    events = sorted(({"date": (x.get("releases") or {}).get("EN", {}).get("releasedAt"), "set": x["slug"], "name": x["name"],
                      "main": x.get("setType") == "main"} for x in sets
                     if ((x.get("releases") or {}).get("EN") or {}).get("precision") == "day"), key=lambda r: r["date"])
    meta = {}  # Cardmarket product -> OpenRift printing (prefer the plain foil/normal one)
    for pr_id, v in links.items():
        p, cm = cat["printings"].get(pr_id), (v.get("cardmarket") or {}).get("productId")
        if p and cm and (cm not in meta or meta[cm]["finish"].startswith("metal")):
            meta[cm] = {**p, "set": set_slug.get(p["setId"], ""), "number": p["publicCode"]}

    # our snapshots: product -> [(date, trend)]
    series, low, avg30, first_row = {}, {}, {}, {}
    for p, d in zip(snaps, snap_days):
        g = gz(p)["guide"]["priceGuides"] if p != snaps[-1] else latest["guide"]["priceGuides"]
        for row in g:
            v = price(row)
            if v:
                series.setdefault(row["idProduct"], []).append((d, v))
                first_row.setdefault(row["idProduct"], row)
            if p == snaps[-1]:
                low[row["idProduct"]] = row.get(f"low{finish(row)}")
                avg30[row["idProduct"]] = row.get(f"avg30{finish(row)}")

    # OpenRift history, rescaled to meet our first snapshot; USD history for the index's early months
    usd, cands, pid_of = {}, {}, {}  # pid_of: printings of the finish we price -> product
    first_cm = None
    for f in sorted(ROOT.glob("backfill/openrift/*.json.gz")):  # fixed order, so runs on the same data agree
        h = gz(f)
        cm = h.get("cardmarket") or {}
        pts = [(s["date"], s["market"] / 100) for s in cm.get("snapshots", []) if s.get("market")]
        tcg = [(s["date"], s["market"] / 100) for s in (h.get("tcgplayer") or {}).get("snapshots", []) if s.get("market")]
        if cm.get("productId") in series:
            cands.setdefault(cm["productId"], []).append((pts, tcg, f.name[:-8]))
    for pid, cs in cands.items():
        for pts, tcg, printing in same_finish(cs, series[pid][0][0], finish_avg(first_row[pid])):
            pid_of[printing] = pid
            if tcg:
                usd.setdefault(pid, tcg)
            if not pts:
                continue
            ours = series[pid]
            before = [x for x in pts if x[0] < ours[0][0]]
            anchor = at_or_before(pts, ours[0][0])
            if before and anchor:
                k = ours[0][1] / anchor
                # history more than 10x today's first price is a stray listing on a thin product (a 657 EUR alt art at 178k)
                series[pid] = [(d, round(v * k, 4)) for d, v in before if v * k <= 10 * ours[0][1]] + ours
            first_cm = min(first_cm or pts[0][0], pts[0][0])

    singles = {i for i in series if names.get(i, {}).get("categoryName", "").endswith("Single")}
    for i in singles:
        series[i] = despike(series[i])
    sealed_ids = {i for i in series if i in names and i not in singles}
    priced = [i for i in singles if series[i][-1][1] >= MIN_EUR]
    # cards OpenRift doesn't link: take the set most common in their Cardmarket expansion
    votes = {}
    for i, m in meta.items():
        if i in names:
            votes.setdefault(names[i]["idExpansion"], {}).setdefault(m["set"], 0)
            votes[names[i]["idExpansion"]][m["set"]] += 1
    exp_set = {e: max(v, key=v.get) for e, v in votes.items()}
    def rarity(i):
        m = meta.get(i)
        if not m:
            return "non mappata"
        if m.get("isSigned"):
            return "signature"
        if m.get("isOvernumbered"):
            return "overnumbered"
        if m.get("artVariant") in ("altart", "ultimate"):
            return "alt art"
        return m["rarity"]
    setc = lambda i: (meta.get(i) or {}).get("set") or exp_set.get(names[i]["idExpansion"], "")

    # 1+2. Riftbound index (EUR from Cardmarket moves; earlier USD moves)
    all_days = sorted({d for i in priced for d, _ in series[i]})
    eur = chain_index(series, all_days, priced)
    rows = [{"date": d, "index": round(v, 2), "source": "eur"} for d, v in eur]
    if first_cm and usd:
        ids = [i for i in usd if i in set(priced)]
        # start once 100+ cards have a USD price: earlier days are a few pre-release listings
        starts = sorted(usd[i][0][0] for i in ids)
        t0 = starts[min(99, len(starts) - 1)] if starts else first_cm
        udays = sorted({d for i in ids for d, _ in usd[i] if t0 <= d <= first_cm})
        u = chain_index(usd, udays, ids)
        if u and rows:
            k = rows[0]["index"] / u[-1][1]  # join the USD run to the EUR run on the first EUR day
            rows = [{"date": d, "index": round(v * k, 2), "source": "usd"} for d, v in u[:-1]] + rows
    base = rows[0]["index"]
    for r in rows:
        r["index"] = round(r["index"] / base * 100, 2)
    write("rb_index", rows, ["date", "index", "source"])
    idx_series = [(r["date"], r["index"]) for r in rows]

    # KPIs over every window asked for
    windows = [("7 giorni", 7), ("30 giorni", 30), ("90 giorni", 90), ("6 mesi", 182), ("12 mesi", 365),
               ("YTD", (date.fromisoformat(today) - date(int(today[:4]), 1, 1)).days)]
    kpis = []
    for label, n in windows:
        c = chg(idx_series, today, n)
        ups = [chg(series[i], today, n) for i in priced]
        ups = [x for x in ups if x is not None]
        src = at_or_before(rows and [(r["date"], r["source"]) for r in rows], ago(today, n))
        kpis.append({"window": label, "change": c, "breadth": round(sum(x > 0 for x in ups) / len(ups), 3) if ups else None,
                     "cards": len(ups), "from_usd": src == "usd"})
    daily = [math.log(b / a) for (_, a), (_, b) in zip(idx_series[-31:], idx_series[-30:]) if a and b]
    vol = round(math.sqrt(sum(x * x for x in daily) / len(daily)) * math.sqrt(365), 3) if len(daily) > 5 else None
    write("kpis", kpis, ["window", "change", "breadth", "cards", "from_usd"])
    write("summary", [{"date": today, "basket_eur": round(sum(series[i][-1][1] for i in priced), 2),
                       "cards_priced": len(priced), "volatility": vol, "first_day": rows[0]["date"]}],
          ["date", "basket_eur", "cards_priced", "volatility", "first_day"])

    # 5/6/7/8. one row per priced single
    cards = []
    for i in singles:
        s, m = series[i], meta.get(i) or {}
        p = s[-1][1]
        cards.append({"id": i, "name": names[i]["name"], "number": m.get("number", ""), "set": setc(i),
                      "set_name": set_name.get(setc(i), ""), "rarity": rarity(i), "price": p, "low": low.get(i),
                      "chg7": chg(s, today, 7), "chg30": chg(s, today, 30), "chg90": chg(s, today, 90),
                      "spread": round(1 - low[i] / p, 3) if low.get(i) and p else None,
                      "url": f"https://www.cardmarket.com/en/Riftbound/Products?idProduct={i}"})
    cols = ["id", "name", "number", "set", "set_name", "rarity", "price", "low", "chg7", "chg30", "chg90", "spread", "url"]
    write("cards", sorted(cards, key=lambda r: -r["price"]), cols)
    # collector versions: daily for the last 90 days, weekly before, to keep the file small
    top = [r for r in cards if r["rarity"] in ("signature", "overnumbered", "alt art", "showcase") and r["price"] >= MIN_EUR]
    cut = ago(today, 90)
    write("top_hist", [{"date": d, "id": r["id"], "price": v} for r in top for d, v in series[r["id"]]
                       if d >= cut or date.fromisoformat(d).weekday() == 0], ["date", "id", "price"])

    # 4. sealed
    seal = []
    for i in sealed_ids:
        if re.search(r"\((French|Chinese|German|Italian|Spanish|Japanese|Korean)", names[i]["name"]):
            continue  # English sealed only: Cardmarket lists other languages as separate products
        s, n = series[i], names[i]
        seal.append({"id": i, "name": n["name"], "category": n["categoryName"].replace("Riftbound ", ""),
                     "price": s[-1][1], "avg30": avg30.get(i), "chg30": chg(s, today, 30), "chg90": chg(s, today, 90),
                     "since": s[0][0], "url": f"https://www.cardmarket.com/en/Riftbound/Products?idProduct={i}"})
    write("sealed", sorted(seal, key=lambda r: -r["price"]),
          ["id", "name", "category", "price", "avg30", "chg30", "chg90", "since", "url"])

    hist = [{"date": d, "id": r["id"], "price": v} for r in seal
            if r["category"] == "Display" and "Chinese" not in r["name"] for d, v in series[r["id"]]]
    write("sealed_hist", hist, ["date", "id", "price"])
    write("events", events, ["date", "set", "name", "main"])

    # 3. sets: singles value (one of each priced card) vs English booster box
    by_set = {}
    for c in cards:
        if c["set"]:
            by_set.setdefault(c["set"], []).append(c)
    boxes = {re.sub(r" Booster Box$", "", r["name"]): r for r in seal if r["name"].endswith(" Booster Box")}
    srows = []
    for code, cs in by_set.items():
        ids = [c["id"] for c in cs]
        ix = chain_index(series, [ago(today, 30), today], ids)
        nm = set_name.get(code, code)
        box = next((b for k, b in boxes.items() if k and k.lower() in nm.lower()), None)
        srows.append({"set": code, "name": nm, "cards": len(cs), "singles_value": round(sum(c["price"] for c in cs), 2),
                      "top_card": max(cs, key=lambda c: c["price"])["name"], "chg30": round(ix[-1][1] / 100 - 1, 4),
                      "box_price": box["price"] if box else None,
                      "value_to_box": round(sum(c["price"] for c in cs) / box["price"], 2) if box else None})
    write("sets", sorted(srows, key=lambda r: -r["singles_value"]),
          ["set", "name", "cards", "singles_value", "top_card", "chg30", "box_price", "value_to_box"])

    # 1. cross-TCG benchmark: running product of each game's daily step
    bench, run = [], {}
    bf = ROOT / "benchmark.jsonl"
    for r in map(json.loads, bf.read_text().splitlines() if bf.exists() else []):
        run[r["game"]] = run.get(r["game"], 100.0) * (r["step"] if r["matched"] else 1)
        bench.append({"date": r["date"], "game": r["name"], "index": round(run[r["game"]], 2), "basket_eur": r["basket_eur"]})
    write("benchmark", bench, ["date", "game", "index", "basket_eur"])

    # 9. EU vs US: Cardmarket trend vs TCGplayer market at today's ECB rate
    fx = get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml")
    usd_rate = float(re.search(rb"currency='USD' rate='([\d.]+)'", fx).group(1)) if fx else None
    now = json.loads(get(f"{OPENRIFT}/prices") or b'{"prices":{}}')["prices"]
    eu = []
    if usd_rate:
        for printing, pid in pid_of.items():
            t = (now.get(printing) or {}).get("tcgplayer")
            if t and pid in singles and series[pid][-1][1] >= 5:
                us_eur = t / 100 / usd_rate
                p = series[pid][-1][1]
                eu.append({"id": pid, "name": names[pid]["name"], "set": setc(pid), "cm_eur": p,
                           "tcg_usd": t / 100, "tcg_eur": round(us_eur, 2), "gap": round(us_eur / p - 1, 3)})
    write("eu_us", sorted(eu, key=lambda r: -abs(r["gap"])), ["id", "name", "set", "cm_eur", "tcg_usd", "tcg_eur", "gap"])
    # TCGplayer cross-check for collector cards, only where today's USD price is within ±50% of Cardmarket
    # (bigger gaps are mostly a different printing linked by OpenRift); converted at today's ECB rate
    uh = []
    if usd_rate:
        for r in top:
            u = usd.get(r["id"])
            if u and abs(u[-1][1] / usd_rate / r["price"] - 1) <= 0.5:
                uh += [{"date": d, "id": r["id"], "price": round(v / usd_rate, 2)} for d, v in u
                       if d >= cut or date.fromisoformat(d).weekday() == 0]
    write("usd_hist", uh, ["date", "id", "price"])
    (OUT / "meta.json").write_text(json.dumps({"date": today, "usd_rate": usd_rate}))
    print(f"{today}: {len(priced)} cards priced, index from {rows[0]['date']}, {len(seal)} sealed, {len(eu)} EU/US pairs")


if __name__ == "__main__":
    main()
