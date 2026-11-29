"""Proposed defaults from the PRD. A pharmacist should confirm them before any real use."""
import os
from datetime import date

DB_PATH = os.environ.get("MEDBRIDGE_DB", os.path.join(os.path.dirname(__file__), "..", "data", "medbridge.db"))

DEFAULT_LEAD_TIME_DAYS = 10
DEFAULT_SAFETY_DAYS = 4
FORECAST_WINDOW_DAYS = 28
MIN_HISTORY_DAYS = 14
AGENT_MAX_STEPS = 15

SIMULATED_LABEL = "SIMULATED DATA - hackathon prototype, weather may be live, but stock, news and demand figures are invented. Not clinical advice."


def today() -> date:
    """Demo 'today'. Override with MEDBRIDGE_TODAY=YYYY-MM-DD for repeatable demos/tests."""
    v = os.environ.get("MEDBRIDGE_TODAY")
    return date.fromisoformat(v) if v else date.today()
