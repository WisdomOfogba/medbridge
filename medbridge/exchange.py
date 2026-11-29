"""Module 2: Safe exchange. Requests, approvals, reservations, dispatch and receipt.

Rules enforced here (not in the UI, not in the agent):
  BR-01 batch has batch no, expiry, NAFDAC no, storage + packaging OK, no recall
  BR-02 controlled and temperature-sensitive medicines are blocked
  BR-03 enough shelf life left (proposed minimum 30 days)
  BR-04 eligibility and quantity rechecked at donor approval and again at dispatch
  BR-05 a donor may refuse anything
  BR-06 both approvals come from named people at the two facilities
  NFR-03/04 every state change runs in one exclusive transaction; repeats never move stock twice
"""
import math
from datetime import date

from . import calc, config, db
from .access import AccessDenied, User, require

OPEN_STATES = ("requested", "donor_approved", "accepted")
PHARM = {"pharmacist", "platform_admin"}
STAFF = {"pharmacist", "waste_officer", "platform_admin"}


class TransferError(Exception):
    pass


# ---------- eligibility ----------

def batch_block_reason(b: dict, item: dict, today: date) -> str | None:
    if item["controlled"]:
        return "BR-02: controlled medicine"
    if item["temp_sensitive"]:
        return "BR-02: temperature-sensitive medicine"
    if b["recalled"]:
        return "BR-01: recall flag"
    if not (b["batch_no"] and b["expiry"] and b["nafdac_no"]):
        return "BR-01: missing batch number, expiry or NAFDAC number"
    if not (b["storage_ok"] and b["packaging_ok"]):
        return "BR-01: storage or packaging condition not declared OK"
    if b["status"] != "active":
        return f"batch is {b['status']}"
    days_left = (date.fromisoformat(b["expiry"]) - today).days
    if days_left < config.MIN_SHELF_LIFE_DAYS:
        return f"BR-03: only {days_left} days of shelf life (minimum {config.MIN_SHELF_LIFE_DAYS})"
    return None


def eligible_batches(conn, facility_id, item_id, today=None):
    today = today or config.today()
    item = dict(conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())
    rows = conn.execute("SELECT * FROM batches WHERE facility_id=? AND item_id=? AND quantity>reserved "
                        "ORDER BY expiry", (facility_id, item_id)).fetchall()
    return [dict(b) for b in rows if batch_block_reason(dict(b), item, today) is None]


def _facility(conn, fid):
    return dict(conn.execute("SELECT * FROM facilities WHERE id=?", (fid,)).fetchone())


def _offerable(conn, facility_id, item_id, today=None):
    """What a donor could offer right now: min(Safe-to-Share, eligible unreserved quantity)."""
    st = calc.item_status(conn, facility_id, item_id, today)
    elig = sum(b["quantity"] - b["reserved"] for b in eligible_batches(conn, facility_id, item_id, today))
    return min(st.safe_to_share, elig), st, elig


# ---------- search ----------

def find_donors(conn, user: User, item_id: int, need: int | None = None, max_km: float | None = None):
    """Nearby candidates with backend-calculated safe quantities. Shows offers only, not inventories (NFR-08)."""
    require(user, {"pharmacist", "facility_admin", "platform_admin"})
    me = _facility(conn, user.facility_id)
    max_km = max_km or config.MAX_DONOR_DISTANCE_KM
    if need is None:
        need = calc.item_status(conn, me["id"], item_id).quantity_needed
    out = []
    for f in conn.execute("SELECT * FROM facilities WHERE id!=?", (me["id"],)):
        dist = calc.haversine_km(me["lat"], me["lon"], f["lat"], f["lon"])
        if dist > max_km:
            continue
        offer, st, elig = _offerable(conn, f["id"], item_id)
        if not st.enough_data or not st.daily_forecast:
            why = "Not offered: no usable forecast, so its own need is unknown."
        elif st.safe_to_share == 0:
            why = (f"Spares nothing: it must keep {st.lead_time_days} days of resupply cover plus "
                   f"{st.safety_days} safety days for itself.")
        else:
            why = (f"Can spare {offer} while keeping {st.lead_time_days} days of resupply cover plus "
                   f"{st.safety_days} safety days of its own stock.")
            if elig < st.safe_to_share:
                why += f" Limited by eligible batches (BR-01..03)."
        out.append({"facility_id": f["id"], "facility": f["name"], "code": f["code"],
                    "distance_km": round(dist, 1), "safe_quantity": offer,
                    "covers_need": offer >= need > 0, "explanation": why})
    out.sort(key=lambda d: (not d["covers_need"], -min(d["safe_quantity"], need or 0), d["distance_km"]))
    return out


def plan_offers(donors: list[dict], need: int, exclude: set[int] = frozenset()):
    """Best single donor that covers the need (nearest), else combine offers (largest first)."""
    cands = [d for d in donors if d["safe_quantity"] > 0 and d["facility_id"] not in exclude]
    full = sorted([d for d in cands if d["safe_quantity"] >= need], key=lambda d: d["distance_km"])
    if full:
        return [(full[0], need)]
    plan, left = [], need
    for d in sorted(cands, key=lambda d: -d["safe_quantity"]):
        if left <= 0:
            break
        q = min(left, d["safe_quantity"])
        plan.append((d, q))
        left -= q
    return plan


def find_takers(conn, user: User, batch_id: int):
    """Facilities able to use expiring stock before it expires. Offer <= excess, donor Safe-to-Share,
    and what the taker can use in time."""
    require(user, {"pharmacist", "facility_admin", "platform_admin"})
    b = dict(conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone())
    require(user, {"pharmacist", "facility_admin", "platform_admin"}, b["facility_id"])
    today = config.today()
    excess_rows = [e for e in calc.expiry_risks(conn, b["facility_id"], today) if e["id"] == batch_id]
    excess = excess_rows[0]["excess"] if excess_rows else 0
    donor_sts = calc.item_status(conn, b["facility_id"], b["item_id"], today).safe_to_share
    item = dict(conn.execute("SELECT * FROM items WHERE id=?", (b["item_id"],)).fetchone())
    block = batch_block_reason(b, item, today)
    me = _facility(conn, b["facility_id"])
    days_left = (date.fromisoformat(b["expiry"]) - today).days
    out = []
    for f in conn.execute("SELECT * FROM facilities WHERE id!=?", (me["id"],)):
        dist = calc.haversine_km(me["lat"], me["lon"], f["lat"], f["lon"])
        if dist > config.MAX_DONOR_DISTANCE_KM:
            continue
        st = calc.item_status(conn, f["id"], b["item_id"], today)
        can_use = max(0, math.floor((st.daily_forecast or 0) * days_left - st.available))
        offer = 0 if block else min(excess, donor_sts, can_use)
        out.append({"facility_id": f["id"], "facility": f["name"], "distance_km": round(dist, 1),
                    "can_use_before_expiry": can_use, "offer_quantity": offer,
                    "explanation": block or (f"Offer = min(excess {excess}, donor Safe-to-Share {donor_sts}, "
                                             f"taker can use {can_use} in {days_left} days)")})
    out.sort(key=lambda d: (-d["offer_quantity"], d["distance_km"]))
    return {"batch_id": batch_id, "excess": excess, "days_left": days_left, "blocked": block, "takers": out}


# ---------- state machine ----------

def _get(conn, tid):
    r = conn.execute("SELECT * FROM transfers WHERE id=?", (tid,)).fetchone()
    if not r:
        raise TransferError(f"Transfer {tid} not found")
    return dict(r)


def _move(conn, t, to_state, user_id, reason=None, extra_sql="", extra_args=()):
    """Guarded transition: only succeeds if the row is still in the state we read."""
    cur = conn.execute(f"UPDATE transfers SET state=?, updated_at=datetime('now'){extra_sql} WHERE id=? AND state=?",
                       (to_state, *extra_args, t["id"], t["state"]))
    if cur.rowcount != 1:
        raise TransferError("Transfer changed meanwhile; reload and try again.")
    conn.execute("INSERT INTO transfer_events (transfer_id,from_state,to_state,user_id,reason) VALUES (?,?,?,?,?)",
                 (t["id"], t["state"], to_state, user_id, reason))
    db.audit(conn, f"transfer:{to_state}", "transfer", t["id"], reason, user_id)


def create_request(conn, user: User, item_id: int, from_facility: int, to_facility: int, quantity: int,
                   kind: str = "shortage", note: str | None = None, by_agent: bool = False) -> dict:
    """Creates one request within the safe quantity. Shortage: the receiver asks. Expiry: the holder offers."""
    require(user, PHARM, to_facility if kind == "shortage" else from_facility)
    if from_facility == to_facility or quantity <= 0:
        raise TransferError("Invalid request.")
    with db.tx(conn):
        dup = conn.execute(f"SELECT * FROM transfers WHERE item_id=? AND from_facility=? AND to_facility=? "
                           f"AND state IN {OPEN_STATES}", (item_id, from_facility, to_facility)).fetchone()
        if dup:                                     # NFR-04: repeating a request does not duplicate it
            return {**dict(dup), "duplicate": True}
        offer, st, _ = _offerable(conn, from_facility, item_id)
        if quantity > offer:
            raise TransferError(f"Requested {quantity} exceeds the donor's safe quantity ({offer}).")
        tid = conn.execute(
            "INSERT INTO transfers (kind,item_id,from_facility,to_facility,quantity,state,note,created_by,created_by_agent)"
            " VALUES (?,?,?,?,?,'requested',?,?,?)",
            (kind, item_id, from_facility, to_facility, quantity, note, user.id, int(by_agent))).lastrowid
        conn.execute("INSERT INTO transfer_events (transfer_id,from_state,to_state,user_id,reason) VALUES (?,?,?,?,?)",
                     (tid, None, "requested", user.id, "created by agent" if by_agent else "created"))
        db.audit(conn, "transfer:requested", "transfer", tid, f"qty={quantity}", user.id,
                 "agent" if by_agent else "user")
    return _get(conn, tid)


def donor_approve(conn, user: User, tid: int) -> dict:
    t = _get(conn, tid)
    require(user, PHARM, t["from_facility"])
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] == "donor_approved":
            return t                                # repeat press: no second reservation
        if t["state"] != "requested":
            raise TransferError(f"Cannot approve from state '{t['state']}'.")
        offer, _, _ = _offerable(conn, t["from_facility"], t["item_id"])   # BR-04 recheck, inside the lock
        if t["quantity"] > offer:
            raise TransferError(f"Recheck failed: donor can now safely spare only {offer}. Nothing reserved.")
        left = t["quantity"]
        for b in eligible_batches(conn, t["from_facility"], t["item_id"]):
            if left <= 0:
                break
            q = min(left, b["quantity"] - b["reserved"])
            conn.execute("UPDATE batches SET reserved=reserved+? WHERE id=?", (q, b["id"]))
            conn.execute("INSERT INTO transfer_batches (transfer_id,batch_id,quantity) VALUES (?,?,?)", (tid, b["id"], q))
            left -= q
        if left:
            raise TransferError("Not enough eligible batches to reserve.")
        _move(conn, t, "donor_approved", user.id, "donor approved; stock reserved",
              ", donor_approved_by=?", (user.id,))
    return _get(conn, tid)


def receiver_accept(conn, user: User, tid: int) -> dict:
    t = _get(conn, tid)
    require(user, PHARM, t["to_facility"])
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] == "accepted":
            return t
        if t["state"] != "donor_approved":
            raise TransferError("The donor must approve first.")
        _move(conn, t, "accepted", user.id, "receiver accepted", ", receiver_approved_by=?", (user.id,))
    return _get(conn, tid)


def dispatch(conn, user: User, tid: int) -> dict:
    t = _get(conn, tid)
    require(user, STAFF, t["from_facility"])
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] in ("dispatched", "received", "rejected_at_receipt"):
            return t
        if t["state"] != "accepted" or not (t["donor_approved_by"] and t["receiver_approved_by"]):
            raise TransferError("Nothing can be dispatched without both approvals.")
        item = dict(conn.execute("SELECT * FROM items WHERE id=?", (t["item_id"],)).fetchone())
        tb = conn.execute("SELECT * FROM transfer_batches WHERE transfer_id=?", (tid,)).fetchall()
        for r in tb:                                 # BR-04 recheck at dispatch
            b = dict(conn.execute("SELECT * FROM batches WHERE id=?", (r["batch_id"],)).fetchone())
            reason = batch_block_reason(b, item, config.today())
            if reason:
                raise TransferError(f"Dispatch blocked for batch {b['batch_no']}: {reason}")
        for r in tb:
            conn.execute("UPDATE batches SET quantity=quantity-?, reserved=reserved-? WHERE id=?",
                         (r["quantity"], r["quantity"], r["batch_id"]))
            conn.execute("INSERT INTO stock_movements (batch_id,delta,reason,transfer_id,user_id) VALUES (?,?,?,?,?)",
                         (r["batch_id"], -r["quantity"], "dispatched", tid, user.id))
        _move(conn, t, "dispatched", user.id, "handover recorded")
    return _get(conn, tid)


def _land(conn, t, user, status, reason):
    for r in conn.execute("SELECT * FROM transfer_batches WHERE transfer_id=?", (t["id"],)).fetchall():
        src = dict(conn.execute("SELECT * FROM batches WHERE id=?", (r["batch_id"],)).fetchone())
        nb = conn.execute(
            "INSERT INTO batches (item_id,facility_id,batch_no,expiry,nafdac_no,storage_ok,packaging_ok,recalled,status,quantity)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (src["item_id"], t["to_facility"], src["batch_no"], src["expiry"], src["nafdac_no"], src["storage_ok"],
             src["packaging_ok"], src["recalled"], status, r["quantity"])).lastrowid
        conn.execute("UPDATE transfer_batches SET dest_batch_id=? WHERE transfer_id=? AND batch_id=?",
                     (nb, t["id"], r["batch_id"]))
        conn.execute("INSERT INTO stock_movements (batch_id,delta,reason,transfer_id,user_id) VALUES (?,?,?,?,?)",
                     (nb, r["quantity"], reason, t["id"], user.id))


def confirm_receipt(conn, user: User, tid: int) -> dict:
    t = _get(conn, tid)
    require(user, STAFF, t["to_facility"])
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] == "received":
            return t                                 # repeated receipt never adds stock again
        if t["state"] != "dispatched":
            raise TransferError(f"Cannot receive from state '{t['state']}'.")
        _land(conn, t, user, "active", "received")
        _move(conn, t, "received", user.id, "receipt confirmed")
    return _get(conn, tid)


def reject_at_receipt(conn, user: User, tid: int, reason: str) -> dict:
    t = _get(conn, tid)
    require(user, STAFF, t["to_facility"])
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] == "rejected_at_receipt":
            return t
        if t["state"] != "dispatched":
            raise TransferError(f"Cannot reject from state '{t['state']}'.")
        _land(conn, t, user, "quarantined", "rejected at receipt: quarantined")
        _move(conn, t, "rejected_at_receipt", user.id, reason)
    return _get(conn, tid)


def end_request(conn, user: User, tid: int, action: str, reason: str = "") -> dict:
    """decline (donor, before approval), cancel (either side, before dispatch), expire (time out).
    Ending before dispatch releases any reserved stock."""
    t = _get(conn, tid)
    target = {"decline": "declined", "cancel": "cancelled", "expire": "expired"}[action]
    if action == "decline":
        require(user, PHARM, t["from_facility"])
        allowed = ("requested", "donor_approved")
    else:
        if user.role != "platform_admin" and user.facility_id not in (t["from_facility"], t["to_facility"]):
            raise AccessDenied("Only the two facilities can end this request.")
        require(user, PHARM)
        allowed = OPEN_STATES if action == "cancel" else ("requested", "donor_approved")
    with db.tx(conn):
        t = _get(conn, tid)
        if t["state"] == target:
            return t
        if t["state"] not in allowed:
            raise TransferError(f"Cannot {action} from state '{t['state']}'.")
        for r in conn.execute("SELECT * FROM transfer_batches WHERE transfer_id=?", (tid,)).fetchall():
            conn.execute("UPDATE batches SET reserved=reserved-? WHERE id=?", (r["quantity"], r["batch_id"]))
        conn.execute("DELETE FROM transfer_batches WHERE transfer_id=?", (tid,))
        _move(conn, t, target, user.id, reason or action)
    return _get(conn, tid)


def draft_procurement(conn, user: User, item_id: int, shortfall: int, by_agent: bool = False) -> dict:
    """Drafts a purchase request. It is never sent automatically."""
    require(user, PHARM, user.facility_id)
    item = conn.execute("SELECT name, unit FROM items WHERE id=?", (item_id,)).fetchone()
    fac = _facility(conn, user.facility_id)
    text = (f"DRAFT - NOT SENT. Purchase request from {fac['name']}: {shortfall} x {item['name']} ({item['unit']}). "
            f"Reason: forecast shortfall; no nearby facility could safely share enough. (Simulated data.)")
    with db.tx(conn):
        pid = conn.execute("INSERT INTO procurement_drafts (facility_id,item_id,shortfall,text,created_by) VALUES (?,?,?,?,?)",
                           (fac["id"], item_id, shortfall, text, user.id)).lastrowid
        db.audit(conn, "procurement:drafted", "procurement_draft", pid, text, user.id, "agent" if by_agent else "user")
    return {"id": pid, "text": text, "sent": False}
