# MedBridge

**An agent that spots a likely drug shortage early and finds a nearby facility that can safely spare stock, for pharmacists to approve.**

> ⚠️ **Hackathon prototype on SIMULATED data.** It is not cleared for real medicine transfers or waste handling.
> Facility-to-facility transfers in Nigeria are not yet confirmed as permitted; a real pilot needs advice from the
> Pharmacy Council of Nigeria and NAFDAC.

10Alytics Global Hackathon 2026 · **Health track** · SDG 12 (targets 12.5 reduce waste, 12.4 sound waste management)

## The problem

One facility runs short of a medicine while a facility nearby holds more than it will use before expiry. Items that
do expire, and used supplies, also need a safe, recorded way out.

## What MedBridge does

| Module | Question | Result |
|---|---|---|
| 1. Track and forecast | What will run short, or expire unused? | An early warning with the numbers behind it |
| 2. Safe exchange | Who nearby can safely help, or use this stock? | A transfer both pharmacists approve and track |
| 3. Safe disposition | What happens to items that cannot be used? | A staff-confirmed route and a handover record |

**Code does every calculation; the agent only searches, coordinates and explains. Only people approve a movement of stock.**

### The shortage rescue (demo)

1. Hospital R has **6 days** of Artemether-Lumefantrine against a **10-day** resupply (+4 safety days). It needs **80**.
2. The agent finds Hospital A looks well stocked (150) but can **safely spare only 10**, and explains why.
3. Hospital B can safely spare **188**, so the agent drafts a request to B for 80.
4. B's pharmacist approves (stock is reserved), R's pharmacist accepts, staff record dispatch and receipt.
5. Stock and days of cover update at both facilities.
6. An expired batch is routed to regulated disposal with a demo handover record.

Expiry rescue runs the other way: Hospital B's Sulfadoxine-Pyrimethamine will expire with 265 packs unused, and the
agent offers 250 to Hospital R, which is short of it.

## Run it

Requires Python 3.10+.

```bash
pip install -r requirements.txt
python -m medbridge.seed          # optional: (re)creates data/medbridge.db with simulated data
streamlit run app.py              # the app also seeds itself on first run
```

Open http://localhost:8501 and sign in. **All demo accounts use the password `demo1234`.**

| User | Role | Facility |
|---|---|---|
| `pharm_r` | Pharmacist | Hospital R (receiver in the demo) |
| `pharm_a` | Pharmacist | Hospital A |
| `pharm_b` | Pharmacist | Hospital B (donor in the demo) |
| `admin_r` | Facility administrator (view only) | Hospital R |
| `waste_r` | Waste officer | Hospital R |
| `platform` | Platform administrator | all |

**Demo walk-through:** sign in as `pharm_r` → *Agent* → *Run shortage rescue* → sign out, sign in as `pharm_b` →
*Exchange* → *Approve as donor* → `pharm_r` → *Accept as receiver* → `pharm_b` → *Record dispatch* → `pharm_r` →
*Confirm receipt* → *Dashboard* (warning gone) → `waste_r` → *Disposition* → flag batch `AL-R-2311` → confirm →
record handover → close with a reference. *Demo tools → Reset simulated data* starts over.

### Tests

```bash
python -m pytest -q
```

30 tests, including every "must pass" test from the PRD:

- The worked example returns a need of 80 and safe quantities of 10 and 188.
- No approval takes a donor below its floor, including two approvals at once.
- Nothing can be dispatched without both approvals.
- A user from another facility cannot approve.
- Repeating a receipt does not add stock again.
- Expired, recalled and blocked (controlled / temperature-sensitive) batches never appear as offers.
- A looser disposal route than the rules allow is rejected.
- Instructions typed into a note cannot make the agent approve or move stock.
- A headless run of the whole demo script through the Streamlit app.

### Impact simulation

```bash
python scripts/impact_simulation.py   # writes docs/impact_results.md
```

## Calculations (proposed defaults; a pharmacist should confirm them)

| Value | Rule |
|---|---|
| Usable stock | On hand, excluding expired, recalled and quarantined batches |
| Available stock | Usable − reserved |
| Daily forecast | Average daily dispensing over the last 28 days **excluding stockout days**, × season factor (1). Under 14 days of history → "not enough data" |
| Days of cover | Available ÷ daily forecast |
| Shortage warning | Days of cover < lead time (10) + safety days (4) |
| Quantity needed | Forecast × (lead + safety) − available − confirmed incoming, ≥ 0 |
| Safe-to-Share | Available − forecast × lead − forecast × safety days, ≥ 0. Incoming stock never raises it; no forecast → never offered |
| Expiry excess | Earliest-expiring batch used first; quantity not expected to be used before expiry |
| Expiry offer | ≤ excess, ≤ donor's Safe-to-Share, ≤ what the taker can use before expiry |

Transfer rules: BR-01 batch number, expiry, NAFDAC number, storage and packaging OK, no recall · BR-02 controlled and
temperature-sensitive medicines blocked · BR-03 at least 30 days of shelf life · BR-04 recheck at donor approval and at
dispatch · BR-05 a donor can always refuse · BR-06 both approvals from named people at the two facilities.

## Architecture

One Python application with clear modules, SQLite storage and a Streamlit interface.

```
app.py                     Streamlit screens (calls the service functions directly - no separate API layer)
medbridge/
  access.py                sign-in (PBKDF2-hashed passwords), roles, facility limits - checked on every call
  calc.py                  forecast, days of cover, need, Safe-to-Share, expiry excess, supply readiness
  exchange.py              donor/taker search, transfer state machine, reservations, dispatch, receipt
  disposition.py           routing rules, staff confirmation, handover and close
  agent.py                 tool loop (6 tools, max 8 steps, every call logged)
  db.py                    schema, exclusive write transactions, append-only audit triggers
  seed.py                  invented simulated data (3 Lagos hospitals, malaria items)
scripts/impact_simulation.py
tests/
```

Transfer states: `requested → donor_approved → accepted → dispatched → received | rejected_at_receipt`, plus
`declined`, `cancelled`, `expired` before dispatch (which release any reserved stock). Stock refused at receipt is
quarantined at the receiving facility.

**Safety design**

- Every state change runs in one exclusive SQLite transaction (`BEGIN IMMEDIATE`) and rechecks quantities inside
  it, so stock cannot be reserved twice or go below zero. Repeating any action is a no-op.
- History tables (`audit_events`, `transfer_events`, `stock_movements`) are append-only, enforced by database triggers.
- Other facilities see only offers and safe quantities, not full inventories. No patient data is stored.
- Distance is straight-line between sample coordinates, not road distance or travel time.

### About the agent

**This build uses a rule-based coordinator, not an AI language model.** It calls the six PRD tools (`get_risks`,
`find_donors`, `find_takers`, `create_request`, `draft_procurement`, `suggest_route`) in a fixed order and writes
explanations from the backend numbers. It has no tool to approve, dispatch, receive, confirm disposal or change stock;
it stops after 8 steps; user notes are stored as data and never interpreted; every tool call is logged. The same tool
interface is ready for a language-model planner, which would gain no extra powers. Every task also works manually.

## Not in this prototype

Controlled or temperature-sensitive medicines · patient-level data · drug substitution, diagnosis or treatment
advice · bartering · payments, maps or live delivery tracking · treating or processing waste (MedBridge only records
and routes it). Waste handlers and recyclers shown are labelled placeholders; none has agreed to accept these items.

## Evidence and limits

Studies from South Africa, Uganda and Sierra Leone support looking at redistribution, but they do not prove MedBridge
will work in Nigeria. Forecasting, batch tracking and redistribution tools exist; the pitch is one reviewed flow: spot
the risk, protect the donor, find another option, and record what happens to unusable items.

**Business model (hypothesis, untested):** a per-facility subscription for forecasting, exchange and records; no cut of
drug transfers. Hospital groups and health programmes are other possible payers.
