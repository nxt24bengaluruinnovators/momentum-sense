# Momentum Sense: constraints implementation guide

Status as of December 10, 2026. **WP1 to WP8 are now built and tested locally; the AWS steps are not done.** What was built, where it differs from this guide, and the AWS steps still to do are in section 12 of the [implementation progress](./Momentum%20Sense%20implementation%20progress.md#12-constraint-harness-build-log). This guide is kept as the design. Companion to the [business and technical overview](./Momentum%20Sense%20business%20and%20technical%20overview.md) and the [implementation progress](./Momentum%20Sense%20implementation%20progress.md).

This guide covers the constraints from the data pack that the code does not yet enforce, and how to build each one. It is written for the engineer who will pick up a work package. Line references are to `main` as read on December 10. The code blocks are sketches to show the shape of a change; none of them has been run.

## 1. Where we are

Enforced in code today, and not covered again here:

| Where | Rules |
| --- | --- |
| `decision_core.check_constraints` | R02 budget, R04 frequency cap, R05 9am to 9pm, R06 freezes, R10 expiry and lead time, R15 remembrance days, R16 five-working-day lead time for T08 and T31, R20 25,000 cap, segment eligibility, trigger cooldown |
| `decision_core.approval_tier`, `approval.py` | R01 cost tiers, R03 named approver and reason, state re-checked at approval |
| `decision_core.check_copy`, `drafts.format_checks` | R12, R14, R17, R24, R25, SMS and WhatsApp format |
| `tools.py`, AgentCore Policy | Tool order, policy's action only, one decision per offer, Rs 25,00,000 cap, no approval tool |

Not enforced, and the subject of this guide:

| Group | Gap |
| --- | --- |
| Org_Approvals | Thresholds and roles are hard-coded, not read from the file. Turnaround times are not tracked. Non-cost sign-offs (Legal, Brand and Inclusion, Finance, Operations, Compliance and Campaign Ops) are not recorded. "VP Marketing plus Finance" is one approver |
| Guardrails with no check | R09, R18, R21, R26, R27, R28, R31, R32 |
| Guardrails checked only by the reviewer model | R13, R19, R33, R34 |
| Guardrails that are only a flag | R07, R11, R29, R30 |
| Data limits | Opt-in rates not applied; segment overlap not removed; contact counts start at zero; allowed hours hard-coded |

## 2. Design rules for every change

1. **A constraint is code, never a prompt.** If a rule has an exact answer, it goes in Python and gets a test. The model may explain a result; it may not produce one.
2. **Three kinds of result, and only three.** Pick one per rule:

   | Kind | Meaning | Where it lives | Effect |
   | --- | --- | --- | --- |
   | Block | The action cannot be recommended | `blocks` on a candidate | Policy skips the candidate |
   | Sign-off | A named party other than the cost approver must agree | `signoffs` on the decision (new) | Approval is refused until it is recorded |
   | Acknowledgement | A soft rule the approver must knowingly accept | `acknowledge` on the decision (new) | Approval is refused unless the approver lists it |

   Free-text `flags` stay for information only. Nothing that matters should be only a flag.
3. **Enforce at the last gate.** Whatever is checked when a play is recommended is checked again in `approval._approve`, because state changes between the two.
4. **Read values from `data/reference/`, not from constants.** A change in the workbook must reach the code through `build_json.py`.
5. **The agent gets no new powers.** No sign-off tool, no acknowledgement tool. Add a test for each, like `test_the_agent_has_no_approval_tool`.
6. **Do not silently change published numbers.** SB01 at Rs 19,06,373 is the checkpoint used across the docs and the deployment guide. Any change that alters costs goes behind a setting in `config/runtime.json` that defaults to the current behaviour, until the team agrees to switch.

## 3. Work packages

| # | Package | Closes | Size | Depends on |
| --- | --- | --- | --- | --- |
| WP1 | Approval matrix from data | Hard-coded tiers and roles | Small | |
| WP2 | Sign-offs | Non-cost sign-offs, "VP plus Finance", R16, R20, R27, R28, R31 | Large | WP1 |
| WP3 | Acknowledgements | R29, R30, negative ROI | Small | |
| WP4 | Turnaround and escalation | Turnaround times | Medium | WP1, WP2 |
| WP5 | Reach, consent, holdout | R26, R07, opt-in rates, overlap, allowed hours | Medium | |
| WP6 | Frequency cap inputs | R04 starting at zero | Small | |
| WP7 | Route and copy rules | R09, R13, R18, R19, R21, R27, R28, R32, R33, R34 | Medium | WP2 for some |
| WP8 | Tests on the DynamoDB backend | The class of bug found three times in review | Medium | |

Suggested order: WP1, WP2, WP3, then WP8, then WP5 to WP7 in any order, then WP4. WP2 is the one that changes what an approver sees, so it should land first after its prerequisite.

---

### WP1. Approval matrix from data

**Problem.** `approval_tier()` in [decision_core.py:98](./src/decision_core.py#L98) has Rs 5,00,000 and Rs 25,00,000 as literals, and `ROLES` in [approval.py:25](./src/approval.py#L25) is a typed list. `org_approvals.json` is not read. The sheet also mixes two tables in one: 13 team rows, then an "Approval matrix" title row, a header row (`decision`, `approver`, `turnaround`), and 8 matrix rows reusing the team columns.

**Change.**

1. In [build_json.py](./scripts/build_json.py), split the sheet. Keep `org_approvals.json` as it is, and write a second file, `reference/rules/approval_matrix.json`, from the rows after the `decision` header row:

   ```json
   {"kind": "cost_tier", "decision": "Under Rs 5,00,000", "approver": "Loyalty Marketing Manager",
    "min_inr": 0, "max_inr": 500000, "turnaround": "Within 4 business hours for P1 signals",
    "turnaround_hours": 4, "turnaround_unit": "business_hours"}
   {"kind": "signoff", "decision": "Points match terms", "approver": "Legal (72 hours)",
    "party": "Legal", "turnaround_hours": 72, "turnaround_unit": "hours",
    "condition": "Required before any points match launch"}
   ```

   Parse amounts with the existing `num()` after stripping "Rs". A row is a `cost_tier` if `decision` contains "Rs", otherwise a `signoff`. Fail the build if a cost row does not parse; do not guess.
2. `approval_tier(total_inr, matrix)` picks the first cost row whose range holds the amount. Keep today's boundaries exactly: under 5,00,000 is the Manager; 5,00,000 to 25,00,000 inclusive is the Director.
3. `approval.ROLES` becomes a function that returns the cost-tier approvers in ascending order of `min_inr`.
4. `tools.COST_CAP_INR` defaults to the top tier's `min_inr` instead of a literal. The AgentCore Policy `when` clause holds the same number; add a line to the deploy notes that it must be updated by hand if the sheet changes.
5. `inbox_api.py` and `deploy_inbox.py` take their role names from the same function.

**Naming to settle.** The team row says "VP Marketing plus Finance"; the matrix row and R01 say "VP Marketing and Finance". Use the matrix row as the role name, as the code does now.

**Tests.** The three tiers at the boundary values (4,99,999; 5,00,000; 25,00,000; 25,00,001). A matrix with a changed threshold changes the tier. All 31 decisions unchanged.

---

### WP2. Sign-offs

This is the main package. It turns the non-cost rows of the approval matrix into recorded, enforced sign-offs.

**Problem.** Five matrix rows require a party other than the cost approver. Today they appear, at best, as a line of text in `flags` ("Legal review required", "R16: ... Brand and Inclusion review"). Nothing records that the review happened, and `approve()` succeeds without it.

#### 2a. Derive the required sign-offs in code

New module `src/signoffs.py` with one pure function:

```python
def required_signoffs(action, trigger, start, days, key_dates, cost, draft=None, matrix=None):
    """-> [{"id", "party", "rule", "reason", "turnaround_hours", "turnaround_unit"}]"""
```

The derivation rules, each from a named field so that it is testable:

| Sign-off id | Party (matrix row) | Required when | Source rule |
| --- | --- | --- | --- |
| `legal_terms` | Legal | `action["legal_review_required"]` starts with "Y" (A05 and A16 today), or copy matches the R24 pattern | R20, R24 |
| `brand_inclusion` | Brand and Inclusion review | The trigger is T08 or T31, or any `key_dates` row with rule `cultural_event` falls in the play's days | R16 |
| `finance_price` | Finance | The trigger's `blocked_if` names R17 (T02 and T20 today), or the action is A12, or the draft copy contains a price (`Rs` or `₹` followed by digits) | R17, matrix "Price communications" |
| `operations_notice` | Operations | `action["category"] == "Service"` (A13) | R28 |
| `template_registration` | Compliance and Campaign Ops | The draft has an `sms` or `whatsapp` entry | R31 |
| `finance_cosign` | Finance | The cost tier is the top tier | R01, "VP Marketing plus Finance" |
| `partner_agreement` | See open question 3 | The action's category is "Partner" (A15, A16) | R27 |
| `cx_goodwill` | Customer Care | The action is A13 and the draft copy offers points | R28 |

Three points on this table:

- **`finance_cosign` is how "VP Marketing plus Finance" becomes two parties.** The VP approves as the cost approver; Finance signs separately. No change to the role list is needed.
- **`key_dates.json` has no cultural entry for Christmas.** The matrix lists Christmas among the moments that need Brand and Inclusion review, but `key_dates.json` only carries the December 25 send freeze. Add a `cultural_event` row for Christmas (and check Diwali, Eid and Holi for later months) in the `KEY_DATES` list in `build_json.py`, or plays on December 24 will not get this sign-off.
- **Draft-dependent sign-offs are computed twice.** Once without a draft at recommendation time, and again in `create_draft`, which may add `finance_price`, `template_registration` or `cx_goodwill`.

On today's 10 recommended plays this would add: `finance_price` on the four A12 plays; `template_registration` on the four A06 plays (their template M10 has WhatsApp text); `brand_inclusion` on any play whose days touch a cultural date once Christmas is added. Confirm against a run; do not rely on this sentence.

#### 2b. Store them on the decision

In `run_offer.decide()`, after the policy has chosen, attach:

```json
"signoffs": [
  {"id": "finance_price", "party": "Finance", "rule": "R17",
   "reason": "T02 is a price trigger; no price claims without Finance sign-off",
   "status": "pending", "by": null, "role": null, "at": null, "note": null, "copy_hash": null}
]
```

Also add `required_signoffs` to each candidate row in `evaluate_candidates`, so the approver can see what an edit to the alternative would require. The slim view returned to the agent in [tools.py:102](./src/tools.py#L102) should include the ids only.

#### 2c. Record a sign-off

New function in `approval.py`, called by a person:

```python
def sign_off(state, offer_id, signoff_id, outcome, signer, role, note, at=None):
    """outcome: "sign" | "decline". Refused unless role may sign for that party. Always logged."""
```

Rules, in order:

1. The decision exists and is `pending_approval` or `needs_review`.
2. `signoff_id` is in the decision's `signoffs`.
3. A named signer and a note are required (the same wording as R03).
4. `role` must be allowed to sign for the party. Use a table in `signoffs.py`, keyed by party, with roles from the Org_Approvals team rows:

   | Party | Role that may sign |
   | --- | --- |
   | Legal | Marketing counsel |
   | Brand and Inclusion review | Creative director |
   | Finance | Pricing and FP&A |
   | Operations | Regional ops heads |
   | Compliance and Campaign Ops | Campaign Ops lead |
   | Customer Care | Care lead |

   A cost approver may **not** sign a party's sign-off, however senior. That separation is the point of the sheet.
5. For `template_registration`, the note must carry the DLT template id (SMS) and the WhatsApp template name, and `copy_hash` is set to a hash of the current draft copy.
6. Write the decision and a log entry with `event: "signoff"`, refusals included.

A `decline` sets the sign-off to `declined`. The decision stays `pending_approval`; the cost approver can then only reject it, or edit to a candidate that does not need that sign-off.

#### 2d. Enforce at approval

In `_approve` ([approval.py:63](./src/approval.py#L63)), after the R01 role check and only for `approve` and `edit`:

```python
missing = [s for s in d.get("signoffs", []) if s["status"] != "signed"]
if missing:
    raise ApprovalError("; ".join(f"{s['rule']}: {s['party']} sign-off not recorded ({s['id']})" for s in missing))
```

Two more cases:

- **Edit.** When an approver switches to another candidate, replace `d["signoffs"]` with that candidate's `required_signoffs`, keeping any already-signed entry with the same id. The edit then fails the check above if new ones are missing, which is correct: the approver sees what is needed.
- **Copy changed after sign-off.** If `template_registration.copy_hash` differs from the hash of the current draft copy, treat the sign-off as `pending`. A registered template is only valid for the text that was registered.

Reject needs no sign-offs.

#### 2e. Inbox API and page

- Route: `POST /decisions/{offer_id}/signoffs/{signoff_id}` with `{"outcome", "note"}`. Role and name come from the token, as for approval. Add it to `handler()` in [inbox_api.py](./src/inbox_api.py) and to the `--serve` handler.
- `deploy_inbox.py`: the route, and one demo user per signing role, using the same `custom:role` attribute. Passwords printed once, as now.
- `web/app.js`: a checklist on the card showing each sign-off, its party and status; a Sign button visible only to a matching role; the Approve and Edit buttons disabled while any sign-off is not signed. Every value through `esc()`.
- `summary`: add a count of decisions waiting on sign-offs.

The agent, the Gateway and AgentCore Policy do not change. The route is not a tool.

#### 2f. Tests

- Each derivation rule: one action and trigger that requires the sign-off, one that does not.
- Approval refused with a pending sign-off; succeeds once signed; refused again after the copy changes.
- A cost approver cannot sign; a signer cannot approve.
- An edit swaps the required list and keeps a matching signed entry.
- A declined sign-off blocks approve and allows reject.
- The tool list has no sign-off tool.
- The 21 `logged` decisions carry an empty list.

---

### WP3. Acknowledgements for soft rules

**Problem.** R29 (overlap with a baseline promotion) and R30 (capacity) are soft: allowed "if incremental and approved". Today they are text in `flags`, so an approver can approve without having read them. The negative-ROI warning has the same weakness.

**Change.**

1. `check_constraints` returns a third list, `acknowledge`, of `{"rule", "text"}`. Move the R29 and R30 lines there ([decision_core.py:156](./src/decision_core.py#L156) and [:168](./src/decision_core.py#L168)). `run_offer` adds `{"rule": "ROI", ...}` where it now adds the negative-return flag.
2. `approve()` takes `acknowledged: list[str]`. For `approve` and `edit`, refuse unless every rule id in the decision's `acknowledge` list is present: `"R29: not acknowledged; overlaps Double Points Weekend"`.
3. The approval log entry records the list.
4. The page shows one tick box per item above the Approve button and sends the ticked ids.

**R30 itself.** The current test is `lift_median_pct > 8` on a peak day, which compares a lift in incremental visits among participants with a limit on total regional visits. To compute it properly: expected extra visits = participants × lift, divided by the region's normal daily visits (members in region × `avg_weekly_visits` / 7 from `segments.json` and `regions_stores.json`). If that ratio exceeds 8% for any region on a capacity day, raise the acknowledgement with the number. Keep it soft, as the sheet says.

**Tests.** Approve without the acknowledgement is refused and logged; with it, succeeds. A00 has none.

---

### WP4. Turnaround and escalation

**Problem.** The matrix gives a turnaround per row (4 business hours, 1 business day, 2 business days, 72 hours, 5 working days). Nothing is tracked, and nothing shows that a play will miss its start because approval is slow.

**Change.**

1. `src/business_time.py`: `add_business_hours(start, hours)` and `add_business_days(start, days)`. `decision_core.add_working_days` already exists for days. Business hours need a definition (open question 2); put it in `config/runtime.json` as `business_hours: {"start": "09:30", "end": "18:30", "days": [0,1,2,3,4]}` so it is a setting, not a constant.
2. At `propose_action`, set on the decision:
   - `approval_due_at` from the cost tier's turnaround, counted from the proposal time.
   - `due_at` on each sign-off, from its own turnaround.
   - `latest_approval_at` = `proposed_start` minus the action's `min_lead_time_hours`.
3. Add a block at recommendation time when the slowest sign-off cannot finish before `latest_approval_at`. This is the same idea as the existing R16 lead-time block, made general: `"R20: Legal needs 72 hours; latest approval is 11 Dec 10:00"`.
4. `overdue` and `escalate_to` (the next role up) are computed when the decision is read, in `inbox_api.get_decision` and `decision_summary`. Nothing is stored, so there is no scheduler to run.
5. The page sorts overdue cards first and shows the due time.

**Which clock.** `at` is the fixed simulated time from `config/runtime.json`, so for the demo `overdue` is computed against that same value and will only change when the file does. That is acceptable for a replay of a fixed pack. For live use, proposal and approval times must be real; this is the same pending item as "a real timestamp" in the decision log, and should be done once for both. Keep the two clocks apart, as the replay lock fix did: the business date for rules, real time for anything about elapsed time.

**For a live system, later:** an EventBridge Scheduler entry per pending decision at `approval_due_at`, calling a Lambda that writes an `escalated` log entry and notifies the next role.

**Tests.** Business-hour arithmetic across an evening, a weekend and a freeze day. A play whose start is sooner than its sign-off turnaround is blocked. An overdue decision reports the right next role; the top tier reports none.

---

### WP5. Reach, consent and holdout

**Problem.** Four linked gaps in how the audience is counted:

- **R26.** No check that the audience has consent for the channel.
- **Opt-in rates.** `segments.json` has `push_optin_pct`, `email_optin_pct`, `sms_optin_pct` and `whatsapp_optin_pct` per segment; `audience.py` ignores them, so send counts are too high.
- **Overlap.** Segment member counts are summed.
- **R07.** The 10% holdout is a line of text.

**Change, in [audience.py](./src/audience.py).**

1. **Cap the overlap.** After summing, apply `size = min(size, S01 members × geo share)`. S01 is "All active members", so no audience in a geography can exceed it. This is a tighter upper bound, not a true de-duplication; the pack has no overlap matrix, and `sample_members.json` has 10 rows, too few to estimate one. Say so in `basis`.
2. **Reach per channel.** Add to the result:

   ```json
   "reach": {"whatsapp": 319670, "sms": 352740, "push": 264555, "email": 225974},
   "holdout": {"pct": 10, "size": 55116},
   "send_size": 496040
   ```

   The numbers above are made up to show the shape. For each message channel the action uses, reach = sum over segments of members × that segment's opt-in rate × geo share, with the same S01 cap. In-app is "always on for app users" and is not a consent channel; leave it out.
3. **R26 as a block.** In `check_constraints`, if the action sends messages and the reach is zero on every message channel it uses, block: `"R26: no consented audience on WhatsApp, SMS or push"`. Per-member consent and STOP handling happen in the send system, which is outside Momentum Sense; record that on the decision as `consent_basis: "segment opt-in rates; the send list must be filtered by consent at send time"`.
4. **R07 as a number.** `holdout.size = ceil(10% of size)`. `approve()` refuses a messaging play whose decision has no holdout of at least 10%. It is computed by code, so this only fails if someone edits the record; that is the intent.
5. **Allowed hours per channel.** Parse `allowed_hours_ist` from `channels_comms.json` ("9am to 9pm (promotional)", "Any"). R05 then applies only when the action uses a channel with restricted hours. Email is "Any" in the sheet, and R05 itself names only SMS, WhatsApp and push; today `sends_messages()` counts email as well. No current action is email-only, so the 31 decisions do not change.

**Cost.** Opt-in rates and the holdout both reduce the number of messages, and so the cost. The README formula charges the whole audience, and SB01's Rs 19,06,373 depends on it. Add `costing.audience_basis` to `config/runtime.json` with three values: `"segment"` (today, the default), `"reach"` (per-channel reach), `"reach_less_holdout"`. `cost_action` takes the size it is given; `run_offer` chooses which to pass. Until the team decides (open question 1), keep `"segment"` and show the reach figure beside it on the card.

**Tests.** Reach never exceeds size. Size never exceeds S01 × share. A segment with zero opt-in on the action's channels is blocked. With the default setting, all 31 costs are unchanged to the rupee.

---

### WP6. Frequency cap inputs

**Problem.** R04 is coded, but the counts it reads start at zero, and they are kept per segment id, so a send to S01 (all active members) does not count against S07.

**Change.**

1. **Seed from our own calendar.** `campaign_calendar.json` has `start`, `end`, `status`, `audience` and `channels` for 18 campaigns. In `State.reset()` (and once for the DynamoDB table), record a send for each campaign that is Running or Scheduled, has a message channel, and whose audience maps to a segment through the existing `audience_segments()` and `WORD_SEGMENTS` rules; "All members" maps to S01. Mark these `source: "calendar"` so they are told apart from approved plays. One send per campaign on its start date is a lower bound; say so.
2. **Count S01 against everyone.** `State.promo_messages_last_7d(segment_id, at)` also counts sends recorded against S01, because every member is in S01. A send to S07 does not count against S09; that would need overlap data.
3. **Pending plays.** R04 ends "plays that overlap in audience must be sequenced or merged". At recommendation time, if another `pending_approval` decision targets the same segment within 7 days, add an acknowledgement (WP3): `"R04: SB01 and CC03 both message S07 within 7 days; sequence or merge"`. The hard block stays at approval, where it is today.

This will change results: the Double Points Weekend and Festive Gifting sends may block or flag plays that pass today. Run the 31 offers before and after and record the differences in the progress doc. That is the rule working, not a regression.

**Tests.** A calendar campaign to all members counts against a segment play in the same week. Two pending plays on one segment raise the acknowledgement. The seed is not duplicated on a second reset.

---

### WP7. Route and copy rules

Each of these is small. They share two mechanisms, so build those first.

**Mechanism A: route rules.** Some guardrails say "this kind of signal never gets a promotion". Add a table in `decision_core.py` and one check at the top of `check_constraints`:

```python
NON_PROMOTIONAL_TRIGGERS = {"T16": "R18", "T17": "R13", "T26": "R13", "T32": "R13"}

if promo and trigger and trigger["trigger_id"] in NON_PROMOTIONAL_TRIGGERS:
    blocks.append(f"{NON_PROMOTIONAL_TRIGGERS[trigger['trigger_id']]}: this trigger takes no promotional action")
```

The table is keyed by trigger and not derived from `blocked_if`, because T04, T05 and T31 also name R13 there and have promotional defaults (A08, A09, A07); for them R13 is a caution about copy, not a ban on acting. T16, T17, T26 and T32 are the non-promotional ones. Their defaults and alternatives are already A00 or A17, so this is a guard against a future edit to the sheet, with a test that fails if a promotional action is ever attached to them.

**Mechanism B: copy rules as functions.** `COPY_RULES` in [decision_core.py:199](./src/decision_core.py#L199) is a list of regular expressions. Some new rules need a number compared with a limit, so allow an entry to be a function `text -> finding or None`, and pass `check_copy` the action and the decision's facts.

| Rule | What to build | Kind |
| --- | --- | --- |
| R09 one signal per event | Already true by construction: decisions are per `offer_id`, and `propose_action` refuses a second. Add what is missing: `evidence.primary_signal_id` (the highest-tier source) and `evidence.corroborating_signal_ids`, set in `understand_offer.gather`, and a test that no two decisions share a signal id | Data + test |
| R13 no promotion on tragedy, politics, disputes | Mechanism A for T17 and T26. Mechanism B: a keyword pre-check before the reviewer model (flood deaths, riot, strike, election, verdict, communal, and so on). Keep the reviewer; the code check is a floor, not a replacement | Block + copy |
| R18 misinformation goes to Brand Protection | Mechanism A for T16. A00 and A17 decisions on T16 get `route: "Brand Protection and Comms"`, which the card shows | Block + route |
| R19 weather plays | A09 is blocked unless the understanding carries `alert: {"official": true, "level": ..., "pin_codes": [...]}` from a Tier 1 source. Add those fields to the `understand_offer` schema and its code check. Copy must contain a safety phrase from a short list and must not match travel encouragement ("come over", "visit us", "step out"). No weather offer is in the current pack, so this is test-only for now | Block + copy |
| R21 discount depth and add-on value | Mechanism B: `(\d+)\s*% off` above 25 is a finding; "free ... worth Rs N" above 60 is a finding. Route: for a trigger that names R21 (T02), block any candidate in the Loyalty category, so a sheet edit cannot make a price cut route to a counter-offer | Block + copy |
| R27 partner plays | Lead time is already covered: A16's `min_lead_time_hours` is 504, which is 21 days. Signed agreement: `partner_agreement` sign-off (WP2). Opt-in deadline for A15 and T14: add `optin_deadline` to the understanding; block when `now` is past it | Sign-off + block |
| R28 service notices | `operations_notice` and `cx_goodwill` sign-offs (WP2). Mechanism B for A13: no promotional words (points boost, offer, % off, free) and any points figure at most 300. Timing: add `confirmed_at` to the understanding; block when `start` is more than 24 hours after it | Sign-off + copy + block |
| R31 DLT and WhatsApp templates | `template_registration` sign-off with the template ids and a copy hash (WP2). The pack has no registry of template ids, so the system can record and enforce the sign-off but cannot verify an id | Sign-off |
| R32 ad disclosure | For an action whose channels include "paid" or "influencer" (A05, A08): copy for those channels must contain `#ad` or `#sponsored`. `drafts.py` has no paid-social channel field today, so this only bites once such copy is drafted; until then add a `media_brief` sign-off by the Social lead, or leave it on the approver's checklist and say so. R23's "no paid search on competitor brand terms": if a keyword list is ever drafted, run `competitor_names()` over it | Copy |
| R33 food labelling | `menu_pricing.json` has a `diet` column. If the copy names a menu item whose category is food, the copy must carry that item's veg or non-veg mark. Fasting days are not in `key_dates.json`; add them (open question 4) before the second half of the rule can be coded | Copy |
| R34 national symbols | Mechanism B: "flag", "tiranga", "tricolour flag", "Ashoka Chakra", "national emblem" is a finding. "Tricolour" alone is allowed, as a palette. Images are out of scope; the system drafts text only | Copy |
| R11 confidence cap | Already computed by code and stored as `confidence`. Add a test that the model's justification step cannot raise it, and a copy check that the justification does not say "high confidence" when the cap is lower | Test |

Keep the reviewer model for all of these. Code catches what has an exact answer; the reviewer catches tone and context. The `not reviewed by a model` note on a template-only draft stays.

**Tests.** One passing and one failing string per copy rule. One test per non-promotional trigger. Schema tests for the new understanding fields, with a missing field treated as "not confirmed", so the play is blocked.

---

### WP8. Tests on the DynamoDB backend

**Problem.** Three review passes found more than a dozen bugs in code the 84 tests never touch, because the tests only use the local JSON backend. WP2 to WP6 add more state (sign-offs, acknowledgements, seeded sends, due times), so the same risk grows.

**Change.**

1. Parametrise the `box` fixture in [tests/test_agent.py](./tests/test_agent.py) over two backends: the temp-folder JSON store, and a DynamoDB table from `moto` (`mock_aws`), created with the same `pk`/`sk` schema. Every state and approval test then runs on both.
2. Add the cases the reviews found by hand: first commit against a new month's budget; two sends at the same instant; two log entries with the same `at`; log order equals write order.
3. For new state, decide the item layout before writing code. Sign-offs and acknowledgements live inside the decision document (`pk=DECISION`), so they need no new item type. Because the whole document is rewritten on save, two people signing different sign-offs at the same moment can overwrite each other. Add a `version` number to the decision and make `save_decision` a conditional write on it; on conflict, reload and re-apply. Test it.
4. A handler test for `inbox_api.handler` with a fake API Gateway event for each route, including the new sign-off route and a token with a signing role.

`moto` is a test-only dependency; do not add it to the Lambda packages.

---

## 4. Changes to the decision record

New fields, all optional for old records so that existing items in DynamoDB still load:

| Field | Set by | Package |
| --- | --- | --- |
| `signoffs[]`: `id`, `party`, `rule`, `reason`, `status`, `by`, `role`, `at`, `note`, `copy_hash`, `due_at` | `decide`, `create_draft`, `sign_off` | WP2, WP4 |
| `candidates[].required_signoffs` | `evaluate_candidates` | WP2 |
| `acknowledge[]`: `rule`, `text` | `check_constraints`, `decide` | WP3 |
| `approval.acknowledged[]` | `approve` | WP3 |
| `approval_due_at`, `latest_approval_at` | `propose_action` | WP4 |
| `audience.reach`, `audience.holdout`, `audience.send_size`, `consent_basis` | `audience_size` | WP5 |
| `evidence.primary_signal_id`, `evidence.corroborating_signal_ids` | `understand_offer.gather` | WP7 |
| `understanding.alert`, `optin_deadline`, `confirmed_at` | `understand_offer` | WP7 |
| `version` | `save_decision` | WP8 |

New log events: `signoff` (with result `signed`, `declined` or `refused`). The `approval` event gains `acknowledged`.

Update section B10 of the overview and the three samples in `data/eval/samples/` when WP2 lands.

## 5. Rollout

For each package:

1. Code and tests locally; all tests pass on both backends once WP8 exists.
2. `agent.py --reset --no-model` on the 31 offers. Compare with the last run and write down every decision that changed and why. WP1, WP3 and WP7 should change none. WP2 adds sign-offs but no change of action. WP4 and WP6 may change actions.
3. Rebuild `data/` with `build_json.py` if the package touched it, and sync to S3.
4. Redeploy both Lambdas. `ms-inbox-api` has `scripts/deploy_inbox.py`; `ms-tools` is still packaged by hand, so writing its deploy script first would save time across all eight packages.
5. Existing decisions in DynamoDB were written without the new fields. Either reset the table before the demo, or run a one-off script that recomputes `signoffs` and `acknowledge` for every `pending_approval` decision. Do not leave old pending decisions approvable without them: in `_approve`, treat a pending decision with no `signoffs` key as "recompute first".
6. Repeat the demo script through the inbox API, adding: approve refused for a missing sign-off, sign as the right role, approve succeeds.

AgentCore Gateway, Policy and Runtime need no change for any package, because none adds or alters a tool. The one exception is the cost cap number in the Policy if WP1 changes the top threshold.

## 6. Open questions for the business

1. **Cost basis.** Should cost use the whole segment (README formula, today), the opted-in reach, or reach less the holdout? This changes every cost figure, including the Rs 62.2 lakh total.
2. **Business hours.** The matrix says "4 business hours" and "1 business day" but the pack does not define the working day or the holiday list. What are they?
3. **Partner agreements.** R27 needs a signed agreement, but Org_Approvals has no partnerships role. Who signs: Marketing counsel?
4. **Fasting days.** R33 refers to fasting-day moments; `key_dates.json` has none. Which dates apply?
5. **"P1 signals".** The Manager's 4-hour turnaround is "for P1 signals". The pack does not define P1. Proposed reading: relevance high. Agree?
6. **Who may sign.** Is the table in WP2, section 2c right, and may a deputy sign for a party?
7. **Declined sign-off.** Does a decline end the play, or may the cost approver override it with a reason? This guide assumes it cannot be overridden.
8. **Seeded sends.** Is one promotional message per calendar campaign a fair starting count for R04, or does the send system hold the real figure?

## 7. What stays outside the system

These cannot be enforced by Momentum Sense, whatever is built, and should stay on the approver's checklist or with the owning team:

- Per-member consent and STOP handling at send time (R26). The system sizes by opt-in rate; the send system filters the list.
- Whether a DLT or WhatsApp template id is really registered (R31). The system records who said so.
- Images and packaging (R33 symbols on creative, R34). The system drafts text.
- Stock levels and product availability by store, beyond the Protein Cold Foam metro rule (R25).
- Whether a play is "incremental" (R29). The system makes the approver say so on the record.
