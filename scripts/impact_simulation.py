"""Impact simulation (SIMULATED results, not real-world impact).

For each of the 3 simulated hospitals x 9 medicines, 500 runs over 14 days:
  true daily demand ~ Poisson(normal demand x the day's signal multiplier)  (assumes the rules are right)
  routine resupply of 30 days' normal demand arrives on day 10 (the lead time) in both arms
  WITHOUT MedBridge: nothing else (stock looked fine against normal demand)
  WITH MedBridge:    the recommended extra order is placed today; it arrives at the lead time
                     (day 10), or on day 3 as an emergency order if the alert was already urgent

Run:  python scripts/impact_simulation.py      -> writes docs/impact_results.md
"""
import math
import os
import random
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from medbridge import db, seed, surge  # noqa: E402

RUNS, SEED, TODAY = 500, 42, date(2026, 11, 29)


def poisson(rng, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while p > L:
        k += 1
        p *= rng.random()
    return k - 1


def simulate(a, extra, arrive_day, rng):
    stock, unmet, out_days = a["available"], 0, 0
    for i, d in enumerate(a["daily"]):
        if i == a["lead_time_days"]:
            stock += round(a["base_daily"] * 30)
        if extra and i == arrive_day:
            stock += extra
        want = poisson(rng, d["expected_demand"])
        got = min(stock, want)
        stock -= got
        if got < want:
            unmet += want - got
            out_days += 1
    return unmet, out_days, stock


def main():
    conn = db.connect(":memory:")
    fid = seed.seed(conn, TODAY)
    alerts = [a for f in fid.values() for a in surge.facility_alerts(conn, f, TODAY)]
    rng = random.Random(SEED)
    tot = {"base": [0, 0], "mb": [0, 0]}
    per = []
    extra_units = 0
    for a in alerts:
        arrive = 3 if a["urgent"] else a["lead_time_days"]
        extra = a["recommended_order"] if a["alert"] else 0
        extra_units += extra
        bu = bd = mu = md = 0
        for _ in range(RUNS):
            u, d, _ = simulate(a, 0, 0, rng); bu += u; bd += d
            u, d, _ = simulate(a, extra, arrive, rng); mu += u; md += d
        tot["base"][0] += bu / RUNS; tot["base"][1] += bd / RUNS
        tot["mb"][0] += mu / RUNS; tot["mb"][1] += md / RUNS
        if a["alert"]:
            per.append((a["city"], a["item_name"], ", ".join(s["label"] for s in a["signals"]),
                        bd / RUNS, md / RUNS, bu / RUNS, mu / RUNS, extra))
    lines = [
        "# Impact assessment - SIMULATION RESULTS",
        "",
        "> Results from a simulation on invented stock, demand and news data. They are **not** real-world impact. "
        "They also assume the demand rules are correct, which still needs checking against real dispensing data.",
        "",
        f"Setup: 3 simulated hospitals (Kano, Abuja, Lagos) x 9 seasonal medicines, 14 days, {RUNS} runs each, random "
        "daily demand around the signal-adjusted level. Both arms get the routine resupply on day 10. With MedBridge, "
        "the recommended extra order is placed today (emergency delivery on day 3 when the alert is already urgent).",
        "",
        "## Totals across all 27 hospital-medicine pairs (mean per 14 days)",
        "",
        "| Measure | Without MedBridge | With MedBridge |",
        "|---|---|---|",
        f"| Stockout days | {tot['base'][1]:.1f} | {tot['mb'][1]:.1f} |",
        f"| Patient-demand units not met | {tot['base'][0]:.0f} | {tot['mb'][0]:.0f} |",
        f"| Extra units ordered | 0 | {extra_units} |",
        "",
        "## Per alert",
        "",
        "| City | Medicine | Signals | Stockout days without -> with | Unmet units without -> with | Extra ordered |",
        "|---|---|---|---|---|---|",
    ]
    for c, i, s, bd, md, bu, mu, ex in per:
        lines.append(f"| {c} | {i} | {s} | {bd:.1f} -> {md:.1f} | {bu:.0f} -> {mu:.0f} | {ex} |")
    lines += [
        "",
        "## Reading the results",
        "",
        "- Urgent alerts (Kano) were already inside the resupply window: these results depend on an emergency "
        "delivery by day 3. On a normal 10-day lead time they would still run short, so earlier signals matter most.",
        "- In Abuja and Lagos the alerts mostly restore the safety margin rather than prevent stockouts in this window.",
        "- Orders are sized only for the resupply window (lead time + safety days), so MedBridge does not encourage "
        "bulk buying that later expires (SDG 12.5: less waste, less unnecessary procurement).",
        "- Items with no active signal get no extra order, which avoids blanket over-stocking.",
        "",
        "## Limits",
        "",
        "- Invented stock, dispensing history and news items; weather can be live but defaults to a simulated forecast.",
        "- Uplift percentages are proposed assumptions for pharmacist review, not clinical evidence.",
        "- Stock planning only: MedBridge gives no diagnosis or treatment advice.",
    ]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "impact_results.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
