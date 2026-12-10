# Momentum Sense: business and technical overview

Status as of December 10, 2026, 18:00 IST. Based on the [implementation progress](./Momentum%20Sense%20implementation%20progress.md) and the [plan and architecture](./Momentum%20Sense%20plan%20and%20architecture.md).

This document explains Momentum Sense in two parts. **Part A** is for business readers: what problem it solves, what it decides, what it has found so far and what people need to decide. **Part B** is for technical readers: the architecture, the decision flow, the components and the data contract. **Part C** walks through real examples from the data pack. Diagrams use Mermaid and render in GitHub and in VS Code's Markdown preview.

---

## Part A. Business view

### A1. The problem

Roast Republic, an Indian coffee chain with the Republic Club loyalty programme, receives a steady stream of competitor promotions: Starbucks doubles its Stars on Christmas Eve, Chaayos runs buy-2-get-1 on chai, Third Wave cuts Rs 100 off app orders. For each one a marketer has to decide, quickly and within budget, whether to respond and how.

Today that decision is made by hand. It is slow, inconsistent between people, and easy to get wrong: a response can overspend, clash with a campaign we are already running, message customers too often, or break a brand rule such as "we never match a competitor's discount".

### A2. What Momentum Sense does

Momentum Sense is a **decision inbox**. For every competitor offer it:

1. Collects all the evidence (emails, SMS, WhatsApp messages, posters) and treats repeats of the same offer as one signal.
2. Works out what the competitor is doing and which of the 32 approved triggers it matches.
3. Picks a response from the approved action library, or recommends **doing nothing** and says why.
4. Prices the response, checks it against budget, calendar and brand rules, and names who must approve it.
5. Drafts the customer message, checks it, and **holds it until a person approves**.
6. Records every approval, edit or rejection with a reason, and learns from it.

```mermaid
flowchart LR
    A["Competitor offers<br/>email, SMS, WhatsApp, posters"] --> B["Momentum Sense<br/>understands, prices, checks"]
    B --> C{"Recommendation"}
    C -->|"Act"| D["Costed play + held draft"]
    C -->|"Do nothing"| E["Logged with reason, Rs 0"]
    D --> F["Marketer: approve, edit or reject<br/>(reason required)"]
    F --> G["Decision log + lessons"]
    E --> G
    G -.->|"next round"| B
```

**The one-line pitch:** anyone can ask an AI what a competitor is doing; Momentum Sense decides what the brand is *allowed* to do about it, shows why, and waits for sign-off.

### A3. Why it can be trusted

| Concern | How it is handled |
| --- | --- |
| "Will the AI overspend?" | Costs and budget checks run in ordinary code, not in the AI. The AI cannot change a price or skip a check. |
| "Will it invent a campaign?" | It can only choose from the approved action library (A00 to A17). |
| "Will it send something by itself?" | No. There is no send or approve tool. Only a named person can approve. |
| "Will it break brand rules?" | Every draft is checked in code (competitor names, the confidential January 11 price revision, metro claims) and then by a second, independent AI reviewer. |
| "Will it react to everything?" | Doing nothing is a normal, justified outcome. In the first run, 21 of 31 offers were answered "do nothing". |
| "Can we see why?" | Every recommendation shows evidence, trigger, cost breakdown, rule checks, approver and a modelled return, clearly labelled as an estimate. |

### A4. Who does what

| Role | Responsibility |
| --- | --- |
| AI models | Read posters, understand offers, match triggers, write the explanation and draft copy, review drafts |
| Code (rules engine) | Costing, budget, calendar, contact limits, cooldowns, approval routing, the final choice of action |
| Loyalty Marketing Manager | Approves plays under Rs 5,00,000 |
| Director of Marketing | Approves Rs 5,00,000 to Rs 25,00,000 |
| VP Marketing and Finance | Approves above Rs 25,00,000 (these are flagged `needs_review`) |

A higher role may approve a lower tier.

### A5. Results of the first full run

All 31 competitor offers in the data pack were processed end to end.

| Outcome | Offers |
| --- | ---: |
| Do nothing: one of our own campaigns already covers it | 17 |
| Do nothing: low relevance | 4 |
| Value reassurance messaging (A12) | 4 |
| Daypart points boost (A06) | 4 |
| Menu spotlight (A07) | 2 |
| **Total** | **31** |

The 10 recommended plays cost **Rs 62.2 lakh against Rs 70 lakh** left in December's reactive budget. Budget is only deducted when a play is approved.

**Three business findings:**

1. **Our own calendar answers most competitor moves.** 17 of 31 offers fall inside a campaign we already run or have planned (Festive Gifting, Double Points Weekend, New Year Reset, Lohri, Republic Day, Valentine's Day). Reacting again would waste budget and over-message customers.
2. **We never match a discount.** Every competitor price cut gets value messaging (A12), never a counter-offer, as the brand rules require.
3. **Most loyalty responses do not pay back inside their own window.** With the pack's 30% incremental margin, a play needs Rs 3.33 of revenue per rupee spent to break even. Only 13 of 52 past reactive plays managed that. The points boost (A06) chosen for the two largest plays has a median of Rs 1.99, so its modelled return is about -47%. Menu spotlights (A07) are positive at about +56%.

| Plays | Cost each | Modelled ROI (low / mid / high) |
| --- | --- | --- |
| A07 menu spotlight, 2 plays | Rs 4.6 lakh | 55% / 56% / 223% |
| A12 value reassurance, 4 plays | Rs 1.4 to 2.0 lakh | -61% / -8% / 47% |
| A06 points boost, 4 plays | Rs 2.6 to 24.6 lakh | -83% / -47% / -31% |
| **All 10 plays, net profit** | | **Rs -30.8 lakh / -17.3 lakh / +6.9 lakh** |

"Negative" here means "does not pay back in its own window". The history has no measure of customers kept from switching to a competitor, which is the real purpose of a defensive play.

### A6. Decisions needed from the business

- [ ] **Negative ROI.** Keep the triggers' default actions and show a warning (current behaviour), or prefer a candidate with positive modelled ROI?
- [ ] **Start time.** A play starts on the competitor's first day at 10:00, not as early as possible. Agree?
- [ ] **Approval rules.** Higher roles may approve lower tiers; an approval re-checks budget and limits; a cooldown starts at approval; after a rejection the alternative action goes first. Agree?
- [ ] **Source tiers.** The pack does not define Tier 1 to Tier 4. We treat a competitor's own email, SMS or WhatsApp as Tier 1. Agree?
- [ ] **Human checks.** Someone must check the 14 poster readings and at least 10 offer understandings.

### A7. Where we are

```mermaid
flowchart LR
    classDef done fill:#d4edda,stroke:#2e7d32,color:#1b5e20
    classDef partial fill:#fff3cd,stroke:#b7950b,color:#7d6608
    classDef todo fill:#f8d7da,stroke:#c62828,color:#7f1d1d
    S1["1-5 Intake, posters,<br/>understanding, audience,<br/>end-to-end decisions"]:::done
    S6["6-9, 11 State, approval,<br/>drafts, evaluation,<br/>learning"]:::done
    S3b["3b First real<br/>model run"]:::partial
    S10["10 AWS deployment<br/>(local agent built)"]:::partial
    S12["12 Web inbox<br/>(design exists)"]:::todo
    S1 --> S6 --> S3b --> S10 --> S12
```

| Area | Status |
| --- | --- |
| Decision logic, rules, costing, approval, drafts, learning | Built and tested locally (84 tests pass) |
| AI model calls | Code ready; waiting for an OpenRouter key. Current answers were produced by Claude in a Claude Code session and are labelled as such |
| AWS deployment | Not started; local stand-ins exist for every service |
| Web inbox | Design exists; not built. Approvals run from the command line |

---

## Part B. Technical view

### B1. Design principles

1. **Code where there is an exact answer.** Costing, guardrails, approval routing, time windows, audience sizing, send timing and the choice of action are Python.
2. **Models only for judgement and language.** Reading posters, understanding offers, matching triggers, explaining, drafting, reviewing and choosing the next tool.
3. **Rules enforced outside the model.** A model never chooses the action and has no approval tool.
4. **Decide once per offer, not per message.** 66 messages become 31 offers (guardrail R09).
5. **Supplied data only.** No live scraping, no vector store, no training.

### B2. Target architecture (AWS)

```mermaid
flowchart TB
    subgraph UI["Interface"]
        INBOX["Web decision inbox"]
        COG["Amazon Cognito"]
        APIGW["API Gateway<br/>approval endpoint"]
    end

    subgraph AGENT["Agent layer"]
        RT["Strands agent on<br/>AgentCore Runtime"]
        MEM["AgentCore Memory<br/>(lessons)"]
        OBS["AgentCore Observability<br/>+ Evaluations"]
    end

    subgraph TOOLS["Tool layer"]
        GW["AgentCore Gateway"]
        POL["AgentCore Policy<br/>cost cap, no approval access"]
        L1["Lambda: get_offer"]
        L2["Lambda: understand_offer"]
        L3["Lambda: evaluate_candidates"]
        L4["Lambda: propose_action"]
        L5["Lambda: create_draft"]
        L6["Lambda: log_decision"]
    end

    subgraph MODELS["Models"]
        BR["Amazon Bedrock<br/>Claude Sonnet / Opus / Haiku"]
    end

    subgraph DATA["Data and state"]
        S3[("Amazon S3<br/>sheets as JSON, posters")]
        DDB[("DynamoDB<br/>budget, sends, cooldowns,<br/>decisions, log")]
    end

    INBOX --> COG --> APIGW
    APIGW -->|"approve / edit / reject"| DDB
    INBOX -->|"read decisions"| DDB
    RT --> GW
    GW --- POL
    GW --> L1 & L2 & L3 & L4 & L5 & L6
    RT <--> MEM
    RT --> OBS
    RT --> BR
    L2 --> BR
    L5 --> BR
    L1 & L2 & L3 --> S3
    L3 & L4 & L5 & L6 --> DDB
```

### B3. Current local implementation

Every AWS component has a local stand-in, so the system runs end to end on a laptop today.

```mermaid
flowchart LR
    subgraph IN["Ingestion"]
        XL["3 workbooks<br/>+ 14 posters"] --> BJ["scripts/build_json.py"]
        BJ --> DATA[("data/<br/>45 JSON files")]
        EP["scripts/extract_posters.py"] --> DATA
    end
    subgraph CORE["Decision"]
        AG["src/agent.py<br/>loop"] --> TL["src/tools.py<br/>6 tools + limits"]
        TL --> UO["understand_offer.py"]
        TL --> RO["run_offer.py<br/>decide()"]
        RO --> DC["decision_core.py<br/>cost, checks, policy"]
        RO --> AU["audience.py"]
        TL --> DR["drafts.py"]
    end
    subgraph ST["State and review"]
        SJ[("data/state/<br/>state.json + log")]
        AP["approval.py<br/>(person, CLI)"]
        EV["evaluate.py"]
    end
    LLM["llm.py<br/>OpenRouter or Bedrock"]
    DATA --> TL
    UO --> LLM
    DR --> LLM
    AG --> LLM
    TL --> SJ
    AP --> SJ
    EV --> SJ
```

| Planned AWS component | Local stand-in | Remaining work |
| --- | --- | --- |
| S3 | `data/` | `aws s3 sync` |
| Bedrock | OpenRouter via `llm.py` | Set `MS_PROVIDER=bedrock` |
| Strands on AgentCore Runtime | `agent.py` | Port prompt and loop to Strands |
| Gateway + Lambda tools | `tools.py` | Wrap each function as a Lambda target |
| AgentCore Policy | Checks inside `propose_action` | Cost cap; deny approval endpoint |
| DynamoDB | `state.json` | Same functions over a table |
| AgentCore Memory | `lessons` in state | Store and retrieve lessons |
| Observability / Evaluations | `evaluate.py`, decision log | Traces |
| Cognito, API Gateway, inbox | `approval.py` CLI | Step 12 |

### B4. The decision flow

Green boxes are code; blue boxes are models; the orange box is a person.

```mermaid
flowchart TB
    classDef code fill:#e8f5e9,stroke:#2e7d32
    classDef model fill:#e3f2fd,stroke:#1565c0
    classDef human fill:#fff3e0,stroke:#e65100

    M["66 messages"]:::code --> G["Group by offer_id → 31 offers"]:::code
    G --> P["Read poster<br/>(vision model)"]:::model
    P --> U["Understand offer,<br/>match 1 of 32 triggers<br/>(reason model)"]:::model
    U --> C1["Conflict check (T30)<br/>Evidence check (R08)<br/>Trigger time window"]:::code
    C1 --> C2["Covered by our own calendar?"]:::code
    C2 --> SL["Shortlist:<br/>default, alternative, A00"]:::code
    SL --> AS["Audience size"]:::code
    AS --> STT["Start time<br/>(lead time, send windows, freezes)"]:::code
    STT --> CO["Cost: low / mid / high"]:::code
    CO --> CK["Constraint checks with state<br/>budget, 2-per-7-days, cooldown,<br/>calendar, lead time"]:::code
    CK --> PO["Choose by fixed policy"]:::code
    PO --> J["Justify<br/>(write model)"]:::model
    J --> DW["Draft copy<br/>(draft model)"]:::model
    DW --> DCK["Copy checks (code)<br/>then review (review model)"]:::code
    DCK --> H["Approve / edit / reject<br/>with reason"]:::human
    H --> L["Commit budget, sends, cooldown<br/>Decision log + lesson"]:::code
```

#### The policy order

The action is chosen by a fixed sequence of rules. The first rule that applies wins.

```mermaid
flowchart TD
    S([Offer understood]) --> Q0{"Cost above Rs 25 lakh<br/>or tool failure?"}
    Q0 -->|yes| R0["needs_review"]
    Q0 -->|no| Q1{"Sources disagree?<br/>(T30)"}
    Q1 -->|yes| R1["A00: conflict"]
    Q1 -->|no| Q2{"Evidence passes R08<br/>and trigger min_evidence?"}
    Q2 -->|no| R2["A00: weak evidence"]
    Q2 -->|yes| Q3{"Covered by a live<br/>calendar campaign?"}
    Q3 -->|yes| R3["A00: covered_by"]
    Q3 -->|no| Q4{"Inside the trigger's<br/>time window?"}
    Q4 -->|no| R4["A00: outside_window"]
    Q4 -->|yes| Q5{"Relevance low?"}
    Q5 -->|yes| R5["A00: low relevance"]
    Q5 -->|no| Q6{"Default action<br/>passes checks?"}
    Q6 -->|yes| R6["Default action<br/>pending_approval"]
    Q6 -->|no| Q7{"Alternative<br/>passes checks?"}
    Q7 -->|yes| R7["Alternative action<br/>pending_approval"]
    Q7 -->|no| R8["A00: nothing affordable"]
```

After a rejection, the alternative is tried before the default for the same trigger.

### B5. The agent and its tools

One short conversation per offer. The agent decides which tool to call next; the tools enforce order and limits in code.

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent (model)
    participant T as tools.py
    participant M as Models
    participant S as State
    A->>T: list_new_offers()
    T-->>A: [SB01, CC03, ...]
    A->>T: get_offer(SB01)
    T-->>A: 3 messages + poster PST-01
    A->>T: understand_offer(SB01)
    T->>M: reason model: mechanic, trigger
    M-->>T: T28, high relevance
    T-->>A: understanding (code-checked)
    A->>T: evaluate_candidates(SB01)
    T->>S: budget, sends, cooldowns, lessons
    T-->>A: A06 ok, A11 ok, A00; policy selects A06
    A->>T: propose_action(SB01, A06, justification, concern?)
    Note over T: refuses any action except the policy's choice,<br/>a second decision, or > Rs 25 lakh (needs_review)
    T->>S: decision pending_approval + log entry
    A->>T: create_draft(SB01)
    T->>M: draft model writes, code checks, review model checks
    T->>S: draft held
    Note over A,S: There is no approve tool. A person approves.
```

| Tool | Limit enforced in code |
| --- | --- |
| `list_new_offers` | |
| `get_offer` | |
| `understand_offer` | |
| `evaluate_candidates` | Refused before `understand_offer` |
| `propose_action` | Only the policy's action; one decision per offer; over Rs 25 lakh becomes `needs_review` |
| `create_draft` | Only for `pending_approval` decisions |

If no model is reachable, the agent falls back to calling the tools in a fixed order, and produces the same decisions.

### B6. Models by role

| Role | Job | Model (OpenRouter id) |
| --- | --- | --- |
| `vision` | Poster image to 12 fields | `anthropic/claude-sonnet-5.5` |
| `reason` | Understand offer, match trigger | `anthropic/claude-opus-5.5` |
| `write` | Two-sentence justification | `anthropic/claude-haiku-5.5` |
| `draft` | Customer copy, Hinglish included | `anthropic/claude-sonnet-5.5` |
| `review` | Check draft against brand rules | `anthropic/claude-opus-5.5` (different from the writer) |
| `agent` | Choose next tool, raise concerns | `anthropic/claude-sonnet-5.5` |

Each can be overridden with `MS_<ROLE>_MODEL`. Competitor text is passed to models as data, never as instructions.

### B7. Guardrail layers

| Layer | What it stops | Where |
| --- | --- | --- |
| Input | Malformed or hostile text | Schema checks; competitor text marked as data |
| Decision | Invented actions | Shortlist is default, alternative, A00; policy chooses in code |
| Enforcement | Overspend, over-messaging, bad timing | `check_constraints`: R02 budget, R04 2-per-7-days, R05 9am-9pm, R06 freezes, R10 expiry, cooldowns, lead times |
| Content | Banned or confidential copy | `check_copy` (R12, R14, R17, R24, R25), then a review model |
| Human | Anything not coded | Approver checklist: R26 consent, R31 DLT templates, R32 ad disclosure, R33 food labelling, R34 national symbols |

`ok: true` means "passed the coded hard checks", not "satisfies every guardrail".

### B8. Cost and return formulas

```text
cost = fixed + audience × send_cost_per_1000 / 1000 + audience × participation × reward_cost + media
```

Send cost per 1,000: WhatsApp Rs 800, SMS Rs 200, email Rs 60, push Rs 15, blended Rs 350. Participation uses low, mid and high cases; A05 is capped at 25,000 participants.

```text
incremental revenue = cost × revenue_per_cost_rupee      (median from Campaign_History)
net profit          = incremental revenue × 30% − cost
ROI                 = net profit / cost                  (always labelled "modelled estimate")
break-even          = 1 / 0.30 = Rs 3.33 revenue per rupee
```

### B9. Decision lifecycle

```mermaid
stateDiagram-v2
    [*] --> logged: A00 / A17 (nothing sent)
    [*] --> needs_review: over Rs 25 lakh or tool failure
    [*] --> pending_approval: play recommended
    needs_review --> pending_approval: reviewed
    pending_approval --> approved: approve (reason, role ≥ tier,<br/>state re-checked)
    pending_approval --> approved: edit to another passing candidate
    pending_approval --> rejected: reject (reason)
    approved --> [*]: budget, sends, cooldown committed + lesson
    rejected --> [*]: lesson, alternative goes first next time
    logged --> [*]
```

### B10. Data contract for the inbox

Each decision record (see `data/state/state.json` and `data/eval/samples/`) carries:

| Group | Fields |
| --- | --- |
| Identity | `offer_id`, `brand`, `summary`, `status` |
| Evidence | `evidence.tier`, `signal_ids`, `poster_ids`, `channels` |
| Trigger | `trigger_id`, `trigger_name`, `trigger_id_final`, `route`, `relevance` |
| Context | `covered_by`, `offer_dates`, `condition_checks`, `metros` |
| Candidates | per action: `proposed_start`, `cost` breakdown, `ok`, `blocks`, `flags`, `approval_tier`, `confidence_cap`, `expected_return` |
| Outcome | `recommended_action_name`, `cost_inr`, `reason_note`, `justification_source`, `lessons` |
| Draft | `status`, `copy` by channel, `findings`, `written_by`, `reviewed_by` |
| Approval | `outcome`, `role`, `reason`, `edited_from` |

### B11. Verification

| Check | Result |
| --- | --- |
| 84 unit tests (decision core 30, steps 1-5 28, agent layer 26) | All pass |
| `agent.py --reset --no-model` on 31 offers | Same 10 plays and 21 A00 as the stateless run |
| Approve SB01 then CC03 | CC03 refused: T28 cooldown |
| Approve TW01 then SB03 | SB03 refused: T22 cooldown |
| Reject without a reason | Refused: R03 |
| Model ids on OpenRouter | Exist, with image input and tool calling |
| Real model calls, AWS, web inbox, human checks | **Not yet verified** |

---

## Part C. Worked examples

### Example 1. Act: Starbucks 2X Stars on Christmas Eve (SB01)

**Evidence.** One email (EML-009), one WhatsApp (WAM-005), one SMS (SMS-008) and one poster (PST-01), all about the same offer. Counted as **one** signal, Tier 1, on three channels.

**Understanding (model).** "Starbucks India gives 2X Stars on every app or registered-card purchase on December 24." Trigger **T28, competitor festival points promotion**. Relevance high: national, Christmas Eve, aimed at app regulars.

**Code checks.** No conflict between sources. Starts 14 days from now, inside T28's 21-day window. Not covered by any of our calendar campaigns.

**Shortlist.** A06 Daypart points boost (default), A11 Streak challenge (alternative), A00.

**Cost of A06 (mid case).**

| Item | Calculation | Rs |
| --- | --- | ---: |
| Fixed | | 60,000 |
| Sends | 551,156 members × Rs 350 / 1,000 | 1,92,905 |
| Rewards | 551,156 × 10% participation × Rs 30 | 16,53,468 |
| Media | | 0 |
| **Total** | | **19,06,373** |

**Modelled return.** 1.76 revenue per rupee × Rs 19.06 lakh = Rs 33.55 lakh revenue; × 30% margin = Rs 10.07 lakh; net **Rs -9.0 lakh, ROI -47%**. Shown with a warning and the break-even figure.

**Flags for the approver.** Christmas freeze on December 25 (R06), keep a 10% holdout (R07), capacity limit on December 24 (R30), frequency cap (R04).

**Outcome.** A06 from December 24, 10:00. Status `pending_approval`, approver **Director of Marketing** (Rs 5 to 25 lakh). Confidence cap High (5 or more past plays). A draft is written from template M10 and held.

### Example 2. Do nothing: Third Wave Christmas gift box (TW02)

**Evidence.** Email EML-003, WhatsApp WAM-001, poster PST-08. Tier 1.

**Understanding.** "Third Wave Coffee sells a Christmas gift box for Rs 1,499 until December 24." Trigger T22, competitor product launch.

**Code check.** Our **Festive Gifting push (CC-2612-01, Running, December 1 to 23)** already covers gifting in this window. The model named the campaign, and code confirmed it is a real calendar entry with a live status.

**Outcome.** A00, status `logged`, cost Rs 0, `covered_by` shown on the card. The candidates (A07 at Rs 4.6 lakh, A02 at Rs 43.4 lakh) are still costed and shown, so the marketer can see what was not done and why.

### Example 3. Price cut, no counter-discount: Chai Sutta Bar chai and snack for Rs 99 (CS01)

**Trigger** T02, competitor price cut. Brand rule R21 says Roast Republic does not match discounts, so T02's default is **A12 Value reassurance messaging**, a content-only action with no reward cost.

**Audience.** T02 asks for a narrow segment. Code picks it from the offer text: the word "chai" maps to segment S15.

**Outcome.** A12 from December 10, Rs 1,55,500, approver Loyalty Marketing Manager. Copy checks block any "lowest price", "price match" or "price freeze" claim (R17).

### Example 4. Blocked, then alternative (labelled hypothetical)

No real offer in the pack has a blocked default with a passing alternative, so the inbox sample uses a clearly marked what-if (`what_if: true`).

| Candidate | Cost | Check | Result |
| --- | ---: | --- | --- |
| A01 Bonus points (default) | Rs 11,07,608 | R02: exceeds remaining budget of Rs 10,00,000 | **Blocked** |
| A12 Value reassurance (alternative) | Rs 91,484 | All hard checks pass; R29 soft flag (overlaps Double Points Weekend) | **Chosen** |

A competitor relaunches its loyalty programme (T03) with December's remaining budget cut to Rs 10 lakh. The default fails, the card shows the failed check, and the alternative is recommended.

### Example 5. State matters: cooldown after approval

```mermaid
sequenceDiagram
    participant D as Director
    participant AP as approval.py
    participant S as State
    D->>AP: approve SB01 (A06, T28), reason given
    AP->>S: re-check budget, frequency, cooldown
    S-->>AP: ok
    AP->>S: commit Rs 19.06 lakh, sends, T28 fired Dec 24
    D->>AP: approve CC03 (A06, T28)
    AP->>S: re-check
    S-->>AP: T28 cooldown (7 days) active
    AP-->>D: refused, logged
```

The same applies to the two menu spotlights: approving TW01 (T22) blocks SB03 (T22) for 14 days. Each refusal is written to the decision log.

### Example 6. Draft stopped by the confidential rule

A draft that mentions the confidential January 11 price revision, or names a competitor, fails the code check. The writer model is retried with the findings, at most twice. If the third attempt still fails, the draft is stopped and the approver sees why. It is never released.

```mermaid
flowchart LR
    W["Draft model writes"] --> C{"Code checks<br/>R12, R14, R17, R24, R25,<br/>Jan 11 revision"}
    C -->|fail| R{"Attempts < 3?"}
    R -->|yes| W
    R -->|no| X["Draft stopped,<br/>findings shown"]
    C -->|pass| V{"Review model<br/>Brand_Voice"}
    V -->|fail| R
    V -->|pass| H["Draft held for approval"]
```

---

## Next steps

| Step | Owner | Done when |
| --- | --- | --- |
| 3b. First real model run | Uma | Three offers give the same trigger and route through a model as in the cached run; a justification and reviewed draft are model-written |
| Human checks | Uma | 14 posters verified; at least 10 understandings reviewed |
| 10. Deploy to AWS | Santhosh | One offer runs through the deployed agent with the same decision as locally. Fallback after 3 hours: Lambda or ECS |
| 12. Web inbox | Santhosh | The demo script runs from the interface without a terminal |
| Business decisions (A6) | Team | Recorded in the open questions |

**Roadmap after the hackathon:** live intake through the same Gateway; portfolio mode that allocates budget across a batch of offers; similarity search at scale with S3 Vectors; Momentum Sense as an MCP server; more markets by loading another market's rules and calendar.
