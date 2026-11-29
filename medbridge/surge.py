"""Demand-surge early warning: weather and news signals -> explainable demand uplifts -> stock-up alerts.

Code does every calculation. Each uplift comes from a named rule that staff can read and question.
Rule percentages are PROPOSED assumptions for the prototype, not clinical evidence; a pharmacist
should review them. This is stock planning, not treatment advice.
"""
import json
import math
import urllib.request
from datetime import date, timedelta

from . import calc, config, db

ITEM = {"vitc": 1, "para": 2, "cough": 3, "lorat": 4, "salb": 5, "eye": 6, "ors": 7, "zinc": 8, "al": 9}

# signal -> (label, why, {item_id: uplift as a fraction})
RULES = {
    "harmattan": ("Harmattan (dust / very dry air)",
                  "Dust and dry air drive catarrh, coughs, allergies, asthma attacks and eye irritation",
                  {1: .40, 2: .25, 3: .50, 4: .40, 5: .35, 6: .60}),
    "cold_nights": ("Cold nights",
                    "Cold nights are linked to more colds and flu-like illness",
                    {1: .20, 2: .15, 3: .25}),
    "heavy_rain": ("Heavy rain",
                   "Standing water raises malaria and diarrhoeal illness in the following weeks",
                   {9: .30, 7: .20}),
    "heat": ("Heat",
             "Very hot days increase dehydration",
             {7: .30}),
    "cholera_outbreak": ("Cholera / diarrhoea outbreak report",
                         "Outbreak reports mean more diarrhoea cases needing ORS and zinc",
                         {7: .80, 8: .80}),
    "population_inflow": ("Visitor surge",
                          "More people in the city means more demand for every common medicine",
                          {}),            # uplift taken from the news item, applied to all items
    "harmattan_advisory": ("Harmattan advisory (news)",
                           "Official advisory of Harmattan conditions",
                           {}),           # used only when no weather data shows Harmattan that day
}
NEWS_SIGNALS = ["cholera_outbreak", "population_inflow", "harmattan_advisory"]
MAX_MULTIPLIER = 2.5

# weather thresholds (proposed)
DUST_UGM3 = 150
DRY_RH = 25
COLD_NIGHT_C = 17
HEAVY_RAIN_MM = 20
HOT_C = 37


def weather_signals(w: dict) -> list[tuple[str, str]]:
    out = []
    if (w.get("dust") is not None and w["dust"] >= DUST_UGM3) or (w.get("rh_min") is not None and w["rh_min"] < DRY_RH):
        bits = []
        if w.get("dust") is not None:
            bits.append(f"dust {w['dust']:.0f} ug/m3 (>= {DUST_UGM3})" if w["dust"] >= DUST_UGM3 else f"dust {w['dust']:.0f}")
        if w.get("rh_min") is not None:
            bits.append(f"min humidity {w['rh_min']:.0f}%" + (f" (< {DRY_RH}%)" if w["rh_min"] < DRY_RH else ""))
        out.append(("harmattan", ", ".join(bits)))
    if w.get("tmin") is not None and w["tmin"] < COLD_NIGHT_C:
        out.append(("cold_nights", f"night low {w['tmin']:.0f} C (< {COLD_NIGHT_C} C)"))
    if w.get("precip") is not None and w["precip"] >= HEAVY_RAIN_MM:
        out.append(("heavy_rain", f"rain {w['precip']:.0f} mm (>= {HEAVY_RAIN_MM} mm)"))
    if w.get("tmax") is not None and w["tmax"] >= HOT_C:
        out.append(("heat", f"high {w['tmax']:.0f} C (>= {HOT_C} C)"))
    return out


# ---------- data sources ----------

def fetch_live_weather(conn, city, lat, lon, today: date) -> bool:
    """Open-Meteo (free, no key). Stores rows with source='open-meteo'. Returns False on any failure."""
    try:
        u = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&daily=temperature_2m_max,"
             "temperature_2m_min,precipitation_sum,relative_humidity_2m_min&timezone=Africa%%2FLagos&forecast_days=14"
             % (lat, lon))
        d = json.load(urllib.request.urlopen(u, timeout=6))["daily"]
        dust = {}
        try:
            a = json.load(urllib.request.urlopen(
                "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=%s&longitude=%s&hourly=dust"
                "&timezone=Africa%%2FLagos&forecast_days=5" % (lat, lon), timeout=6))["hourly"]
            for t, v in zip(a["time"], a["dust"]):
                if v is not None:
                    dust[t[:10]] = max(dust.get(t[:10], 0), v)
        except Exception:
            pass
        with db.tx(conn):
            conn.execute("DELETE FROM weather_daily WHERE city=? AND source='open-meteo'", (city,))
            for i, day in enumerate(d["time"]):
                conn.execute("INSERT INTO weather_daily (city,day,tmax,tmin,rh_min,precip,dust,source) VALUES "
                             "(?,?,?,?,?,?,?,'open-meteo')", (city, day, d["temperature_2m_max"][i],
                                                              d["temperature_2m_min"][i], d["relative_humidity_2m_min"][i],
                                                              d["precipitation_sum"][i], dust.get(day)))
            db.audit(conn, "weather:fetched", detail=f"{city} live from Open-Meteo", actor="system")
        return True
    except Exception:
        return False


def weather(conn, city, today: date, horizon: int, live: bool = False):
    """Daily weather for today..today+horizon-1. Live rows if requested and present, else simulated."""
    src = "simulated"
    if live:
        has = conn.execute("SELECT COUNT(*) c FROM weather_daily WHERE city=? AND source='open-meteo' AND day>=?",
                           (city, today.isoformat())).fetchone()["c"]
        if has:
            src = "open-meteo"
    rows = conn.execute("SELECT * FROM weather_daily WHERE city=? AND source=? AND day>=? ORDER BY day LIMIT ?",
                        (city, src, today.isoformat(), horizon)).fetchall()
    return [dict(r) for r in rows], src


def news(conn, city, day: date):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM news_signals WHERE city=? AND start_day<=? AND end_day>=?", (city, day.isoformat(), day.isoformat()))]


# ---------- the surge calculation ----------

def daily_multipliers(conn, facility, item_id, today: date, horizon: int, live=False):
    """For each day in the horizon: multiplier = 1 + sum of active uplifts (capped), with reasons."""
    wx, src = weather(conn, facility["city"], today, horizon, live)
    wx_by_day = {w["day"]: w for w in wx}
    out = []
    for k in range(horizon):
        d = today + timedelta(days=k)
        active = {}
        w = wx_by_day.get(d.isoformat())
        if w:
            for sig, why in weather_signals(w):
                active[sig] = (RULES[sig][2].get(item_id, 0), f"{RULES[sig][0]}: {why} [{src} weather]")
        for n in news(conn, facility["city"], d):
            sig = n["signal"]
            if sig == "population_inflow":
                active[sig] = ((n["uplift_pct"] or 0) / 100, f"{RULES[sig][0]} +{n['uplift_pct']:.0f}%: "
                               f"\"{n['headline']}\" ({n['source']})")
            elif sig == "harmattan_advisory":
                if "harmattan" not in active:
                    active["harmattan"] = (RULES["harmattan"][2].get(item_id, 0),
                                           f"{RULES['harmattan'][0]} from news: \"{n['headline']}\" ({n['source']})")
            elif sig in RULES:
                active[sig] = (RULES[sig][2].get(item_id, 0), f"{RULES[sig][0]}: \"{n['headline']}\" ({n['source']})")
        active = {s: v for s, v in active.items() if v[0] > 0}
        mult = min(MAX_MULTIPLIER, 1 + sum(v[0] for v in active.values()))
        out.append({"day": d, "multiplier": mult, "signals": active})
    return out, src


def surge_alert(conn, facility_id: int, item_id: int, today: date | None = None, live=False) -> dict:
    today = today or config.today()
    fac = dict(conn.execute("SELECT * FROM facilities WHERE id=?", (facility_id,)).fetchone())
    st = calc.item_status(conn, facility_id, item_id, today)
    horizon = st.lead_time_days + st.safety_days
    days, src = daily_multipliers(conn, fac, item_id, today, horizon, live)
    base = st.daily_forecast or 0
    baseline_need = base * horizon
    surge_need = sum(base * d["multiplier"] for d in days)
    have = st.available + st.confirmed_incoming
    # projected stockout day under surge demand
    left, stockout = have, None
    for i, d in enumerate(days):
        left -= base * d["multiplier"]
        if left < 0 and stockout is None:
            stockout = i
    if stockout is None and base:
        # beyond the horizon, assume the last day's multiplier continues
        m = days[-1]["multiplier"] if days else 1
        stockout = horizon + max(0, math.floor(left / (base * m)))
    signals = {}
    for d in days:
        for sig, (up, why) in d["signals"].items():
            s = signals.setdefault(sig, {"label": RULES[sig][0], "uplift_pct": round(up * 100), "why": why,
                                         "rule": RULES[sig][1], "days": 0, "first_day": d["day"]})
            s["days"] += 1
    order_by = today + timedelta(days=stockout - st.lead_time_days) if stockout is not None else None
    alert = base > 0 and have < surge_need
    return {
        "facility_id": facility_id, "city": fac["city"], "item_id": item_id, "item_name": st.item_name,
        "available": st.available, "incoming": st.confirmed_incoming, "base_daily": base,
        "history_days": st.history_days, "enough_data": st.enough_data,
        "lead_time_days": st.lead_time_days, "safety_days": st.safety_days, "horizon_days": horizon,
        "baseline_need": math.ceil(baseline_need), "surge_need": math.ceil(surge_need),
        "extra_from_signals": math.ceil(surge_need - baseline_need),
        "peak_multiplier": max((d["multiplier"] for d in days), default=1),
        "days_of_cover_baseline": round(st.available / base, 1) if base else None,
        "stockout_in_days": stockout, "order_by": order_by,
        "urgent": order_by is not None and order_by <= today,
        "alert": alert, "ok_without_signals": have >= baseline_need,
        "recommended_order": max(0, math.ceil(surge_need - have)),
        "signals": list(signals.values()), "weather_source": src,
        "daily": [{"day": d["day"].isoformat(), "multiplier": round(d["multiplier"], 2),
                   "expected_demand": round(base * d["multiplier"], 1)} for d in days],
    }


def facility_alerts(conn, facility_id: int, today=None, live=False) -> list[dict]:
    items = [r["item_id"] for r in conn.execute("SELECT DISTINCT item_id FROM batches WHERE facility_id=?", (facility_id,))]
    res = [surge_alert(conn, facility_id, i, today, live) for i in items]
    return sorted(res, key=lambda a: (not a["alert"], not a["urgent"], a["stockout_in_days"] or 999))
