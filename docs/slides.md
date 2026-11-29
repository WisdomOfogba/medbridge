# MedBridge - pitch deck content (12 slides max, export as ONE PDF)

Judging weights: Problem 20% · Innovation 20% · Technical 20% · Impact 20% · UX 10% · Pitch 10%.
Every number below is from simulated data; say so on the slides.

---

## 1. Title
**MedBridge**
An agent that spots a drug shortage early and finds a nearby facility that can safely spare stock, for pharmacists to approve.
**[TEAM NAME] - [ALL MEMBER NAMES]**
10Alytics Global Hackathon 2026 · Health track · SDG 12

## 2. The problem
- One hospital runs out of a malaria medicine while another nearby holds more than it will use before expiry.
- The patient goes without, and the extra stock expires and becomes waste.
- Unusable items (expired medicines, used sharps) need a safe, recorded way out.
- *Still to confirm with pharmacists: how often this happens between nearby Nigerian facilities.*

## 3. Who it's for
- **Pharmacist / store lead** (main user): avoid stockouts and expiry losses.
- Facility administrator: see supply readiness.
- Waste officer: hand over unusable items safely.
- Three simulated Lagos hospitals in the demo.

## 4. The solution: three modules, one reviewed flow
| Track and forecast | Safe exchange | Safe disposition |
|---|---|---|
| Early warning with the numbers | Transfer both pharmacists approve | Staff-confirmed route + handover record |
Spot the risk → protect the donor → find another option → record what happens to unusable items.

## 5. Why it's different: "safe to share", not "has stock"
Worked example (10-day lead time, 4 safety days):
| Hospital | Available | Daily use | Result |
|---|---|---|---|
| R (needs help) | 60 | 10 | 6 days of cover → needs **80** |
| A | 150 | 10 | looks rich, safe to share only **10** |
| B | 300 | 8 | safe to share **188** → covers all 80 |
Safe-to-Share = available − use × lead time − use × safety days. No donor is ever taken below its own floor.

## 6. The agent: does the legwork, never the approving
- Six tools: get_risks, find_donors, find_takers, create_request, draft_procurement, suggest_route.
- **No tool can approve, dispatch, receive or change stock.** Max 8 steps. Every call logged.
- Notes are data, never instructions (tested against prompt injection).
- If a donor declines, it tries the next donor or combines offers; if nobody can help, it drafts a purchase request that is never sent automatically.
- This build: rule-based coordinator (honest: no language model connected); every task also works manually.

## 7. Live demo (screenshots or video)
1. R sees 6 days vs 10-day resupply. 2. Agent: A can spare only 10, and why. 3. B covers 80.
4. Both pharmacists approve; dispatch and receipt recorded. 5. Days of cover update.
6. Expired batch routed to regulated disposal with a handover record.

## 8. Built safe by design
- Two named approvals; nothing dispatches without both.
- Rechecks at approval and dispatch inside one locked database transaction; repeating a click never moves stock twice.
- Blocks controlled and cold-chain medicines, recalled/expired batches, under 30 days' shelf life.
- Disposal: staff can pick a stricter route, never a looser one; closing needs a certificate reference.
- Append-only history; no patient data; other facilities see offers, not inventories.
- 30 automated tests, including every PRD "must pass" test.

## 9. Impact (SIMULATION RESULTS, 500 runs × 60 days)
| | Without | With MedBridge |
|---|---|---|
| Stockout days, Hospital R malaria medicines | ~13 | **0** |
| Patient-demand units unmet (3 hospitals) | ~93 | **~2** |
| SP packs expired unused at Hospital B | ~264 | **~15** |
Demo counts: 80 packs of shortage covered · 250 expiring packs put to use · 1 expired batch with recorded handover.
SDG 12.5 (less waste) · SDG 12.4 (sound handling of waste). *Simulated, not real-world impact.*

## 10. Scalability and business model
- One Python app, modular: hospital-system integration and trained forecasting models slot in later.
- Next: delivery partners, verified recyclers and disposal handlers, more items.
- Business model (hypothesis, untested): per-facility subscription; no cut of drug transfers; hospital groups and health programmes as payers.

## 11. Honest limits and next steps
- Legal: facility-to-facility transfers not yet confirmed; pilot needs Pharmacy Council of Nigeria and NAFDAC advice.
- Evidence from South Africa, Uganda and Sierra Leone supports redistribution but doesn't prove it works in Nigeria.
- Next: interview pharmacists, confirm defaults (lead time, safety days, shelf life), small pilot with real (anonymised) stock data.

## 12. Thank you
MedBridge: fewer stockouts, less waste, pharmacists in control.
GitHub: [repo link] · Live demo: [Streamlit link] · [TEAM NAME, members, contacts]
