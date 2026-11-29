"""Proposed defaults from the PRD. A pharmacist should confirm them before any real use."""
import os
from datetime import date

DB_PATH = os.environ.get("MEDBRIDGE_DB", os.path.join(os.path.dirname(__file__), "..", "data", "medbridge.db"))

DEFAULT_LEAD_TIME_DAYS = 10
DEFAULT_SAFETY_DAYS = 4
FORECAST_WINDOW_DAYS = 28
MIN_HISTORY_DAYS = 14
MIN_SHELF_LIFE_DAYS = 30          # BR-03
MAX_DONOR_DISTANCE_KM = 25.0
AGENT_MAX_STEPS = 8
REQUEST_TIMEOUT_HOURS = 48

SIMULATED_LABEL = "SIMULATED DATA - hackathon prototype, not cleared for real medicine transfers or waste handling"


def today() -> date:
    """Demo 'today'. Override with MEDBRIDGE_TODAY=YYYY-MM-DD for repeatable demos/tests."""
    v = os.environ.get("MEDBRIDGE_TODAY")
    return date.fromisoformat(v) if v else date.today()
