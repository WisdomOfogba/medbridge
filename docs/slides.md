# MedBridge - pitch deck content (12 slides max, export as ONE PDF)

Judging: Problem 20% · Innovation 20% · Technical 20% · Impact 20% · UX 10% · Pitch 10%.
Label all stock, news and impact numbers as simulated.

---

## 1. Title
**MedBridge**: know what your patients will need before they arrive.
**Team 246 Devs - Wisdom Ofogba (Software Engineer), Odusola Semilore (Data Scientist), Divine Banjoko (Product Manager and Designer)**
10Alytics Global Hackathon 2026 · Health track · SDG 12

## 2. The problem
- Demand for common medicines follows the weather and the news. Harmattan brings catarrh, coughs, allergies, asthma
  and eye irritation; outbreaks bring diarrhoea; festive seasons bring visitors into cities.
- Pharmacies order from last month's averages, so they run out just as patients arrive.
- Then they panic-buy, and the extra stock can expire (waste and unnecessary procurement).

## 3. Who it's for
- **Hospital pharmacist / store lead** (main user): enough stock for the people about to come in.
- Facility administrator: see supply readiness.
- Demo: three simulated hospitals in Kano, Abuja and Lagos.

## 4. The solution
Signals → rules → alerts → pharmacist decides.
- **Weather** (14-day forecast): dust, dry air, cold nights, heavy rain, heat.
- **News and health alerts**: NCDC outbreak reports, NiMet advisories, visitor surges, plus any alert staff add.
- **Alert**: "Order 108 packs of vitamin C today, because Harmattan (+40%) and cold nights (+20%)…"

## 5. How the numbers work (transparent, not a black box)
Kano, vitamin C: normal demand 20/day × 14-day resupply window = 280.
Harmattan +40% and cold nights +20% → ×1.6 → **448**. Stock 340 looked fine (17 days) → **order 108 today**.
Every alert shows the signal, its source, the rule and the daily chart. Pharmacists can see why, and push back.

## 6. Live demo (screenshots or video)
1. Kano pharmacist: 6 alerts, with Harmattan and a cholera report as the causes.
2. Open Signals: weather table (dust 260+ µg/m³, humidity 12%) and the news items.
3. Run the agent: a plain-language summary of what to order and by when.
4. Draft an order (never sent automatically); dismissing an alert needs a reason.
5. Lagos: no Harmattan, but a festive visitor surge from next week → paracetamol, ORS, antimalarial.

## 7. Built responsibly
- Stocks *enough*, not *more*: orders sized only for the resupply window; no signal, no extra order.
- Pharmacists decide; the agent drafts but never sends or changes stock; every action is logged (append-only).
- News typed by staff is data, never instructions (tested).
- Live weather from Open-Meteo with an honest fallback label; no patient data.
- Stock planning only, not diagnosis or treatment advice.

## 8. Impact (SIMULATION RESULTS: 3 hospitals × 9 medicines, 500 runs)
| 14-day window | Without | With MedBridge |
|---|---|---|
| Stockout days | 6.7 | **0.1** |
| Patient-demand units not met | 89 | **0** |
Extra stock is targeted: 12 of 27 medicine-hospital pairs get an order; the rest get none.
Honest note: Kano's alerts needed an emergency delivery; earlier signals = bigger impact.

## 9. SDG 12 fit
- 12.5 less waste: right-sized orders instead of panic buying that later expires.
- Less unnecessary procurement: no blanket stock-ups; each order is tied to a signal.
- Health supply availability: medicines on the shelf when patients arrive.

## 10. Scalability and business model
- Any city with a forecast: weather is a free public API; rules are a table, easy to extend (Lassa, meningitis
  season, rainy-season malaria).
- Next: learn the uplifts from real dispensing history; real NCDC/NiMet feeds; pharmacy-system integration.
- Business model (hypothesis): per-facility subscription; hospital groups, HMOs, state health programmes.

## 11. Limits and next steps
- Uplift percentages are proposed assumptions; stock, history and news are simulated.
- Agent is rule-based in this build (no language model connected).
- Next: pilot with 2–3 pharmacies, fit rules to their data, validate with pharmacists.

## 12. Thank you
MedBridge: medicines on the shelf before the season hits.
GitHub: https://github.com/WisdomOfogba/medbridge · Live demo: https://9p7mgaqezvfs5qd9bbeczg.streamlit.app/ · Team 246 Devs: Wisdom Ofogba, Odusola Semilore, Divine Banjoko
