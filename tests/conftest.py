import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from medbridge import db, seed  # noqa: E402

TODAY = date(2026, 11, 29)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDBRIDGE_TODAY", TODAY.isoformat())
    c = db.connect(str(tmp_path / "test.db"))
    fid = seed.seed(c, TODAY)
    c.fid = fid  # type: ignore[attr-defined]
    yield c
    c.close()
