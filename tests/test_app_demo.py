"""Headless walk-through of the demo through the real Streamlit app."""
import importlib
import os

import pytest
from streamlit.testing.v1 import AppTest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDBRIDGE_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("MEDBRIDGE_TODAY", "2026-11-29")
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


def test_demo(app_env):
    k = login("pharm_k")
    text = " ".join(m.value for m in k.markdown)
    assert "Vitamin C" in text and "Harmattan" in text and "Order **108**" in text
    next(b for b in k.button if b.label == "Draft order").click().run()
    assert any("DRAFT - NOT SENT" in s.value for s in k.success)
    for p in ("Signals", "Agent", "Stock", "History"):
        go(k, p)
    go(k, "Agent")
    next(b for b in k.button if b.label == "Run demand watch").click().run()
    assert not k.exception and any("Harmattan" in m.value for m in k.markdown)
    l = login("pharm_l")
    assert any("Visitor surge" in m.value for m in l.markdown)
