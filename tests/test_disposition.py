import pytest

from medbridge import calc, disposition as dp
from medbridge.access import get_user


def waste_r(conn):
    return get_user(conn, conn.execute("SELECT id FROM users WHERE username='waste_r'").fetchone()["id"])


def expired_batch(conn):
    return conn.execute("SELECT id FROM batches WHERE batch_no='AL-R-2311'").fetchone()["id"]


def test_expired_batch_routed_and_closed(conn):
    u = waste_r(conn)
    s = dp.suggest_route(conn, expired_batch(conn))
    assert s["condition"] == "expired" and s["suggested_route"] == "regulated_disposal"
    r = dp.flag(conn, u, expired_batch(conn))
    r = dp.confirm(conn, u, r["id"], "regulated_disposal")
    r = dp.handover(conn, u, r["id"], certificate_ref="")
    r = dp.handover(conn, u, r["id"])                     # repeat: no double stock movement
    with pytest.raises(dp.DispositionError):
        dp.close(conn, u, r["id"], "")
    r = dp.close(conn, u, r["id"], "DEMO-CERT-0001")
    assert r["status"] == "closed"
    assert calc.item_status(conn, conn.fid["R"], 1).on_hand == 60


def test_looser_route_rejected(conn):
    u = waste_r(conn)
    r = dp.flag(conn, u, expired_batch(conn))
    for loose in ("reuse", "recycling", "quarantine"):
        with pytest.raises(dp.DispositionError):
            dp.confirm(conn, u, r["id"], loose, "trying")


def test_expired_cannot_be_called_reusable(conn):
    s = dp.suggest_route(conn, expired_batch(conn), "unused_sealed")
    assert s["condition"] == "expired"


def test_change_needs_reason(conn):
    u = waste_r(conn)
    bid = conn.execute("SELECT id FROM batches WHERE batch_no='AL-A-2399'").fetchone()["id"]   # recalled at A
    pa = get_user(conn, conn.execute("SELECT id FROM users WHERE username='pharm_a'").fetchone()["id"])
    r = dp.flag(conn, pa, bid)
    assert r["suggested_route"] == "quarantine"
    with pytest.raises(dp.DispositionError):
        dp.confirm(conn, pa, r["id"], "regulated_disposal")
    assert dp.confirm(conn, pa, r["id"], "regulated_disposal", "manufacturer advised destruction")["status"] == "confirmed"
