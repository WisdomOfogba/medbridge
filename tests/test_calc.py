from datetime import date

import pytest

from medbridge import calc
from conftest import TODAY

AL = 1


def test_worked_example_need_80_and_safe_10_188(conn):
    r = calc.item_status(conn, conn.fid["R"], AL)
    a = calc.item_status(conn, conn.fid["A"], AL)
    b = calc.item_status(conn, conn.fid["B"], AL)
    assert (r.available, r.daily_forecast, r.days_of_cover) == (60, 10, 6.0)
    assert r.shortage and r.quantity_needed == 80
    assert (a.available, a.safe_to_share) == (150, 10)
    assert (b.available, b.safe_to_share) == (300, 188)


def test_stockout_days_excluded_from_forecast(conn):
    r = calc.item_status(conn, conn.fid["R"], AL)
    assert r.history_days == 26 and r.daily_forecast == 10


def test_expired_and_recalled_not_usable(conn):
    r = calc.item_status(conn, conn.fid["R"], AL)
    assert r.on_hand == 90 and r.usable == 60      # 30 expired excluded
    a = calc.item_status(conn, conn.fid["A"], AL)
    assert a.on_hand == 175 and a.usable == 150    # 25 recalled excluded


def test_zero_or_missing_forecast_never_donates():
    assert calc.safe_to_share(500, None, 10, 4) == 0
    assert calc.safe_to_share(500, 0, 10, 4) == 0


def test_not_enough_history(conn):
    conn.execute("DELETE FROM dispensing_records WHERE facility_id=? AND item_id=? AND day < ?",
                 (conn.fid["A"], AL, "2026-11-17"))
    a = calc.item_status(conn, conn.fid["A"], AL)
    assert not a.enough_data and a.daily_forecast is None and a.safe_to_share == 0


def test_incoming_does_not_raise_safe_to_share():
    assert calc.safe_to_share(150, 10, 10, 4) == 10
    assert calc.quantity_needed(10, 10, 4, 60, incoming=30) == 50


def test_expiry_excess_fefo():
    t = date(2026, 1, 1)
    out = calc.expiry_excess([{"id": 1, "expiry": date(2026, 2, 15), "available": 400}], 3, t)
    assert out[0]["expected_use"] == 135 and out[0]["excess"] == 265


def test_expiry_risk_found_for_b_sp(conn):
    risks = calc.expiry_risks(conn, conn.fid["B"])
    sp = [r for r in risks if r["item_id"] == 2]
    assert sp and sp[0]["excess"] == 265
