"""Headless walk-through of the PRD demo script through the real Streamlit app."""
import os

import pytest
from streamlit.testing.v1 import AppTest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDBRIDGE_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("MEDBRIDGE_TODAY", "2026-11-29")
    import importlib
    from medbridge import config
    importlib.reload(config)
    yield
    importlib.reload(config)


def login(username):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.selectbox[0].set_value(username)
    at.text_input[0].input("demo1234")
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def go(at, page):
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, at.exception


def click(at, label):
    b = next(b for b in at.button if b.label == label)
    b.click().run()
    assert not at.exception, at.exception


def test_demo_script(app_env):
    r = login("pharm_r")
    assert any("Shortage warning" in e.value for e in r.error)          # 1. 6 days vs 10-day resupply
    go(r, "Agent")
    click(r, "Run shortage rescue")
    text = " ".join(m.value for m in r.markdown)
    assert "spare 10" in text and "for 80" in text                      # 2-3. A only 10, B covers 80
    b = login("pharm_b"); go(b, "Exchange"); click(b, "Approve as donor")  # 4. both approve
    r = login("pharm_r"); go(r, "Exchange"); click(r, "Accept as receiver")
    b = login("pharm_b"); go(b, "Exchange"); click(b, "Record dispatch")
    r = login("pharm_r"); go(r, "Exchange"); click(r, "Confirm receipt")
    go(r, "Dashboard")
    assert not any("Shortage warning: Artemether" in e.value for e in r.error)   # 5. cover updated
    w = login("waste_r"); go(w, "Disposition")                          # 6. expired batch -> disposal
    import sqlite3
    bid = sqlite3.connect(os.environ["MEDBRIDGE_DB"]).execute(
        "SELECT id FROM batches WHERE batch_no='AL-R-2311'").fetchone()[0]
    w.selectbox[0].set_value(bid).run()
    click(w, "Flag as unusable")
    click(w, "Confirm route")
    w.text_input[-1].input("DEMO-CERT-0001").run()
    click(w, "Record handover")
    click(w, "Close record")
    assert any("`closed`" in m.value for m in w.markdown)
    go(w, "History")
