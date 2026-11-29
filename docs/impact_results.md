# Impact assessment - SIMULATION RESULTS

> These are results from a simulation on invented data. They are **not** real-world impact and do not prove MedBridge works in Nigerian facilities.

Setup: 3 simulated Lagos hospitals, 2 malaria medicines, 60 days, 500 runs with random daily demand (Poisson around each seeded forecast), routine monthly resupply of 30 days' demand arriving on days 10 and 40. MedBridge run = the two transfers the agent proposes in the demo (80 AL packs and 250 SP packs, Hospital B to Hospital R), approved by both pharmacists on day 0.

| Measure (mean over runs) | Without MedBridge | With MedBridge |
|---|---|---|
| Patient-demand units not met (all 3 hospitals, AL + SP) | 92.6 (90% range 63-125) | 1.9 (90% range 0-12) |
| Facility-item stockout days | 13.8 (90% range 11-18) | 0.6 (90% range 0-3) |
| Hospital R stockout days - Artemether-Lumefantrine | 5.2 (90% range 3-8) | 0.0 (90% range 0-0) |
| Hospital R stockout days - Sulfadoxine-Pyrimethamine | 8.1 (90% range 6-11) | 0.0 (90% range 0-0) |
| Units expired unused (all) | 264.2 (90% range 245-282) | 15.8 (90% range 0-34) |
| Hospital B SP packs expired unused | 264.2 (90% range 245-282) | 14.9 (90% range 0-32) |

## Demo measures (direct counts from the prototype)

| Measure | Value |
|---|---|
| Shortage quantity covered (AL, Hospital R) | 80 packs, with no donor below its floor (A offered only its safe 10) |
| Expiring units offered for use (SP, Hospital B to R) | 250 of 265 excess packs |
| Unusable batches with a recorded handover | 1 expired AL batch (30 packs), demo certificate reference |

## Expected benefits (not measured)

- Fewer emergency purchases: the agent checks nearby safe stock before drafting a purchase request.
- Less pharmaceutical waste (SDG 12.5) and recorded, regulated handover of what cannot be used (SDG 12.4).
- Pharmacists keep control: every movement has two named approvals and an append-only history.

## Limits

- Invented demand, stock and distances (straight-line, not road travel time).
- One scenario; real benefit depends on how often nearby facilities hold safe surplus, which still needs confirming with pharmacists.
- Facility-to-facility transfers are not yet confirmed as permitted; a pilot needs PCN and NAFDAC advice.
