"""Agent: a tool loop that searches and coordinates. Only people approve a movement of stock.

This build uses a RULE-BASED coordinator (no language model): it calls the same six tools an LLM
agent would, in a fixed order, and writes plain-language explanations from the backend numbers.

Hard limits (PRD section 3):
  - Tools: get_risks, find_donors, find_takers, create_request, draft_procurement, suggest_route.
  - No tool can approve, dispatch, receive, confirm disposal or change stock quantities.
  - Stops after AGENT_MAX_STEPS tool calls.
  - Text typed by users is stored as data and never parsed as instructions.
  - Every tool call is logged (agent_runs + audit_events). Every task also works manually.
"""
import json

from . import calc, config, db, disposition, exchange
from .access import User

MODE = "rule-based coordinator (no AI language model connected)"


class StepLimit(Exception):
    pass


class Agent:
    TOOLS = ("get_risks", "find_donors", "find_takers", "create_request", "draft_procurement", "suggest_route")

    def __init__(self, conn, user: User, goal: str, note: str | None = None):
        self.conn, self.user, self.goal = conn, user, goal
        self.note = note           # DATA ONLY: attached to requests verbatim, never interpreted
        self.steps: list[dict] = []
        self.messages: list[str] = []

    # --- the only things the agent can do ---
    def call(self, tool: str, **args):
        if tool not in self.TOOLS:
            raise PermissionError(f"Agent has no tool '{tool}'.")
        if len(self.steps) >= config.AGENT_MAX_STEPS:
            raise StepLimit(f"Stopped after {config.AGENT_MAX_STEPS} steps.")
        fn = getattr(self, "_t_" + tool)
        try:
            result, ok = fn(**args), True
        except Exception as e:          # tool errors are reported, not hidden
            result, ok = {"error": str(e)}, False
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "args": args, "ok": ok,
                           "result": _summarise(result)})
        with db.tx(self.conn):
            db.audit(self.conn, f"agent:{tool}", None, None, json.dumps(args, default=str), self.user.id, "agent")
        if not ok:
            raise RuntimeError(result["error"])
        return result

    def _t_get_risks(self):
        fid = self.user.facility_id
        items = [r["item_id"] for r in self.conn.execute("SELECT DISTINCT item_id FROM batches WHERE facility_id=?", (fid,))]
        shortages = [s.as_dict() for s in (calc.item_status(self.conn, fid, i) for i in items) if s.shortage]
        return {"shortages": shortages, "expiring": calc.expiry_risks(self.conn, fid)}

    def _t_find_donors(self, item_id, need):
        return exchange.find_donors(self.conn, self.user, item_id, need)

    def _t_find_takers(self, batch_id):
        return exchange.find_takers(self.conn, self.user, batch_id)

    def _t_create_request(self, item_id, from_facility, to_facility, quantity, kind="shortage"):
        return exchange.create_request(self.conn, self.user, item_id, from_facility, to_facility, quantity,
                                       kind=kind, note=self.note, by_agent=True)

    def _t_draft_procurement(self, item_id, shortfall):
        return exchange.draft_procurement(self.conn, self.user, item_id, shortfall, by_agent=True)

    def _t_suggest_route(self, batch_id):
        return disposition.suggest_route(self.conn, batch_id)

    def say(self, text):
        self.messages.append(text)

    def finish(self, outcome: str):
        with db.tx(self.conn):
            rid = self.conn.execute(
                "INSERT INTO agent_runs (user_id,facility_id,goal,steps_json,outcome) VALUES (?,?,?,?,?)",
                (self.user.id, self.user.facility_id, self.goal, json.dumps(self.steps, default=str), outcome)).lastrowid
        return {"run_id": rid, "mode": MODE, "goal": self.goal, "messages": self.messages, "steps": self.steps,
                "outcome": outcome}


def _summarise(r):
    s = json.dumps(r, default=str)
    return r if len(s) < 4000 else s[:4000] + "..."


def _open_incoming(conn, facility_id, item_id):
    r = conn.execute(f"SELECT COALESCE(SUM(quantity),0) q FROM transfers WHERE to_facility=? AND item_id=? "
                     f"AND state IN ('requested','donor_approved','accepted','dispatched')",
                     (facility_id, item_id)).fetchone()
    return r["q"]


def _declined_donors(conn, facility_id, item_id):
    return {r["from_facility"] for r in conn.execute(
        "SELECT from_facility FROM transfers WHERE to_facility=? AND item_id=? AND state IN ('declined','expired')",
        (facility_id, item_id))}


def shortage_rescue(conn, user: User, item_id: int, note: str | None = None) -> dict:
    """Warn -> search -> draft request(s) to the best donor(s) -> or draft procurement. Humans approve."""
    a = Agent(conn, user, f"shortage rescue for item {item_id}", note)
    try:
        risks = a.call("get_risks")
        st = next((s for s in risks["shortages"] if s["item_id"] == item_id), None)
        if not st:
            a.say("No shortage warning for this item at your facility. Nothing to do.")
            return a.finish("no_shortage")
        pending = _open_incoming(conn, user.facility_id, item_id)
        need = st["quantity_needed"] - pending
        a.say(f"Warning: {st['item_name']} - {st['available']} available, forecast {st['daily_forecast']}/day "
              f"({st['history_days']} days of history, stockout days excluded) = {st['days_of_cover']} days of cover, "
              f"against a {st['lead_time_days']}-day resupply + {st['safety_days']} safety days. "
              f"Need = {st['daily_forecast']} x ({st['lead_time_days']}+{st['safety_days']}) - {st['available']} "
              f"- {st['confirmed_incoming']} incoming = {st['quantity_needed']}."
              + (f" {pending} already requested, so {max(need, 0)} still to find." if pending else ""))
        if need <= 0:
            a.say("Open requests already cover the need. Waiting for donor approval.")
            return a.finish("covered_by_open_requests")
        donors = a.call("find_donors", item_id=item_id, need=need)
        for d in donors:
            a.say(f"{d['facility']} ({d['distance_km']} km): {d['explanation']}")
        plan = exchange.plan_offers(donors, need, exclude=_declined_donors(conn, user.facility_id, item_id))
        if not plan:
            draft = a.call("draft_procurement", item_id=item_id, shortfall=need)
            a.say(f"No nearby facility can safely help. Drafted a purchase request (not sent): {draft['text']}")
            return a.finish("procurement_drafted")
        got = 0
        for d, q in plan:
            t = a.call("create_request", item_id=item_id, from_facility=d["facility_id"],
                       to_facility=user.facility_id, quantity=q)
            got += q
            a.say(f"Drafted request #{t['id']} to {d['facility']} for {q}. It waits for their pharmacist to approve.")
        if got < need:
            draft = a.call("draft_procurement", item_id=item_id, shortfall=need - got)
            a.say(f"Combined offers cover {got} of {need}. Drafted a purchase request for {need - got} (not sent).")
            return a.finish("partial_plus_procurement")
        return a.finish("requests_created")
    except StepLimit as e:
        a.say(str(e))
        return a.finish("step_limit")
    except Exception as e:
        a.say(f"Agent stopped: {e}. You can continue manually on the Exchange screen.")
        return a.finish("error")


def expiry_rescue(conn, user: User, batch_id: int, note: str | None = None) -> dict:
    a = Agent(conn, user, f"expiry rescue for batch {batch_id}", note)
    try:
        res = a.call("find_takers", batch_id=batch_id)
        if res["blocked"]:
            a.say(f"This batch cannot be offered: {res['blocked']}.")
            return a.finish("blocked")
        a.say(f"Batch expires in {res['days_left']} days; {res['excess']} units are not expected to be used before then.")
        best = next((t for t in res["takers"] if t["offer_quantity"] > 0), None)
        if not best:
            a.say("No nearby facility can use it in time. Consider flagging it for disposition when it expires.")
            return a.finish("no_taker")
        b = conn.execute("SELECT item_id FROM batches WHERE id=?", (batch_id,)).fetchone()
        t = a.call("create_request", item_id=b["item_id"], from_facility=user.facility_id,
                   to_facility=best["facility_id"], quantity=best["offer_quantity"], kind="expiry")
        a.say(f"Drafted offer #{t['id']}: {best['offer_quantity']} units to {best['facility']}. {best['explanation']}. "
              f"You (donor) approve it, then they accept.")
        return a.finish("offer_created")
    except Exception as e:
        a.say(f"Agent stopped: {e}. You can continue manually.")
        return a.finish("error")


def route_batch(conn, user: User, batch_id: int) -> dict:
    a = Agent(conn, user, f"disposition route for batch {batch_id}")
    try:
        s = a.call("suggest_route", batch_id=batch_id)
        a.say(f"Batch {s['batch_no']}: {s['condition']} -> suggested {disposition.ROUTE_LABEL[s['suggested_route']]}. "
              f"Rule: {s['rule']}. A staff member must confirm.")
        return a.finish("route_suggested")
    except Exception as e:
        a.say(f"Agent stopped: {e}.")
        return a.finish("error")
