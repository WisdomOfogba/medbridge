"""Module 3: Safe disposition. MedBridge only records and routes; it does not treat or process waste.

Records move flagged -> confirmed -> handed_over -> closed. Closing needs a certificate or receipt
reference. Staff may pick a stricter route; the system blocks a looser one.
Handlers in the demo are labelled PLACEHOLDERS; none has agreed to accept these items."""
from datetime import date

from . import config, db
from .access import User, require

ROUTE_LABEL = {
    "reuse": "Reuse (only after all transfer rules pass)",
    "recycling": "Recycling (only after staff confirm)",
    "quarantine": "Quarantine",
    "regulated_disposal": "Regulated disposal via an approved handler",
    "clinical_waste_disposal": "Regulated clinical waste disposal",
}

# condition -> (suggested route, rule text, allowed routes: suggested + stricter ones)
RULES = {
    "expired": ("regulated_disposal", "Expired medicine: regulated disposal; never reused or recycled",
                ["regulated_disposal"]),
    "recalled": ("quarantine", "Recalled item: quarantine", ["quarantine", "regulated_disposal"]),
    "damaged": ("quarantine", "Damaged item: quarantine", ["quarantine", "regulated_disposal"]),
    "unknown": ("quarantine", "Unknown item: quarantine", ["quarantine", "regulated_disposal"]),
    "used_contaminated": ("clinical_waste_disposal",
                          "Used or contaminated syringes, sharps, gloves or lab items: regulated clinical waste; "
                          "never resold or recycled", ["clinical_waste_disposal"]),
    "opened_sterile": ("regulated_disposal", "Opened gloves or sterile items: never reused; regulated disposal, "
                       "or quarantine if staff are unsure", ["regulated_disposal", "quarantine", "clinical_waste_disposal"]),
    "unused_sealed": ("reuse", "Unused, unexpired, sealed supplies: reuse after all transfer rules pass",
                      ["reuse", "quarantine", "regulated_disposal"]),
    "clean_packaging": ("recycling", "Clean, never-contaminated packaging or non-hazardous lab plastic: "
                        "recycling only after staff confirm", ["recycling", "regulated_disposal"]),
}
CONDITION_LABEL = {
    "expired": "Expired medicine", "recalled": "Recalled", "damaged": "Damaged", "unknown": "Unknown item",
    "used_contaminated": "Used/contaminated sharps, gloves or lab items", "opened_sterile": "Opened gloves/sterile items",
    "unused_sealed": "Unused, unexpired, sealed", "clean_packaging": "Clean packaging / non-hazardous plastic",
}
HANDLER_KIND = {"regulated_disposal": "regulated_disposal", "clinical_waste_disposal": "clinical_waste",
                "recycling": "recycling"}


class DispositionError(Exception):
    pass


STAFF = {"pharmacist", "waste_officer", "platform_admin"}


def detect_condition(batch: dict, today: date | None = None) -> str | None:
    today = today or config.today()
    if batch["expiry"] and date.fromisoformat(batch["expiry"]) <= today:
        return "expired"
    if batch["recalled"]:
        return "recalled"
    return None


def suggest_route(conn, batch_id: int, condition: str | None = None) -> dict:
    """Rule-based route for a batch, with the rule shown."""
    b = dict(conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone())
    cond = condition or detect_condition(b) or "unknown"
    if cond == "unused_sealed" and detect_condition(b):
        cond = detect_condition(b)          # an expired/recalled batch can never be called reusable
    route, rule, allowed = RULES[cond]
    return {"batch_id": batch_id, "batch_no": b["batch_no"], "condition": cond, "suggested_route": route,
            "rule": rule, "allowed_routes": allowed}


def flag(conn, user: User, batch_id: int, condition: str | None = None, quantity: int | None = None) -> dict:
    b = dict(conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone())
    require(user, STAFF, b["facility_id"])
    s = suggest_route(conn, batch_id, condition)
    with db.tx(conn):
        open_rec = conn.execute("SELECT * FROM disposition_records WHERE batch_id=? AND status!='closed'",
                                (batch_id,)).fetchone()
        if open_rec:
            return dict(open_rec)
        qty = quantity or (b["quantity"] - b["reserved"])
        if b["reserved"]:
            raise DispositionError("Batch has stock reserved for a transfer; cancel that first.")
        rid = conn.execute(
            "INSERT INTO disposition_records (batch_id,facility_id,condition,quantity,suggested_route,rule,status,flagged_by)"
            " VALUES (?,?,?,?,?,?,'flagged',?)",
            (batch_id, b["facility_id"], s["condition"], qty, s["suggested_route"], s["rule"], user.id)).lastrowid
        if b["status"] == "active":          # flagged stock leaves usable stock immediately
            conn.execute("UPDATE batches SET status='quarantined' WHERE id=?", (batch_id,))
        db.audit(conn, "disposition:flagged", "disposition", rid, f"{s['condition']} -> {s['suggested_route']}", user.id)
    return get(conn, rid)


def get(conn, rid):
    return dict(conn.execute("SELECT * FROM disposition_records WHERE id=?", (rid,)).fetchone())


def confirm(conn, user: User, rid: int, route: str, reason: str = "") -> dict:
    r = get(conn, rid)
    require(user, STAFF, r["facility_id"])
    allowed = RULES[r["condition"]][2]
    if route not in allowed:
        raise DispositionError(f"Route '{route}' is looser than the rules allow for '{r['condition']}'. "
                               f"Allowed: {', '.join(allowed)}")
    if route != r["suggested_route"] and not reason.strip():
        raise DispositionError("A reason is required when changing the suggested route.")
    with db.tx(conn):
        r = get(conn, rid)
        if r["status"] != "flagged":
            return r
        conn.execute("UPDATE disposition_records SET route=?, status='confirmed', confirmed_by=?, "
                     "confirmed_at=datetime('now'), reason=? WHERE id=? AND status='flagged'",
                     (route, user.id, reason or "accepted suggested route", rid))
        db.audit(conn, "disposition:confirmed", "disposition", rid, f"route={route}; reason={reason}", user.id)
        if route == "reuse":
            conn.execute("UPDATE batches SET status='active' WHERE id=?", (r["batch_id"],))
            conn.execute("UPDATE disposition_records SET status='closed', closed_at=datetime('now'), "
                         "certificate_ref='N/A - returned to stock' WHERE id=?", (rid,))
            db.audit(conn, "disposition:closed", "disposition", rid, "returned to usable stock", user.id)
    return get(conn, rid)


def handover(conn, user: User, rid: int, handler_id: int | None = None, certificate_ref: str = "") -> dict:
    """Record handover to a (placeholder) handler. Stock leaves the facility once, here."""
    r = get(conn, rid)
    require(user, STAFF, r["facility_id"])
    with db.tx(conn):
        r = get(conn, rid)
        if r["status"] in ("handed_over", "closed"):
            return r
        if r["status"] != "confirmed":
            raise DispositionError("Confirm the route first.")
        if r["route"] == "quarantine":
            raise DispositionError("Quarantined items stay on site until staff choose a final route.")
        if handler_id is None:
            h = conn.execute("SELECT id FROM handlers WHERE kind=?", (HANDLER_KIND[r["route"]],)).fetchone()
            handler_id = h["id"]
        conn.execute("UPDATE disposition_records SET status='handed_over', handler_id=?, certificate_ref=?, "
                     "handed_over_at=datetime('now') WHERE id=?", (handler_id, certificate_ref or None, rid))
        conn.execute("UPDATE batches SET quantity=quantity-?, status=CASE WHEN quantity-?=0 THEN 'disposed' ELSE status END "
                     "WHERE id=?", (r["quantity"], r["quantity"], r["batch_id"]))
        conn.execute("INSERT INTO stock_movements (batch_id,delta,reason,user_id) VALUES (?,?,?,?)",
                     (r["batch_id"], -r["quantity"], f"handed over: {r['route']}", user.id))
        db.audit(conn, "disposition:handed_over", "disposition", rid, f"handler={handler_id}", user.id)
    return get(conn, rid)


def close(conn, user: User, rid: int, certificate_ref: str) -> dict:
    r = get(conn, rid)
    require(user, STAFF, r["facility_id"])
    ref = (certificate_ref or r["certificate_ref"] or "").strip()
    if not ref:
        raise DispositionError("Closing needs a certificate or receipt reference.")
    with db.tx(conn):
        r = get(conn, rid)
        if r["status"] == "closed":
            return r
        if r["status"] != "handed_over":
            raise DispositionError("Record the handover first.")
        conn.execute("UPDATE disposition_records SET status='closed', certificate_ref=?, closed_at=datetime('now') "
                     "WHERE id=?", (ref, rid))
        db.audit(conn, "disposition:closed", "disposition", rid, f"ref={ref}", user.id)
    return get(conn, rid)
