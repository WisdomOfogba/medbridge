"""MedBridge Streamlit interface. Run:  streamlit run app.py
The interface calls the service functions directly (no separate API layer in this prototype)."""
import json
import os
from datetime import date

import pandas as pd
import streamlit as st

from medbridge import agent, calc, config, db, disposition as dp, exchange as ex, seed
from medbridge.access import AccessDenied, get_user, sign_in

st.set_page_config(page_title="MedBridge (simulated)", page_icon="💊", layout="wide")


@st.cache_resource
def get_conn():
    fresh = not os.path.exists(config.DB_PATH)
    c = db.connect()
    db.init_schema(c)
    if fresh:
        seed.seed(c)
    return c


conn = get_conn()
st.warning(f"⚠️ {config.SIMULATED_LABEL}")   # NFR-09 on every screen


def fac_name(fid):
    r = conn.execute("SELECT name FROM facilities WHERE id=?", (fid,)).fetchone()
    return r["name"] if r else "-"


def item_name(iid):
    return conn.execute("SELECT name FROM items WHERE id=?", (iid,)).fetchone()["name"]


def user_name(uid):
    if not uid:
        return "-"
    r = conn.execute("SELECT full_name FROM users WHERE id=?", (uid,)).fetchone()
    return r["full_name"] if r else "-"


def run_action(fn, *args, ok="Done.", **kw):
    try:
        res = fn(*args, **kw)
        st.session_state["flash"] = ("success", ok)
        return res
    except (ex.TransferError, dp.DispositionError, AccessDenied) as e:
        st.session_state["flash"] = ("error", str(e))


# ---------------- sign in ----------------
if "uid" not in st.session_state:
    st.title("💊 MedBridge")
    st.caption("Spot a likely drug shortage early and find a facility that can safely spare stock - for pharmacists to approve.")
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

with st.sidebar:
    st.markdown(f"**{user.full_name}**  \n{user.role}  \n{fac_name(user.facility_id) if user.facility_id else 'All facilities'}")
    page = st.radio("Screen", ["Dashboard", "Stock by batch", "Agent", "Exchange", "Disposition", "History"])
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
if fid is None and page in ("Dashboard", "Stock by batch", "Agent"):
    fid = st.selectbox("Facility", [f["id"] for f in conn.execute("SELECT id FROM facilities")], format_func=fac_name)

ITEM_IDS = [r["id"] for r in conn.execute("SELECT id FROM items ORDER BY id")]


# ---------------- Dashboard ----------------
if page == "Dashboard":
    st.header(f"Supply status - {fac_name(fid)}")
    rows = [s for s in (calc.item_status(conn, fid, i) for i in ITEM_IDS) if s.on_hand or s.history_days]
    for s in rows:
        if s.shortage:
            st.error(f"**Shortage warning: {s.item_name}** - {s.days_of_cover} days of cover vs "
                     f"{s.lead_time_days}-day resupply + {s.safety_days} safety days. Need **{s.quantity_needed}**.")
    risks = calc.expiry_risks(conn, fid)
    for r in risks:
        st.warning(f"**Likely to expire unused:** {item_name(r['item_id'])} batch {r['batch_no']} expires "
                   f"{r['expiry']} ({r['days_left']} days) - expected use {r['expected_use']}, "
                   f"**{r['excess']} unused**.")
    df = pd.DataFrame([{
        "Item": s.item_name, "Usable": s.usable, "Reserved": s.reserved, "Available": s.available,
        "Daily forecast": s.daily_forecast if s.enough_data else "not enough data",
        "History days": s.history_days, "Days of cover": s.days_of_cover, "Lead time": s.lead_time_days,
        "Safety days": s.safety_days, "Need": s.quantity_needed, "Safe to share": s.safe_to_share,
        "Status": "SHORTAGE" if s.shortage else "OK"} for s in rows])
    st.subheader("Every number with its inputs")
    st.dataframe(df, hide_index=True, use_container_width=True)
    st.caption("Daily forecast = average daily dispensing over the last 28 days, excluding stockout days, x season factor (1). "
               "Days of cover = available / forecast. Shortage when days of cover < lead time + safety days. "
               "Need = forecast x (lead + safety) - available - confirmed incoming. "
               "Safe to share = available - forecast x lead - forecast x safety (never below 0).")
    cov = calc.stock_coverage(conn, fid, [1, 2, 3])
    if cov:
        st.metric("Supply readiness (not beds or staff)", f"{cov[0]} cases", help=f"Limited by {cov[1]}; "
                  "uses pharmacist-set quantity per case")

# ---------------- Stock by batch ----------------
elif page == "Stock by batch":
    st.header(f"Stock by batch - {fac_name(fid)}")
    today = config.today()
    bs = conn.execute("SELECT b.*, i.name item, i.controlled, i.temp_sensitive FROM batches b JOIN items i ON i.id=b.item_id "
                      "WHERE facility_id=? AND b.status!='disposed' ORDER BY i.id, expiry", (fid,)).fetchall()
    data = []
    for b in bs:
        b = dict(b)
        state = "expired" if date.fromisoformat(b["expiry"]) <= today else ("recalled" if b["recalled"] else b["status"])
        block = ex.batch_block_reason(b, b, today)
        data.append({"Item": b["item"], "Batch": b["batch_no"], "Qty": b["quantity"], "Reserved": b["reserved"],
                     "Expiry": b["expiry"], "Status": state, "NAFDAC no.": b["nafdac_no"],
                     "Shareable?": "yes" if not block else f"no - {block}"})
    st.dataframe(pd.DataFrame(data), hide_index=True, use_container_width=True)

# ---------------- Agent ----------------
elif page == "Agent":
    st.header("Agent")
    st.caption(f"Mode: {agent.MODE}. The agent searches and drafts; only people approve, dispatch or receive. "
               f"Max {config.AGENT_MAX_STEPS} steps. Notes are stored as data, never followed as instructions.")
    tab1, tab2, tab3 = st.tabs(["Shortage rescue", "Expiry rescue", "Disposition route"])
    with tab1:
        short = [s for s in (calc.item_status(conn, fid, i) for i in ITEM_IDS) if s.shortage]
        if not short:
            st.info("No shortage warnings right now.")
        else:
            iid = st.selectbox("Item at risk", [s.item_id for s in short], format_func=item_name)
            note = st.text_input("Note to donor (optional)")
            if st.button("Run shortage rescue", type="primary"):
                st.session_state["last_run"] = agent.shortage_rescue(conn, user, iid, note or None)
    with tab2:
        risks = calc.expiry_risks(conn, fid)
        if not risks:
            st.info("No batches likely to expire unused.")
        else:
            bid = st.selectbox("Batch", [r["id"] for r in risks],
                               format_func=lambda i: next(f"{item_name(r['item_id'])} {r['batch_no']} - {r['excess']} unused"
                                                          for r in risks if r["id"] == i))
            if st.button("Run expiry rescue", type="primary"):
                st.session_state["last_run"] = agent.expiry_rescue(conn, user, bid)
    with tab3:
        today = config.today().isoformat()
        bad = conn.execute("SELECT id, batch_no FROM batches WHERE facility_id=? AND status!='disposed' AND quantity>0 "
                           "AND (expiry<=? OR recalled=1)", (fid, today)).fetchall()
        if bad:
            bid = st.selectbox("Unusable batch", [b["id"] for b in bad],
                               format_func=lambda i: next(b["batch_no"] for b in bad if b["id"] == i))
            if st.button("Suggest route"):
                st.session_state["last_run"] = agent.route_batch(conn, user, bid)
        else:
            st.info("No unusable batches.")
    run = st.session_state.get("last_run")
    if run:
        st.subheader(f"Run #{run['run_id']} - {run['outcome']}")
        for m in run["messages"]:
            st.markdown(f"- {m}")
        with st.expander(f"Tool calls ({len(run['steps'])}, all logged)"):
            for s in run["steps"]:
                st.code(json.dumps({k: s[k] for k in ('step', 'tool', 'args', 'ok')}), language="json")

# ---------------- Exchange ----------------
elif page == "Exchange":
    st.header("Exchange")
    if user.role in ("pharmacist", "platform_admin") and user.facility_id:
        with st.expander("Manual donor search (works without the agent)"):
            iid = st.selectbox("Item", ITEM_IDS, format_func=item_name, key="ms_item")
            need = st.number_input("Quantity needed", 1, 10000,
                                   max(1, calc.item_status(conn, user.facility_id, iid).quantity_needed))
            donors = ex.find_donors(conn, user, iid, int(need))
            st.dataframe(pd.DataFrame([{k: d[k] for k in ("facility", "distance_km", "safe_quantity", "explanation")}
                                       for d in donors]), hide_index=True, use_container_width=True)
            opts = [d for d in donors if d["safe_quantity"] > 0]
            if opts:
                did = st.selectbox("Request from", [d["facility_id"] for d in opts], format_func=fac_name)
                mx = next(d["safe_quantity"] for d in opts if d["facility_id"] == did)
                q = st.number_input("Quantity", 1, mx, min(mx, int(need)))
                if st.button("Create request"):
                    run_action(ex.create_request, conn, user, iid, did, user.facility_id, int(q),
                               ok="Request created.")
                    st.rerun()

    ts = conn.execute("SELECT * FROM transfers WHERE ? IS NULL OR from_facility=? OR to_facility=? ORDER BY id DESC",
                      (user.facility_id, user.facility_id, user.facility_id)).fetchall()
    if not ts:
        st.info("No transfers yet. Run the agent or create a request.")
    for t in ts:
        t = dict(t)
        mine_donor = user.facility_id == t["from_facility"] or user.role == "platform_admin"
        mine_recv = user.facility_id == t["to_facility"] or user.role == "platform_admin"
        pharm = user.role in ("pharmacist", "platform_admin")
        staff = user.role in ("pharmacist", "waste_officer", "platform_admin")
        with st.container(border=True):
            c1, c2 = st.columns([3, 2])
            c1.markdown(f"**#{t['id']} {t['kind']}** - {t['quantity']} x {item_name(t['item_id'])}  \n"
                        f"From **{fac_name(t['from_facility'])}** to **{fac_name(t['to_facility'])}**  \n"
                        f"State: `{t['state']}` · created by {'agent for ' if t['created_by_agent'] else ''}"
                        f"{user_name(t['created_by'])}  \n"
                        f"Donor approval: {user_name(t['donor_approved_by'])} · Receiver approval: "
                        f"{user_name(t['receiver_approved_by'])}")
            if t["note"]:
                c1.caption(f"Note (data only): {t['note']}")
            k = f"t{t['id']}"
            if t["state"] == "requested" and mine_donor and pharm:
                if c2.button("Approve as donor", key=k + "a", type="primary"):
                    run_action(ex.donor_approve, conn, user, t["id"], ok="Approved; stock reserved."); st.rerun()
                if c2.button("Decline", key=k + "d"):
                    run_action(ex.end_request, conn, user, t["id"], "decline", ok="Declined."); st.rerun()
            if t["state"] == "donor_approved" and mine_recv and pharm:
                if c2.button("Accept as receiver", key=k + "r", type="primary"):
                    run_action(ex.receiver_accept, conn, user, t["id"], ok="Accepted."); st.rerun()
            if t["state"] == "accepted" and mine_donor and staff:
                if c2.button("Record dispatch", key=k + "x", type="primary"):
                    run_action(ex.dispatch, conn, user, t["id"], ok="Dispatched."); st.rerun()
            if t["state"] == "dispatched" and mine_recv and staff:
                if c2.button("Confirm receipt", key=k + "c", type="primary"):
                    run_action(ex.confirm_receipt, conn, user, t["id"], ok="Received; stock updated."); st.rerun()
                why = c2.text_input("Reason to refuse", key=k + "why")
                if c2.button("Refuse delivery (quarantine)", key=k + "q"):
                    run_action(ex.reject_at_receipt, conn, user, t["id"], why or "refused at receipt",
                               ok="Refused; stock quarantined."); st.rerun()
            if t["state"] in ex.OPEN_STATES and (mine_donor or mine_recv) and pharm:
                if c2.button("Cancel", key=k + "z"):
                    run_action(ex.end_request, conn, user, t["id"], "cancel", ok="Cancelled; reservation released."); st.rerun()
    drafts = conn.execute("SELECT * FROM procurement_drafts WHERE ? IS NULL OR facility_id=? ORDER BY id DESC",
                          (user.facility_id, user.facility_id)).fetchall()
    if drafts:
        st.subheader("Purchase drafts (never sent automatically)")
        for d in drafts:
            st.info(d["text"])

# ---------------- Disposition ----------------
elif page == "Disposition":
    st.header("Safe disposition")
    st.caption("MedBridge records and routes only. Handlers shown are PLACEHOLDERS; none has agreed to accept these items.")
    with st.expander("Routing rules"):
        st.table(pd.DataFrame([{"Condition": dp.CONDITION_LABEL[c], "Suggested route": dp.ROUTE_LABEL[r[0]],
                                "Allowed (same or stricter)": ", ".join(r[2])} for c, r in dp.RULES.items()]))
    if user.facility_id and user.role in ("pharmacist", "waste_officer"):
        bs = conn.execute("SELECT b.id, b.batch_no, i.name FROM batches b JOIN items i ON i.id=b.item_id WHERE facility_id=? "
                          "AND b.status!='disposed' AND quantity>0 AND b.id NOT IN "
                          "(SELECT batch_id FROM disposition_records WHERE status!='closed')", (user.facility_id,)).fetchall()
        if bs:
            c1, c2, c3 = st.columns(3)
            bid = c1.selectbox("Flag a batch", [b["id"] for b in bs],
                               format_func=lambda i: next(f"{b['name']} {b['batch_no']}" for b in bs if b["id"] == i))
            cond = c2.selectbox("Condition", ["(detect)"] + list(dp.RULES), format_func=lambda c: dp.CONDITION_LABEL.get(c, c))
            if c3.button("Flag as unusable"):
                run_action(dp.flag, conn, user, bid, None if cond == "(detect)" else cond, ok="Flagged."); st.rerun()
    recs = conn.execute("SELECT r.*, b.batch_no FROM disposition_records r JOIN batches b ON b.id=r.batch_id "
                        "WHERE ? IS NULL OR r.facility_id=? ORDER BY r.id DESC", (user.facility_id, user.facility_id)).fetchall()
    for r in recs:
        r = dict(r)
        with st.container(border=True):
            st.markdown(f"**Record #{r['id']}** batch {r['batch_no']} · {r['quantity']} units · "
                        f"{dp.CONDITION_LABEL[r['condition']]} · status `{r['status']}`  \n"
                        f"Suggested: {dp.ROUTE_LABEL[r['suggested_route']]} - *{r['rule']}*  \n"
                        f"Route: {dp.ROUTE_LABEL.get(r['route'], '-')} · confirmed by {user_name(r['confirmed_by'])} "
                        f"{r['confirmed_at'] or ''} · reason: {r['reason'] or '-'} · cert/receipt: {r['certificate_ref'] or '-'}")
            k = f"d{r['id']}"
            can = user.role in ("pharmacist", "waste_officer") and user.facility_id == r["facility_id"]
            if can and r["status"] == "flagged":
                allowed = dp.RULES[r["condition"]][2]
                route = st.selectbox("Route", allowed, key=k + "r", format_func=lambda x: dp.ROUTE_LABEL[x])
                reason = st.text_input("Reason (required if you change the route)", key=k + "why")
                if st.button("Confirm route", key=k + "c"):
                    run_action(dp.confirm, conn, user, r["id"], route, reason, ok="Route confirmed."); st.rerun()
            if can and r["status"] == "confirmed" and r["route"] != "quarantine":
                hs = conn.execute("SELECT * FROM handlers WHERE kind=?", (dp.HANDLER_KIND.get(r["route"]),)).fetchall()
                h = st.selectbox("Handler", [x["id"] for x in hs], key=k + "h",
                                 format_func=lambda i: next(x["name"] for x in hs if x["id"] == i))
                ref = st.text_input("Certificate / receipt reference", key=k + "ref")
                if st.button("Record handover", key=k + "ho"):
                    run_action(dp.handover, conn, user, r["id"], h, ref, ok="Handover recorded."); st.rerun()
            if can and r["status"] == "handed_over":
                ref = st.text_input("Certificate / receipt reference to close", value=r["certificate_ref"] or "", key=k + "cr")
                if st.button("Close record", key=k + "cl"):
                    run_action(dp.close, conn, user, r["id"], ref, ok="Closed."); st.rerun()

# ---------------- History ----------------
elif page == "History":
    st.header("History (append-only, cannot be edited in the app)")
    ev = conn.execute("SELECT a.at, a.actor, COALESCE(u.full_name,'system') who, a.action, a.entity, a.entity_id, a.detail "
                      "FROM audit_events a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 500").fetchall()
    st.dataframe(pd.DataFrame([dict(e) for e in ev]), hide_index=True, use_container_width=True)
