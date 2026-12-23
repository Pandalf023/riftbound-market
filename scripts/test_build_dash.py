"""Self-check for build_dash's choice between a product's normal and foil histories.
Usage: python scripts/test_build_dash.py
"""
from build_dash import finish_avg, same_finish

normal = ([("2026-12-20", 8.92), ("2026-12-21", 8.68)], [])
reprint = (normal[0], [("2026-12-21", 9.0)])  # another printing of the same finish shares its history
foil = ([("2026-12-20", 25.04), ("2026-12-21", 25.32)], [("2026-12-21", 26.0)])
row = {"avg": 8.68, "low": 6.99, "trend": 9.37, "avg-foil": 25.32, "low-foil": 17.98, "trend-foil": 22.83}

assert same_finish([foil, normal, reprint], "2026-12-21", finish_avg(row)) == [normal, reprint]
assert same_finish([normal, foil, reprint], "2026-12-21", finish_avg({**row, "trend": 0})) == [foil]  # foil-only price
assert finish_avg({**row, "avg": None}) == 6.99  # OpenRift falls back to the low too
assert same_finish([foil, normal], "2026-12-21", None) == [foil, normal]  # nothing to compare with: keep all
print("ok")
