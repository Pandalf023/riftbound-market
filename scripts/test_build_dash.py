"""Self-check for build_dash's choice between a product's normal and foil prices and histories.
Usage: python scripts/test_build_dash.py
"""
from build_dash import finish_avg, price, same_finish

normal = ([("2026-12-20", 8.92), ("2026-12-21", 8.68)], [])
reprint = (normal[0], [("2026-12-21", 9.0)])  # another printing of the same finish shares its history
foil = ([("2026-12-20", 25.04), ("2026-12-21", 25.32)], [("2026-12-21", 26.0)])
row = {"avg": 8.68, "low": 6.99, "trend": 9.37, "avg-foil": 25.32, "low-foil": 17.98, "trend-foil": 22.83}

assert same_finish([foil, normal, reprint], "2026-12-21", finish_avg(row)) == [normal, reprint]
assert same_finish([normal, foil, reprint], "2026-12-21", finish_avg({**row, "trend": 0})) == [foil]  # foil-only price
assert finish_avg({**row, "avg": None, "trend-foil": 0}) == 6.99  # OpenRift falls back to the low too

assert price(row) == 9.37  # both finishes on sale: the normal one
jayce = {"avg": None, "low": 320, "trend": 0.1, "avg-foil": 1150, "low-foil": 320, "trend-foil": 1160.52}
assert price(jayce) == 1160.52 and finish_avg(jayce) == 1150  # stray normal trend on a foil-only card
assert price({"avg": 19.99, "trend": 19.99, "trend-foil": 0}) == 19.99  # normal only
assert same_finish([foil, normal], "2026-12-21", None) == [foil, normal]  # nothing to compare with: keep all
print("ok")
