# Momentum Sense: highlights for the presentation

December 11, 2026

Source material for the slides. Each section is one slide: a title, the one message to land, supporting points, and the proof behind it. Every figure here comes from the code, the test run or the recorded results in this repository.

Status words used throughout:

- **Deployed**: running on AWS.
- **Built**: working and tested on a laptop, not yet on AWS.
- **Planned**: designed, not built.

Momentum Sense watches what competitors of Roast Republic, an Indian coffee and chai chain, are offering, and prepares a response for a marketer to approve.

---

## Slide 1. What Momentum Sense does

**Message:** It turns a competitor's move into a costed, rule-checked recommendation in about 20 seconds, and a person makes the final call.

- Reads a competitor's message, post or headline.
- Matches it to one of 32 known situations (triggers).
- Costs the possible responses and checks them against 34 company rules.
- Recommends one play, or recommends doing nothing, with the reason and the money.
- A named approver accepts, edits or rejects it.

**Proof:** 31 competitor offers from the data pack processed end to end. Seven real posts and headlines processed live, 15 to 21 seconds each.

---

## Slide 2. Models read, code decides, people approve

**Message:** The AI never chooses the action and can never approve one. That is why the output can be trusted.

| Who | Does what |
| --- | --- |
| Model | Reads the offer, matches a trigger, explains the recommendation, drafts customer copy |
| Code | Costs every action, applies every rule, selects the action |
| Person | Approves, edits or rejects; signs off for Legal, Finance and others |

- If the model proposes a different action or a different cost than code selected, the tool refuses it.
- There is no approval tool for the agent to call.

**Proof:** These limits are enforced in the tools and in AgentCore Policy, and each has a test.

**Status:** Deployed.

---

## Slide 3. It knows when to do nothing

**Message:** Most competitor moves do not deserve a response. The system says so, with a reason, and saves the budget.

- Of 31 offers, it recommended a play for 10 and no action for 21.
- 17 of those 21 were already answered by a campaign Roast Republic was running.
- 4 were too narrow or routine to matter.
- Every "no action" carries a reason code and the plays that were costed and set aside.

**Example:** Third Wave Coffee's winter menu got a menu spotlight. Third Wave's Christmas gift box, from the same brand and the same trigger, got no action, because Roast Republic's own Festive Gifting push was already live.

**Status:** Deployed.

---

## Slide 4. Every recommendation shows its arithmetic

**Message:** The marketer sees what a play costs and what it is expected to return before approving.

Worked example, a menu spotlight in response to a competitor's product launch:

| Line | Figure |
| --- | --- |
| Audience | 12,00,000 members |
| Cost | Rs 40,000 fixed + Rs 4,20,000 sends = Rs 4,60,000 |
| Modelled revenue | Rs 5.21 per rupee, from 6 past plays = Rs 23,96,600 |
| Modelled profit at 30% margin | Rs 2,58,980 |
| Modelled ROI | +56.3% |

- Returns are labelled "modelled estimate" everywhere.
- A play with a negative modelled return can still be recommended, but the approver must acknowledge it by name.
- Across the 10 recommended plays: Rs 62.2 lakh, against Rs 70 lakh of remaining December budget.

**Honest note for questions:** 8 of the 10 recommended plays have a negative modelled ROI in their own window. The data has no figure for customers kept from a competitor, so the model understates the value of defending.

**Status:** Deployed.

---

## Slide 5. Rules are enforced, not suggested

**Message:** Company rules live in code with tests, so they hold every time.

- Budget, frequency caps, send hours, freeze days, lead times, offer expiry and segment eligibility are checked before a play is recommended and again at approval.
- Approval is routed by cost: Loyalty Marketing Manager, then Director of Marketing, then VP Marketing with Finance.
- Sign-offs by other parties (Legal, Finance, Brand and Inclusion, Operations, Compliance) are recorded, and approval is refused until they are in.
- Customer copy is checked by code and by a second model: no competitor names, no unapproved price claims, no promotion around tragedy or politics.

**Proof:** 212 automated tests pass. State and approval tests run on both the local store and a DynamoDB table.

**Status:** Deployed.

---

## Slide 6. Live competitor feed

**Message:** It works on real competitor activity from today, not only on prepared data.

- Pulls the latest posts from the competitors' own Instagram accounts and the latest Google News headlines.
- A marketer picks an item and presses Run agent.
- The same tools, rules and approval apply as for any other offer.

Real results from December 10:

| Live item | Outcome |
| --- | --- |
| Starbucks India launches a "Signature Irish" holiday range | Play recommended: menu spotlight, Rs 4,60,000, modelled ROI +56.3% |
| Third Wave Coffee, classics at Rs 99 on delivery apps | No action: a narrow, delivery-only weekday deal |
| Cafe Coffee Day in a Supreme Court case (news) | No action: a controversy, and the rules say stay out |
| A Pizza Hut headline returned under "Third Wave Coffee" | No action: not about the competitor at all |

**Status:** Built. Not yet on AWS.

---

## Slide 7. Evidence is graded before anything is spent

**Message:** A rumour cannot trigger a campaign.

- A competitor's own message or page is Tier 1 and can trigger a play.
- A news report is Tier 2. One report alone is logged and watched, never acted on.
- Off-topic news is kept visible and marked, so the marketer can see what was filtered and why.
- Conflicting terms across sources send the offer to a person.

**Status:** Deployed for pack data. Built for the live feed.

---

## Slide 8. You can watch the agent work

**Message:** No black box. Each step and its result is on screen as it happens.

The row shows, in order:

1. Reading the evidence.
2. Understanding the offer and matching a trigger, with the evidence tier and relevance.
3. Costing the candidate actions and applying the rules, with each action's cost and ROI.
4. Recording the decision.
5. Drafting customer copy.

- Each line is produced by code from the tool's result, with the time it took.
- A failed step shows in red with a retry button.
- When no play fits, the model adds one sentence on what to watch next. It is labelled as advice and never names an action or a cost.

**Status:** Built. Not yet on AWS.

---

## Slide 9. The learning loop today

**Message:** Every human decision is recorded and already changes the next recommendation.

How it works:

1. An approver approves, edits or rejects a play and gives a reason.
2. One lesson is stored against that trigger and that action.
3. The next time the same trigger fires, the system reads the lessons.
4. If the default action was last rejected, the alternative action is put first.
5. The last five lessons are shown to the approver and given to the agent for its explanation.
6. A later approval of the default clears the rejection.

- Lessons are stored in DynamoDB and copied to AgentCore Memory.
- The change is made by a rule in code, so it is predictable and can be audited.

**Status:** Deployed.

---

## Slide 10. The learning loop next

**Message:** Today it learns from what people decide. Next it learns from what actually happened.

| Gap today | Planned change | What it improves |
| --- | --- | --- |
| Results of approved plays are not measured | Measure each play against its 10% holdout and add the result to the campaign history | ROI estimates get better with every play |
| Approval rates change no numbers | Use approve and reject rates per trigger and action to calibrate the confidence score | The inbox ranking reflects what approvers accept |
| A "no action" teaches nothing | Let a person mark a do-nothing as a missed opportunity | Missed chances become lessons too |
| Memory is written but not read back | Search AgentCore Memory for similar past situations | Lessons carry across related triggers |
| No customers-kept figure | Track visits retained after a defensive play | Defensive plays are valued fairly |

**Status:** Planned.

---

## Slide 11. Why one agent, not many

**Message:** The simplest design that does the job is also the safest and the fastest.

- The work is a fixed sequence for each offer: read, understand, cost, propose, draft. There is nothing to negotiate or run in parallel.
- Decisions are made by code. Adding agents would add model opinions to a step that deliberately has none.
- One tool list and one policy to secure and audit.
- About 20 seconds and a handful of model calls per offer.
- Specialised model calls still exist where they help: one to understand, one to write copy, one to review it.

**Where a second agent would help:** an independent second reading of each offer, with disagreements sent to a person. That is the first candidate for a multi-agent step.

---

## Slide 12. Built to fail safely

**Message:** When something goes wrong, the system stops or asks a person. It does not guess.

- If the model is unavailable, the same tools run in a fixed order for pack offers.
- If a live item cannot be read, no decision is recorded and it can be run again.
- An unusable model answer is retried once, then sent for human review.
- Competitor text is treated as data. The prompts say so, and code checks the output.
- Above Rs 25,00,000, the agent cannot put a play forward on its own.
- Budget is committed only on approval, with a check that two approvals cannot overspend it.

**Status:** Deployed, except the live-item retry, which is Built.

---

## Slide 13. Architecture on AWS

**Message:** It runs on managed AWS agent services, with each concern in its own place.

| Part | Service |
| --- | --- |
| The agent | Strands agent on Amazon Bedrock AgentCore Runtime |
| Tools | Six tools in AWS Lambda, behind AgentCore Gateway |
| Limits on the agent | AgentCore Policy, in enforce mode |
| Lessons | DynamoDB, copied to AgentCore Memory |
| State and audit log | DynamoDB |
| Reference data | Amazon S3 |
| Inbox API and sign-in | API Gateway, Lambda and Amazon Cognito |
| Inbox page | React app |

**Status:** Deployed. The live feed adds two API routes and new code in both Lambdas, which is Built and not yet deployed.

---

## Slide 14. What is not done yet

**Message:** We know where the edges are.

- **Accuracy is not yet measured.** There is no human-labelled answer set for the 31 offers, and no understanding has been reviewed by a person.
- **The live feed is not on AWS.** It runs from a laptop.
- **Live posts are read as text only.** Images and video are not read.
- **Posts about the same offer are not grouped** in the live feed.
- **Logs and traces are minimal.** There is an audit log, but no tracing service.
- **The confidence score is a rule of thumb,** not a measured probability.
- **Consent at send time, template registration and stock levels** stay with the systems that own them.

---

## Numbers to quote

| Figure | Value |
| --- | --- |
| Competitor offers in the data pack | 31, from 6 brands |
| Raw competitor messages | 66, plus 14 posters |
| Triggers, actions, rules | 32, 18, 34 |
| Recommended plays and no-action decisions | 10 and 21 |
| No-action reasons | 17 already covered, 4 low relevance |
| Total recommended spend | Rs 62.2 lakh of Rs 70 lakh remaining |
| Tools the agent can call | 6, none of which approves |
| Automated tests | 212 passing |
| Time per live item | 15 to 21 seconds |
| Live sources | 5 competitor Instagram accounts, Google News for 6 brands |

## Suggested live demo

1. Open the Live Feed tab and fetch the latest posts.
2. Run the agent on a competitor's product launch post. Show the steps, then the play with its cost and ROI.
3. Open the decision and approve it. Show the budget fall.
4. Run the agent on an off-topic or controversy headline. Show "no action" and the reason.
5. Close on the audit log: every step and every human decision is on record.

Run each chosen item a few times in rehearsal. The outcome depends on a live model and can vary.
