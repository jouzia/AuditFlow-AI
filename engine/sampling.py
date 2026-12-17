"""
sampling.py  -  STEP 3: audit sampling.
Auditors can't check every entry by hand, so they pick a SAMPLE. The standard method is
Monetary Unit Sampling (MUS): every rupee has an equal chance, so big entries are more likely picked.
"""
import random


def mus_sample(L, n=25, seed=7):
    """Pick ~n ledger entries. Entries bigger than the sampling interval are always selected ("key items")."""
    total = sum(r["amount"] for r in L)
    if not L or total <= 0:
        return {"n": 0, "interval": 0, "coverage_pct": 0, "items": []}
    interval = total / n
    rng = random.Random(seed)                      # fixed seed = repeatable, defensible selection
    point = rng.uniform(0, interval)               # random start inside the first interval
    chosen, cum = {}, 0.0
    for r in sorted(L, key=lambda x: x["entry_id"]):
        start, cum = cum, cum + r["amount"]
        if r["amount"] >= interval:                # key item: always tested
            chosen[r["entry_id"]] = (r, "Key item (larger than sampling interval)")
        while point < cum and point >= start:      # a selection point lands inside this entry
            chosen.setdefault(r["entry_id"], (r, "Selected by monetary-unit sampling"))
            point += interval
    items = [{"entry_id": r["entry_id"], "vendor": r["vendor"], "amount": round(r["amount"], 2),
              "date": None if r["date"] is None or str(r["date"]) == "NaT" else str(r["date"])[:10], "reason": why}
             for r, why in chosen.values()]
    items.sort(key=lambda x: -x["amount"])
    covered = sum(i["amount"] for i in items)
    return {"n": len(items), "interval": round(interval, 2), "coverage_pct": round(100 * covered / total, 1), "items": items}
