"""Demand-watch agent: reads weather and news signals, runs the surge calculation and explains it.
It can draft a purchase request, but it never sends one and never changes stock. People decide.

This build uses a RULE-BASED coordinator (no language model): it calls the tools below in a fixed
order and writes plain-language explanations from the backend numbers. Max steps, every call logged,
and text typed by users (e.g. news headlines) is treated as data, never as instructions.
"""
import json

from . import config, db, surge
from .access import User, require

MODE = "rule-based coordinator (no AI language model connected)"


class StepLimit(Exception):
    pass


def draft_procurement(conn, user: User, item_id: int, quantity: int, reason: str, by_agent=False) -> dict:
    """Drafts a purchase request. It is never sent automatically."""
    require(user, {"pharmacist", "platform_admin"}, user.facility_id)
    item = conn.execute("SELECT name, unit FROM items WHERE id=?", (item_id,)).fetchone()
    fac = conn.execute("SELECT name FROM facilities WHERE id=?", (user.facility_id,)).fetchone()
    text = (f"DRAFT - NOT SENT. Purchase request from {fac['name']}: {quantity} x {item['name']} ({item['unit']}). "
            f"Reason: {reason} (Simulated data.)")
    with db.tx(conn):
        pid = conn.execute("INSERT INTO procurement_drafts (facility_id,item_id,shortfall,text,created_by) VALUES (?,?,?,?,?)",
                           (user.facility_id, item_id, quantity, text, user.id)).lastrowid
        conn.execute("INSERT INTO alert_actions (facility_id,item_id,action,reason,user_id) VALUES (?,?,?,?,?)",
                     (user.facility_id, item_id, "drafted_order", f"{quantity} units", user.id))
        db.audit(conn, "procurement:drafted", "procurement_draft", pid, text, user.id, "agent" if by_agent else "user")
    return {"id": pid, "text": text, "sent": False}


def record_action(conn, user: User, item_id: int, action: str, reason: str = ""):
    require(user, {"pharmacist", "platform_admin"}, user.facility_id)
    if action == "dismissed" and not reason.strip():
        raise ValueError("A reason is required to dismiss an alert.")
    with db.tx(conn):
        conn.execute("INSERT INTO alert_actions (facility_id,item_id,action,reason,user_id) VALUES (?,?,?,?,?)",
                     (user.facility_id, item_id, action, reason, user.id))
        db.audit(conn, f"alert:{action}", "item", item_id, reason, user.id)


class Agent:
    TOOLS = ("get_weather", "get_news", "compute_alerts", "draft_procurement")

    def __init__(self, conn, user: User, goal: str, live=False):
        self.conn, self.user, self.goal, self.live = conn, user, goal, live
        self.steps, self.messages = [], []

    def call(self, tool, **args):
        if tool not in self.TOOLS:
            raise PermissionError(f"Agent has no tool '{tool}'.")
        if len(self.steps) >= config.AGENT_MAX_STEPS:
            raise StepLimit(f"Stopped after {config.AGENT_MAX_STEPS} steps.")
        result = getattr(self, "_t_" + tool)(**args)
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "args": args})
        with db.tx(self.conn):
            db.audit(self.conn, f"agent:{tool}", None, None, json.dumps(args, default=str), self.user.id, "agent")
        return result

    def _fac(self):
        return dict(self.conn.execute("SELECT * FROM facilities WHERE id=?", (self.user.facility_id,)).fetchone())

    def _t_get_weather(self):
        f = self._fac()
        if self.live:
            surge.fetch_live_weather(self.conn, f["city"], f["lat"], f["lon"], config.today())
        return surge.weather(self.conn, f["city"], config.today(), 14, self.live)

    def _t_get_news(self):
        return surge.news(self.conn, self._fac()["city"], config.today())

    def _t_compute_alerts(self):
        return surge.facility_alerts(self.conn, self.user.facility_id, config.today(), self.live)

    def _t_draft_procurement(self, item_id, quantity, reason):
        return draft_procurement(self.conn, self.user, item_id, quantity, reason, by_agent=True)

    def finish(self, outcome):
        with db.tx(self.conn):
            rid = self.conn.execute(
                "INSERT INTO agent_runs (user_id,facility_id,goal,steps_json,outcome) VALUES (?,?,?,?,?)",
                (self.user.id, self.user.facility_id, self.goal, json.dumps(self.steps, default=str), outcome)).lastrowid
        return {"run_id": rid, "mode": MODE, "messages": self.messages, "steps": self.steps, "outcome": outcome}


def demand_watch(conn, user: User, live=False, draft_orders=False) -> dict:
    """Scan signals for the user's city and explain which medicines to stock up on, and by when."""
    require(user, {"pharmacist", "facility_admin", "platform_admin"}, user.facility_id)
    a = Agent(conn, user, "demand watch", live)
    try:
        wx, src = a.call("get_weather")
        fac = a._fac()
        hot = [(w["day"], surge.weather_signals(w)) for w in wx]
        sig_days = {}
        for _, sigs in hot:
            for s, _why in sigs:
                sig_days[s] = sig_days.get(s, 0) + 1
        if sig_days:
            a.messages.append(f"Weather ({src}) for {fac['city']}, next {len(wx)} days: " + "; ".join(
                f"{surge.RULES[s][0]} on {n} days" for s, n in sig_days.items()) + ".")
        else:
            a.messages.append(f"Weather ({src}) for {fac['city']}: no demand-raising conditions in the next {len(wx)} days.")
        for n in a.call("get_news"):
            a.messages.append(f"News signal: \"{n['headline']}\" - {n['source']}"
                              + (" (SIMULATED)" if n["simulated"] else " (entered by staff)") + ".")
        alerts = [x for x in a.call("compute_alerts") if x["alert"]]
        if not alerts:
            a.messages.append("Current stock covers expected demand, including the signals. No action needed.")
            return a.finish("no_alerts")
        for x in alerts:
            when = "today (urgent)" if x["urgent"] else x["order_by"].isoformat()
            a.messages.append(
                f"**{x['item_name']}**: expected need over {x['horizon_days']} days rises from {x['baseline_need']} "
                f"to {x['surge_need']} (+{x['extra_from_signals']}) because of "
                + ", ".join(f"{s['label']} (+{s['uplift_pct']}%)" for s in x["signals"])
                + f". You have {x['available']}. Order {x['recommended_order']} by {when}.")
            if draft_orders and x["recommended_order"] > 0:
                d = a.call("draft_procurement", item_id=x["item_id"], quantity=x["recommended_order"],
                           reason="expected demand surge: " + ", ".join(s["label"] for s in x["signals"]))
                a.messages.append(f"Drafted purchase request #{d['id']} (not sent).")
        return a.finish("alerts_found")
    except StepLimit as e:
        a.messages.append(str(e) + " Review the remaining alerts on the dashboard.")
        return a.finish("step_limit")
