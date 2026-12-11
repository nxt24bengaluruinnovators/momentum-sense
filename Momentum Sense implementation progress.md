# Momentum Sense: implementation progress

Status snapshot: December 10, 2026, 18:00 IST. Section 13 (the live feed) was added later the same day and is local only.

This document records what is implemented, what was verified, what earlier assumptions turned out to be wrong, and the next steps in enough detail for anyone on the team to pick one up. It measures progress against the [plan and architecture](./Momentum%20Sense%20plan%20and%20architecture.md). It describes local source and data, not a deployed AWS environment.

## 1. Executive summary

**Steps 1 to 9 and 11 are built and run locally: all 31 competitor offers go from messages to a recorded decision, a checked draft, a human approval and a decision log. A local agent with six tools is built for step 10. No model has been called yet; the code is ready for an OpenRouter key. AWS deployment and the inbox are not built.**

The code follows the plan's principle: **"Code where there is an exact answer."** Costing, guardrail checks, approval routing, the trigger time windows, audience sizing, send timing and the choice between actions all run in Python. Models read the posters, understand each offer and match it to a trigger, write the reason for the recommendation, write and review the draft copy, and decide which tool to call next. A model never chooses the action and cannot approve one.

The end-to-end flow:

```text
Messages -> group by offer -> read poster -> understand offer and match trigger (model)
         -> conflict, evidence and time-window checks (code) -> covered by our own calendar? (code)
         -> shortlist (default, alternative, A00) -> audience size -> start time -> cost -> constraint checks with state
         -> choose (fixed policy) and justify (model) -> draft (model writes, code and a second model check)
         -> human approve, edit or reject -> budget, sends and cooldown recorded -> decision log and lessons
```

Available now:

- One ingestion script, [build_json.py](./scripts/build_json.py), writing one file format.
- 14 posters with extracted text and 31 cached offer understandings, both waiting for a person to check them.
- An agent, [agent.py](./src/agent.py), that handles each offer through six tools and falls back to a fixed order when no model is reachable.
- State, approval with a decision log, drafts, a learning loop and an evaluation report.
- 84 tests, all passing: 30 for the decision core, 28 for steps 1 to 5, 26 for the agent layer.

**One caveat on the model steps.** No model has been called from this code. The poster text and the 31 offer understandings were produced by Claude in a Claude Code session, and every file says so in `extracted_by` or `produced_by`. The OpenRouter request format is tested against a stand-in, and the model ids were checked against OpenRouter's public model list, but the first real call happens when the key is added. Section 9, step 3b says how.

**Update, same day:** AWS deployment (step 10) and the inbox (step 12), plus AgentCore Memory (order 7,
optional), are now built and deployed too — see section 7 for what was created in us-west-2 and verified
against it. The paragraph above describes the local-only state this document started from; nothing in it
about steps 1-9 and 11 changed.

## 2. Corrections to earlier assumptions

Reading the full Triggers, Action_Library and Guardrails sheets changed several parts of the plan. Anything built on the old assumptions should be updated.

| Earlier assumption | What the pack says | Effect |
| --- | --- | --- |
| Evidence is scored with freshness points and source-strength points | Guardrail R08 defines evidence by source tier: Tier 1; or Tier 2 with attribution; or two Tier 2 sources. Each trigger adds its own `min_evidence` | The points scheme is dropped. `evidence_ok()` implements R08. The scoring config written by the old `ingest.py` is gone |
| Freshness separates strong signals from weak ones | All 66 messages fall between December 3 and December 9, within 7 days of the fixed "now" | Freshness does not discriminate. Timing matters through offer dates and lead times instead (R10) |
| Evidence will filter out many signals | Every current signal is a competitor's own email, SMS or WhatsApp, which triggers T28 and T30 treat as a primary source | All 31 offers pass the evidence rule. Trigger fit, timing, the calendar and conflicts do the filtering |
| The unit of decision is a message | R09: reports of the same event from several sources are one signal | Decide once per `offer_id` (31 offers), never per message (66) |
| Signals come from seven channels | Social_Posts, Influencer_Posts, Blog_Posts and Posters sheets are empty | Signals are email, SMS and WhatsApp only |
| Poster metadata comes from the Posters sheet | The sheet has headers but no rows; the 14 images have no metadata | Vision extraction is required. The sheet's headers define the fields to extract |
| The shortlist is the 3 to 5 best-fitting actions | Each trigger names one `default_action_id` and one `alternative_action_id` | The shortlist is default, alternative and A00 |
| Do-nothing is a fallback the build must invent | A00 "Do nothing (log and monitor)" and A17 "Hold and escalate" are actions in the library | Both are first-class outcomes with zero cost |
| The marketer approves or rejects | R03: every play needs a named approver and a recorded reason for approve, edit or reject | The inbox needs three outcomes, each with a reason |
| A competitor discount may be answered with an offer | R21 and trigger T02: Roast Republic does not match discounts. T02 routes to A12, a content-only action | Price cuts get value messaging, never a counter-discount |
| A 20% budget reserve is part of the rules | It is not in the pack. It was a design suggestion | Optional. Not implemented |
| Every competitor offer needs a reactive answer | Campaign_Calendar lists Roast Republic's own running and planned campaigns: Festive Gifting, Double Points Weekend, New Year Reset, Lohri, Republic Day, Valentine's Day | 17 of 31 offers are already answered by one of these. Found while building step 5; see section 5 |

Trigger T30 says that when sources disagree on a multiplier, date or region for the same offer, the answer is A00. The understanding step compares every message and poster, and code also compares poster dates with message dates. **No offer in the pack has a conflict**: all messages and posters for each offer agree. The T30 route is covered by tests instead.

## 3. Data preparation

### One ingestion script (step 1, done)

[build_json.py](./scripts/build_json.py) is the only ingestion script. `ingest.py` is retired to [scripts/retired/](./scripts/retired/) and kept for reference; nothing imports it.

- **Format.** Every data file is `{"meta": {...}, "rows": [...]}`. There are two exceptions: `config/runtime.json`, which is a config object, and `reference/company/brand_summary.md`, which is prompt text.
- **Sheets.** Every non-empty sheet in the three workbooks has a named target file. Empty channel sheets are written with zero rows and a note.
- **Ported from `ingest.py`.** Competitor profiles (`reference/competitors/profiles.json`), the brand summary, the empty channel sheets and the manifest (`data/manifest.json`, now in the same envelope).
- **Rebuilt on every run.** `reference/`, `config/`, `signals/by_channel/`, `signals.json`, `offers.json` and the manifest.
- **Never deleted.** `signals/posters/` (extractions and human checks are kept; link fields are refreshed), `signals/understanding/` and `eval/`.

Run it with `.venv/bin/python scripts/build_json.py`.

### Signal data verified locally

| Channel | Messages |
| --- | ---: |
| Email | 29 |
| SMS | 23 |
| WhatsApp | 14 |
| **Total** | **66** |

The messages cover 31 distinct offers from six brands: Starbucks India, Cafe Coffee Day, Chaayos, Chai Sutta Bar, Third Wave Coffee and Zepto Cafe. Eleven offers appear on all three channels. One email is marked `REAL`; the rest are `SYNTHETIC`.

### Posters (step 2, done except the human check)

All 14 poster files have `extracted` filled with the 12 fields the empty Posters sheet defines. The fine print on PST-01 and PST-05 is too small to read even when cropped, so it is `null` rather than guessed. Every poster has `verified_by_human: false`.

[extract_posters.py](./scripts/extract_posters.py) runs the Bedrock vision step for any poster whose `extracted` is null, and records the human check:

```bash
.venv/bin/python scripts/extract_posters.py --status
.venv/bin/python scripts/extract_posters.py --verify PST-01 PST-02 --by "Insights lead"
```

## 4. The decision engine

[decision_core.py](./src/decision_core.py) is unchanged, apart from one backward-compatible addition: `evaluate_candidates` accepts a function for `start`, because each action has its own lead time. Each candidate row now carries its `proposed_start`. Its functions and checks are as before:

| Function | What it does | Rules |
| --- | --- | --- |
| `cost_action(action, audience_size, case)` | The README cost formula with low, mid and high cases; caps A05 at 25,000 participants | R20, R22, R23 |
| `shortlist_actions(trigger, actions)` | Default action, alternative action and A00 | |
| `audience_segments(text)` | Segment ids found in a text field | |
| `evidence_ok(trigger, tier, ...)` | The evidence rule plus the trigger's own `min_evidence` | R08 |
| `approval_tier(total_inr)` | Approver role by cost | R01 |
| `confidence_cap(action)` | Low with no past plays, Medium with fewer than 5, otherwise High | R11 |
| `check_constraints(...)` | Hard blocks and soft flags for one action at one start time | R02, R04, R05, R06, R10, R15, R16, R17, R29, R30 and others |
| `check_copy(text, competitor_names, metros)` | Keyword checks on draft copy | R12, R14, R17, R24, R25 |
| `return_per_rupee(history, action_id)` | Median revenue per cost rupee from Campaign_History, blended with the all-action median when plays are few | |
| `expected_return(cost, rpr, gross_margin)` | Incremental revenue, profit and ROI. Always labelled "modelled estimate" | |
| `evaluate_candidates(trigger, actions, ...)` | One row per shortlisted action with start, cost, checks, approver, confidence cap and expected return | |

**`ok` means "passed the implemented hard checks", not "satisfies every guardrail".** Rules listed in a trigger's `blocked_if` are passed to the approver as items to verify. R26 (consent), R31 (DLT templates), R32 (ad disclosure), R33 (food labelling) and R34 (national symbols) are not coded and belong on the approver's checklist.

### New modules for steps 3 to 5

| Module | What it does |
| --- | --- |
| [llm.py](./src/llm.py) | The only place that calls Claude: `AnthropicBedrockMantle`, region `us-west-2`. Poster reading uses `anthropic.claude-sonnet-5-5` and reasoning uses `anthropic.claude-opus-5-5`; both can be changed through environment variables. When the SDK or credentials are missing it raises `ModelUnavailable`, and callers fall back |
| [understand_offer.py](./src/understand_offer.py) | Step 3. Builds the prompt, with competitor text marked as data and not instructions. Retries an invalid answer once, caches the raw answer, then runs the code checks |
| [audience.py](./src/audience.py) | Step 4. `audience_size(trigger, offer_metros, offer_text)` |
| [run_offer.py](./src/run_offer.py) | Step 5. `decide(offer_id)`, the run over all offers, the run summary and the inbox samples |

### Agent layer (steps 6 to 11)

| File | Step | Purpose |
| --- | --- | --- |
| [llm.py](./src/llm.py) | 3b | One place that calls a model. OpenRouter if `OPENROUTER_API_KEY` is set, else Bedrock. One model per role |
| [state.py](./src/state.py) | 6 | Budget commitments, sends per segment, trigger dates, decisions, lessons, and the append-only decision log, in `data/state/` |
| [approval.py](./src/approval.py) | 7 | `approve()` for a person: approve, edit or reject, with role and reason checks |
| [drafts.py](./src/drafts.py) | 8 | Draft copy: a writer model, code checks, a reviewer model, at most two retries |
| [evaluate.py](./src/evaluate.py) | 9 | The one-slide numbers, written to `data/eval/report.json` |
| [tools.py](./src/tools.py) | 10 | The six tools the agent may call, with their schemas and limits |
| [agent.py](./src/agent.py) | 10 | The orchestrator loop, one short conversation per offer |

**Which model does what.** Ids are OpenRouter's; each can be changed with `MS_<ROLE>_MODEL`.

| Role | Job | Model | Why this one |
| --- | --- | --- | --- |
| `vision` | Read a poster image into fields | `anthropic/claude-sonnet-5.5` | Reads small print and Hindi text well; 14 images, so cost is not a concern |
| `reason` | Understand an offer and match one of 32 triggers | `anthropic/claude-opus-5.5` | The judgement that decides most outcomes; 31 calls |
| `write` | Two-sentence justification from facts already decided | `anthropic/claude-haiku-5.5` | Restating given facts needs no large model |
| `draft` | Customer copy in the brand voice, Hinglish included | `anthropic/claude-sonnet-5.5` | Tone and language quality matter; short outputs |
| `review` | Check a draft against Brand_Voice and the copy rules | `anthropic/claude-opus-5.5` | A different, stronger model than the writer, so it does not approve its own work |
| `agent` | Decide which tool to call next; write the justification; raise concerns | `anthropic/claude-sonnet-5.5` | Reliable tool calling at moderate cost; the hard judgement sits inside `understand_offer` |

**The tools the agent has.**

| Tool | What it does | Limit enforced in code |
| --- | --- | --- |
| `list_new_offers` | Offers with no decision yet | |
| `get_offer` | Messages and poster text for one offer | |
| `understand_offer` | Model reads the offer; code checks the answer | |
| `evaluate_candidates` | Costs and checks each candidate, applies the policy, returns lessons | Refused before `understand_offer` |
| `propose_action` | Records the decision and writes a log entry | Only the action the policy selected; one decision per offer; above Rs 25,00,000 the status is `needs_review` (the stand-in for AgentCore Policy) |
| `create_draft` | Draft copy for a pending play | Only for `pending_approval` decisions |

There is no approval tool. `approve()` is called by a person from the command line now, and from the inbox later.

**What the agent adds beyond the fixed order.** It reads the raw evidence, writes the justification, and can attach a one-sentence `concern` when the evidence does not fit the understanding. The concern appears in the decision's flags as "Agent concern". It cannot change the action.

**Rules decided while building, for the team to confirm:**

- **A higher role may approve a lower tier.** A Director can approve a play under Rs 5,00,000.
- **An edit switches to another candidate that passed its checks.** Changing the audience or start time is not supported yet.
- **Approval checks state again.** Budget, the two-messages-in-seven-days cap and the trigger cooldown are checked at approval, because other plays may have been approved since the recommendation.
- **A cooldown starts when a play is approved,** not when it is recommended. Approving SB01 (T28) therefore blocks CC03 (also T28) for 7 days.
- **Template for each action.** `drafts.py` maps actions to the pack's creative templates (A06 to M10, A12 to A12, A01 to M02, and so on). A03, A07 and A08 have no template, so their draft status is `no_template`.
- **After a rejection, the alternative goes first** for the same trigger, if it passes its checks. A later approval of the default clears this.

## 5. Results of the first full run

Command: `.venv/bin/python src/run_offer.py --no-model --samples`. Output: `data/eval/runs/<time>/results.json` and `understanding.json`. The understanding is the cached Claude Code answers; the justifications are templates.

| Recommendation | Offers |
| --- | ---: |
| A00 Do nothing, because one of our own campaigns already covers it | 17 |
| A00 Do nothing, because relevance is low | 4 |
| A12 Value reassurance messaging | 4 |
| A06 Daypart points boost | 4 |
| A07 Menu spotlight | 2 |

The 10 offers with an action:

| Offer | What the competitor does | Trigger | Action | Cost | Approver |
| --- | --- | --- | --- | ---: | --- |
| SB01 | Starbucks: 2X Stars on December 24 | T28 | A06 from Dec 24 | Rs 19,06,373 | Director of Marketing |
| CC03 | CCD: 3X Beans on New Year's Eve | T28 | A06 from Dec 31 | Rs 20,93,450 | Director of Marketing |
| CH01 | Chaayos: buy 2 chai, get 1 free, Dec 21 to 27 | T21 | A06 from Dec 21 | Rs 3,09,612 | Loyalty Marketing Manager |
| CS04 | Chai Sutta Bar: free snack with 2 chai, Dec 31 | T21 | A06 from Dec 31 | Rs 3,39,782 | Loyalty Marketing Manager |
| TW03 | Third Wave: Rs 100 off app orders, Dec 21 to 27 | T02 | A12 from Dec 21 | Rs 1,95,050 | Loyalty Marketing Manager |
| CS01 | Chai Sutta Bar: chai and snack for Rs 99 until Jan 31 | T02 | A12 from Dec 10 | Rs 1,55,500 | Loyalty Marketing Manager |
| CS02 | Chai Sutta Bar: 10 chai for Rs 499, Dec 21 to 25 | T02 | A12 from Dec 21 | Rs 1,55,500 | Loyalty Marketing Manager |
| CH03 | Chaayos: New Year's Eve combo for 4, Rs 699 | T02 | A12 from Dec 31 | Rs 1,44,874 | Loyalty Marketing Manager |
| TW01 | Third Wave: winter menu | T22 | A07 from Dec 10 | Rs 4,60,000 | Loyalty Marketing Manager |
| SB03 | Starbucks: festive menu until Jan 5 | T22 | A07 from Dec 10 | Rs 4,60,000 | Loyalty Marketing Manager |

Together these cost **Rs 62,20,141 against Rs 70,00,000 remaining in December**. Each decision is checked against the budget on its own; step 6 deducts on approval.

What the run shows:

- **Our own calendar decides most cases.** CCD's 2X Beans on December 19 and 20 falls on our Double Points Weekend. Four gifting offers fall inside our running Festive Gifting push. The January and February teasers fall on our planned Lohri, New Year Reset, Republic Day and Valentine's campaigns. The model names the covering campaign, and code accepts it only if it is a calendar entry that is Running, Scheduled, In planning, Planned or Operational.
- **Every price cut gets value messaging (A12), never a counter-discount**, as R21 and T02 require.
- **The modelled ROI is negative for most loyalty actions**, for example -47% for A06. This follows from Campaign_History's revenue per cost rupee and the pack's 30% incremental margin. It is a modelled estimate, but the approver should see it, and step 9 should check it.
- **No offer has a blocked default with a passing alternative.** Every alternative in these triggers costs more than its default and needs at least as much lead time. The inbox sample for that case is therefore a labelled hypothetical; see step 5 below.
- **The two A07 menu spotlights both use T22.** T22 has a 14-day cooldown, so once state exists (step 6), the second one would be blocked.
- **TW01 has no end date**, so it carries an R10 flag: set an expiry before approving.

## 6. Progress against the pipeline stations

| # | Station | Status | What remains |
| --- | --- | --- | --- |
| 1 | Intake and grouping | Done | |
| 2 | Poster reading | Done; no model call yet | A person checks the 14 posters |
| 3 | Offer understanding and trigger match | Done; no model call yet | A person reviews at least 10 answers; step 3b |
| 4 | Evidence and conflict | Done | |
| 5 | Shortlist | Done | |
| 6 | Audience size | Done | Segment overlap is not removed; the size is an upper bound |
| 7 | Cost | Done | |
| 8 | Constraint checks | Done, with state for budget, contact counts and cooldowns | Contact counts start at zero; the pack has no send history per segment |
| 9 | Choose and justify | Done; model justification not yet run | |
| 10 | Approve, edit or reject | Done from the command line | The inbox buttons (step 12) |
| 11 | Drafts | Done; template text until a model is connected | |
| 12 | Learning | Done: lessons recorded and used | Lessons live in the state file, not AgentCore Memory |

## 7. AWS and interface status

Following the [AgentCore deployment guide](./Momentum%20Sense%20AgentCore%20deployment%20guide.md). **All seven
orders of its section 9 are done and verified**: code changes against a real DynamoDB table; the tool Lambda;
the Cognito pool, Gateway and target; Policy, in `ENFORCE`; the Strands agent on Runtime; the inbox API and page;
AgentCore Memory for lessons. Models are still reached through OpenRouter for local runs; `llm.py` switches to
Bedrock (via `bedrock-runtime` `converse`, not the `anthropic` package's client — see below) when no OpenRouter
key is set, which is what the deployed Lambdas and the Strands agent all use.

| Planned component | Status | Remaining |
| --- | --- | --- |
| Amazon S3 | `data/`, uploaded and corrected (see note below on the path and stale files) | None for reading; writes still local |
| Bedrock | OpenRouter locally; deployed Lambdas and Runtime agent call Bedrock for real, via `converse`/Strands | Point `agent.py`'s own loop at Bedrock too, if wanted locally |
| Strands on AgentCore Runtime | `momentum_sense` runtime, deployed and invoked | None |
| AgentCore Gateway and Lambda tools | Gateway `momentum-sense`, target `ms` -> `ms-tools` Lambda, deployed | None |
| AgentCore Policy | Policy engine `momentum_sense_policy`, `ENFORCE` | None |
| DynamoDB | `state.py`'s `State` class now supports both: local JSON (default, and what tests use) or the `momentum-sense` table when `MS_TABLE` is set | None; done |
| AgentCore Memory | `momentum_sense_lessons` memory, SEMANTIC strategy, written as a side channel from `State.add_lesson` | None; see order 7 below for what stays on DynamoDB and why |
| Evaluations and Observability | `evaluate.py`; the decision log | Traces |
| Cognito, API Gateway and web inbox | `ms-inbox-api` Lambda behind an HTTP API, a Cognito JWT authorizer, and `web/` | None; see order 6 below |

### Order 1 (deployment guide section 9): done, with two deviations found

- **S3 path.** The data bucket is `nxt24-innovators-raw-data-2026-479401384667-us-west-2-an`, and `data/` sits one
  level deeper than the guide assumes: `s3://<bucket>/nxt24-innovators-momentum-sense/data/`, not `s3://<bucket>/data/`.
  The tool Lambda's `_sync_data` prefix is adjusted for this.
- **Model ids.** The sandbox's inference-profile list actually includes Opus (`us.anthropic.claude-opus-5-5`), unlike
  what the guide assumed, but the guide's own instruction to use Sonnet and Haiku for the Lambda roles is followed
  anyway: `us.anthropic.claude-sonnet-5-5` and `us.anthropic.claude-haiku-5-5`.

The four code changes (`MS_DATA_DIR` in `decision_core.py`; `Toolbox` saving `understood`/`evaluated` to state in
`tools.py`; `State` backed by DynamoDB behind the same method names in `state.py`; `cost_inr` required and checked
on `propose_action`) are in place. A `momentum-sense` DynamoDB table (`pk`/`sk`, on-demand billing) was created in
us-west-2 with the schema from the guide's section 3. Verification: all 84 local tests pass; `agent.py --no-model`
gives the same 31-decision summary (21 A00, 4 A12, 4 A06, 2 A07) whether the local JSON file or the DynamoDB table
is the store; SB01 matches the guide's named checkpoint exactly (A06, Rs 19,06,373, `pending_approval`) against
DynamoDB.

### Order 2 (deployment guide section 4): the tool Lambda, done

`lambda_tools.py` is built and deployed as `ms-tools` (Python 3.13, arm64, 1024 MB, 120s timeout), packaged with
`uv pip install --python-platform aarch64-manylinux2014 --python-version 3.13` for `anthropic` and `requests` (the
Gateway's own IAM role auth means nothing else needs bundling; `boto3` comes from the Lambda runtime).

Two more things turned up during this step, on top of the stale-S3-file issue above:

- **Model access confirmed real, but through a different route than the guide expected.** The guide names the
  `anthropic` package's `AnthropicBedrockMantle` client as untested (section 10). It is not usable here: every
  model id 404s against `bedrock-mantle.<region>.api.aws`, in every region tried, regardless of id format. The fix
  is the guide's own documented fallback: `llm.py`'s Bedrock branch now calls `bedrock-runtime`'s `converse` API
  directly with `boto3`, which works and needs the inference-profile id format (`us.anthropic.claude-sonnet-5-5`,
  not the bare `anthropic.claude-sonnet-5-5` the Mantle route would have wanted). `ROLE_MODELS`'s Bedrock defaults
  and the Lambda's `MS_*_MODEL` env vars were both updated to the `us.` prefixed ids.
- First real model calls in the project happened here (`understand_offer`, `create_draft` on CS01 via the deployed
  Lambda): a kulhad-chai price cut understood correctly, routed to A12 (value reassurance, not a counter-discount,
  per R21/T02), Rs 1,55,500, with a passing two-line draft on the first attempt.

Verified end to end through direct `aws lambda invoke` (no Gateway yet): all six tools against the real DynamoDB
table and real Bedrock calls, including the full `understand_offer` -> `evaluate_candidates` -> `propose_action`
(with the now-required `cost_inr`) -> `create_draft` chain on a freshly reset offer (CS01), and `propose_action`'s
guard against a wrong action and an already-decided offer.

### Orders 3-4 (deployment guide section 5): Gateway and Policy, done

Built with boto3 (`bedrock-agentcore-control`), matching the guide's own code. Resources created in us-west-2:

- **Cognito**: user pool `momentum-sense` (`us-west-2_XKinQFaMv`), resource server `ms-gateway` with scope
  `invoke`, hosted domain `ms-933313e60b`, and an `ms-agent` app client (client-credentials / 2LO) that the
  Gateway trusts as its `CUSTOM_JWT` authorizer.
- **Gateway**: `momentum-sense` (`momentum-sense-zgfqc9xqcw`), MCP protocol, with target `ms` wrapping the
  `ms-tools` Lambda via `GATEWAY_IAM_ROLE`. `tools/list` shows all six tools as `ms___<tool>`.
- **Policy**: engine `momentum_sense_policy`, one `permit` per tool, with the Rs 25,00,000 cap on
  `propose_action`'s `cost_inr` as a `when` clause. Ran in `LOG_ONLY` first, now in `ENFORCE`.

Two more real problems, beyond what the guide anticipated in section 10:

- **The sandbox's own boto3/botocore (1.35.99) don't know `bedrock-agentcore-control` or `bedrock-agentcore` at
  all** — `UnknownServiceError`. Fixed with `pip install --upgrade boto3 botocore`. Worth checking first in any
  fresh shell before assuming the control-plane API is unavailable for some other reason.
  The `agentcore` CLI itself is on this box (`~/.nvm/versions/node/v22.23.5/bin/agentcore`) but errors under the
  default Node (v18); not pursued further since the boto3 route the guide itself documents works directly.
- **`validationMode="FAIL_ON_ANY_FINDINGS"` silently fails any unconditional `permit`.** All five policies with
  no `when` clause (every tool except `propose_action`) came back `CREATE_FAILED` with reason "Overly Permissive"
  — a lint finding, not a real error, but fatal under `FAIL_ON_ANY_FINDINGS`. `create_policy`'s only other option
  is `IGNORE_ALL_FINDINGS`; there is no middle ground (no "fail on severe only"). The five unconditional permits
  are intentional here (only `propose_action` needs a condition), so they were recreated with
  `IGNORE_ALL_FINDINGS`. **Anyone copying section 5's Python should know the sample's own
  `validationMode="FAIL_ON_ANY_FINDINGS"` will fail exactly this way** unless every permit carries a `when`.

Verified end to end through the Gateway (Cognito token, `curl` to the `/mcp` endpoint), in `ENFORCE` mode:
`get_offer` and `evaluate_candidates` succeed; a `propose_action` above the Rs 25,00,000 cap is denied with
"No policy applies to the request (denied by default)"; an unlisted tool name is rejected by the Gateway itself
before policy is even evaluated.

### Order 5 (deployment guide section 6): the Strands agent on Runtime, done

[main.py](./main.py) and [agent_prompt.py](./agent_prompt.py) (the same `SYSTEM` text as `src/agent.py`, with a
line added telling the model its tools carry the `ms___` prefix). Deployed as the `momentum_sense` agent runtime
with direct code deployment (Python 3.13, arm64, `bedrock-agentcore` + `strands-agents` + `mcp` + `requests`
packaged with `uv`, 32 MB zipped).

Three real problems turned up, none covered by the guide's own section 6 or section 10:

- **The installed `mcp` package (2.3.0) doesn't match the guide's import names.** `streamablehttp_client` is
  named `streamable_http_client` here, and it takes no `headers=` kwarg at all — the bearer token has to go
  through an `httpx2.AsyncClient` built with `create_mcp_http_client(headers=...)` and passed as `http_client=`.
  Both names and the call shape may simply have moved on since the guide's sources were read; check the installed
  package's actual signature before copying the guide's snippet verbatim.
- **`BedrockAgentCoreApp.run()` defaults to port 8080, and so must the deployed container.** Local testing used
  `PORT=8090` (8080 is taken by Code Editor on this box, per this repo's CLAUDE.md), which is fine locally but
  the same default carried into the zipped `main.py` would have made the *deployed* container listen on 8090 too
  — and the Runtime's health check expects 8080. First deploy attempt came back `CREATE_FAILED`: "The runtime
  failed its health check." Fixed by defaulting to 8080 and only overriding via a `PORT` env var for local runs.
- Deleting a `CREATE_FAILED` runtime and recreating one with the same name is not instant: `delete_agent_runtime`
  took a few minutes before `create_agent_runtime` would accept the name again (`ConflictException` until then).

Verified end to end: locally first (`python main.py` on :8090, through the real deployed Gateway and real
Bedrock), on a freshly reset offer (TW04 -> A00, Rs 0, `logged`, correctly recorded in DynamoDB) and on the
already-decided SB01 (the agent read the existing pending_approval decision and explained it rather than
re-proposing). Then through `invoke_agent_runtime` against the deployed `momentum_sense` runtime: SB01 gives
the same decision as the local run (A06, Rs 19,06,373, `pending_approval`) — the guide's own named checkpoint —
and the `ms-tools` Lambda's CloudWatch log shows the four tool calls (`get_offer`, `understand_offer`,
`evaluate_candidates`, `propose_action`) for that invocation.

### Bugs found by review before order 6, all fixed

A review of the `agentcore_implementation` branch after orders 1-4 found 10 real bugs in the DynamoDB backend and
the Lambda, all introduced here and none caught by the local test suite (which only ever exercises the local-JSON
backend, never DynamoDB). Checked each against the code directly, confirmed all 10, fixed all 10 in `state.py`,
`tools.py`, `llm.py`, `lambda_tools.py`, `evaluate.py` and `drafts.py`:

1. **Every budget approval crashed on DynamoDB.** `commit_budget` sent Python floats to `update_item`; the boto3
   DynamoDB resource only accepts `Decimal`. Fixed by converting `amount_inr` and the budget limit to `Decimal`
   before the call.
2. **The budget cap wasn't enforced on a month's first commit.** `attribute_not_exists(committed_inr) OR ...`
   let any amount through when the month had no record yet. Fixed with a lazy `put_item` (committed_inr=0,
   `ConditionExpression="attribute_not_exists(pk)"`, ignoring the conflict if it already exists) before the
   `update_item`, so the cap condition always evaluates against a real value, first commit included.
3. **Two sends to the same segment at the same instant overwrote each other** (`sk={segment_id}#{at}`), undercounting
   the R04 frequency cap. Fixed by adding `offer_id` to the sort key and storing `at` as its own attribute instead
   of parsing it back out of the key.
4. **The decision log lost entries** (`sk={at}#{offer_id}`); `ctx.now` is fixed, so a draft entry could overwrite
   its own proposal entry. Fixed by adding the event name and a short uuid suffix to the sort key.
5. **Lessons overwrote each other** (`sk={trigger_id}#{at}`) the same way, able to lose a rejection. Fixed by
   adding `action_id` and a uuid suffix.
6. **The CLI scripts crashed under `MS_TABLE`.** `evaluate.py`, `drafts.py` and `state.py`'s own `__main__` read
   `state.d`/`state.path`/`state.folder` directly, which are never set on the DynamoDB backend. Added
   `State.all_decisions()` (used by `evaluate.py`'s `report()` and `main()`), and switched the other two call
   sites to `state.table_name or state.path` / the new method.
7. **A badly formatted `cost_inr` (e.g. `"12,000"`) crashed the agent loop** — `int(cost_inr)` raised `ValueError`,
   and `Toolbox.call` only caught `TypeError`. Fixed inside `propose_action` itself: a bad value now comes back
   as a normal `{"error": ...}` the model can read and correct.
8. **Bedrock errors were sorted into the wrong buckets.** `ValidationException` (a real bug — prompt too long, a
   bad image) was being treated as "model unavailable" and silently falling back to template output instead of
   surfacing; `ThrottlingException` wasn't caught at all and crashed the run. Fixed: removed `ValidationException`
   from the fallback list, added `ThrottlingException` and related availability errors to it.
9. **Direct Lambda invokes without Gateway context could crash the handler** — `event.pop("_tool")` raised
   `KeyError` with no `_tool`, and `split("___", 1)[1]` raised `IndexError` on a tool name with no `___`. Fixed
   with `.get`/default handling and a `-1` index, returning a normal `{"error": ...}` instead.
10. **Lambda data-dir mismatch and stale per-container state.** `_sync_data` wrote to a hard-coded `/tmp/data/`
    while the code reads `MS_DATA_DIR`; fixed to read the same env var. `BOX`/`Context` were created once per
    container, so `ctx.now` and the Toolbox's local caches carried over between requests on a warm container;
    fixed by creating both fresh inside `handler()` per call instead of at module scope.

Verified: all 84 local tests still pass; a direct smoke test against the real `momentum-sense` table confirmed
the budget cap now holds on a first commit and on a second commit that would push the total over, the three
key-collision fixes each produce two preserved rows instead of one overwritten row, and the redeployed Lambda
returns a clean `{"error": ...}` for a missing tool name and a malformed `cost_inr` instead of crashing.

### Order 6 (deployment guide section 7): the inbox, done

[inbox_api.py](./src/inbox_api.py) holds the routes as plain functions (`list_decisions`, `get_decision`,
`do_approval`, `decision_log`, `decision_summary`, `run_replay`) so the same code runs two ways: a `--serve`
mode with no AWS for early testing, and a Lambda `handler` behind API Gateway. [scripts/deploy_inbox.py](./scripts/deploy_inbox.py)
creates the AWS side and writes [web/config.js](./web/config.js); [web/index.html](./web/index.html) and
[web/app.js](./web/app.js) are the page from the deployment guide's table (feed, card, sign-off, log), vanilla
JS with no build step.

Resources created in us-west-2, reusing the Cognito pool, DynamoDB table and S3 bucket from orders 1-3:

- **Lambda `ms-inbox-api`** (Python 3.13, arm64), packaged from `src/*.py`, reading `MS_TABLE` and syncing
  `data/` from S3 the same way `ms-tools` does.
- **API Gateway HTTP API `ms-inbox`**, a `JWT` authorizer on the existing Cognito pool (audience = the new
  app client below), CORS open for the page, six routes matching the guide's table, `$default` auto-deploy stage.
- **Cognito**: a new public app client `ms-inbox` (`USER_PASSWORD_AUTH`, no secret, so the browser can sign in
  directly), and one demo user per role, username `<role-slug>.<first-name>` so the role reads straight off the
  login screen: `loyalty-marketing-manager.santhosh`, `director-of-marketing.uma`,
  `vp-marketing-and-finance.priya`. Each password is generated once at creation and printed once to the
  terminal by `deploy_inbox.py` - never written to a file, never reset on a later run - so it is never
  committed. (A review after this section was first written found an earlier draft of this script that did
  commit a fixed, predictable password; see "Bugs found by review" below for what changed and why.)

**One deviation from the guide, worth flagging.** The guide reads the approver's role from `cognito:groups`.
Cognito group names cannot contain spaces, and R01's role names do ("Loyalty Marketing Manager", "Director of
Marketing", "VP Marketing and Finance"), so a lossy mapping would be needed either way. `deploy_inbox.py`
instead adds a `custom:role` attribute holding the exact string `approval.py` expects, and the Lambda reads
that claim straight off the ID token. Simpler, and the two strings never need to agree by convention.

**`/replay` is asynchronous, as the guide asks.** The route's own invocation re-invokes the same Lambda with
`InvocationType="Event"` and returns 202 at once; the async invocation is the one that actually loops over
`list_new_offers` and calls `invoke_agent_runtime` per offer. With no `AGENT_RUNTIME_ARN` set it falls back to
running `agent.py` locally per offer, for testing without Runtime deployed.

Verified end to end against the real deployed stack (API Gateway, Lambda, DynamoDB, Cognito), with a real ID
token from `admin-initiate-auth`, repeating the demo script in the guide's section 7:

- `GET /summary` and `GET /decisions` return the real 31 decisions from DynamoDB (not a local file).
- `GET /decisions/SB01` returns the full decision shape plus a working presigned S3 URL for `PST-01`.
- Approving SB01 as Director of Marketing succeeds; approving CC03 (also trigger T28) right after is refused
  with "Trigger T28 is in cooldown (7 days, last fired 10 Dec)", HTTP 409.
- Rejecting TW03 with a reason succeeds; approving CC03 again as Loyalty Marketing Manager (a role below its
  Rs 20,93,450 tier) is refused with the R01 message, HTTP 409.
- `GET /summary` afterwards shows the budget reduced by SB01's cost and the status counts updated; `GET /log`
  shows all four calls, the two refusals included, with their rule text.
- `POST /replay` returns 202 at once; the Lambda's own log shows the async self-invocation ran and found no
  new offers (all 31 are already decided), with no errors.
- The page (`web/index.html`) served locally on :8510 and reachable at `$WORKSHOP_URL/app/8510/`; `config.js`
  and `app.js` both load; the login, feed and card logic were checked against the same verified API calls
  above (no headless browser was available in this environment to click through the page itself — the
  underlying requests it makes are the ones verified above).

### Order 7 (deployment guide section 8): AgentCore Memory, done

As the guide suggests, DynamoDB's `lessons` (see `state.py`) stays the source `decide()` and
`rejected_default()` read from — long-term memory records take time to appear after an event is written, and
the agent's next recommendation cannot wait on that. [memory_store.py](./src/memory_store.py) adds Memory as a
side channel instead: `State.add_lesson` now also calls `write_lesson_event`, best effort (any exception is
swallowed so a Memory outage can never block an approval).

[scripts/deploy_memory.py](./scripts/deploy_memory.py) created memory `momentum_sense_lessons`
(`momentum_sense_lessons-wO4gzRG2Rc`) with one `SEMANTIC` strategy and namespace `/lessons/{actorId}`, actor id
= trigger id, exactly as the guide's `MemorySessionManager` snippet shows (`create_memory_session`,
`add_turns`, `search_long_term_memories` all exist on the installed SDK under those names). `MS_MEMORY_ID` is
now set on both `ms-tools` and `ms-inbox-api`.

Verified: `write_lesson_event` against the real memory resource returns `True` (a real `add_turns` call, not a
stand-in); `search_lessons` returned nothing immediately after, which matches the guide's own warning that
long-term records appear some time after the event is written, not a failure. The 84 local tests still pass.

### Bugs found by review after order 6, all fixed

A review of commit `5e7c3f7` (orders 6 and 7) found four important problems, all real, all introduced here
and none caught by the local test suite (which never exercises a browser, Cognito, or a cold Lambda
container). Checked each against the code, confirmed all four, fixed all four:

1. **The inbox page ran any HTML in the data it showed.** `web/app.js` built every card and table row with
   `innerHTML` from unescaped values - the approval reason, the agent's justification and concern, the offer
   summary, flags and draft copy - several of which ultimately come from a competitor's own message text via
   the model, or from a lower-role approver's own typed reason. A reject reason such as
   `<img src=x onerror=...>` would run as script in the browser of whoever next opened the Log tab or that
   offer's card, with that person's own signed-in token - including a VP's. Fixed: every interpolated value
   now goes through an `esc()` helper before reaching `innerHTML`, and the four buttons that used to be
   `onclick="act('${d.offer_id}', ...)"` string-built attributes are now wired with `addEventListener` and a
   JS closure instead, so a value can never break out of an attribute either.
2. **Demo credentials were predictable and committed.** `deploy_inbox.py` set the same fixed password on
   all three accounts, including the VP's, on every run - undoing any change an operator made - and
   `web/config.js` (the real API URL and Cognito client id) was tracked in git alongside it. Fixed:
   `deploy_inbox.py` now generates a random password **once**, at account creation, prints it to the
   terminal exactly once, and never touches an existing user's password again; `web/config.js` is now
   gitignored (`git rm --cached` run on the already-tracked copy); the three live demo passwords were
   rotated by hand once, outside the script, since the script itself no longer resets them. The one-time
   migration code that deleted the two old (pre-review) demo usernames on every run is also gone now that the
   migration is done - it would otherwise have deleted any future renamed account the same way. **The fixed
   password and the real API endpoint are still in this repository's git history** (the commit this review
   covers); rewriting that history is a separate, explicit decision for the team, not done here.
3. **Turning on Memory could 500 an approval halfway through.** `memory_store._manager()` imports
   `bedrock_agentcore` and was called *outside* `write_lesson_event`'s and `search_lessons`'s `try` blocks; on
   the `ms-inbox-api` Lambda, which only ever shipped `src/*.py` with no dependencies, setting `MS_MEMORY_ID`
   (exactly what `deploy_memory.py` tells you to do) made every approval's `add_lesson` call raise an
   uncaught `ModuleNotFoundError` - after the budget was already committed and the decision already saved as
   approved, so the approver saw a bare 500 and the approval never reached the decision log. Separately,
   re-running `deploy_inbox.py` replaced the Lambda's whole environment and silently dropped `MS_MEMORY_ID`.
   Fixed both ways, not just one: `_manager()` is now called inside the `try` in both functions (confirmed
   locally by blocking the import and checking `write_lesson_event` returns `False`, not an exception), *and*
   `deploy_inbox.py` now bundles `bedrock-agentcore` into the `ms-inbox-api` zip (it is the Lambda whose
   `approval.py` actually calls `add_lesson`; `ms-tools` never does) and merges the Lambda's environment
   instead of overwriting it, so `MS_MEMORY_ID` survives a re-run.
4. **Replay could time out, re-run offers, and had no role check.** `run_replay` listed every new offer and
   called the synchronous `invoke_agent_runtime` for each **inside one Lambda invocation**, which the
   function's own 60-second timeout could not survive once there was more than one new offer, each able to
   take minutes; the replay branch also ran *before* `_sync_data()`, so a fresh container would fail on
   `list_new_offers` with `FileNotFoundError` before it ever reached an offer; any signed-in user could call
   `/replay` with no role check; and Lambda's default two retries on a failed async invocation meant a
   timeout would be retried into running the same offers again. Fixed: the sync now runs first in `handler()`
   regardless of route; `/replay` fans out **one** async self-invocation per new offer instead of looping
   inside one (`run_replay_one`, confirmed against the real deployed stack - it correctly reported zero
   offers to replay since all 31 already have a decision); the Lambda's timeout is now 300 seconds (enough
   for one offer, not every offer in series); `MaximumRetryAttempts=0` is now set via
   `put_function_event_invoke_config`; and `/replay` now requires Director of Marketing or above (confirmed:
   a Loyalty Marketing Manager's token gets a 403).

Minor issues from the same review, also fixed: the Reject button was enabled below the approver's tier even
though R01 applies to `reject` too, not just approve and edit (confirmed by reading `approval.py` - it checks
the tier before branching on outcome); a Cognito challenge (e.g. a forced password change) surfaced as a raw
`TypeError` instead of a readable message, and the page never refreshed its token, so a long-open tab would
start failing after about an hour - both fixed in `app.js` (an explicit `ChallengeName` check, and an
automatic refresh-and-retry on a 401); an invalid JSON request body returned a 500 with the raw exception
text instead of a 400, in both the Lambda handler and the local dev server; `GET /decisions` sorted oldest
first against its own docstring's claim of newest first - now actually newest first; the local dev server's
docstring now says plainly that its `X-Dev-Approver`/`X-Dev-Role` headers are for curl and scripts only and
are never sent by `web/`, rather than implying page compatibility that was never there; the unused
`eval_report` import (pulling `evaluate`, `run_offer` and `llm` into every cold start for nothing) is gone;
`build_zip()` now removes `build/inbox/` before repopulating it, so a file deleted from `src/` stops shipping
in the zip; and `.env.agentcore`'s own "written by" header no longer grows a new copy of itself on every run.

Verified after all of the above: all 84 local tests still pass; the deployed API was re-exercised end to end
(newest-first ordering, a malformed-JSON 400, a 403 for `/replay` from a Loyalty Marketing Manager token, and
a 202 with an empty offer list for `/replay` from a Director token); `web/app.js` still parses
(`node --check`); a simulated missing-`bedrock_agentcore` import now makes `write_lesson_event` return
`False` instead of raising. The live approval flow with Memory turned on (the exact crash in problem 3) was
not re-exercised against the deployed stack in this pass - the harness declined a further live approval
call in this session - but the fix is covered two ways regardless of that: the code can no longer raise past
its own `try`, and the Lambda now actually bundles the SDK it needs.

### Second review pass: two more real problems in the replay fix itself, both fixed

The fan-out fix above (one async invocation per offer instead of one invocation looping over all of them)
introduced two new problems of its own, found by a second review pass:

1. **The local dev server's replay now lost decisions instead of racing them.** Fanning out one *thread*
   per offer (mirroring the Lambda's one *Lambda invocation* per offer) is wrong for `--serve`: the local
   JSON backend (`State.save()`) rewrites the whole `state.json` file on every save, so N threads each
   holding their own stale in-memory copy overwrite each other's decisions when they save around the same
   time - worse than the single loop this replaced. DynamoDB does not have this problem, because each
   Lambda invocation's save touches only its own offer's item, never a whole-file snapshot of every offer -
   so the Lambda side of the fix was correct and is unchanged. Fixed: `--serve`'s `/replay` now starts
   **one** background thread that runs every new offer's `run_replay_one` in sequence, the same as before
   the fan-out change, while the deployed Lambda keeps its one-invocation-per-offer fan-out.
2. **A slow agent run could be started more than once for the same offer.** `invoke_agent_runtime` blocks
   until the agent finishes - which the function's own docstring says can take minutes - but the boto3
   client used boto3's defaults: a 60-second read timeout and up to two retries. Past 60 seconds it would
   give up, retry, and invoke the agent again for the same offer, possibly more than once inside the
   300-second Lambda window. Fixed: the client in `run_replay_one` now sets
   `Config(read_timeout=290, retries={"max_attempts": 0})` - long enough for one offer, and no silent
   retries if it still fails.

Also fixed, from the same pass:

- **Overlapping replays had no server-side guard**, only a flag in the browser tab's own memory - useless
  against a second tab, a second signed-in user, or a page reload. `State.try_start_replay(now)` is a new
  method: a conditional write (DynamoDB) or an in-memory check (local JSON) that lets one replay through and
  refuses any other started within the next 10 minutes, auto-expiring so a crashed run cannot wedge it open
  forever. Both `/replay` routes (Lambda and `--serve`) call it before fanning out, returning 409 if refused.
  Confirmed against the deployed stack: a second `/replay` call made immediately after the first comes back
  409, and the lock item is visible in DynamoDB with the expected `expires_at`.
- **A replay refusal was silent on the page.** `replay()` in `app.js` had a `finally` but no `catch`, so a
  403 (wrong role) or the new 409 (already running) threw an unhandled rejection and the button simply did
  nothing. It now shows an alert either way, and a successful call reports how many offers were started (or
  that there was nothing new to replay).
- **The hard-coded `uv` path** (`/home/participant/.local/bin/uv`, this box's own path, used as a fallback
  when `shutil.which` could not see it) would fail on any other machine. `_find_uv()` now checks
  `shutil.which`, `~/.local/bin/uv` and `/usr/local/bin/uv` before raising a clear error naming what it
  checked, instead of hard-coding one person's home directory.
- **Log and lesson entries sharing the same `at`** (`ctx.now` is fixed for a whole run) sorted by a random
  uuid suffix on DynamoDB, not by the order they were actually written in - flagged in both review passes
  and left untouched after the first. `state.py`'s `log()` and `add_lesson()` now use a new `_seq()` helper
  (a zero-padded wall-clock nanosecond stamp) as a sort-key suffix instead of `uuid.uuid4()` - but see the
  next pass below for where this still wasn't enough for the log.

Verified: all 84 local tests still pass; the replay lock, the silent-failure fix, and the newest-first /
400 / role-gate behaviours from the first pass were all re-confirmed against the live deployed API after
this round's redeploy.

### Third review pass: two more bugs, both in the fixes above

1. **The log's `_seq()` stamp was in the wrong position.** `log()`'s key was
   `{at}#{offer_id}#{event}#{seq}` - `read_log()` sorts on the whole key, so entries sharing an `at` still
   sorted by offer id first and event name second ("draft" before "proposal"), and only fell back to real
   write order once offer id and event also matched, which is rare. Since `at` is fixed for most of a run,
   this was most of the log. Fixed: the key is now `{at}#{seq}#{offer_id}#{event}` - the stamp decides the
   order, offer id and event stay in the key only to keep it unique and readable. (`lessons_for`'s key keeps
   `trigger_id` first, because `lessons_for` queries by that prefix; `rejected_default` already filters to
   one `action_id` before reading, so the stamp deciding ties within that one action was already correct
   without this change - the reviewer confirmed this one needed no fix.)
2. **The replay lock never expired.** `try_start_replay` took `now` from its caller, and both callers
   passed `runtime_now()` - the fixed simulated date from `config/runtime.json`, the same value on every
   call for the life of this demo. The first replay stored `expires_at` as that fixed value plus 10
   minutes; every later call compared against that same fixed value, which never advances, so the lock
   looked permanently live and `/replay` returned 409 forever, on both backends, until someone deleted the
   item or edited `runtime.json`. Fixed: `try_start_replay` no longer takes `now` as an argument at all - it
   reads `dt.datetime.now(dt.timezone.utc)` itself. A mutex needs real elapsed time; the simulated business
   date used everywhere else in this codebase is a different thing and was never the right clock for this.

Verified: a local `State` in a temp folder returns `True`, then `False` immediately, then `True` again
after the `ttl_seconds` actually elapses in real time. Redeployed `ms-tools` and `ms-inbox-api` (both bundle
`state.py`). Against the live stack: a `/replay` call that an old, now-irrelevant lock item had been
blocking (left over from before this fix, timed against the fixed simulated date) went through again, a
second immediate call still correctly returned 409, and the lock item's `expires_at` in DynamoDB is a real
2026-12-10 UTC timestamp a genuine 10 minutes out, not the fixed simulated one. All 84 local tests pass.

## 8. Verification performed

| Check | Result |
| --- | --- |
| `build_json.py` rebuilds `data/` from the workbooks, writes 45 files in the envelope, and keeps poster extractions | Confirmed locally |
| 84 tests (`.venv/bin/python -m pytest -q`) | All pass locally |
| `src/agent.py --reset --no-model` decides all 31 offers through the tools | Same 10 actions and 21 A00 as the stateless run |
| Approving SB01, then CC03: the second is refused by the T28 cooldown. Approving TW01, then SB03: refused by the T22 cooldown. A reject with no reason: refused by R03 | Confirmed from the command line; all five calls are in the decision log |
| Tests for state and approval: budget is committed only on approval and survives a reload; a play is refused when the budget is used up; the frequency cap; all three outcomes; refusals for a missing reason, an unknown role, a role below the tier and an invalid edit; a refused edit changes nothing | All pass |
| Tests for drafts: template text passes; a draft naming a competitor or the January 11 price revision is stopped after three attempts; the writer is retried with the reviewer's findings; SMS and WhatsApp format rules | All pass, with stand-in model replies |
| Tests for the agent: no approval tool exists; tools refuse a wrong action, a second decision and an out-of-order call; the cost cap; the loop runs the tools a model asks for; fallback to the fixed order | All pass, with stand-in model replies |
| Model ids exist on OpenRouter with image input and tool calling | Checked against OpenRouter's public model list on December 10 |

Not verified locally: the human checks of posters and understanding, and a full model run over all 31 offers. The AWS services and the inbox API were verified separately (section 7); what is still unverified there is listed in section 10.

## 9. Next steps

Steps 1 to 9 and 11 are built, and steps 10 and 12 (AWS deployment and the inbox) are now done too, including
Memory (order 7). What remains is listed below, in suggested order, with an owner for each. Section 10
(Pending work) gives the detail behind each item, and adds the pending work on approvals, rules data and
the decision log.

Owners are roles from the pack's Org_Approvals sheet (`data/reference/rules/org_approvals.json`), not named
people. The sheet has no engineering role, so technical items are owned by the "Build team", meaning the
hackathon team that built Momentum Sense. These assignments are suggestions for the team to confirm, matching
the table in the [overview document](./Momentum%20Sense%20business%20and%20technical%20overview.md#next-steps).

| # | Item | Owner (role) | Done when |
| --- | --- | --- | --- |
| 1 | Confirm the Lambdas run the merged code | Build team | `scripts/deploy_inbox.py` re-run for `ms-inbox-api`; `ms-tools` repackaged by hand |
| 2 | Step 3b: full real-model run | Build team; Insights lead compares the results with the cached run | All 31 offers run through the agent with real models; at least three give the same trigger and route as the cached run; justifications and reviewed drafts are model-written |
| 3 | Test `/replay` with an undecided offer | Build team, with a Director of Marketing sign-in | One offer goes from the inbox button through Runtime to a decision |
| 4 | Host the inbox page and click through it | Build team; Loyalty Marketing Manager and Director of Marketing run the demo script | The demo script runs from a browser without a terminal |
| 5 | Human checks | Insights lead | 14 posters verified; at least 10 understandings reviewed |
| 6 | Business decisions (A6 in the overview) | Director of Marketing, with Pricing and FP&A (negative ROI) and Marketing counsel (non-cost sign-offs) | Recorded in the open questions |
| 7 | Traces and structured logs | Build team | AgentCore Observability on; the Lambdas log more than start and end lines |
| 8 | Verify Memory retrieval | Build team | `search_lessons` returns a lesson written earlier |
| 9 | Clear old DynamoDB items | Build team | Log items from before the sort-key change and any stale replay lock removed |
| 10 | Deploy scripts for the table, `ms-tools`, Cognito, Gateway, Policy and Runtime | Build team | The stack can be recreated without manual `boto3` calls |
| 11 | Hardening before anything beyond a demo | Build team; Marketing counsel for the git-history decision | Inbox API CORS restricted; functions no longer share `nxt-hack-app-role`; the three demo passwords confirmed rotated; old password removed from git history if the team decides so |

### Done: steps 1 to 5

| Step | Built | Remaining |
| --- | --- | --- |
| 1. One ingestion contract | `build_json.py`; `ingest.py` retired | None |
| 2. Poster text | `extract_posters.py`; 14 posters extracted | A person opens each image beside its JSON, corrects it, and runs `--verify` |
| 3. Understand and match | `understand_offer.py`; 31 answers cached in `data/signals/understanding/`; code checks for conflict, evidence, time window, expiry and calendar coverage | A person reads at least 10 answers against the messages and sets `reviewed_by_human`; step 3b |
| 4. Audience size | `audience.py`; every trigger returns a size and a one-line basis | None |
| 5. End to end | `run_offer.py`; 31 decisions; three samples | Model-written justifications (step 3b) |

**Rules decided while building, for the team to confirm:**

- **Start time.** A play starts on the competitor's first day at 10:00, but never before now plus the action's lead time. It then moves to the next allowed time if it falls outside 9am to 9pm, on December 25 or January 30, or before 10am on January 1 or January 26. The plan said "now plus lead time"; aligning with the competitor seemed more useful. Change `proposed_start` if the team disagrees.
- **Policy order.** needs_review, conflict and evidence come first, then covered by our calendar, then outside the trigger window, then low relevance, then default, alternative, A00.
- **Relevance score.** Relevance is a score from 0 to 100 worked out in code (`decision_core.relevance_score`), not the model's word alone. The model's level is 40 of the 100 (high 40, medium 24, low 8). The other 60 are counted from the offer: the share of our active members in its cities (25), whether it names a concrete reward (15), how many channels carried it (10) and how long it runs (10). Low is up to 44, medium up to 69, high above. The model's "low" holds the score in the low band, because only reading the text can tell that an item is not a competitor's offer; the model's "high" cannot by itself lift a small, weak offer. The policy's low-relevance step and the confidence score both use this score. A decision recorded earlier gains a score when it is read and keeps the level it was decided with.
- **Trigger shortlist.** The model no longer reads the whole trigger library for each offer (`understand_offer.read_offer`). A small first call sorts the signal into one or two signal families, taken from the trigger sheet's own `signal_family` column; code keeps the triggers of those families; the reading call is shown only those and may answer `NONE`, in which case the whole library is read as before. Checked on the 41 offers on December 11 2026: the stored trigger was inside the shortlist for 38, with 4 triggers shown on average instead of 32. Of the 3 misses, the fallback to the whole library fired for 2 and the third read a neighbouring trigger. A shortlist made without a model was measured as well: word matching put the stored trigger in the top 8 for 23 of 41, and the sheet's channel column kept it for 34 of 41, so the first step stays a model call. Each reading records which triggers were shown (`triggers_shown`).
- **Reason codes.** Three codes were added to the list in the plan: `needs_review`, `outside_window` and `trigger_default`.
- **Status.** An A00 decision has status `logged`, not `pending_approval`, because nothing is sent.
- **"Narrow segment" (T02) is picked by rule from the offer text:** chai goes to S15, delivery to S14, app orders to S09, cold coffee to S12, gifting to S11, and anything else to S13.

### Step 3b. Run the model steps (OpenRouter now, Bedrock in the sandbox)

```bash
cp .env.example .env                                   # then put the OpenRouter key in .env
.venv/bin/python scripts/extract_posters.py --redo PST-01            # compare with the Claude Code extraction
.venv/bin/python src/understand_offer.py SB01 CC01 TW03 --refresh    # compare with the cached answers
.venv/bin/python src/agent.py --reset SB01 TW02 CS01                 # the agent on three offers, with drafts
.venv/bin/python src/agent.py                                        # the remaining 28
.venv/bin/python src/evaluate.py
```

`--refresh` overwrites a cached answer only when the model answers. The agent prints token use and cost per role at the end. Rough size of a full run: 31 agent conversations of about five tool calls each, plus 10 drafts with reviews.

**Done when:** at least three offers give the same trigger and route through a model as in the cached run, the agent's steps for them are `get_offer > understand_offer > evaluate_candidates > propose_action`, and a justification and a reviewed draft are written by models.

### Decision shape (the contract for the inbox)

The shape in the plan, with these additions:

- `trigger_name`, `trigger_id_final` (T30 or T27 when a check overrides the trigger) and `route`.
- `covered_by`, `offer_dates`, `condition_checks`, `reason_note` (why a default was blocked) and `justification_source`.
- `recommended_action_name`, `cost_inr`, `flags` and `understanding` (mechanic, terms, trigger reason, conflict, who produced it).
- `proposed_start` on each candidate.
- `what_if: true` on hypothetical samples.
- `metros`, `lessons`, and `draft` (`status`, `copy` by channel, `findings`, `written_by`, `reviewed_by`).
- `approval` gains `role`; `edited_from` is set when an approver switched the action.
- Status values: `logged`, `pending_approval`, `needs_review`, `approved`, `rejected`.

Samples:

- [acted.json](./data/eval/samples/acted.json): SB01, A06.
- [blocked_then_alternative.json](./data/eval/samples/blocked_then_alternative.json): a hypothetical T03 with December's remaining budget cut to Rs 10 lakh, so A01 fails R02 and A12 is chosen.
- [do_nothing.json](./data/eval/samples/do_nothing.json): TW02, covered by Festive Gifting.

### Done: steps 6 to 9 and 11

| Step | Built | Remaining |
| --- | --- | --- |
| 6. State | `state.py`; `decide()` reads budget, contact counts, cooldowns and lessons from it | DynamoDB behind the same functions |
| 7. Approval and log | `approval.py`; every call, refused ones included, is logged | The API endpoint for the inbox |
| 8. Drafts | `drafts.py`; 8 of the 10 recommended plays get a draft, 2 (A07) have no template | Run with models; a person reads the copy |
| 9. Evaluate | `evaluate.py`; `data/eval/report.json` | Decide what to do about negative ROI (below) |
| 11. Learning loop | Lesson line per approval outcome; lessons passed to the justification; a rejected default yields to the alternative | AgentCore Memory |

**Step 9 result: why modelled ROI is negative.** At the pack's 30% incremental margin, a play must bring Rs 3.33 of revenue per rupee of cost to pay for itself inside its own window. 13 of 52 past reactive plays did. Only A07, A12 and A14 clear that line at the median; A06, the action the triggers select for the two largest plays, has a median of Rs 1.99. So the formula reads the data correctly and the negative figure is real. Campaign_History holds no figure for visits kept from a competitor after the play, so negative means "does not pay back in its own window".

| Recommended plays | Cost (low / mid / high) | ROI (low / mid / high) |
| --- | --- | --- |
| A07 menu spotlight, 2 plays | Rs 4,60,000 each | 55% / 56% / 223% |
| A12 value reassurance, 4 plays | Rs 1,44,874 to Rs 1,95,050 each | -61% / -8% / 47% |
| A06 daypart points boost, 4 plays | Rs 2,64,905 to Rs 24,57,650 | -83% / -47% / -31% |
| All 10 plays, net profit | | Rs -30.8 lakh / Rs -17.3 lakh / Rs +6.9 lakh |

Low, mid and high pair the action's low, midpoint and high participation with its worst, pooled and best past play. Every candidate with a negative figure now carries a flag that says so, with the break-even number. **For the team to decide:** keep the triggers' defaults and show the flag (the current behaviour), or add a policy step that prefers a candidate with positive modelled ROI.

Each action's `lift_median_pct` and `past_plays_n` in the Action Library match Campaign_History for all 15 actions with history.

### Step 10. Deploy — done; see section 7, orders 1-5

The agent, its tools and their limits now run on AWS, not just locally. See section 7's orders 1 to 5 for what
was built and verified (DynamoDB, the tool Lambda, Gateway and Policy, the Strands agent on Runtime). The plan
below is kept for reference; it is what orders 1-5 actually followed.

1. Upload: `aws s3 sync data/ s3://<bucket>/ --region us-west-2`.
2. Deploy a minimal Strands agent to AgentCore Runtime with direct code deployment. If the CLI cannot create IAM roles, deploy with boto3 and `nxt-hack-app-role`.
3. Wrap these as Lambda tools on AgentCore Gateway:

| Tool | Function behind it |
| --- | --- |
| `get_offer` | Read an offer, its messages and poster from S3 (`understand_offer.gather`) |
| `understand_offer` | `understand_offer.understand` |
| `evaluate_candidates` | `run_offer.decide` with state from step 6 |
| `propose_action` | Write a `pending_approval` decision |
| `create_draft` | Step 8 |
| `log_decision` | Append to the decision log |

4. Attach AgentCore Policy to the Gateway: a per-action cost cap on `propose_action`, and no agent access to the approval endpoint.
5. Store lessons in AgentCore Memory and turn on Observability.

**Checkpoint:** if the agent is not running on Runtime three hours after starting this step, run the same agent on Lambda or ECS and keep Gateway and Memory.

**Done when:** one offer runs through the deployed agent and produces the same decision as the local run.



### Step 12. Inbox — done; see section 7, order 6

Design: [Momentum Sense decision inbox](https://claude.ai/artifact/B4EwEmSn5tQgZCqn7dxE7h). Built against the
decision shape and samples above, as [web/index.html](./web/index.html) and [web/app.js](./web/app.js): an
offer feed with a replay button ordered by `first_seen`, a decision card with every part listed below, approve
/ edit / reject each requiring a reason, a decision log screen, and a header with the fixed date, budget
remaining and next calendar rule. See section 7, order 6 for the API behind it and what was verified.

- Offer feed with a replay button, ordered by `first_seen`.
- Decision card: summary, poster image, messages, trigger, candidates with blocks and flags, cost breakdown, expected return labelled as a modelled estimate, approver role, confidence, and `covered_by` when it applies.
- Three buttons: approve, edit, reject. Each requires a reason.
- Decision log screen.
- Header: the fixed date, budget remaining, next calendar rule.

**Done when:** the demo script in the plan runs from the interface without touching a terminal. The API side of
this is verified end to end (section 7, order 6); the page itself was not clicked through in a browser in this
session (none was available) — its requests are the ones already verified against the live stack.

## 10. Pending work

As of December 10, 2026, after the `agentcore_implementation` branch was merged into `main`. This section is
the single list of what is left; where it disagrees with an older "Remaining" column above, this section is
the current one. Items in the code and rules lists come from reading the code on `main`; the AWS items could
not be checked against the account from the machine this was written on (no credentials there).

### AWS

| # | Item | Why it is pending |
| --- | --- | --- |
| 1 | Confirm `ms-tools` and `ms-inbox-api` run the merged code | The last two fix commits changed `state.py` (in both Lambdas) and `inbox_api.py`. Re-run `scripts/deploy_inbox.py` for the inbox; `ms-tools` has no deploy script and is repackaged by hand |
| 2 | Run the agent on all 31 offers with real models (step 3b) | Only CS01, TW04 and SB01 have gone through Bedrock; the other decisions come from the no-model run |
| 3 | Test `/replay` with an undecided offer | Replay has only run when all 31 offers were already decided, so the inbox-to-Runtime path has never done real work |
| 4 | Traces and structured logs | No OpenTelemetry or AgentCore Observability setup; the Lambdas print nothing, so CloudWatch shows only start and end lines |
| 5 | Host the inbox page and click through it in a browser | `web/` has only been served locally; no browser test has been done |
| 6 | Verify Memory retrieval | `write_lesson_event` works; `search_lessons` returned nothing when tested, and nothing reads lessons from Memory |
| 7 | Clear old DynamoDB items | `LOG` items written before the sort-key change interleave with new ones; an old `REPLAY`/`LOCK` item may remain |
| 8 | Deploy scripts for orders 1 to 5 | The table, `ms-tools`, the Cognito pool, Gateway, Policy and Runtime were created by hand with boto3; only the inbox and Memory have scripts |
| 9 | Hardening before anything beyond a demo | Inbox API CORS allows any origin; every function runs as `nxt-hack-app-role`; the old demo password is still in git history (confirm the three passwords were rotated) |

To operate the stack from a new machine, three things are needed that `git pull` does not bring: AWS
credentials, `.env.agentcore`, and `frontend/.env.local` (written by `scripts/deploy_inbox.py`, or fill in `frontend/.env.example`). The page moved from `web/` to the React app in `frontend/`; see `frontend/README.md`.

### Approvals (`org_approvals.json`)

**Update:** the four items below are now built locally; see section 12. They are still pending on AWS.

The three cost tiers and role names match the sheet's approval matrix, and are enforced by code: the tier is
set in `decision_core.approval_tier`, the agent cannot change it, and `approval.py` refuses a role below the
tier. Still pending:

- **The file is not read.** Thresholds and role names are hard-coded in `decision_core.py` and `approval.py`;
  a change to the sheet does not reach the code.
- **Turnaround times** (4 business hours, 1 business day, 2 business days) are not tracked and nothing escalates.
- **Non-cost sign-offs** (Legal for points match, Brand and Inclusion for cultural moments, Finance for price
  communications, Operations for notices, Compliance and Campaign Ops for templates) have no role and no
  recorded sign-off. They appear only as flags on the card.
- **"VP Marketing plus Finance"** is two parties in the sheet and one role with one approver in the code.

### Rules data (`data/reference/rules/`)

**Update:** `org_approvals.json` (through `approval_matrix.json`) and the allowed hours in `channels_comms.json` are now read, and most of the guardrails listed below have a code check locally; see section 12. R32 and R33 still have none.

| File | Read by code | Pending |
| --- | --- | --- |
| `budget.json`, `key_dates.json`, `campaign_calendar.json` | Yes | None |
| `guardrails.json` | Yes, for rule text only | The logic is hard-coded per rule |
| `org_approvals.json` | No | See above |
| `channels_comms.json` | No | Opt-in rates are not applied, so audience sizes and send costs are upper bounds; allowed hours are hard-coded |

Guardrails with no check anywhere in `src/`: R09, R18, R21, R26 (consent), R27, R28, R31 (DLT and WhatsApp
templates), R32. Guardrails checked only by the reviewer model, not by code: R13, R19, R33, R34. Flag-only for
the approver: R07, R11, R29, R30.

### Decision log

The log records every proposal, draft, approval (refusals included) and feedback entry. Still pending:

- A real timestamp: `at` is the fixed simulated time from `config/runtime.json`.
- Entries for `understand_offer`, `evaluate_candidates`, tool refusals, and who started a replay.
- A session or trace id that ties an entry to an agent Runtime session.

### People and decisions

- Check the 14 posters and at least 10 offer understandings.
- Decide the open questions in section 11: negative modelled ROI, the start-time rule and policy order, the
  approval and learning rules.
- Known limits carried forward: segment overlap is not removed, contact counts start at zero, the two A07
  plays have no draft template, and the pack does not define source tiers 1 to 4.

## 11. Open questions

- [x] Does `budget.json` use the pool name "Reactive play budget" for all three months? Yes.
- [x] Is there a gross margin figure in Economics? Yes: "Incremental margin assumption on promo visits", 30%. It is used for profit and ROI.
- [x] What are the columns of Segments, Regions_Stores and Metros? Members by segment; members and share by region; members by metro. Step 4 uses them.
- [x] Does anything depend on the `ingest.py` format? Nothing in `src/`, `scripts/` or `tests/`. It is retired.
- [ ] Where does the pack define Tier 1 to Tier 4 sources? Not found in any sheet beyond R08 and the trigger texts. The build treats a competitor's own email, SMS or WhatsApp as Tier 1.
- [x] Which Claude models and which AgentCore services are enabled in the sandbox? Opus, Sonnet and Haiku (as `us.` inference-profile ids), Gateway, Policy and Memory are all enabled; found while building orders 1-7. Models still run through OpenRouter for local, non-AWS runs.
- [ ] Should a negative modelled ROI change the choice, or only be flagged? (Step 9 result.)
- [ ] Does the team agree with the approval and learning rules listed under "Agent layer"?
- [ ] Does the team agree with the start-time rule and the policy order in "Done: steps 1 to 5"?
- [ ] What are the judging criteria?

## 12. Constraint harness: build log

December 10, 2026. Work packages WP1 to WP8 of the [constraints implementation guide](./Momentum%20Sense%20constraints%20implementation%20guide.md)
are built and tested **locally**. Nothing in this section has been deployed or run against the AWS account; the AWS
steps are listed at the end. Where sections 7 and 10 above say a constraint is not enforced, this section is the
current one for the local code.

### What was built

| # | Package | What now happens in code | Files |
| --- | --- | --- | --- |
| WP1 | Approval matrix from data | `build_json.py` writes `reference/rules/approval_matrix.json` from the second table in 1.7 Org_Approvals (3 cost tiers, 5 sign-off rows, turnarounds parsed). Tiers, role names and the agent's cost cap are read from it; nothing is a literal any more. The build fails on a cost row it cannot read | `scripts/build_json.py`, `decision_core.py`, `approval.py`, `tools.py` |
| WP2 | Sign-offs | `signoffs.required()` derives which other parties must sign (Legal, Brand and Inclusion, Finance, Operations, Compliance and Campaign Ops, Customer Care). `approval.sign_off()` records one, by a role allowed for that party only. `approve()` refuses approve and edit until all are signed. A template sign-off stores a hash of the copy and lapses if the copy changes | `signoffs.py` (new), `approval.py`, `run_offer.py`, `tools.py` |
| WP3 | Acknowledgements | R29, R30 and negative modelled ROI are returned as `acknowledge`. `approve()` refuses until the approver names each one; the names are stored on the approval and in the log | `decision_core.py`, `run_offer.py`, `approval.py` |
| WP4 | Turnaround | Each proposal stores `approval_due_at`, a `due_at` per sign-off and `latest_approval_at`. A sign-off that cannot finish before the first send blocks the action. The inbox works out `overdue` and `escalate_to` when a decision is read | `business_time.py` (new), `run_offer.py`, `tools.py`, `inbox_api.py` |
| WP5 | Reach, consent, holdout | The audience carries opted-in `reach` per channel, a 10% `holdout`, `send_size` and `consent_basis`. Size is capped at all active members. R26 blocks a messaging play with no consented reach. R07 is checked at approval. R05 hours are read per channel from `channels_comms.json` | `audience.py`, `decision_core.py`, `approval.py` |
| WP6 | Frequency cap inputs | A send to S01 counts against every segment. Other pending plays on the same segment within 7 days must be acknowledged (R04). Sends can be seeded from our own calendar, behind a setting that is off | `state.py`, `approval.py`, `audience.py`, `tools.py` |
| WP7 | Route and copy rules | T16, T17, T26 and T32 can never take a promotional action (R18, R13). No loyalty offer in reply to a price cut (R21). A09 needs a confirmed official alert (R19). Partner opt-in deadline (R27). Notice within 24 hours (R28). Copy checks for R13, R21, R28 and R34. The agent cannot state more confidence than the cap (R11). Evidence records a primary source (R09) | `decision_core.py`, `understand_offer.py`, `tools.py`, `drafts.py` |
| WP8 | Tests on the DynamoDB backend | Every state and approval test runs twice: on the local JSON store and on a DynamoDB table mocked by `moto`. Decisions carry a `version`; a save is refused if someone else wrote first | `tests/conftest.py` (new), `tests/test_harness.py` (new), `state.py` |

The inbox API has one new route, `POST /decisions/{offer_id}/signoffs/{signoff_id}`, and the approval route takes
`acknowledged`. The page (`web/app.js`) shows the sign-off checklist, tick boxes for the soft rules, due times and an
overdue marker. The agent's tool list is unchanged: six tools, with no tool for a sign-off or an acknowledgement.

From the command line:

```bash
.venv/bin/python src/approval.py CS01 sign finance_price --by "Finance" --role "Pricing and FP&A" --note "no price claim"
.venv/bin/python src/approval.py CS01 approve --by "Manager" --role "Loyalty Marketing Manager" --reason "fits the plan" --ack ROI
```

### Verification (local only)

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest -q` | 197 passed, 1 skipped (the skip is a DynamoDB-only test on its JSON run). 98 test functions; those using state run on both backends |
| The 31 decisions, before and after | Unchanged: same action, reason, cost, tier, start, audience size and draft status for every offer. Still 21 A00, 4 A06, 4 A12, 2 A07 and Rs 62,20,141; SB01 is still A06 at Rs 19,06,373 |
| `node --check web/app.js` | Parses. The page was **not** opened in a browser |
| `build_json.py` | Rebuilt `data/`. Only `approval_matrix.json` (new), `key_dates.json`, `config/runtime.json` and the manifest changed |

What the 10 recommended plays now need before approval:

| Offer | Action | Sign-offs | Soft rules to accept |
| --- | --- | --- | --- |
| SB01 | A06 | Brand and Inclusion; Compliance and Campaign Ops (templates) | ROI |
| CC03 | A06 | Compliance and Campaign Ops (templates) | R29, ROI |
| CH01 | A06 | Brand and Inclusion; Compliance and Campaign Ops (templates) | ROI |
| CS04 | A06 | Compliance and Campaign Ops (templates) | R29, ROI |
| TW03 | A12 | Brand and Inclusion; Finance (price) | ROI |
| CS01 | A12 | Finance (price) | ROI |
| CS02 | A12 | Brand and Inclusion; Finance (price) | ROI |
| CH03 | A12 | Finance (price) | R29, ROI |
| TW01, SB03 | A07 | None | None |

Plays that both message the same segment within 7 days of each other also need R04 acknowledged while both are pending.

**One bug found by running the old tests on DynamoDB for the first time.** `State.commit_budget` called without
budget rows treated the month's limit as zero on DynamoDB and refused every amount, while the local store accepted
it. The approval path always passes the rows, so no approval was affected. It now reads the budget sheet itself.

### Settings added, and what they would change

All three are in `config/runtime.json` and default to today's behaviour.

| Setting | Default | Measured effect if changed |
| --- | --- | --- |
| `costing.audience_basis` | `segment` (the README formula) | `reach`: total for the 10 plays falls from Rs 62,20,141 to Rs 48,64,273. `reach_less_holdout`: Rs 44,25,840. No action or tier changes in either case |
| `frequency.seed_from_calendar` | `false` | `true` seeds three sends (Festive Gifting to S11, Double Points Weekend and New Year Reset to S01). No action changes on the 31 offers |
| `business_hours` | 09:30 to 18:30, Monday to Friday | An assumption; the pack does not define the working day |

### Where the build differs from the guide

- **Not built: the R30 capacity formula.** The guide proposed expected extra visits over regional daily visits. The pack does not say what `lift_median_pct` is a lift of, so the old test (lift above 8% on a capacity day) is kept, now as an acknowledgement.
- **Not built: R33 (veg and non-veg mark) and R32 (ad disclosure) in code.** The pack does not say how the mark appears in text, and no paid-social copy is drafted. R33 stays with the reviewer model; R32 stays on the approver's checklist.
- **Added: a sign-off for an alternative can be recorded before an edit.** Without it an edit to an action with different sign-offs could never pass, because nothing could be signed until the edit had gone through.
- **The R04 overlap between pending plays is worked out when a decision is read or approved,** not stored, because it depends on the other decisions.
- **The turnaround block compares a sign-off's due time with the first send,** not with the first send less the lead time. An action's lead time already contains its review time (A05's 120 hours contain Legal's 72).
- **`reach` as a cost basis uses the largest opted-in reach among the action's channels.** It is still an upper bound across channels.
- **"4 business hours for P1 signals" is applied to every play in the Manager's tier.** The pack does not define P1.
- **`partner_agreement` is signed by Legal (Marketing counsel) for now.** The sheet has no partnerships role.
- **Christmas was added to `key_dates.json` as a cultural date (December 25),** because the approval matrix requires Brand and Inclusion review for it. This is why SB01, CH01, TW03 and CS02 need that sign-off.
- **The local store now re-reads `state.json` before saving a decision,** so a stale copy is refused there too, not only on DynamoDB.
- **Three optional fields were added to the understanding prompt** (`alert`, `optin_deadline`, `confirmed_at`). The 31 cached answers do not have them, which is treated as "not confirmed". No real model has been called with the new prompt.

### AWS-level harness: done, December 10 2026

All nine steps below were run against the sandbox account (479401384667, us-west-2) in a Claude Code session with
AWS credentials. Before running them, `moto` was found missing from `.venv` (declared in `requirements.txt` but
never installed), which had silently skipped all 43 DynamoDB-backend tests in WP8 (`.venv/bin/python -m pytest -q`
showed 155 passed, 43 skipped instead of the documented 197 passed, 1 skipped). Installing it
(`uv pip install -r requirements.txt`) restored the full run: 197 passed, 1 skipped, matching the doc exactly. This
is the gap WP8 exists to catch — the DynamoDB backend had been running untested since it was first written.

What was done, in order:

1. **S3 data.** `data/` was already built (no raw workbooks in this checkout); synced as-is. `approval_matrix.json` confirmed present.
2. **`ms-tools` redeployed.** Packaged with `signoffs.py` and `business_time.py` included; confirmed via direct invoke that `evaluate_candidates` on CS01 returns `required_signoffs: ["finance_price (Finance)"]` and `to_acknowledge: ["ROI"]`.
3. **`ms-inbox-api` redeployed** via `scripts/deploy_inbox.py`.
4. **Sign-off route added** — `scripts/deploy_inbox.py`'s `routes` list in `ensure_http_api` now includes `POST /decisions/{offer_id}/signoffs/{signoff_id}` (not just created by hand), so it survives future redeploys. Confirmed 7 routes.
5. **All six signing-role Cognito users created** (Marketing counsel, Creative director, Pricing and FP&A, Regional ops heads, Campaign Ops lead, Care lead). None existed before this pass. `custom:role` verified exact-match including the ampersand.
6. **DynamoDB reset and replayed.** Backed up 107 items to `table-backup.json` first (kept on the build machine and gitignored, not in the repository), then deleted all eight partitions and ran `/replay` as Director. All 31 offers came back with the exact documented distribution: 21 A00, 4 A06, 4 A12, 2 A07; SB01 reproduced as A06 at Rs 19,06,373, `pending_approval`.
7. **Full verification.** The 9-call CS01 sequence from the doc passed call for call (409 missing Finance sign-off, 403 wrong role signing, 403 wrong role approving, 409 missing acknowledgement, 200 approved). The CH01 template sign-off's validation (refuses with no `details`, succeeds with both template fields) was exercised via the equivalent SB01/CC03 template sign-offs. Unchanged-behaviour checks all held: Gateway `tools/list` still shows the same six tools; Policy still denies a `propose_action` above the cap with the same default-deny message; approving SB01 (Director tier, two sign-offs, two acknowledgements) and then trying CC03 produced `"Trigger T28 is in cooldown (7 days, last fired 10 Dec)"`, the same cooldown refusal as before.
8. **The page.** `web/` was already being served on port 8510 from an earlier session (confirmed serving the current build); reachable at `$WORKSHOP_URL/app/8510/`. Nobody clicked through it in this session — a browser is needed for that, see below.
9. **Policy and Runtime.** Confirmed unchanged, as the doc expected; the optional prompt update (mentioning sign-offs in `agent_prompt.py`) was not made.

Password resets were needed on two pre-existing demo accounts (`director-of-marketing.uma`, `loyalty-marketing-manager.santhosh`) to obtain tokens for replay and verification, since no passwords from earlier sessions were available; this was confirmed with the user before running. Generated passwords for all eight accounts touched in this pass are at `/tmp/ms-secrets/` on the build machine, not in the repo.

The original draft steps are kept below for reference; they are no longer "not done."

**What changes on AWS, and what does not.**

| Component | Change needed | Why |
| --- | --- | --- |
| S3 `data/` | Yes: three files | `approval_matrix.json` is new; `key_dates.json` and `config/runtime.json` changed |
| Lambda `ms-tools` | Yes: new code | Sign-offs and acknowledgements are attached when a play is proposed and drafted |
| Lambda `ms-inbox-api` | Yes: new code | Enforcement at approval, the sign-off route, due times |
| API Gateway `ms-inbox` | Yes: one route | Routes are listed one by one, so the new path is not reachable until it is added |
| Cognito pool `momentum-sense` | Yes: six users | Nobody holds a signing role today |
| DynamoDB `momentum-sense` | No schema change; old items need a decision | Same `pk`/`sk`; `DECISION` items gain a `version` attribute |
| AgentCore Gateway and target | No | The six tools and their input schemas are unchanged |
| AgentCore Policy | No | No tool added; the cap is still Rs 25,00,000 |
| AgentCore Runtime `momentum_sense` | No, unless the prompt should mention sign-offs | `main.py` and `agent_prompt.py` are unchanged |
| AgentCore Memory | No | Lessons are written as before |
| IAM `nxt-hack-app-role` | No | Same table, bucket and Lambda as before |

**Order matters.** Data first, then code, then the route and users, then checks. A Lambda copies `data/` from S3
once per cold start and keeps it; deploying new code forces a cold start, so data uploaded *before* the code is
picked up, and data uploaded *after* it may not be until the container is replaced.

#### Before starting

- AWS credentials for the sandbox account, region `us-west-2`, in the shell.
- `.env.agentcore` in the repo root (it holds `MS_BUCKET`, `MS_BUCKET_PREFIX`, `MS_TABLE`, `COGNITO_USER_POOL_ID`, `INBOX_CLIENT_ID`, `INBOX_API_ENDPOINT`). It is gitignored; copy it from the sandbox.
- `uv` on the path, and a `boto3` recent enough to know `bedrock-agentcore-control` (section 7, orders 3-4).
- This branch checked out, with `.venv/bin/python -m pytest -q` passing (197 passed, 1 skipped).

```bash
set -a; source .env.agentcore; set +a
aws sts get-caller-identity --query Account --output text      # expect the value of AWS_ACCOUNT_ID in .env.agentcore
```

#### Step 1. Upload the rule data to S3

The new code has **no fallback** for `reference/rules/approval_matrix.json`. If it is missing, every tier lookup
raises `FileNotFoundError`, and both Lambdas fail on the first request that needs a tier.

```bash
.venv/bin/python scripts/build_json.py                          # only if the workbooks changed; data/ is already built
aws s3 sync data/ "s3://$MS_BUCKET/$MS_BUCKET_PREFIX" --region us-west-2 \
  --exclude "state/*" --exclude "eval/*" --exclude ".DS_Store"
aws s3 ls "s3://$MS_BUCKET/${MS_BUCKET_PREFIX}reference/rules/"   # expect approval_matrix.json in the list
```

`MS_BUCKET_PREFIX` is `nxt24-innovators-momentum-sense/data/` in this sandbox (section 7, order 1); check that it
ends with a slash before running the sync. Do not sync `data/state/`: state lives in DynamoDB on AWS.

**Check:** `aws s3 cp "s3://$MS_BUCKET/${MS_BUCKET_PREFIX}reference/rules/approval_matrix.json" - | head -20` shows
the three cost tiers.

#### Step 2. Redeploy `ms-tools`

It has no deploy script. Package it as in the deployment guide's section 4; `cp src/*.py` picks up the two new
modules (`signoffs.py`, `business_time.py`).

```bash
rm -rf build/tools && mkdir -p build/tools && cp src/*.py lambda_tools.py build/tools/
uv pip install --python-platform aarch64-manylinux2014 --python-version 3.13 \
  --target build/tools --only-binary=:all: anthropic requests
(cd build/tools && zip -qr ../tools.zip .)
unzip -l build/tools.zip | grep -E "signoffs.py|business_time.py|approval.py"     # all three must be listed
aws lambda update-function-code --region us-west-2 --function-name ms-tools --zip-file fileb://build/tools.zip
aws lambda wait function-updated --region us-west-2 --function-name ms-tools
```

No environment variable changes. `MS_AGENT_COST_CAP_INR` is optional: if it is not set, the cap is now read from
the approval matrix (Rs 25,00,000), the same number as before.

**Check,** by direct invoke, on an offer that has no decision yet (or after step 6's reset):

```bash
aws lambda invoke --region us-west-2 --function-name ms-tools --cli-binary-format raw-in-base64-out \
  --payload '{"_tool":"understand_offer","offer_id":"CS01"}' out.json && head -c 400 out.json
aws lambda invoke --region us-west-2 --function-name ms-tools --cli-binary-format raw-in-base64-out \
  --payload '{"_tool":"evaluate_candidates","offer_id":"CS01"}' out.json && cat out.json
```

Expect each candidate to carry `required_signoffs` (for CS01's A12: `finance_price (Finance)`) and `to_acknowledge`
(`ROI`). An error mentioning `approval_matrix.json` means step 1 did not reach the prefix the Lambda reads.

#### Step 3. Redeploy `ms-inbox-api`

```bash
.venv/bin/python scripts/deploy_inbox.py
```

The script packages `src/*.py` with `bedrock-agentcore`, updates the code, and merges (does not replace) the
environment, so `MS_MEMORY_ID` survives. It leaves existing users' passwords alone. It now also adds the sign-off
route (step 4), but not the signing users (step 5).

**Check:** `aws lambda get-function-configuration --region us-west-2 --function-name ms-inbox-api --query LastModified`
shows the current time, and `GET /summary` (see step 7 for the token) returns `signer_roles` and
`waiting_on_signoffs` in its body.

#### Step 4. Add the sign-off route to the HTTP API

`deploy_inbox.py` creates routes from a fixed list and has no catch-all, so
`POST /decisions/{offer_id}/signoffs/{signoff_id}` returns 404 from API Gateway until it exists. The first way below was the one used, and the line is now in the script. Two ways:

*Either* add it to the list in `ensure_http_api` in [deploy_inbox.py](./scripts/deploy_inbox.py) and re-run the
script (existing routes are skipped, so only the new one is created):

```python
    routes = [("GET /decisions", True), ("GET /decisions/{offer_id}", True), ("POST /decisions/{offer_id}/approval", True),
              ("POST /decisions/{offer_id}/signoffs/{signoff_id}", True),          # new
              ("GET /log", True), ("GET /summary", True), ("POST /replay", True)]
```

*Or* create it by hand, reusing the existing integration and the `ms-cognito` authorizer:

```bash
API_ID=$(aws apigatewayv2 get-apis --region us-west-2 --query "Items[?Name=='ms-inbox'].ApiId" --output text)
AUTH_ID=$(aws apigatewayv2 get-authorizers --region us-west-2 --api-id $API_ID --query "Items[?Name=='ms-cognito'].AuthorizerId" --output text)
INTEG_ID=$(aws apigatewayv2 get-integrations --region us-west-2 --api-id $API_ID --query "Items[0].IntegrationId" --output text)
aws apigatewayv2 create-route --region us-west-2 --api-id $API_ID \
  --route-key 'POST /decisions/{offer_id}/signoffs/{signoff_id}' \
  --target "integrations/$INTEG_ID" --authorization-type JWT --authorizer-id $AUTH_ID
```

The `$default` stage auto-deploys, so no deployment call is needed. CORS already allows `POST` and the
`authorization` and `content-type` headers.

**Check:** `aws apigatewayv2 get-routes --region us-west-2 --api-id $API_ID --query "Items[].RouteKey"` lists seven routes.

#### Step 5. Create a Cognito user for each signing role

The API reads the role from the `custom:role` claim and compares it with the exact strings in
`signoffs.PARTY_ROLES`. `deploy_inbox.py` creates only the three cost approvers. Until these users exist **nobody
can sign, so no play that needs a sign-off can be approved** (8 of the 10 recommended plays).

| Username (suggested) | `custom:role` (exact) | Signs |
| --- | --- | --- |
| `marketing-counsel.demo` | `Marketing counsel` | Legal terms, partner agreement |
| `creative-director.demo` | `Creative director` | Brand and Inclusion review |
| `pricing-fpa.demo` | `Pricing and FP&A` | Price communications, top-tier co-sign |
| `regional-ops-heads.demo` | `Regional ops heads` | Operational notices |
| `campaign-ops-lead.demo` | `Campaign Ops lead` | DLT and WhatsApp templates |
| `care-lead.demo` | `Care lead` | Goodwill points |

```bash
POOL=$COGNITO_USER_POOL_ID
create_signer () {   # username, role
  PW="$(openssl rand -base64 12)!1Aa"
  aws cognito-idp admin-create-user --region us-west-2 --user-pool-id $POOL --username "$1" --message-action SUPPRESS \
    --user-attributes Name=custom:role,Value="$2" Name=email,Value="$1@example.invalid" Name=email_verified,Value=true
  aws cognito-idp admin-set-user-password --region us-west-2 --user-pool-id $POOL --username "$1" --password "$PW" --permanent
  echo "$1  $PW"    # shown once; do not write it to a file in the repo
}
create_signer marketing-counsel.demo   "Marketing counsel"
create_signer creative-director.demo   "Creative director"
create_signer pricing-fpa.demo         "Pricing and FP&A"
create_signer regional-ops-heads.demo  "Regional ops heads"
create_signer campaign-ops-lead.demo   "Campaign Ops lead"
create_signer care-lead.demo           "Care lead"
```

Keep to the rule from the earlier review (section 7): a password is generated once, shown once, and never committed.
For the demo it is enough to create the three roles the current plays need: Creative director, Pricing and FP&A,
and Campaign Ops lead.

**Check:** `aws cognito-idp admin-get-user --region us-west-2 --user-pool-id $POOL --username pricing-fpa.demo`
shows `custom:role` with the exact string, ampersand included.

#### Step 6. Decide what to do with the decisions already in DynamoDB

The 31 `DECISION` items were written by the old code: no `version` attribute, no `signoffs`, no `acknowledge`. The
new code handles them without a migration:

- A decision with no `version` is accepted on its first save and gets `version: 1`.
- A pending decision with no `signoffs` or `acknowledge` has them worked out when it is read or approved, so an old pending play cannot be approved without them.
- Approved, rejected and logged decisions are not touched. SB01 (approved) and TW03 (rejected) keep their history.

For a clean demo a reset is simpler, because old pending plays have no due times and their drafts were made before
template sign-offs existed. To reset, delete the items of each partition and replay:

```bash
for PK in DECISION WORK SEND TRIGGER BUDGET LESSON LOG REPLAY; do
  aws dynamodb query --region us-west-2 --table-name $MS_TABLE --key-condition-expression "pk = :p" \
    --expression-attribute-values "{\":p\":{\"S\":\"$PK\"}}" --projection-expression "pk, sk" --output json \
  | .venv/bin/python -c "import sys, json, subprocess
for i in json.load(sys.stdin)['Items']:
    subprocess.run(['aws','dynamodb','delete-item','--region','us-west-2','--table-name','$MS_TABLE','--key',json.dumps(i)], check=True)"
done
```

**This deletes the approval history and the decision log.** It also clears the old `LOG` items and stale
`REPLAY`/`LOCK` item listed as pending in section 10. Export the table first if the history matters:
`aws dynamodb scan --region us-west-2 --table-name $MS_TABLE > table-backup.json`. Then run the agent on all 31
offers (section 10, AWS item 2), through `/replay` as a Director or by invoking the Runtime agent per offer.

#### Step 7. Verify end to end against the deployed API

Get an ID token per role (the `ms-inbox` client allows `ADMIN_USER_PASSWORD_AUTH`; the JWT authorizer's audience is
that client, so the **ID** token is the one to send):

```bash
token () {   # username, password
  aws cognito-idp admin-initiate-auth --region us-west-2 --user-pool-id $POOL --client-id $INBOX_CLIENT_ID \
    --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters USERNAME="$1",PASSWORD="$2" \
    --query AuthenticationResult.IdToken --output text
}
MGR=$(token loyalty-marketing-manager.santhosh '<password>')
FIN=$(token pricing-fpa.demo '<password>')
API=$INBOX_API_ENDPOINT
post () { curl -s -w "\n%{http_code}\n" -X POST "$API$2" -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "$3"; }
```

Run these in order on CS01 (A12, Rs 1,55,500, Manager tier, needs Finance, soft rule ROI). Each line is one
deterministic check; the local tests assert the same sequence (`test_inbox_routes_enforce_signoffs_acknowledgements_and_roles`).

| # | Call | Expect |
| --- | --- | --- |
| 1 | `curl -s "$API/summary" -H "Authorization: Bearer $MGR"` | 200; `waiting_on_signoffs` contains CS01; `signer_roles` lists six roles |
| 2 | `curl -s "$API/decisions/CS01" -H "Authorization: Bearer $MGR"` | 200; `signoffs[0].id` is `finance_price`, status `pending`; `acknowledge[0].rule` is `ROI`; `approval_due_at` set |
| 3 | `post $MGR /decisions/CS01/approval '{"outcome":"approve","reason":"fits","acknowledged":["ROI"]}'` | 409, "R17: Finance sign-off not recorded" |
| 4 | `post $MGR /decisions/CS01/signoffs/finance_price '{"outcome":"sign","note":"ok"}'` | 403: a cost approver has no signing role |
| 5 | `post $FIN /decisions/CS01/signoffs/finance_price '{"outcome":"sign","note":"no price claim in the copy"}'` | 200; the sign-off is `signed` by `pricing-fpa.demo` |
| 6 | `post $FIN /decisions/CS01/approval '{"outcome":"approve","reason":"fits","acknowledged":["ROI"]}'` | 403: a signer cannot approve |
| 7 | `post $MGR /decisions/CS01/approval '{"outcome":"approve","reason":"fits"}'` | 409, "ROI: not acknowledged" |
| 8 | `post $MGR /decisions/CS01/approval '{"outcome":"approve","reason":"fits","acknowledged":["ROI"]}'` | 200; status `approved`; `approval.acknowledged` is `["ROI"]` |
| 9 | `curl -s "$API/log" -H "Authorization: Bearer $MGR"` | The `signoff` and `approval` entries above, refusals included |

Then the template sign-off, on CH01 (A06, Manager tier), as `campaign-ops-lead.demo`: a `sign` with no `details` is
refused with "R31: give dlt_template_id and whatsapp_template"; with
`{"outcome":"sign","note":"registered","details":{"dlt_template_id":"<id>","whatsapp_template":"<name>"}}` it succeeds.

Also confirm the things that must **not** have changed:

- Through the Gateway, `tools/list` still shows six tools (`ms___list_new_offers` … `ms___create_draft`), and a `propose_action` with `cost_inr` above 2,500,000 is still denied by Policy.
- SB01 through the Runtime agent, on a reset table, still gives A06 at Rs 19,06,373, `pending_approval`.
- The cooldown check from section 7 still holds: approve SB01 (after its two sign-offs and its acknowledgements), then CC03 is refused by the T28 cooldown.

#### Step 8. The page

Run the page (`npm install && npm run dev` in `frontend/`, with `frontend/.env.local` in place; it replaced `web/`) and click through the
parts that have never been rendered in a browser:

- A pending card shows "Sign-offs by other parties" with party, rule, status and due time.
- Signed in as a cost approver: Approve is disabled while a sign-off is pending, with the list of who is awaited; Reject stays enabled.
- Signed in as a signing role: the Sign and Decline buttons appear only on that party's sign-off; the template sign-off shows the two template fields.
- The soft rules appear as tick boxes; approving without ticking them shows the server's refusal under the buttons.
- An overdue card shows the marker and the role to escalate to.

#### Step 9. AgentCore Policy and Runtime

Nothing to deploy. Two things to know:

- The Policy's `when { context.input.cost_inr <= 2500000 }` clause is a number typed into the policy. The code now reads its cap from the sheet. If the top threshold in Org_Approvals ever changes, update the policy by hand in the same change, or the two limits will disagree. Policy is default-deny, so the stricter of the two always wins.
- `evaluate_candidates` now returns `required_signoffs` and `to_acknowledge` for each candidate. The agent's prompt does not mention them. To have the justification name the awaited parties, add a line to `SYSTEM` in `agent_prompt.py` and `src/agent.py`, re-zip and call `update_agent_runtime` (deployment guide, section 6). Optional.

#### If something goes wrong

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| 500 with `approval_matrix.json` in the message | Step 1 was skipped, or went to the wrong prefix | Sync again; then force a cold start by re-running the code deploy |
| 404 `Not Found` from API Gateway on the sign-off path | Step 4 not done | Add the route |
| 403 "no role that may record a sign-off" | The user's `custom:role` is not an exact signing role string | Fix the attribute (step 5) and sign in again for a new token |
| 409 "was changed by someone else; reload it and try again" | Two people saved the same decision at once | Expected; reload the card and repeat |
| Every play shows a sign-off nobody can clear | Step 5 not done | Create the signing users |
| Old pending cards show no due time | Decisions proposed by the old code | Reset and replay (step 6) |

**Rollback.** Check out the commit before this build, repackage `ms-tools` and re-run `deploy_inbox.py`. The extra
file in S3, the extra route and the extra users are harmless to the old code. Decisions saved by the new code
carry extra fields the old code ignores.

#### Still not covered on AWS after these steps

- **Real time.** Due times are counted from the simulated date in `config/runtime.json`, so `overdue` only changes when that file does. A live system needs real proposal times and a scheduler (for example EventBridge Scheduler, one entry per pending decision at `approval_due_at`) to write an escalation entry and notify the next role. This is the same pending item as the real timestamp in the decision log (section 10).
- **Conditional writes on a real table.** The `version` check on `DECISION` items and the budget condition were tested against `moto` only. Step 7 exercises the happy path; a true race needs two concurrent calls.
- **Signing users in the deploy script.** The sign-off route (step 4) is now in `deploy_inbox.py`; creating the six signing users (step 5) is still manual.
- **Hardening** from section 10 is unchanged: open CORS, one shared role, and the new signing accounts are demo accounts.

### Still open after this build

- The questions in section 6 of the constraints guide: cost basis, business hours, who signs a partner agreement, fasting days, the meaning of P1, who may sign for each party, whether a declined sign-off can be overridden, and the calendar seed.
- Per-member consent at send time, real DLT template ids, images and packaging, and stock levels stay outside the system.
- The overview document's sections B5, B7 and B10 describe the code before this build and need the same update.

## 13. Live feed: build log

Added December 10, 2026. **Built and tested locally with a real model. Not deployed to AWS.** Until this section the system read only the supplied data pack. It can now also read real competitor posts and headlines, one at a time, when a person asks.

### What it does

1. The inbox has a **Live Feed** tab. It lists the five latest Instagram posts of each competitor and the five latest Google News headlines per brand, newest first.
2. An approver presses **Run agent** on one item. Nothing runs without that press.
3. The item becomes an offer (`LIVE-<brand code>-<n>`, for example `LIVE-SB-01`) and goes through the same six tools, rules, policy and approval as a pack offer.
4. While the agent works, the row shows each tool call as it starts and finishes, with its time and a one-line result.
5. The row then shows the decision: play or no action, the justification, audience, cost breakdown, modelled revenue, profit and ROI, and the candidates that were costed and not chosen. A link opens the full decision card to approve.

### What was built

| File | Change |
| --- | --- |
| [live_feed.py](./src/live_feed.py) (new) | `instagram()` reads the Instagram Business Discovery API; `news()` reads the Google News RSS search feed; `feed()` merges both and caches for 60 seconds; `make_offer()` turns one feed row into an offer and a signal in the pack's shapes |
| [state.py](./src/state.py) | `save_live()` and `live()` store live offers in state (`pk=LIVE` on DynamoDB, a `live` key in `state.json`). `save_work()` also keeps the agent's step trail |
| [understand_offer.py](./src/understand_offer.py) | `gather()` and `understand()` accept live offers. Evidence tiers: a brand's own Instagram account is Tier 1, a news report is Tier 2. A live offer is never cached under `data/signals/understanding/`. One line added to the prompt: material that is not about an offer, product, store or loyalty change is low relevance |
| [tools.py](./src/tools.py) | The toolbox includes live offers. `call()` records every tool call as a step (`running`, then `done` or `refused`) with a result line worked out in code |
| [inbox_api.py](./src/inbox_api.py) | `GET /feed` and `POST /feed/run` on both the Lambda handler and the local server. Decision lists and evidence include live offers |
| [deploy_inbox.py](./scripts/deploy_inbox.py) | Adds the two routes and passes `IG_ACCESS_TOKEN` to the Lambda when it is in `.env.agentcore`. Not run |
| [App.jsx](./frontend/src/App.jsx), [radarApi.js](./frontend/src/services/radarApi.js), [DecisionModal.jsx](./frontend/src/components/DecisionModal.jsx) | The Live Feed tab, the Run agent button, the step trail, the decision panel, and a source link on each evidence item |
| [test_live_feed.py](./tests/test_live_feed.py) (new) | Six tests, no network and no model |

### Added after the first browser check (December 11)

- **A failed read can be run again.** When the model does not answer, a live item gets no decision. The row shows the failure in red and a "Run agent again" button. Before this, the fixed-order fallback recorded a final "needs review" decision that could not be retried.
- **Suggested next step.** The understanding model returns one sentence of advice on what to watch or check next (`next_step`, stored as `suggestion` on the decision). The row shows it under the justification, labelled as the model's advice and not a costed play. It never names an action or a cost.
- **Off-brand news is left out.** Google's search also returns articles that do not name the brand. Only headlines that name the competitor are kept, and the five newest of those are shown.
- **Tests.** 212 passed, 1 skipped.
- **Live check.** The Pizza Hut Singapore headline returned under "Third Wave Coffee" was run: T27, A00, reason `evidence`, with the suggestion to treat it as a mis-tagged item.

### Decisions taken

| Question | Decision | Reason |
| --- | --- | --- |
| Is a brand's own Instagram account Tier 1? | Yes | T28 names "competitor message or page" as Tier 1. Agreed by the product owner on December 10 |
| What tier is a news headline? | Tier 2 | R08. One Tier 2 report with no attribution cannot trigger an action, so a single headline is logged as T27 and never becomes a play |
| Who decides which items the agent reads? | A person, with a button | Predictable in a demo and keeps a person in control. Only 6 of the 25 sample Starbucks posts were offers |
| Is there a mode switch between pack data and live data? | No | Live offers sit beside the pack offers in the same state and the same inbox |
| What is the audience of a live offer? | National | A national account or a news report is not tied to a seed account's city, so `metros` is empty |
| Is the step trail the model's reasoning? | No | Each line is written by code from the tool's result. The page labels it "Agent steps" |

### Verification

- **Tests.** 210 passed, 1 skipped (204 before, plus the six new ones).
- **Frontend.** `npm run lint` and `npm run build` pass. Nobody has opened the tab in a browser yet.
- **Live run, December 10.** The local server, a real Instagram token and the OpenRouter model. Each item took 15 to 21 seconds.

| Item | Source | Trigger | Outcome |
| --- | --- | --- | --- |
| Starbucks "Signature Irish range" | Instagram | T22 | A07 Menu spotlight, Rs 4,60,000, modelled ROI +56.3%, profit Rs 2,58,980, pending approval |
| Third Wave "Classics at Rs 99" | Instagram | T21 | A00, low relevance (delivery-only weekday morning deal) |
| Cafe Coffee Day "Cold Brew with Protein Foam" | Instagram | T22 | A00, low relevance; A07 was costed at +56.3% |
| Chai Sutta Bar opening in Keonjhar | Instagram | T04 | A00, low relevance |
| Cafe Coffee Day Supreme Court case | News | T17 | A00; brand-risk topic |
| "Third Wave targets students with weekday offer" | News | T27 | A00; one news report does not meet R08 |

These outcomes depend on a live model. Run an item several times in rehearsal before relying on it on stage.

### Settings

| Setting | Where | Meaning |
| --- | --- | --- |
| `IG_ACCESS_TOKEN` | `.env` (git-ignored) | The Instagram token. It stays on the server and is never sent to the browser |
| `IG_USER_ID` | `.env`, optional | The Instagram professional account that makes the lookups; found from the token when not set |
| `SOURCES` | `live_feed.py` | Brand, Instagram username and news query. Zepto Cafe has no Instagram account of its own, so it appears in news only |

### Known limits

- **One item at a time locally.** The agent runs as a second process that rewrites the whole `state.json`. The buttons are disabled while one item is being read. DynamoDB has no such limit.
- **Text only.** The post's image or video is not read.
- **One item is one offer.** Posts about the same offer are not grouped, so R09 is not applied to live items.
- **News is noisy.** A "Third Wave Coffee" query returned a Pizza Hut Singapore headline. Such rows are marked, not removed; the agent logged that one as no action.
- **The clock.** `now` in `config/runtime.json` is still December 10, 2026. On any later day it must be moved to the real date before live items are read.
- **The token is over-scoped.** It carries ad management, page messaging and lead permissions. Replace it with a read-only token after the demo.
- **The Instagram usernames were guessed** and five of six resolved. Confirm they are the official accounts.

### AWS steps still to do

1. Add `IG_ACCESS_TOKEN` to `.env.agentcore` and run `scripts/deploy_inbox.py` (new routes, token, new code).
2. Redeploy the `ms-tools` Lambda. Without the new code the agent's tools cannot see a live offer.
3. Check that both Lambdas can reach `graph.facebook.com` and `news.google.com`.
4. Run one item through the deployed inbox. The DynamoDB path for live offers (`pk=LIVE`) has no test yet; add it to the `box` fixture runs.

### Pull request 6 compared

[Pull request 6](https://github.com/nxt24bengaluruinnovators/momentum-sense/pull/6) ("live api connection") solves the same problem a different way: seven source adapters, automatic grouping of signals into offers, and replay, hybrid and live modes served from copies of `data/`. It branches from the first merge and does not touch the current inbox or frontend. It is not merged. The mode switching and its separate console are not wanted. Parts worth porting into `live_feed.py` later:

| Part | File in the pull request | What it would add here |
| --- | --- | --- |
| Signal grouping | `src/sources/grouping.py` | Several posts about one offer become one offer (R09), with number conflicts recorded for T30 |
| R08 quarantine | `src/sources/grouping.py` | A group of only unverified user posts is held back |
| Brand and metro matching | `src/sources/normalize.py`, `domain.py` | A brand filter for news, and metros from the text so the audience is not always national |
| Image reading | `src/sources/media.py` | The image of a post read by the vision model as a poster |
| Email source | `src/sources/adapters/gmail_imap.py` | A real seed mailbox; mail from a competitor's domain is Tier 1 |
| Careful HTTP | `src/sources/base.py` | Retries with backoff, a size cap, no secrets in errors |

## Bottom line

**Completed:** all 12 steps / 7 orders. Steps 1 to 9 and 11 locally; step 10 (AWS: DynamoDB, the tool Lambda,
Gateway, Policy in `ENFORCE`, the Strands agent on Runtime) and step 12 (the inbox: `ms-inbox-api` behind a
Cognito-authorized API Gateway, and the `web/` page) are deployed and verified against the real AWS resources;
Memory (order 7) is wired in as a side channel for lessons. The constraint harness (section 12: sign-offs,
acknowledgements, turnaround, reach and holdout, route and copy rules) is built, tested locally on both state
backends (197 passed, 1 skipped, once `moto` was actually installed), **and now deployed to AWS** — data, both
Lambdas, the sign-off route and all six signing users are live, the table was reset and replayed, and the 9-call
verification sequence plus the unchanged-behaviour checks (Gateway tool list, Policy cap, T28 cooldown) all passed.
31 offers decided (10 plays, 21 A00), with SB01 now actually approved through two sign-offs and two
acknowledgements, and CC03 blocked by the cooldown exactly as designed.

**Added after that (section 13):** a live feed of real Instagram posts and news headlines, read by the agent one item
at a time when an approver presses Run agent. Built and run locally with a real model (210 tests pass); not deployed.

**Waiting on people:** a full real-model run over all 31 offers (step 3b, Build team with the Insights lead);
checking the 14 posters and at least 10 understandings (Insights lead); the business decisions in section A6
of the overview (Director of Marketing, Pricing and FP&A, Marketing counsel); clicking through `web/` in an
actual browser (Build team, Loyalty Marketing Manager, Director of Marketing) — the page is live at
`$WORKSHOP_URL/app/8510/`, but nobody clicked through the sign-off checklist, the ticked soft rules or the
overdue marker in this session.

**Next:** click through `web/` per step 8 of section 12 (credentials are in `/tmp/ms-secrets/` on the build
machine); add the sign-off route and signing users to `deploy_inbox.py` itself (currently the route is in the
script, but user creation in step 5 is still manual); wire real proposal times and a scheduler for `overdue`;
a full real-model run over all 31 offers; then the remaining hardening and housekeeping items in section 10.
