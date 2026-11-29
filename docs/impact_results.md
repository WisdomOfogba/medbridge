# Impact assessment - SIMULATION RESULTS

> Results from a simulation on invented stock, demand and news data. They are **not** real-world impact. They also assume the demand rules are correct, which still needs checking against real dispensing data.

Setup: 3 simulated hospitals (Kano, Abuja, Lagos) x 9 seasonal medicines, 14 days, 500 runs each, random daily demand around the signal-adjusted level. Both arms get the routine resupply on day 10. With MedBridge, the recommended extra order is placed today (emergency delivery on day 3 when the alert is already urgent).

## Totals across all 27 hospital-medicine pairs (mean per 14 days)

| Measure | Without MedBridge | With MedBridge |
|---|---|---|
| Stockout days | 6.7 | 0.1 |
| Patient-demand units not met | 89 | 0 |
| Extra units ordered | 0 | 698 |

## Per alert

| City | Medicine | Signals | Stockout days without -> with | Unmet units without -> with | Extra ordered |
|---|---|---|---|---|---|
| Kano | Oral rehydration salts (ORS) | Cholera / diarrhoea outbreak report | 1.6 -> 0.0 | 30 -> 0 | 138 |
| Kano | Zinc 20mg dispersible tablets | Cholera / diarrhoea outbreak report | 2.2 -> 0.0 | 30 -> 0 | 102 |
| Kano | Cough syrup (dextromethorphan) 100ml | Harmattan (dust / very dry air), Cold nights | 1.2 -> 0.0 | 18 -> 0 | 102 |
| Kano | Lubricating eye drops 10ml | Harmattan (dust / very dry air) | 1.1 -> 0.0 | 7 -> 0 | 37 |
| Kano | Vitamin C 100mg tablets | Harmattan (dust / very dry air), Cold nights | 0.1 -> 0.0 | 1 -> 0 | 108 |
| Kano | Salbutamol 100mcg inhaler | Harmattan (dust / very dry air) | 0.0 -> 0.0 | 0 -> 0 | 3 |
| Abuja | Cough syrup (dextromethorphan) 100ml | Harmattan (dust / very dry air), Cold nights | 0.4 -> 0.0 | 3 -> 0 | 63 |
| Abuja | Vitamin C 100mg tablets | Harmattan (dust / very dry air), Cold nights | 0.0 -> 0.0 | 0 -> 0 | 55 |
| Abuja | Loratadine 10mg tablets (antihistamine) | Harmattan (dust / very dry air) | 0.1 -> 0.1 | 0 -> 0 | 29 |
| Lagos | Paracetamol 500mg tablets | Visitor surge | 0.0 -> 0.0 | 0 -> 0 | 36 |
| Lagos | Oral rehydration salts (ORS) | Visitor surge | 0.0 -> 0.0 | 0 -> 0 | 14 |
| Lagos | Artemether-Lumefantrine 20/120mg tablets | Visitor surge | 0.0 -> 0.0 | 0 -> 0 | 11 |

## Reading the results

- Urgent alerts (Kano) were already inside the resupply window: these results depend on an emergency delivery by day 3. On a normal 10-day lead time they would still run short, so earlier signals matter most.
- In Abuja and Lagos the alerts mostly restore the safety margin rather than prevent stockouts in this window.
- Orders are sized only for the resupply window (lead time + safety days), so MedBridge does not encourage bulk buying that later expires (SDG 12.5: less waste, less unnecessary procurement).
- Items with no active signal get no extra order, which avoids blanket over-stocking.

## Limits

- Invented stock, dispensing history and news items; weather can be live but defaults to a simulated forecast.
- Uplift percentages are proposed assumptions for pharmacist review, not clinical evidence.
- Stock planning only: MedBridge gives no diagnosis or treatment advice.
