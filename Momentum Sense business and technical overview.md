# Momentum Sense: business and technical overview

Status as of December 10, 2026, after the AWS deployment and the merge of `agentcore_implementation` into `main`. Based on the [implementation progress](./Momentum%20Sense%20implementation%20progress.md) the [plan and architecture](./Momentum%20Sense%20plan%20and%20architecture.md) and the [AgentCore deployment guide](./Momentum%20Sense%20AgentCore%20deployment%20guide.md).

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
5. Drafts the customer message, checks it, and **holds it until a person approves** in the web inbox.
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
| "Will the AI overspend?" | Costs and budget checks run in ordinary code, not in the AI. The AI cannot change a price or skip a check. On AWS a second, independent policy layer denies any proposal above Rs 25,00,000. |
| "Will it invent a campaign?" | It can only choose from the approved action library (A00 to A17). |
| "Will it send something by itself?" | No. There is no send or approve tool. Only a named person, signed in to the inbox with their role, can approve. |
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

A higher role may approve a lower tier. A role below a play's tier can neither approve, edit nor reject it. Each approver signs in to the inbox with an account that carries their role.

Sign-offs that are not about cost (Legal, Brand and Inclusion, Finance for price communications, Operations, Compliance) are shown as flags on the card; the system does not yet record them. "VP Marketing and Finance" is two parties in the pack and one approver in the system.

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

The 10 recommended plays cost **Rs 62.2 lakh against Rs 70 lakh** left in December's reactive budget. Budget is only deducted when a play is approved. 8 of the 10 plays have a held draft; the two menu spotlights (A07) have no creative template in the pack.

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
- [ ] **Non-cost sign-offs.** Should Legal, Brand, Finance, Operations and Compliance sign-offs be recorded in the system, or stay as flags for the approver?
- [ ] **Git history.** An early demo password and the API address are still in the repository's history. The live passwords were changed; decide whether to rewrite the history.

### A7. Where we are

All 12 build steps are done. The system runs on a laptop and is also deployed on AWS (region us-west-2), where the agent, its tools, the policy layer, the approval API and lesson memory were each checked against the real services.

```mermaid
flowchart LR
    classDef done fill:#d4edda,stroke:#2e7d32,color:#1b5e20
    classDef partial fill:#fff3cd,stroke:#b7950b,color:#7d6608
    S1["1-5 Intake, posters,<br/>understanding, audience,<br/>end-to-end decisions"]:::done
    S6["6-9, 11 State, approval,<br/>drafts, evaluation,<br/>learning"]:::done
    S10["10 AWS deployment"]:::done
    S12["12 Web inbox<br/>(API verified; page not yet<br/>clicked through)"]:::done
    S3b["3b Full real-model run<br/>(3 of 31 offers so far)"]:::partial
    HC["Human checks<br/>and business decisions"]:::partial
    S1 --> S6 --> S10 --> S12 --> S3b --> HC
```

| Area | Status |
| --- | --- |
| Decision logic, rules, costing, approval, drafts, learning | Built and tested (84 tests pass) |
| AWS deployment | Done and verified: agent on AgentCore Runtime, six tools behind AgentCore Gateway, Policy enforcing the cost cap, DynamoDB for state, Memory for lessons |
| Web inbox | Built. The approval API is verified end to end on AWS with real sign-ins. The page has only been served locally and has not yet been clicked through in a browser |
| AI model calls | Real calls work through Amazon Bedrock. Three offers (CS01, TW04, SB01) have run with real models; the other 28 decisions use answers produced by Claude in a Claude Code session, labelled as such |
| Human checks | Not started: 14 poster readings and at least 10 offer understandings |

**What is left** is listed in the Next steps table at the end: a full real-model run, the human checks, a browser test of the inbox, and hardening before anything beyond a demo.

---

## Part B. Technical view

### B1. Design principles

1. **Code where there is an exact answer.** Costing, guardrails, approval routing, time windows, audience sizing, send timing and the choice of action are Python.
2. **Models only for judgement and language.** Reading posters, understanding offers, matching triggers, explaining, drafting, reviewing and choosing the next tool.
3. **Rules enforced outside the model.** A model never chooses the action and has no approval tool.
4. **Decide once per offer, not per message.** 66 messages become 31 offers (guardrail R09).
5. **Supplied data first.** The 31 pack offers are the baseline. A live feed of real Instagram posts and news headlines was added on December 10; the agent reads one only when a person asks (see section 13 of the implementation progress). No vector store, no training.

### B2. Deployed architecture (AWS, us-west-2)

This is what is deployed, not a target. Names in quotes are the real resource names.

```mermaid
flowchart TB
    subgraph UI["Interface"]
        INBOX["Web inbox<br/>frontend/ (React, served locally for now)"]
        COG["Amazon Cognito<br/>pool 'momentum-sense'"]
        APIGW["API Gateway HTTP API 'ms-inbox'<br/>JWT authorizer"]
        LAPI["Lambda 'ms-inbox-api'<br/>decisions, approval, log,<br/>summary, replay"]
    end

    subgraph AGENT["Agent layer"]
        RT["Strands agent 'momentum_sense'<br/>on AgentCore Runtime"]
        MEM["AgentCore Memory<br/>'momentum_sense_lessons'"]
    end

    subgraph TOOLS["Tool layer"]
        GW["AgentCore Gateway 'momentum-sense'<br/>MCP, target 'ms'"]
        POL["AgentCore Policy (ENFORCE)<br/>one permit per tool,<br/>Rs 25 lakh cap on propose_action"]
        LT["Lambda 'ms-tools'<br/>list_new_offers, get_offer,<br/>understand_offer, evaluate_candidates,<br/>propose_action, create_draft"]
    end

    subgraph MODELS["Models"]
        BR["Amazon Bedrock (converse API)<br/>Claude Sonnet / Haiku / Opus"]
    end

    subgraph DATA["Data and state"]
        S3[("Amazon S3<br/>sheets as JSON, posters")]
        DDB[("DynamoDB 'momentum-sense'<br/>budget, sends, cooldowns,<br/>decisions, log, lessons, replay lock")]
    end

    INBOX -->|"sign in"| COG
    INBOX -->|"ID token"| APIGW --> LAPI
    LAPI -->|"read decisions,<br/>approve / edit / reject"| DDB
    LAPI -->|"lesson (best effort)"| MEM
    LAPI -.->|"replay: one async call per new offer"| RT
    LAPI -->|"signed poster link"| S3
    RT -->|"client-credentials token"| GW
    GW --- POL
    GW --> LT
    RT --> BR
    LT --> BR
    LT --> S3
    LT --> DDB
```

How it differs from the original plan:

| Plan | As deployed | Why |
| --- | --- | --- |
| Six Lambdas, one per tool, including `log_decision` | One Lambda, `ms-tools`, exposing six tools as `ms___<tool>`. Logging happens inside `propose_action`, `create_draft` and approval, so there is no `log_decision` tool; `list_new_offers` is a tool instead | One package and one Gateway target to deploy |
| API Gateway writes approvals to DynamoDB | Lambda `ms-inbox-api` behind an HTTP API runs the same `approval.py` as the command line | An approval re-checks budget, frequency and cooldown, so it needs code |
| Approver role from Cognito groups | A `custom:role` attribute holding the exact role name | Group names cannot contain spaces; role names do |
| The agent reads lessons from AgentCore Memory | DynamoDB stays the source for lessons; Memory receives a copy on each approval outcome | Long-term memory records appear some time after they are written; the next recommendation cannot wait |
| Claude through the `anthropic` package's Bedrock client | `bedrock-runtime` `converse` through `boto3`, with `us.` inference-profile ids | The Mantle endpoint returned 404 for every model id |
| Observability and Evaluations | Not set up. `evaluate.py` and the decision log stand in | Pending |

The inbox API has six routes, all behind the Cognito JWT authorizer:

| Route | Purpose |
| --- | --- |
| `GET /decisions` | All decisions, newest first; `?status=` filters |
| `GET /decisions/{offer_id}` | One decision, with a signed link to its poster |
| `POST /decisions/{offer_id}/approval` | Approve, edit or reject, with a reason. Role comes from the token |
| `GET /log` | The decision log, refusals included |
| `GET /summary` | Fixed date, budget left by month, next calendar rule, counts by status |
| `POST /replay` | Run the agent on every undecided offer. Director of Marketing or above; one replay at a time (10-minute lock); returns 202 and fans out one asynchronous invocation per offer |

### B3. Local implementation

Every AWS component has a local equivalent, so the system also runs end to end on a laptop with no AWS account. The same source files run in both places: `state.py` uses a local JSON file by default and the DynamoDB table when `MS_TABLE` is set; `llm.py` uses OpenRouter when `OPENROUTER_API_KEY` is set and Bedrock otherwise. The tests use the local backends only.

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
        SJ[("data/state/<br/>state.json + log<br/>(or DynamoDB)")]
        AP["approval.py<br/>(person, CLI)"]
        IA["inbox_api.py --serve<br/>+ frontend/"]
        EV["evaluate.py"]
    end
    LLM["llm.py<br/>OpenRouter or Bedrock"]
    DATA --> TL
    UO --> LLM
    DR --> LLM
    AG --> LLM
    TL --> SJ
    AP --> SJ
    IA --> AP
    EV --> SJ
```

| AWS component | Local equivalent | Deployed as |
| --- | --- | --- |
| S3 | `data/` | `data/` uploaded under the `nxt24-innovators-momentum-sense/data/` prefix; both Lambdas sync it at start |
| Bedrock | OpenRouter via `llm.py` | `converse` API; used by both Lambdas and the Runtime agent |
| Strands on AgentCore Runtime | `src/agent.py` | `main.py` + `agent_prompt.py` (same system prompt), runtime `momentum_sense` |
| Gateway + Lambda tools | `src/tools.py` | `lambda_tools.py` as `ms-tools`, Gateway target `ms` |
| AgentCore Policy | Checks inside `propose_action` | Engine `momentum_sense_policy`, `ENFORCE`; the code checks remain as well |
| DynamoDB | `data/state/state.json` | Table `momentum-sense` (`pk`/`sk`, on-demand) |
| AgentCore Memory | `lessons` in state | `memory_store.py` writes each lesson to `momentum_sense_lessons` as a side channel |
| Observability / Evaluations | `evaluate.py`, decision log | Not set up |
| Cognito, API Gateway, inbox | `approval.py` CLI; `inbox_api.py --serve` | `ms-inbox-api`, HTTP API `ms-inbox`, app client `ms-inbox`, three demo users (one per role) |

Only the inbox (`scripts/deploy_inbox.py`) and Memory (`scripts/deploy_memory.py`) have deploy scripts. The table, `ms-tools`, the Cognito pool, Gateway, Policy and Runtime were created by hand with `boto3`. To operate the stack from a new machine you need AWS credentials, `.env.agentcore` and `web/config.js` (gitignored; fill in `web/config.example.js`).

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
| `list_new_offers` | Returns only offers with no decision yet |
| `get_offer` | |
| `understand_offer` | Model answer is checked by code before it is returned |
| `evaluate_candidates` | Refused before `understand_offer` |
| `propose_action` | Only the policy's action; one decision per offer; `cost_inr` is required and must be a number; over Rs 25 lakh becomes `needs_review` |
| `create_draft` | Only for `pending_approval` decisions |

On AWS the same limits apply twice: once in the tool code, and once in AgentCore Policy at the Gateway, which permits only the six named tools and denies a `propose_action` whose `cost_inr` is above Rs 25,00,000 ("denied by default"). A tool name that is not listed is rejected by the Gateway before policy is evaluated.

The agent may attach a one-sentence `concern` when the evidence does not fit the understanding. It appears in the decision's flags as "Agent concern" and cannot change the action.

If no model is reachable, the agent falls back to calling the tools in a fixed order, and produces the same decisions. Only an availability error (for example throttling) triggers the fallback; a validation error is surfaced as a bug.

### B6. Models by role

| Role | Job | OpenRouter id (local) | Bedrock id (default) |
| --- | --- | --- | --- |
| `vision` | Poster image to 12 fields | `anthropic/claude-sonnet-5.5` | `us.anthropic.claude-sonnet-5-5` |
| `reason` | Understand offer, match trigger | `anthropic/claude-opus-5.5` | `us.anthropic.claude-opus-5-5` |
| `write` | Two-sentence justification | `anthropic/claude-haiku-5.5` | `us.anthropic.claude-haiku-5-5` |
| `draft` | Customer copy, Hinglish included | `anthropic/claude-sonnet-5.5` | `us.anthropic.claude-sonnet-5-5` |
| `review` | Check draft against brand rules | `anthropic/claude-opus-5.5` (different from the writer) | `us.anthropic.claude-opus-5-5` |
| `agent` | Choose next tool, raise concerns | `anthropic/claude-sonnet-5.5` | `us.anthropic.claude-sonnet-5-5` |

Each can be overridden with `MS_<ROLE>_MODEL`. The deployed `ms-tools` Lambda sets these to the Sonnet and Haiku profiles, as the deployment guide asks, although Opus is also enabled in the sandbox. Competitor text is passed to models as data, never as instructions.

### B7. Guardrail layers

| Layer | What it stops | Where |
| --- | --- | --- |
| Input | Malformed or hostile text | Schema checks; competitor text marked as data |
| Decision | Invented actions | Shortlist is default, alternative, A00; policy chooses in code |
| Enforcement | Overspend, over-messaging, bad timing | `check_constraints`: R02 budget, R04 2-per-7-days, R05 9am-9pm, R06 freezes, R10 expiry, cooldowns, lead times. Checked again at approval |
| Platform | A tool call outside the allowed set, or above the cost cap | AgentCore Policy on the Gateway, `ENFORCE` |
| Content | Banned or confidential copy | `check_copy` (R12, R14, R17, R24, R25), then a review model (which alone covers R13, R19, R33, R34) |
| Human | Anything not coded | Approver checklist: R26 consent, R31 DLT templates, R32 ad disclosure, R33 food labelling, R34 national symbols. Flag-only for the approver: R07, R11, R29, R30 |
| Interface | Hostile text reaching the approver's browser | Every value shown in the inbox is escaped; role is read from the signed token, never from the request |

`ok: true` means "passed the coded hard checks", not "satisfies every guardrail". Guardrails with no explicit check in `src/`: R09, R18, R21, R26, R27, R28, R31, R32. R09 and R21 are met by design (one decision per offer; T02 routes to A12) but nothing would catch a violation.

Known limits of the rule data: approval thresholds and role names are hard-coded and not read from `org_approvals.json`; approval turnaround times are not tracked; opt-in rates in `channels_comms.json` are not applied, so audience sizes and send costs are upper bounds; segment overlap is not removed; contact counts start at zero because the pack has no send history.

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
    approved --> [*]: budget, sends, cooldown committed + lesson<br/>(lesson also copied to AgentCore Memory)
    rejected --> [*]: lesson, alternative goes first next time
    logged --> [*]
```

### B10. Data contract for the inbox

Each decision record (returned by `GET /decisions/{offer_id}`; see also `data/state/state.json` and `data/eval/samples/`) carries:

| Group | Fields |
| --- | --- |
| Identity | `offer_id`, `brand`, `summary`, `status` |
| Evidence | `evidence.tier`, `signal_ids`, `poster_ids`, `channels` |
| Trigger | `trigger_id`, `trigger_name`, `trigger_id_final`, `route`, `relevance` |
| Context | `covered_by`, `offer_dates`, `condition_checks`, `metros` |
| Candidates | per action: `proposed_start`, `cost` breakdown, `ok`, `blocks`, `flags`, `approval_tier`, `confidence_cap`, `expected_return` |
| Outcome | `recommended_action_name`, `cost_inr`, `flags`, `reason_note`, `justification_source`, `lessons` |
| Draft | `status`, `copy` by channel, `findings`, `written_by`, `reviewed_by` |
| Approval | `outcome`, `role`, `reason`, `edited_from` |

Status values: `logged`, `pending_approval`, `needs_review`, `approved`, `rejected`. Hypothetical samples carry `what_if: true`.

The decision log records every proposal, draft, approval (refusals included) and feedback entry. Its `at` field is the fixed simulated time from `config/runtime.json`, not a real timestamp; entries are ordered by a write-order stamp in the key. It does not yet record `understand_offer` or `evaluate_candidates` calls, tool refusals, who started a replay, or a Runtime session id.

### B11. Verification

Local:

| Check | Result |
| --- | --- |
| 84 unit tests (decision core 30, steps 1-5 28, agent layer 26) | All pass |
| `agent.py --reset --no-model` on 31 offers | Same 10 plays and 21 A00 as the stateless run, on the JSON file and on DynamoDB |
| Approve SB01 then CC03 | CC03 refused: T28 cooldown |
| Approve TW01 then SB03 | SB03 refused: T22 cooldown |
| Reject without a reason | Refused: R03 |
| Model ids on OpenRouter | Exist, with image input and tool calling |

On AWS, against the real resources:

| Check | Result |
| --- | --- |
| All six tools by direct Lambda invoke, with real Bedrock calls | CS01 understood, routed to A12 at Rs 1,55,500, draft passed on the first attempt |
| Through the Gateway with a Cognito token, Policy in `ENFORCE` | `get_offer` and `evaluate_candidates` succeed; `propose_action` above Rs 25,00,000 denied; unlisted tool rejected |
| Deployed Runtime agent on SB01 | Same decision as locally: A06, Rs 19,06,373, `pending_approval` |
| Inbox API with real ID tokens | 31 decisions from DynamoDB; SB01 approved; CC03 refused by cooldown (HTTP 409); a role below the tier refused (R01); log shows all calls |
| `/replay` | 202 at once; 403 for a Loyalty Marketing Manager; a second call within 10 minutes gets 409 |
| Memory | A lesson write succeeds; a search straight after returns nothing (records appear later) |

Three review passes of the AWS code found and fixed 10 bugs in the DynamoDB backend and Lambda (for example, the budget cap was not enforced on a month's first commit, and log entries overwrote each other), four in the inbox (unescaped HTML, a committed demo password, an approval that could fail halfway when Memory was on, a replay that could time out and re-run offers), and then further problems in those fixes themselves (local replay losing decisions, a slow agent run started twice, log entries in the wrong order, a replay lock that never expired). None was caught by the local tests, which never touch DynamoDB, Cognito or a browser.

**Not yet verified:**

- A real-model run over all 31 offers (only CS01, TW04 and SB01 so far).
- That `ms-tools` and `ms-inbox-api` run the code now on `main` (the last fixes changed `state.py` and `inbox_api.py`).
- `/replay` with an undecided offer; it has only run when all 31 were decided.
- The inbox page in a real browser.
- Reading lessons back from Memory.
- A live approval with Memory turned on, after the fix for the halfway failure.
- The human checks of posters and understandings.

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
    participant AP as approval.py (CLI or inbox API)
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

The same applies to the two menu spotlights: approving TW01 (T22) blocks SB03 (T22) for 14 days. Each refusal is written to the decision log. Through the inbox API the same refusal comes back as HTTP 409 with the rule text, for example "Trigger T28 is in cooldown (7 days, last fired 10 Dec)".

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

Steps 1 to 12 are built. What remains, in suggested order:

| # | Item | Owner (role) | Done when |
| --- | --- | --- | --- |
| 1 | Confirm the Lambdas run the merged code | Build team | `scripts/deploy_inbox.py` re-run for `ms-inbox-api`; `ms-tools` repackaged by hand |
| 2 | Step 3b: full real-model run | Build team; Insights lead compares the results with the cached run | All 31 offers run through the agent with real models; at least three give the same trigger and route as the cached run; justifications and reviewed drafts are model-written |
| 3 | Test `/replay` with an undecided offer | Build team, with a Director of Marketing sign-in | One offer goes from the inbox button through Runtime to a decision |
| 4 | Host the inbox page and click through it | Build team; Loyalty Marketing Manager and Director of Marketing run the demo script | The demo script runs from a browser without a terminal |
| 5 | Human checks | Insights lead | 14 posters verified; at least 10 understandings reviewed |
| 6 | Business decisions (A6) | Director of Marketing, with Pricing and FP&A (negative ROI) and Marketing counsel (non-cost sign-offs) | Recorded in the open questions |
| 7 | Traces and structured logs | Build team | AgentCore Observability on; the Lambdas log more than start and end lines |
| 8 | Verify Memory retrieval | Build team | `search_lessons` returns a lesson written earlier |
| 9 | Clear old DynamoDB items | Build team | Log items from before the sort-key change and any stale replay lock removed |
| 10 | Deploy scripts for the table, `ms-tools`, Cognito, Gateway, Policy and Runtime | Build team | The stack can be recreated without manual `boto3` calls |
| 11 | Hardening before anything beyond a demo | Build team; Marketing counsel for the git-history decision | Inbox API CORS restricted; functions no longer share `nxt-hack-app-role`; the three demo passwords confirmed rotated; old password removed from git history if the team decides so |

Owners are roles from the pack's Org_Approvals sheet (`data/reference/rules/org_approvals.json`), not named people. The sheet has no engineering role, so technical items are owned by the "Build team", meaning the hackathon team that built Momentum Sense. These assignments are suggestions for the team to confirm.

**Roadmap after the hackathon:** live intake through the same Gateway; reading thresholds, roles and opt-in rates from the rule files so that a change in the sheets reaches the code; recording non-cost sign-offs and approval turnaround times; portfolio mode that allocates budget across a batch of offers; similarity search at scale with S3 Vectors; Momentum Sense as an MCP server for other agents (the tools are already served over MCP by the Gateway); more markets by loading another market's rules and calendar.
