"""Module 1: Track and forecast. Code does every calculation; the AI only coordinates and explains.

Every result carries the inputs used, so staff can check it (NFR-07)."""
import math
from dataclasses import dataclass, asdict, field
from datetime import date, timedelta

from . import config


# ---------- pure formulas (PRD section 5) ----------

def days_of_cover(available: float, daily_forecast: float | None) -> float | None:
    if not daily_forecast:
        return None
    return available / daily_forecast


def is_shortage(available: float, daily_forecast: float | None, lead: int, safety: int) -> bool:
    doc = days_of_cover(available, daily_forecast)
    return doc is not None and doc < lead + safety


def quantity_needed(daily_forecast: float, lead: int, safety: int, available: float, incoming: float = 0) -> int:
    return max(0, math.ceil(daily_forecast * (lead + safety) - available - incoming))


def safe_to_share(available: float, daily_forecast: float | None, lead: int, safety: int) -> int:
    """Incoming stock is deliberately NOT counted: it never raises a donor's Safe-to-Share."""
    if not daily_forecast:          # no forecast or zero forecast -> never offered automatically
        return 0
    safety_stock = daily_forecast * safety
    return max(0, math.floor(available - daily_forecast * lead - safety_stock))


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def expiry_excess(batches: list[dict], daily_forecast: float | None, today: date) -> list[dict]:
    """Earliest-expiring batch is used first. Excess = quantity not expected to be used before expiry.
    `batches`: dicts with id, expiry (date), available."""
    out, used_before = [], 0.0
    for b in sorted(batches, key=lambda b: b["expiry"]):
        days_left = (b["expiry"] - today).days
        can_use_total = (daily_forecast or 0) * max(0, days_left)
        will_use = max(0.0, min(b["available"], can_use_total - used_before))
        used_before += will_use
        excess = max(0, math.floor(b["available"] - will_use))
        out.append({**b, "days_left": days_left, "expected_use": math.floor(will_use), "excess": excess})
    return out


# ---------- DB-backed views ----------

@dataclass
class ItemStatus:
    facility_id: int
    item_id: int
    item_name: str
    on_hand: int
    usable: int
    reserved: int
    available: int
    history_days: int
    daily_forecast: float | None
    season_factor: float
    lead_time_days: int
    safety_days: int
    confirmed_incoming: int
    days_of_cover: float | None
    shortage: bool
    quantity_needed: int
    safe_to_share: int
    enough_data: bool
    qty_per_case: int | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def _settings(conn, facility_id, item_id):
    r = conn.execute("SELECT * FROM facility_item_settings WHERE facility_id=? AND item_id=?",
                     (facility_id, item_id)).fetchone()
    if r:
        return dict(r)
    return {"lead_time_days": config.DEFAULT_LEAD_TIME_DAYS, "safety_days": config.DEFAULT_SAFETY_DAYS,
            "season_factor": 1.0, "confirmed_incoming": 0, "qty_per_case": None}


def usable_batches(conn, facility_id, item_id, today: date | None = None):
    """Usable = not expired, not recalled, not quarantined/disposed."""
    today = today or config.today()
    rows = conn.execute(
        """SELECT * FROM batches WHERE facility_id=? AND item_id=? AND status='active' AND recalled=0
           AND quantity > 0 AND expiry IS NOT NULL AND expiry > ? ORDER BY expiry""",
        (facility_id, item_id, today.isoformat())).fetchall()
    return [dict(r) for r in rows]


def forecast(conn, facility_id, item_id, today: date | None = None):
    """Average daily dispensing over the last 28 days, skipping stockout days (zero during a stockout
    is not zero demand), times the season factor. Under 14 usable days -> not enough data."""
    today = today or config.today()
    start = (today - timedelta(days=config.FORECAST_WINDOW_DAYS)).isoformat()
    rows = conn.execute(
        """SELECT quantity FROM dispensing_records WHERE facility_id=? AND item_id=? AND day>=? AND day<?
           AND stockout=0""", (facility_id, item_id, start, today.isoformat())).fetchall()
    n = len(rows)
    s = _settings(conn, facility_id, item_id)
    if n < config.MIN_HISTORY_DAYS:
        return None, n, s
    return sum(r["quantity"] for r in rows) / n * s["season_factor"], n, s


def item_status(conn, facility_id, item_id, today: date | None = None) -> ItemStatus:
    today = today or config.today()
    item = conn.execute("SELECT name FROM items WHERE id=?", (item_id,)).fetchone()
    on_hand = conn.execute("SELECT COALESCE(SUM(quantity),0) q FROM batches WHERE facility_id=? AND item_id=? "
                           "AND status!='disposed'", (facility_id, item_id)).fetchone()["q"]
    ub = usable_batches(conn, facility_id, item_id, today)
    usable = sum(b["quantity"] for b in ub)
    reserved = sum(b["reserved"] for b in ub)
    available = usable - reserved
    fc, n, s = forecast(conn, facility_id, item_id, today)
    lead, safety = s["lead_time_days"], s["safety_days"]
    notes = []
    if fc is None:
        notes.append(f"Not enough data: {n} usable days of history (need {config.MIN_HISTORY_DAYS}).")
    elif fc == 0:
        notes.append("Forecast is zero: not offered as a donor automatically.")
    doc = days_of_cover(available, fc)
    return ItemStatus(
        facility_id=facility_id, item_id=item_id, item_name=item["name"], on_hand=on_hand, usable=usable,
        reserved=reserved, available=available, history_days=n,
        daily_forecast=round(fc, 2) if fc is not None else None, season_factor=s["season_factor"],
        lead_time_days=lead, safety_days=safety, confirmed_incoming=s["confirmed_incoming"],
        days_of_cover=round(doc, 1) if doc is not None else None,
        shortage=is_shortage(available, fc, lead, safety),
        quantity_needed=quantity_needed(fc, lead, safety, available, s["confirmed_incoming"]) if fc else 0,
        safe_to_share=safe_to_share(available, fc, lead, safety),
        enough_data=fc is not None, qty_per_case=s["qty_per_case"], notes=notes,
    )


def expiry_risks(conn, facility_id, today: date | None = None):
    today = today or config.today()
    out = []
    for it in conn.execute("SELECT DISTINCT item_id FROM batches WHERE facility_id=?", (facility_id,)):
        fc, _, _ = forecast(conn, facility_id, it["item_id"], today)
        ub = usable_batches(conn, facility_id, it["item_id"], today)
        bl = [{"id": b["id"], "batch_no": b["batch_no"], "expiry": date.fromisoformat(b["expiry"]),
               "available": b["quantity"] - b["reserved"]} for b in ub]
        for e in expiry_excess(bl, fc, today):
            if e["excess"] > 0:
                e["item_id"] = it["item_id"]
                e["daily_forecast"] = fc
                out.append(e)
    return out


def stock_coverage(conn, facility_id, item_ids, today=None):
    """Supply readiness (not beds or staff): lowest of available / qty per case, rounded down."""
    vals = []
    for iid in item_ids:
        st = item_status(conn, facility_id, iid, today)
        if st.qty_per_case:
            vals.append((st.available // st.qty_per_case, st.item_name))
    return min(vals) if vals else None
