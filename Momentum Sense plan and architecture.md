# Momentum Sense: plan and architecture

Dec 10, 2026 · @Umamaheswari Azhakesan

## Summary

Momentum Sense is a decision inbox for Roast Republic, the fictional Indian coffee chain in the NXT24 challenge N4 data pack. It reads competitor and cultural signals and, for each one, recommends a costed action from the approved library or a justified do-nothing. A marketer approves or rejects every recommendation, and each decision is logged so the next round can learn from it.

The design rests on five decisions:

- **One agent, few tools.** A single Strands agent runs on AgentCore Runtime and reaches all data through MCP tools on AgentCore Gateway.
- **Code where there is an exact answer.** Costing, date checks, budget and contact limits run in code. The model makes three judgement calls: relevance, trigger match and the final choice.
- **Rules enforced outside the model.** AgentCore Policy checks tool calls, and only a human can release a draft.
- **Supplied data only.** Signals come from the data pack and are replayed one at a time. There is no live collection, no vector database and no model training.
- **Must-haves first.** Sensing and recommendation are the core. Drafts and the learning loop are extensions built after the core works.

## The brief

The challenge asks for a platform that senses competitor and cultural signals for one brand and recommends a costed action from an approved library. Sensing and recommendation are the core workflow. Approved drafts and a second round of learning are optional extensions.

| Must-have | How the build meets it |
| --- | --- |
| Provide evidence for every surfaced signal | Each card shows the source, its date, a freshness score and a source-strength score, plus the poster image where one exists |
| Stay within approved budgets and programme constraints | Costs come from the pack's formula in code; Policy and tool code block anything over a limit |
| Include a justified do-nothing recommendation | Weak evidence, low relevance or no affordable action leads to a do-nothing card with the reason |
| Keep generated campaign material in draft until approval | The agent has no publish tool; only the approval endpoint releases a draft |
| Clearly distinguish simulated feedback from measured outcomes | Every feedback record carries a source field, shown on the card |

**Deliverables:** a working prototype within 24 hours, a signal and action feed, a draft and feedback record, a short demo, a one-page recommendation, source code, a solution architecture, a scalability roadmap and a pitch deck.

**Scoring bonus:** using AWS AgentCore services earns an extra 5 marks.

**Sandbox limits:** build in us-west-2. Claude models other than Opus, Amazon Nova Sonic and embedding models are enabled on Bedrock. There are no GPUs, no Bedrock API keys and no provisioned throughput. Execution roles use `nxt-hack-app-role`.

## Data pack

The pack has two workbooks and 14 poster images. Only the index sheet of the first workbook and the Real\_References tab of the second have been read so far. The other descriptions below come from sheet names and need checking against the sheets themselves.

### Workbook 1: company, loyalty, promotions and actions

All data is synthetic. "Now" is fixed at Thursday, December 10, 2026, 07:00 IST. Republic Club has no tiers: members earn 8 points per Rs 100, a point is worth Rs 0.50 to the member and costs the company about Rs 0.20.

| Sheets | Used for | Load in |
| --- | --- | --- |
| 4.2 Triggers (32 rows) | Mapping a signal to candidate actions | Wave 1 |
| 4.1 Action\_Library (A00 to A17) | The closed set of actions, cost inputs, lead times, benchmarks | Wave 1 |
| 2.8 Channels\_Comms | Send costs and contact limits | Wave 1 |
| 1.6 Segments, 1.2 Regions\_Stores | Audience size and relevance | Wave 1 |
| 2.15 Budget, 2.14 Guardrails | Spending limit and hard rules | Wave 1 |
| 3.2 Campaign\_Calendar | Freezes, time-of-day rules, clashes | Wave 1 |
| 3.3 Campaign\_History (55 reactive plays, 14 baseline promotions) | Evaluation, do-nothing threshold, learning loop | Wave 2 |
| 1.7 Org\_Approvals | Routing each recommendation to an approver | Wave 2 |
| 2.6 Economics, 3.1 Always\_On | Reward cost checks, avoiding duplicate offers | Wave 2 |
| 1.5 Brand\_Voice, 3.4 Creative\_Templates, 1.4 Menu\_Pricing | Draft copy and price comparison | Wave 3 |
| Remaining company and loyalty sheets | A 150-word brand summary for the prompt | Reference only |

The pack states how to cost an action. Media budget applies to A05 and A08 only, and participation uses the midpoint of the range:

```latex
\text{cost} = \text{fixed} + \frac{\text{audience} \times \text{send cost per 1{,}000}}{1{,}000} + \text{audience} \times \text{participation} \times \text{reward cost} + \text{media budget}
```

Send cost per 1,000 messages is Rs 800 for WhatsApp, Rs 200 for SMS, Rs 60 for email, Rs 15 for push and in-app, and Rs 350 blended.

**Calendar rules stated on the index sheet:** Double Points Weekend on Dec 19 and 20; Christmas send freeze on Dec 25; no promotional sends before 10am on Jan 1 and Jan 26; New Year Reset Jan 4 to 10; a confidential price revision on Jan 11; Lohri on Jan 13; Sankranti and Pongal Jan 14 to 17 on regional calendars; no promotions on Martyrs' Day, Jan 30; Valentine's Day on Feb 14.

### Workbook 2: competitor references and signals

| Tab | Contents | Used for |
| --- | --- | --- |
| Real\_References | 13 sourced facts (RR01 to RR13) on Starbucks India, Third Wave Coffee, Zepto and Zepto Cafe, Cafe Coffee Day, Chai Sutta Bar and Chaayos | Competitor profiles and supporting evidence |
| Seed\_Accounts | Probably the accounts being watched | Defining permitted sources |
| Emails, SMS, WhatsApp | Probably competitor messages by channel | Signals |
| Social\_Posts, Influencer\_Posts, Blog\_Posts | Probably public posts | Signals |
| Posters | Probably the index for the 14 poster images | Signals with visual evidence |

Real\_References mixes dates from 2023 to 2026, and several rows have no stated date. Most of it is background context, too old to justify spending on its own.

### Loading approach

1. One ingest script converts every sheet to a JSON file in S3, keeping the IDs.
2. Each poster goes through Claude vision once to extract brand, offer, price, dates and region. All 14 extractions are checked by hand.
3. The seven signal tabs merge into one table with a common set of fields.
4. Tools query the tables by ID. The workbooks are never pasted into prompts.

## Architecture

One Strands agent on AgentCore Runtime does the work, and it touches data only through MCP tools on AgentCore Gateway, where Policy checks each call.

&#91;embedded content: solution architecture · five layers\]

Data flows down from the pack to the inbox. Lessons from the decision log flow back up to the agent for the next round.

| Component | Service | Role |
| --- | --- | --- |
| Agent | AgentCore Runtime with Strands | Runs the pipeline loop with capped retries and timeouts |
| Tools | AgentCore Gateway with Lambda targets | `get_signals`, `get_brand_rules`, `shortlist_actions`, `cost_action`, `propose_action`, `create_draft`, `log_decision` |
| Rules | AgentCore Policy | Per-action caps on `propose_action`; denies the approval tool to the agent |
| Models | Amazon Bedrock, Claude | A small model for relevance; Sonnet for trigger match, final choice, drafts and poster reading |
| Data | Amazon S3 | One JSON file per sheet, plus poster images and their extracted fields |
| State | Amazon DynamoDB | Signal status, budget left, contact counts, decisions |
| Lessons | AgentCore Memory | One line per lesson from approvals and rejections |
| Quality | AgentCore Evaluations and a replay script | Scores recommendations against Campaign\_History |
| Trace | AgentCore Observability | Shows each step of a decision |
| Interface | Web app behind Amazon Cognito and API Gateway | The decision inbox and the approval endpoint |

Step Functions can hold the flow while an approval is pending. It is optional and comes after the core works.

## Decision pipeline

Every signal passes through the same eight stations. The model is used at three of them; code handles the rest.

| # | Station | Done by | What happens |
| --- | --- | --- | --- |
| 1 | Intake | Code | Read the next signal from the feed, validate its fields, drop duplicates |
| 2 | Score evidence | Code | Compute freshness and source strength; weak evidence goes straight to do-nothing |
| 3 | Relevance | Small model | Judge whether the signal affects Roast Republic's regions and segments, using the competitor profile |
| 4 | Match trigger | Model | Pick which of the 32 triggers the signal fits; the trigger sheet names the candidate actions |
| 5 | Cost actions | Code | Apply the pack's cost formula to each candidate |
| 6 | Check constraints | Code and Policy | Remove candidates that break budget, contact limits, calendar rules or lead times |
| 7 | Recommend | Model (Sonnet) | Choose one surviving action using past results, write the reason, or recommend do-nothing |
| 8 | Approve and log | Human, then code | The marketer approves or rejects; the decision and reason go to the decision log |

If station 6 blocks the first choice, the agent tries the next candidate, up to three attempts. If nothing survives, the recommendation is do-nothing. Any tool failure also falls back to do-nothing with a "needs review" flag.

### Evidence scoring

Both scores are computed in code against the fixed date of December 10, 2026. The point values and cut-offs are starting values to tune against Campaign\_History.

| Freshness | Points | Source strength | Points |
| --- | --- | --- | --- |
| 0 to 14 days old | 3 | Competitor's own channel | 3 |
| 15 to 60 days | 2 | Established press | 2 |
| 61 to 365 days | 1 | Third-party listing | 1 |
| Over a year, or undated | 0 | Unknown | 0 |

A signal seen on two or more channels gains one point. A total of 5 or more is strong, 3 to 4 is moderate and carries a "verify before spending" mark, and 0 to 2 is weak and leads to do-nothing. Free-text dates such as "About December 2024" are normalised once at ingest and checked by hand.

### Choosing between actions

The default preference is the cheapest approved action that protects the affected members. An optional refinement ranks candidates by expected value per rupee, using outcomes from Campaign\_History. A budget reserve of about 20% is held back for high-relevance signals. Before recommending anything new, the agent checks Always\_On and Campaign\_Calendar so it does not duplicate a planned promotion such as the Double Points Weekend.

## Guardrails and human approval

Four layers of guardrail sit between a signal and any spend, so one failure cannot let a bad action through.

| Layer | What it stops | How |
| --- | --- | --- |
| Input | Malformed or hostile signal text | Schema validation; signal content is passed to the model as data, never as instructions |
| Decision | Invented actions | The model's output must name an action ID from the shortlist, or none |
| Enforcement | Over-budget, over-contact or badly timed actions | AgentCore Policy on the `propose_action` tool for per-action caps; running totals and calendar rules checked in tool code |
| Content | Banned topics and confidential facts in drafts | A keyword list in code, then a model check against Brand\_Voice and Guardrails |

The confidential price revision on January 11 is a named content rule: no draft or evidence text may mention it.

Policy evaluates one tool call at a time, so it suits per-action limits. Totals that build up over time, such as budget left and messages sent per member, live in the application's own store and are checked by the tool.

### Approval flow

1. A recommendation is created with the status `proposed` and moves to `pending_approval`.
2. The approver role comes from Org\_Approvals.
3. The marketer approves or rejects on the card. A rejection requires a reason.
4. Only the approval endpoint can set `approved`. Policy denies that tool to the agent.
5. The decision, reason and any feedback go to the decision log. Each feedback record is marked `simulated` or `measured`.

## Token and quota plan

Bedrock quotas in the sandbox are shared, so fewer and smaller model calls also protect the demo from throttling.

- **Filter before the model.** Duplicates and weak-evidence signals are removed in code and never reach a model.
- **Two model sizes.** A small Claude model handles relevance; Sonnet handles the trigger match, the final choice and drafts. Which models are enabled needs checking in the Bedrock console.
- **Shortlist the library.** The model sees 3 to 5 candidate actions, never all 18 with full detail.
- **Cache the static prefix.** The brand summary, guardrails and trigger list sit at the start of the prompt with prompt caching, if the account supports it.
- **Small outputs.** JSON only, a one-sentence reason and a low output limit.
- **Arithmetic in code.** Costing and limit checks use no tokens.
- **Lessons, not transcripts.** Memory stores one line per lesson and returns only the few most relevant.
- **Cache by signal ID.** A processed signal is never sent again, which makes the demo replay instant.
- **Posters processed once.** Vision extraction runs at ingest on resized images, not during the demo.

## Interface and demo script

The interface is a decision inbox, not a dashboard. A first design is on the canvas [Momentum Sense decision inbox](https://claude.ai/artifact/B4EwEmSn5tQgZCqn7dxE7h).

- **Header:** the simulated date, the next calendar rule, budget left and a count of lessons learned.
- **Signal feed:** one row per signal with its channel, date and status. A replay button feeds in the next signal.
- **Decision card:** evidence with the poster or message, freshness and source scores, why it matters, the agent's steps, the recommended action with its cost breakdown, each constraint check, the held draft, and approve and reject buttons.
- **Do-nothing card:** the reason in one or two sentences, the evidence reference and a cost of Rs 0.
- **Decision log:** approvals, rejections, reasons and feedback, each marked simulated or measured.

### Demo script, about three minutes

1. **Act.** A fresh competitor offer arrives. The card shows the evidence, the relevance and one costed action.
2. **Blocked.** The agent's first choice exceeds the budget. The check fails on screen and the agent picks a cheaper allowed action.
3. **Do nothing.** An old or undated signal arrives, such as the Third Wave Coffee gift box reported about December 2024. The card recommends no action and says why.
4. **Draft held.** A cultural signal from a poster produces a draft from an approved template. It stays in draft until the marketer approves.
5. **Confidential rule.** A draft that would touch the January 11 price revision is stopped by the content check.
6. **Learn.** After a rejection with a reason, the same kind of signal gets a different recommendation.
7. **Close.** The architecture slide with the AgentCore services, and the evaluation numbers against Campaign\_History.

## 24-hour build plan

The core workflow is working by hour 13, which leaves time for evaluation, the extensions and the pitch. The owner split is a suggestion: Uma on decision logic and evaluation, Santhosh on deployment and interface.

| Hours | Work | Owner |
| --- | --- | --- |
| 0 to 1 | Ingest script: every sheet to JSON in S3 | Uma |
| 0 to 3 | Skeleton Strands agent on AgentCore Runtime; Gateway with one Lambda tool; Cognito authoriser | Santhosh |
| 1 to 2 | Poster extraction with Claude vision and manual check of all 14 | Uma |
| 2 to 4 | Signal table, date normalisation, evidence scoring | Uma |
| 3 to 9 | Inbox interface: feed, decision card, agent steps, buttons | Santhosh |
| 4 to 9 | Relevance, trigger match, cost function, final choice, do-nothing rule | Uma |
| 9 to 13 | Constraint checks, Policy rules, retry loop, decision log in Memory | Both |
| 13 to 16 | Replay the full feed, score against Campaign\_History, tune thresholds | Uma |
| 13 to 16 | Approval flow, decision log screen, feedback labels | Santhosh |
| 16 to 20 | Extensions in order: drafts from templates, content checks, learning loop | Both |
| 20 to 24 | Pitch deck, one-page recommendation, architecture write-up, five rehearsals, backup video | Both |

Two checkpoints decide whether to change course:

- **Hour 3:** if the agent is not running on AgentCore Runtime, run the same Strands agent on Lambda or ECS and keep Gateway and Memory.
- **Hour 16:** if the core must-haves are not all working, skip the extensions and spend the time on the core and the demo.

## Risks and fallbacks

The largest risk is that nobody on the team has deployed to AgentCore Runtime before. The other risks are smaller and each has a fallback.

| Risk | Fallback |
| --- | --- |
| First AgentCore deployment fails or takes too long | Use direct code deployment; if the CLI cannot create IAM roles, deploy with boto3 and `nxt-hack-app-role`; at hour 3 switch to Lambda or ECS |
| Gateway authoriser setup stalls | Call the Lambda tools directly from the agent until Gateway works; Policy then moves into tool code |
| Bedrock throttling during the demo | Cached results per signal ID, a pre-run before going on stage, a 60-second timeout per step |
| Poster text misread by the vision model | Manual check of all 14 at ingest; unreadable fields marked unverified |
| Trigger or action sheets differ from what their names suggest | Read sheets 4.1, 4.2, 2.14 and 2.15 before writing any tool |
| Do-nothing threshold set wrongly | Tune against Campaign\_History in hours 13 to 16 and report the result |
| Live demo fails | Fixed inputs, rehearsed order, recorded backup video |
| Reused open-source code breaks a rule | Confirm the hackathon's rules on open-source code and credit the AWS samples in the architecture write-up |

## Open questions

These points are unverified and several change the build, so they come first on the day.

- [ ] Is this the right data pack? Its title reads "N5 Part 1" while the challenge drawn is N4, though the contents match Momentum Sense.
- [ ] Which AgentCore services are enabled in the sandbox: Runtime, Gateway, Memory, Policy, Evaluations, Observability?
- [ ] Can the AgentCore CLI create IAM roles, or must every deployment use `nxt-hack-app-role`?
- [ ] Which Claude models are enabled, and is prompt caching available?
- [ ] Is A00 the do-nothing action?
- [ ] What do the Triggers and Action\_Library columns contain, and do triggers name actions by ID?
- [ ] What exactly do Guardrails, Budget and Channels\_Comms limit?
- [ ] What do the 14 posters show: competitor offers, cultural events or Roast Republic's own creatives?
- [ ] How are signals dated in the channel tabs, and does the Posters tab reference image file names?
- [ ] Does Campaign\_History record an outcome per action that can serve as its value?
- [ ] What are the judging criteria, and does the AgentCore bonus depend on how many services are used?
- [ ] Do the hackathon rules allow open-source starting code?

## Pitch positioning and roadmap

Momentum Sense is a decision factory: the governed loop of a software factory applied to marketing decisions. Signals go in, approved and costed actions come out, and every decision improves the next one.

Three points separate it from asking a chat assistant for competitive analysis:

- **Guarantees.** Budget and contact rules are enforced outside the model, so the agent cannot overspend.
- **A closed set of actions.** Every recommendation is an approved, costed action the marketer can act on at once.
- **Knowing when not to act.** Do-nothing is a scored, justified outcome with a threshold tuned on past results.

A one-line pitch: anyone can ask an AI what a competitor is doing; Momentum Sense decides what the brand is allowed to do about it, shows why, and waits for sign-off.

### Roadmap after the hackathon

- **Live intake.** Connect real sources through the same Gateway. Nothing downstream changes, because the agent only sees signals in a standard format.
- **Portfolio mode.** Allocate budget across a batch of signals as a knapsack problem, solved in AgentCore Code Interpreter.
- **Similarity search at scale.** Move trigger and campaign matching to S3 Vectors when signals and campaigns number in the thousands.
- **Momentum Sense as an MCP server.** Expose pending recommendations and approvals as tools for other assistants.
- **More markets.** Load another market's rules, calendar and action library without changing the agent.
