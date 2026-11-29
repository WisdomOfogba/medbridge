"""Impact simulation (SIMULATED results, not real-world impact).

Compares 60 days across the three simulated hospitals WITHOUT and WITH MedBridge, using the
seeded stock and the two transfers MedBridge proposes in the demo:
  - shortage rescue: 80 AL packs, Hospital B -> Hospital R
  - expiry rescue:  250 SP packs, Hospital B -> Hospital R (B's batch expires on day 45)
Daily demand is random (Poisson around each facility's seeded forecast); 500 runs.
Every facility receives a routine resupply of 30 days' demand on days 10 and 40.

Run:  python scripts/impact_simulation.py      -> writes docs/impact_results.md
"""
import os
import random
import statistics as stats

RUNS, DAYS, SEED = 500, 60, 42
LEAD = 10

# facility -> item -> list of [qty, expiry_day]  (from medbridge/seed.py, usable stock only)
START = {
    "R": {"AL": [[40, 120], [20, 210]], "SP": [[20, 300]]},
    "A": {"AL": [[100, 150], [50, 260]], "SP": [[50, 280]]},
    "B": {"AL": [[100, 160], [200, 300]], "SP": [[400, 45]]},
}
DEMAND = {("R", "AL"): 10, ("A", "AL"): 10, ("B", "AL"): 8, ("R", "SP"): 6, ("A", "SP"): 4, ("B", "SP"): 3}
TRANSFERS = [("B", "R", "AL", 80), ("B", "R", "SP", 250)]


def poisson(rng, lam):
    # Knuth's algorithm (small lambdas)
    import math
    L, k, p = math.exp(-lam), 0, 1.0
    while p > L:
        k += 1
        p *= rng.random()
    return k - 1


def take(batches, qty):
    """FEFO: remove qty from earliest-expiring batches; return list of moved [qty, expiry]."""
    moved = []
    for b in sorted(batches, key=lambda b: b[1]):
        q = min(b[0], qty)
        if q:
            b[0] -= q
            moved.append([q, b[1]])
            qty -= q
    return moved


def run(with_medbridge, rng):
    stock = {f: {i: [list(b) for b in bs] for i, bs in items.items()} for f, items in START.items()}
    if with_medbridge:
        for src, dst, item, q in TRANSFERS:
            if item == "SP":   # expiry rescue moves the expiring batch specifically
                b = stock[src][item][0]; b[0] -= q; stock[dst][item].append([q, b[1]])
            else:
                stock[dst][item].extend(take(stock[src][item], q))
    unmet = {k: 0 for k in DEMAND}
    stockout_days = {k: 0 for k in DEMAND}
    expired = {k: 0 for k in DEMAND}
    for day in range(DAYS):
        if day in (LEAD, LEAD + 30):
            for (f, i), d in DEMAND.items():
                stock[f][i].append([d * 30, day + 365])
        for (f, i), d in DEMAND.items():
            bs = stock[f][i]
            for b in bs:                     # expire
                if b[1] <= day and b[0] > 0:
                    expired[(f, i)] += b[0]; b[0] = 0
            want = poisson(rng, d)
            got = sum(q for q, _ in take(bs, want))
            if got < want:
                unmet[(f, i)] += want - got
                stockout_days[(f, i)] += 1
    return unmet, stockout_days, expired


def summarise(results):
    tot = lambda r, idx: sum(r[idx].values())
    return {
        "unmet_units": [tot(r, 0) for r in results],
        "stockout_days": [tot(r, 1) for r in results],
        "expired_units": [tot(r, 2) for r in results],
        "R_AL_stockout_days": [r[1][("R", "AL")] for r in results],
        "R_SP_stockout_days": [r[1][("R", "SP")] for r in results],
        "B_SP_expired": [r[2][("B", "SP")] for r in results],
    }


def fmt(xs):
    s = sorted(xs)
    return f"{stats.mean(xs):.1f} (90% range {s[int(.05 * len(s))]}-{s[int(.95 * len(s)) - 1]})"


def main():
    rng = random.Random(SEED)
    base = summarise([run(False, rng) for _ in range(RUNS)])
    rng = random.Random(SEED)
    mb = summarise([run(True, rng) for _ in range(RUNS)])
    rows = [
        ("Patient-demand units not met (all 3 hospitals, AL + SP)", "unmet_units"),
        ("Facility-item stockout days", "stockout_days"),
        ("Hospital R stockout days - Artemether-Lumefantrine", "R_AL_stockout_days"),
        ("Hospital R stockout days - Sulfadoxine-Pyrimethamine", "R_SP_stockout_days"),
        ("Units expired unused (all)", "expired_units"),
        ("Hospital B SP packs expired unused", "B_SP_expired"),
    ]
    lines = [
        "# Impact assessment - SIMULATION RESULTS",
        "",
        "> These are results from a simulation on invented data. They are **not** real-world impact and "
        "do not prove MedBridge works in Nigerian facilities.",
        "",
        f"Setup: 3 simulated Lagos hospitals, 2 malaria medicines, {DAYS} days, {RUNS} runs with random daily "
        "demand (Poisson around each seeded forecast), routine monthly resupply of 30 days' demand arriving on days 10 and 40. "
        "MedBridge run = the two transfers the agent proposes in the demo (80 AL packs and 250 SP packs, "
        "Hospital B to Hospital R), approved by both pharmacists on day 0.",
        "",
        "| Measure (mean over runs) | Without MedBridge | With MedBridge |",
        "|---|---|---|",
    ]
    for label, k in rows:
        lines.append(f"| {label} | {fmt(base[k])} | {fmt(mb[k])} |")
    lines += [
        "",
        "## Demo measures (direct counts from the prototype)",
        "",
        "| Measure | Value |",
        "|---|---|",
        "| Shortage quantity covered (AL, Hospital R) | 80 packs, with no donor below its floor (A offered only its safe 10) |",
        "| Expiring units offered for use (SP, Hospital B to R) | 250 of 265 excess packs |",
        "| Unusable batches with a recorded handover | 1 expired AL batch (30 packs), demo certificate reference |",
        "",
        "## Expected benefits (not measured)",
        "",
        "- Fewer emergency purchases: the agent checks nearby safe stock before drafting a purchase request.",
        "- Less pharmaceutical waste (SDG 12.5) and recorded, regulated handover of what cannot be used (SDG 12.4).",
        "- Pharmacists keep control: every movement has two named approvals and an append-only history.",
        "",
        "## Limits",
        "",
        "- Invented demand, stock and distances (straight-line, not road travel time).",
        "- One scenario; real benefit depends on how often nearby facilities hold safe surplus, which still "
        "needs confirming with pharmacists.",
        "- Facility-to-facility transfers are not yet confirmed as permitted; a pilot needs PCN and NAFDAC advice.",
    ]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "impact_results.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
