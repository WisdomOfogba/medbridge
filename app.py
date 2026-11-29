"""MedBridge Streamlit interface: demand-surge early warning for hospital pharmacies.
Run:  streamlit run app.py"""
import json
import os
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from medbridge import agent, calc, config, db, seed, surge
from medbridge.access import AccessDenied, get_user, sign_in

st.set_page_config(page_title="MedBridge", page_icon="💊", layout="wide")


@st.cache_resource
def get_conn():
    fresh = not os.path.exists(config.DB_PATH)
    c = db.connect()
    db.init_schema(c)
    if fresh:
        seed.seed(c)
    return c


conn = get_conn()
st.warning(f"⚠️ {config.SIMULATED_LABEL}")


def item_name(iid):
    return conn.execute("SELECT name FROM items WHERE id=?", (iid,)).fetchone()["name"]


# ---------------- sign in ----------------
if "uid" not in st.session_state:
    st.title("💊 MedBridge")
    st.caption("Know what your patients will need before they arrive: weather and news signals turned into "
               "explainable stock-up alerts for hospital pharmacies.")
    users = conn.execute("SELECT username, full_name, role FROM users ORDER BY id").fetchall()
    with st.form("signin"):
        uname = st.selectbox("User (demo accounts)", [u["username"] for u in users],
                             format_func=lambda x: next(f"{u['full_name']} - {u['role']}" for u in users if u["username"] == x))
        pw = st.text_input("Password", type="password", help=f"Demo password: {seed.DEMO_PASSWORD}")
        if st.form_submit_button("Sign in"):
            u = sign_in(conn, uname, pw)
            if u:
                st.session_state["uid"] = u.id
                st.rerun()
            st.error("Wrong username or password.")
    st.stop()

user = get_user(conn, st.session_state["uid"])
facilities = {f["id"]: dict(f) for f in conn.execute("SELECT * FROM facilities")}

with st.sidebar:
    st.markdown(f"**{user.full_name}**  \n{user.role}")
    page = st.radio("Screen", ["Demand alerts", "Signals", "Agent", "Stock", "History"])
    live = st.toggle("Use live weather (Open-Meteo)", value=st.session_state.get("live", False),
                     help="Free public forecast. Falls back to the simulated forecast if it cannot be reached.")
    st.session_state["live"] = live
    st.caption(f"Agent mode: {agent.MODE}")
    if st.button("Sign out"):
        del st.session_state["uid"]
        st.rerun()
    with st.expander("Demo tools"):
        if st.button("Reset simulated data"):
            conn.close()
            st.cache_resource.clear()
            os.remove(config.DB_PATH)
            st.session_state.clear()
            st.rerun()

if "flash" in st.session_state:
    kind, msg = st.session_state.pop("flash")
    (st.success if kind == "success" else st.error)(msg)

fid = user.facility_id
if fid is None:
    fid = st.selectbox("Facility", list(facilities), format_func=lambda i: facilities[i]["name"])
fac = facilities[fid]
today = config.today()

if live and not st.session_state.get(f"fetched_{fac['city']}"):
    ok = surge.fetch_live_weather(conn, fac["city"], fac["lat"], fac["lon"], today)
    st.session_state[f"fetched_{fac['city']}"] = True
    if not ok:
        st.info("Live weather could not be reached; using the simulated forecast.")

can_act = user.role in ("pharmacist", "platform_admin") and user.facility_id == fid

# ---------------- Demand alerts ----------------
if page == "Demand alerts":
    st.header(f"Demand alerts - {fac['name']}")
    alerts = surge.facility_alerts(conn, fid, today, live)
    on = [a for a in alerts if a["alert"]]
    c1, c2, c3 = st.columns(3)
    c1.metric("Medicines to stock up", len(on))
    c2.metric("Urgent (order today)", sum(a["urgent"] for a in on))
    c3.metric("Weather source", alerts[0]["weather_source"] if alerts else "-")
    if not on:
        st.success("Current stock covers expected demand, including weather and news signals.")
    for a in on:
        when = "**today - urgent**" if a["urgent"] else a["order_by"].strftime("%a %d %b")
        with st.container(border=True):
            left, right = st.columns([3, 2])
            left.markdown(f"### {a['item_name']}\nOrder **{a['recommended_order']}** by {when}. "
                          f"Without action, stock is expected to run out in **{a['stockout_in_days']} days**.")
            left.markdown(f"Expected need over the next {a['horizon_days']} days (resupply {a['lead_time_days']} + "
                          f"{a['safety_days']} safety days): **{a['baseline_need']} → {a['surge_need']}** "
                          f"(+{a['extra_from_signals']} from signals). You have {a['available']}"
                          + (f" + {a['incoming']} incoming" if a["incoming"] else "") + ".")
            for s in a["signals"]:
                left.markdown(f"- **{s['label']} (+{s['uplift_pct']}%)** for {s['days']} of {a['horizon_days']} days "
                              f"from {s['first_day'].strftime('%d %b')}: {s['why']}  \n  _Rule: {s['rule']}_")
            df = pd.DataFrame(a["daily"]).set_index("day")
            df["normal demand"] = a["base_daily"]
            right.line_chart(df[["expected_demand", "normal demand"]], height=200)
            right.caption(f"Normal demand = {a['base_daily']}/day: average of the last {a['history_days']} days "
                          "of dispensing (stockout days excluded).")
            if can_act:
                k = f"a{a['item_id']}"
                b1, b2, b3 = right.columns(3)
                if b1.button("Draft order", key=k + "d", type="primary"):
                    d = agent.draft_procurement(conn, user, a["item_id"], a["recommended_order"],
                                                "expected demand surge: " + ", ".join(s["label"] for s in a["signals"]))
                    st.session_state["flash"] = ("success", d["text"]); st.rerun()
                if b2.button("Acknowledge", key=k + "a"):
                    agent.record_action(conn, user, a["item_id"], "acknowledged")
                    st.session_state["flash"] = ("success", "Acknowledged."); st.rerun()
                why = right.text_input("Reason to dismiss", key=k + "w")
                if b3.button("Dismiss", key=k + "x"):
                    try:
                        agent.record_action(conn, user, a["item_id"], "dismissed", why)
                        st.session_state["flash"] = ("success", "Dismissed; reason saved.")
                    except ValueError as e:
                        st.session_state["flash"] = ("error", str(e))
                    st.rerun()
    with st.expander("All medicines"):
        st.dataframe(pd.DataFrame([{
            "Medicine": a["item_name"], "Available": a["available"], "Normal/day": a["base_daily"],
            "Need (normal)": a["baseline_need"], "Need (with signals)": a["surge_need"],
            "Runs out in (days)": a["stockout_in_days"], "Order": a["recommended_order"],
            "Signals": ", ".join(s["label"] for s in a["signals"]) or "-",
            "Status": "STOCK UP" if a["alert"] else "OK"} for a in alerts]), hide_index=True, use_container_width=True)
    drafts = conn.execute("SELECT * FROM procurement_drafts WHERE facility_id=? ORDER BY id DESC", (fid,)).fetchall()
    if drafts:
        st.subheader("Purchase drafts (never sent automatically)")
        for d in drafts:
            st.info(d["text"])

# ---------------- Signals ----------------
elif page == "Signals":
    st.header(f"Signals - {fac['city']}")
    wx, src = surge.weather(conn, fac["city"], today, 14, live)
    st.subheader(f"Weather forecast ({src})")
    rows = []
    for w in wx:
        sigs = surge.weather_signals(w)
        rows.append({"Day": w["day"], "High C": w["tmax"], "Low C": w["tmin"], "Min humidity %": w["rh_min"],
                     "Rain mm": w["precip"], "Dust ug/m3": w["dust"],
                     "Signals": "; ".join(f"{surge.RULES[s][0]}: {why}" for s, why in sigs) or "-"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.caption(f"Thresholds (proposed): Harmattan when dust >= {surge.DUST_UGM3} ug/m3 or min humidity < {surge.DRY_RH}%; "
               f"cold nights < {surge.COLD_NIGHT_C} C; heavy rain >= {surge.HEAVY_RAIN_MM} mm; heat >= {surge.HOT_C} C.")
    st.subheader("News and health alerts")
    ns = conn.execute("SELECT * FROM news_signals WHERE city=? ORDER BY start_day", (fac["city"],)).fetchall()
    st.dataframe(pd.DataFrame([{"Headline": n["headline"], "Source": n["source"], "Signal": surge.RULES[n["signal"]][0],
                                "Uplift %": n["uplift_pct"], "From": n["start_day"], "To": n["end_day"],
                                "Origin": "SIMULATED" if n["simulated"] else "entered by staff"} for n in ns]),
                 hide_index=True, use_container_width=True)
    if user.role in ("pharmacist", "facility_admin", "platform_admin"):
        with st.form("news"):
            st.markdown("**Add a news or health alert you have seen** (stored as data, never as instructions)")
            h = st.text_input("Headline")
            srcn = st.text_input("Source (e.g. NCDC, NiMet, state ministry)")
            sig = st.selectbox("Signal", surge.NEWS_SIGNALS, format_func=lambda s: surge.RULES[s][0])
            up = st.number_input("Visitor surge % (only for visitor surge)", 0, 100, 20)
            c1, c2 = st.columns(2)
            s0 = c1.date_input("From", today)
            s1 = c2.date_input("To", today + timedelta(days=14))
            if st.form_submit_button("Add signal") and h.strip():
                with db.tx(conn):
                    nid = conn.execute("INSERT INTO news_signals (headline,source,city,signal,uplift_pct,start_day,end_day,"
                                       "simulated,created_by) VALUES (?,?,?,?,?,?,?,0,?)",
                                       (h.strip(), srcn.strip() or "staff", fac["city"], sig,
                                        up if sig == "population_inflow" else None, s0.isoformat(), s1.isoformat(),
                                        user.id)).lastrowid
                    db.audit(conn, "news:added", "news_signal", nid, h.strip(), user.id)
                st.session_state["flash"] = ("success", "Signal added. Alerts are recalculated.")
                st.rerun()
    st.subheader("Demand rules (proposed, for pharmacist review)")
    st.dataframe(pd.DataFrame([{"Signal": r[0], "Why": r[1],
                                "Uplift by medicine": ", ".join(f"{item_name(i)} +{int(v * 100)}%" for i, v in r[2].items())
                                or ("% from the news item, all medicines" if k == "population_inflow"
                                    else "same as Harmattan")} for k, r in surge.RULES.items()]),
                 hide_index=True, use_container_width=True)
    st.caption(f"Uplifts on the same day add up, capped at x{surge.MAX_MULTIPLIER}. Stock planning only, not treatment advice.")

# ---------------- Agent ----------------
elif page == "Agent":
    st.header("Demand-watch agent")
    st.caption(f"Mode: {agent.MODE}. It reads weather and news, runs the calculations and explains them. It can draft "
               "purchase requests but never sends them or changes stock. Every tool call is logged.")
    if user.facility_id is None:
        st.info("Sign in as a facility user to run the agent.")
    else:
        drafts = st.checkbox("Also draft purchase requests (not sent)", value=False, disabled=not can_act)
        if st.button("Run demand watch", type="primary"):
            try:
                st.session_state["last_run"] = agent.demand_watch(conn, user, live, drafts and can_act)
            except AccessDenied as e:
                st.error(str(e))
    run = st.session_state.get("last_run")
    if run:
        st.subheader(f"Run #{run['run_id']} - {run['outcome']}")
        for m in run["messages"]:
            st.markdown(f"- {m}")
        with st.expander(f"Tool calls ({len(run['steps'])}, all logged)"):
            for s in run["steps"]:
                st.code(json.dumps(s, default=str), language="json")

# ---------------- Stock ----------------
elif page == "Stock":
    st.header(f"Stock by batch - {fac['name']}")
    bs = conn.execute("SELECT i.name item, b.batch_no, b.quantity, b.expiry, b.nafdac_no, b.status FROM batches b "
                      "JOIN items i ON i.id=b.item_id WHERE facility_id=? ORDER BY i.id", (fid,)).fetchall()
    st.dataframe(pd.DataFrame([dict(b) for b in bs]), hide_index=True, use_container_width=True)
    risks = calc.expiry_risks(conn, fid, today)
    if risks:
        st.subheader("Likely to expire unused (use these first, order less)")
        st.dataframe(pd.DataFrame(risks), hide_index=True)

# ---------------- History ----------------
elif page == "History":
    st.header("History (append-only, cannot be edited in the app)")
    ev = conn.execute("SELECT a.at, a.actor, COALESCE(u.full_name,'system') who, a.action, a.entity, a.entity_id, a.detail "
                      "FROM audit_events a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 500").fetchall()
    st.dataframe(pd.DataFrame([dict(e) for e in ev]), hide_index=True, use_container_width=True)
