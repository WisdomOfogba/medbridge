import pytest

from medbridge import calc, exchange as ex
from medbridge.access import AccessDenied, get_user

AL, SP = 1, 2


def users(conn):
    q = lambda u: get_user(conn, conn.execute("SELECT id FROM users WHERE username=?", (u,)).fetchone()["id"])
    return q("pharm_r"), q("pharm_a"), q("pharm_b")


def test_find_donors_worked_example(conn):
    r, _, _ = users(conn)
    d = {x["code"]: x for x in ex.find_donors(conn, r, AL, 80)}
    assert d["A"]["safe_quantity"] == 10 and d["B"]["safe_quantity"] == 188
    plan = ex.plan_offers(list(d.values()), 80)
    assert [(p[0]["code"], p[1]) for p in plan] == [("B", 80)]


def test_full_rescue_and_idempotent_receipt(conn):
    r, _, b = users(conn)
    t = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 80)
    assert ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 80)["duplicate"]
    ex.donor_approve(conn, b, t["id"])
    ex.donor_approve(conn, b, t["id"])                          # repeat: no double reservation
    assert calc.item_status(conn, conn.fid["B"], AL).reserved == 80
    ex.receiver_accept(conn, r, t["id"])
    ex.dispatch(conn, b, t["id"]); ex.dispatch(conn, b, t["id"])
    ex.confirm_receipt(conn, r, t["id"]); ex.confirm_receipt(conn, r, t["id"])
    rs = calc.item_status(conn, conn.fid["R"], AL)
    assert rs.available == 140 and not rs.shortage
    assert calc.item_status(conn, conn.fid["B"], AL).available == 220


def test_no_dispatch_without_both_approvals(conn):
    r, _, b = users(conn)
    t = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 50)
    with pytest.raises(ex.TransferError):
        ex.dispatch(conn, b, t["id"])
    ex.donor_approve(conn, b, t["id"])
    with pytest.raises(ex.TransferError):
        ex.dispatch(conn, b, t["id"])


def test_other_facility_cannot_approve(conn):
    r, a, _ = users(conn)
    t = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 50)
    with pytest.raises(AccessDenied):
        ex.donor_approve(conn, a, t["id"])
    with pytest.raises(AccessDenied):
        ex.donor_approve(conn, r, t["id"])


def test_two_approvals_never_breach_floor(conn):
    r, a, b = users(conn)
    # two receivers each ask B for 150 (safe is 188): the second approval must fail on recheck
    t1 = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 150)
    t2 = ex.create_request(conn, a, AL, conn.fid["B"], conn.fid["A"], 150)
    ex.donor_approve(conn, b, t1["id"])
    with pytest.raises(ex.TransferError):
        ex.donor_approve(conn, b, t2["id"])
    assert calc.item_status(conn, conn.fid["B"], AL).available == 150   # floor 112 intact


def test_request_above_safe_quantity_refused(conn):
    r, _, _ = users(conn)
    with pytest.raises(ex.TransferError):
        ex.create_request(conn, r, AL, conn.fid["A"], conn.fid["R"], 11)


def test_cancel_releases_reservation(conn):
    r, _, b = users(conn)
    t = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 80)
    ex.donor_approve(conn, b, t["id"])
    ex.end_request(conn, r, t["id"], "cancel")
    assert calc.item_status(conn, conn.fid["B"], AL).reserved == 0


def test_reject_at_receipt_quarantines(conn):
    r, _, b = users(conn)
    t = ex.create_request(conn, r, AL, conn.fid["B"], conn.fid["R"], 80)
    ex.donor_approve(conn, b, t["id"]); ex.receiver_accept(conn, r, t["id"]); ex.dispatch(conn, b, t["id"])
    ex.reject_at_receipt(conn, r, t["id"], "packaging damaged")
    assert calc.item_status(conn, conn.fid["R"], AL).usable == 60
    q = conn.execute("SELECT quantity FROM batches WHERE facility_id=? AND status='quarantined'", (conn.fid["R"],)).fetchone()
    assert q["quantity"] == 80


def test_blocked_batches_never_offered(conn):
    _, a, b = users(conn)
    # recalled AL at A excluded; controlled (5) at B and temp-sensitive (4) at A never eligible
    assert all(not x["recalled"] for x in ex.eligible_batches(conn, conn.fid["A"], AL))
    assert ex.eligible_batches(conn, conn.fid["B"], 5) == []
    assert ex.eligible_batches(conn, conn.fid["A"], 4) == []
    assert ex.eligible_batches(conn, conn.fid["R"], AL)[0]["batch_no"] != "AL-R-2311"   # expired


def test_expiry_rescue_offer(conn):
    _, _, b = users(conn)
    bid = conn.execute("SELECT id FROM batches WHERE batch_no='SP-B-2312'").fetchone()["id"]
    res = ex.find_takers(conn, b, bid)
    best = res["takers"][0]
    assert res["excess"] == 265 and best["facility"].startswith("Hospital R") and best["offer_quantity"] == 250


def test_audit_is_append_only(conn):
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM audit_events")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE audit_events SET action='x'")
