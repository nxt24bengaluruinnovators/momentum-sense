# Momentum Sense: evaluation of the Monte Carlo ROI script

December 10 2026

This note evaluates a proposed script, `monte_carlo_roi.py`, against the economic model described in [Momentum Sense implementation progress.md](./Momentum%20Sense%20implementation%20progress.md) (sections 4, 9 and 11) and the code behind it in [decision_core.py](./src/decision_core.py) and [evaluate.py](./src/evaluate.py). The script is not in the repo. Its logic was run against [campaign_history.json](./data/reference/promotions/campaign_history.json) to produce the figures below; no repo code was changed.

## 1. Verdict

The script's core maths matches the current model, and its two new outputs (chance of profit, and a P10 to P90 range) are worth having. It should not be adopted as written, for three reasons:

- Its advice text ("do nothing", "don't run yet") answers a question the team has not decided.
- Its median ROI contradicts the ROI already shown on the decision card.
- It cannot load the repo's data, and it is not connected to the pipeline.

The recommendation in section 6 keeps the useful outputs and drops the rest.

## 2. What the script does

For one action it builds 10,000 simulated outcomes. Each draw picks one past revenue-per-cost-rupee result: from the action's own plays with probability n / (n + 3), otherwise from all reactive plays. It converts each draw to ROI with `(revenue per rupee x margin - 1) x 100`, then reports the chance of profit, the 10th, 50th and 90th percentiles, and a colour band with advice:

| Band | Condition | Advice text |
| --- | --- | --- |
| Green | P10 above zero | Safe bet: recommend |
| Amber | P50 above zero | Some risk: pilot with a holdout first |
| Orange | P90 above zero | Risky: watch, don't run yet |
| Red | otherwise | Not worth it: do nothing |

## 3. What matches the current model

| Item | Script | Repo |
| --- | --- | --- |
| ROI formula | `(rpr x margin - 1) x 100` | The same, in `expected_return` and `evaluate.py` |
| Weight on the action's own history | n / (n + 3) | `pooling=3` in `return_per_rupee` |
| Margin | 30% | "Incremental margin assumption on promo visits", 30% |
| Label | "modelled estimate" on every result | The same |
| History used | Reactive plays with a revenue figure | The same 52 plays |

## 4. Results on the repo's data

"Current mid ROI" is what the decision card shows today. The script columns are its output with its fixed seed of 42.

| Action | Plays with revenue | Current mid ROI | Script P10 | Script P50 | Script P90 | Chance of profit | Band |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A01 | 6 | -73% | -97% | -79% | -26% | 9% | Red |
| A02 | 3 | -58% | -87% | -57% | +47% | 13% | Orange |
| A03 | 4 | -26% | -83% | -23% | +35% | 40% | Orange |
| A04 | 5 | -79% | -99% | -84% | -13% | 10% | Red |
| A05 | 2 | -57% | -92% | -57% | +55% | 16% | Orange |
| A06 | 5 | -47% | -83% | -40% | -13% | 10% | Red |
| A07 | 6 | +56% | -80% | +61% | +223% | 75% | Amber |
| A08 | 4 | -80% | -97% | -94% | +35% | 11% | Orange |
| A09 | 5 | -60% | -82% | -60% | -13% | 10% | Red |
| A10 | 2 | -68% | -93% | -73% | +55% | 16% | Orange |
| A11 | 3 | -36% | -87% | -39% | +184% | 30% | Orange |
| A12 | 3 | -8% | -87% | -39% | +47% | 46% | Orange |
| A13 | 0 (3 plays, none with revenue) | -58% | -97% | -57% | +132% | 26% | Orange |
| A14 | 2 | +22% | -92% | +55% | +155% | 56% | Amber |
| A15 | 2 | -64% | -92% | -60% | +55% | 16% | Orange |
| A16, A17 | 0 | -58% | -97% | -57% | +132% | 26% | Orange |

No action is green. Two are amber, eleven are orange and four are red.

## 5. Findings, most serious first

### 5.1 The advice text decides an open question

Section 11 of the progress doc still lists "Should a negative modelled ROI change the choice, or only be flagged?" as undecided. Today the pipeline keeps the trigger's default action, flags a negative ROI and makes the approver acknowledge it.

The script's advice would overturn most of the current recommendations. Of the 10 recommended plays, the four A06 plays would read "do nothing", the four A12 plays "don't run yet", and the two A07 plays "pilot first".

The progress doc also notes that Campaign_History has no figure for visits kept from a competitor after a play, so a negative ROI means "does not pay back in its own window". "Not worth it" claims more than the data supports.

### 5.2 No action can reach green

All six A07 plays were profitable; the worst returned +54%. The script still gives A07 a P10 of -80%, because a third of its draws come from the all-action pool, where 39 of 52 plays lost money.

With a pool weight of 3 and this history, an action would need about 20 past plays, all profitable, before its P10 turned positive. The most any action has is 6. The green band is therefore unreachable in practice.

### 5.3 The script's P50 contradicts the ROI on the card

The repo blends two medians: the action's own and the all-action median. The script takes the median of a mixed sample. These are different numbers.

For A12 the script gives -39%, against the -8% in the step 9 table, in the inbox and behind the ROI acknowledgement. A12's own plays are 1.31, 4.76 and 4.89, so half the mixed sample sits high and half low, and the median lands on the low side. Showing both figures on one card would confuse the approver.

### 5.4 Data loading does not fit the repo

- The script reads the Excel workbook from the working directory. The workbook is under `raw_data/01 Company brief/`, and the progress doc says everything downstream reads the JSON built by `build_json.py`.
- [economics.json](./data/reference/loyalty/economics.json) is a list of metric rows with the value `"30%"`. The script expects a flat `incremental_margin` key. Pointed at the real file, `load_margin` raises a `KeyError`.
- Run as written, it finds no `economics.json` and silently uses its default of 0.30. That is the right number only by coincidence. `gross_margin()` in `decision_core.py` already reads the real row.

### 5.5 The simulation adds noise, not information

The script draws 10,000 times from at most 52 fixed values. The distribution it approximates can be computed exactly as weighted quantiles, with no random draws.

The sampling noise is visible. Changing the seed moves A12's P50 from -38.8% to -30.7%, and A06's P90 from -12.7% to -22.6%. The fixed seed makes the demo repeatable but hides this.

### 5.6 A13 is reported as zero past plays

A13 has three plays in Campaign_History, none with a revenue figure. The script drops them and reports "based on 0 past plays". The Action Library and the R11 confidence cap count three plays and give Medium. The card would contradict the confidence level beside it.

### 5.7 Smaller points

- `card_text` calls the P50 profit "expected profit". It is a median, not an expected value.
- Profit in rupees uses one cost figure. The current model uses low, mid and high participation cases.
- "Pilot with a holdout first" is not a separate option: R07 already requires a 10% holdout on every play.
- The script is not called by `evaluate_candidates`, the tool Lambda or the inbox, and it has no tests.

## 6. Recommendation

Keep the chance of profit and the P10 to P90 range. They describe the spread of past results better than the current worst, pooled and best figures. Build them as a small function in `decision_core.py` rather than adopting the script:

1. Read history and margin the way `return_per_rupee` and `gross_margin` already do.
2. Compute the weighted quantiles exactly, with no numpy, no pandas and no seed.
3. Keep the existing `roi_pct` as the headline figure, so the ROI flag and acknowledgement are unchanged.
4. Show the band as information only, without advice text, until the team answers the section 11 question.
5. Count plays for the card the same way R11 does, and say separately how many had a revenue figure.
6. Revisit the band thresholds: with the current pool weight, green cannot occur.

## 7. For the team to decide

- Should a negative modelled ROI change the choice, or only be flagged? This is the existing section 11 question; the band advice should wait for it.
- If bands are shown, what should green require, given that P10 above zero is unreachable with today's history?
