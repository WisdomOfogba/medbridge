# MedBridge

**Know what your patients will need before they arrive.** MedBridge turns weather forecasts and news or health
alerts into explainable stock-up alerts for hospital pharmacies: which medicine, how much, by when, and why.

> ⚠️ **Hackathon prototype.** The weather can be live (Open-Meteo), but stock, dispensing history, news items and
> demand rules are **simulated / proposed**. Stock planning only, not clinical advice.

**Team 246 Devs**: Wisdom Ofogba (Software Engineer) · Odusola Semilore (Data Scientist) · Divine Banjoko (Product Manager and Designer)

10Alytics Global Hackathon 2026 · **Health track** · SDG 12 (12.5 less waste and unnecessary procurement) · SDG 3

## The problem

Demand for common medicines moves with the seasons and with events. Harmattan brings dust, dry air and cold nights,
and with them catarrh, coughs, allergies, asthma attacks and eye irritation. Outbreak reports bring diarrhoea cases.
Festive seasons bring visitors into cities. Pharmacies that order from last month's averages run out just when
patients arrive. Then they panic-buy, and the extra stock can sit and expire.

## What MedBridge does

1. **Reads signals for each hospital's city.**
   - Weather, 14-day forecast: dust, minimum humidity, night lows, rain and heat.
   - News and health alerts: outbreak reports, Harmattan advisories, visitor surges. Staff can add ones they see.
2. **Applies readable demand rules.** For example: *Harmattan → vitamin C +40%, cough syrup +50%,
   antihistamines +40%, inhalers +35%, eye drops +60%*. The percentages are proposed for pharmacist review.
3. **Forecasts the next resupply window** (lead time + safety days). It uses normal demand from the last 28 days of
   dispensing, excluding stockout days, multiplied by each day's signals.
4. **Alerts** when stock won't cover the expected demand. Each alert shows:
   - how much to order, and the order-by date (or "urgent");
   - when stock runs out;
   - which signal, rule and source caused it;
   - a daily demand chart.
5. **Pharmacists decide.** They can draft a purchase request (never sent automatically), acknowledge an alert, or
   dismiss it with a reason. Every action is logged.

Orders are sized only for the resupply window, and items without a signal get no extra order. MedBridge helps
hospitals stock *enough*, not *more*, which avoids waste from over-buying.

### Demo scenario (simulated, late November)

| Hospital | Signals | Alerts |
|---|---|---|
| Kano | Harmattan (dust 260+ µg/m³, humidity 12%), cold nights (13 °C), NCDC cholera report | Vitamin C, cough syrup, eye drops, inhalers, ORS, zinc |
| Abuja | Moderate Harmattan, cool nights | Vitamin C, cough syrup, antihistamine |
| Lagos | Humid, no Harmattan; festive visitor surge (+25%) from next week | Paracetamol, ORS, antimalarial |

Example: **Kano, vitamin C.** Normal demand is 20 packs a day, so 280 over 14 days. Harmattan (+40%) and cold nights
(+20%) raise that to **448**. Stock is 340, which looked fine (17 days), so MedBridge advises **ordering 108 today**.

## Run it

Requires Python 3.10+.

```bash
pip install -r requirements.txt
python -m medbridge.seed      # optional: (re)creates data/medbridge.db with simulated data
streamlit run app.py          # the app also seeds itself on first run
```

**Live demo:** https://9p7mgaqezvfs5qd9bbeczg.streamlit.app/

Locally, open http://localhost:8501. **All demo accounts use the password `demo1234`.**

| User | Role | Hospital |
|---|---|---|
| `pharm_k` | Pharmacist | Kano |
| `pharm_a` | Pharmacist | Abuja |
| `pharm_l` | Pharmacist | Lagos |
| `admin_k` | Facility administrator (view only) | Kano |
| `platform` | Platform administrator | all (choose a hospital) |

Screens:
- **Demand alerts:** the main view.
- **Signals:** the weather table, news items, an "add a news alert" form and the rules table.
- **Agent:** runs a demand watch and explains it.
- **Stock**
- **History:** append-only.

Toggle **Use live weather** in the sidebar to pull the real forecast from Open-Meteo (free, no key). If it can't be
reached, the app falls back to the simulated forecast and says which source it used.

### Tests and impact simulation

```bash
python -m pytest -q                  # 13 tests, incl. a headless run of the app
python scripts/impact_simulation.py  # writes docs/impact_results.md
```

**Simulation results** (invented data, assumes the rules are right):

| Across 3 hospitals × 9 medicines, 14 days | Without MedBridge | With MedBridge |
|---|---|---|
| Stockout days | 6.7 | 0.1 |
| Patient-demand units not met | 89 | 0 |

Kano's alerts depend on an emergency delivery, because the Harmattan and cholera signals were already inside the
resupply window. See [docs/impact_results.md](docs/impact_results.md).

## How it works

```
app.py                  Streamlit screens
medbridge/
  surge.py              weather signals, news signals, demand rules, daily multipliers, stock-up alerts,
                        live Open-Meteo fetch with simulated fallback
  calc.py               normal demand forecast (28 days, stockout days excluded), usable/available stock
  agent.py              demand-watch agent (rule-based), purchase drafts, acknowledge/dismiss
  access.py             sign-in (PBKDF2-hashed passwords), roles, facility limits
  db.py                 SQLite schema, exclusive write transactions, append-only audit triggers
  seed.py               simulated hospitals, medicines, history, weather and news
scripts/impact_simulation.py
tests/
```

| Value | Rule |
|---|---|
| Normal daily demand | Average daily dispensing over the last 28 days, excluding stockout days. Under 14 days of history → "not enough data" |
| Weather signals (proposed thresholds) | Harmattan: dust ≥ 150 µg/m³ or min humidity < 25% · cold nights < 17 °C · heavy rain ≥ 20 mm · heat ≥ 37 °C |
| News signals | Outbreak report, Harmattan advisory (used when weather data doesn't already show it), visitor surge (+% from the item) |
| Day multiplier | 1 + sum of active uplifts for that medicine, capped at ×2.5 |
| Expected need | Σ over lead time + safety days of normal demand × day multiplier |
| Alert | Available + confirmed incoming < expected need |
| Recommended order | Expected need − available − incoming |
| Order-by date | Projected stockout day − lead time ("urgent" if already past) |

### About the agent

**This build uses a rule-based coordinator, not an AI language model.** It calls four tools (`get_weather`,
`get_news`, `compute_alerts`, `draft_procurement`) and writes explanations from the backend numbers. It can draft
purchase requests but never sends them and never changes stock. It stops after a fixed number of steps and logs every
call. Headlines typed by staff are treated as data, never as instructions; a test checks this. A language model could
later read real news feeds and propose signals, but a pharmacist would still confirm them.

## Limits and next steps

- **Limits:**
  - The uplift percentages are assumptions. The next step is fitting them to real dispensing history against past
    weather and outbreak data.
  - The news items are simulated. Real feeds would come from NCDC situation reports, NiMet advisories and state
    ministries of health.
- **Next steps:**
  - Longer signal horizons, using seasonal outlooks, so alerts arrive before the resupply window.
  - Integration with hospital pharmacy systems.

**Business model (hypothesis, untested):** a per-facility subscription. Hospital groups, HMOs and state health
programmes are other possible payers.
