"""Step 10, local form: the tools the agent may call. Each is a plain function over the modules already built,
with a JSON schema the model sees. On AgentCore the same functions sit behind Gateway as Lambda tools.

  list_new_offers       offers with no decision yet
  get_offer             the messages and poster text for one offer
  understand_offer      model reads the offer and matches a trigger; code checks the answer
  evaluate_candidates   code costs and checks each candidate action and applies the selection policy
  propose_action        records the decision for a person to approve (or logs a do-nothing)
  create_draft          customer copy for a pending play, checked by code and by a reviewer model

What the agent cannot do, enforced here and not in the prompt:
  - approve, edit or reject anything, record a sign-off, or acknowledge a soft rule: src/approval.py is not in this list
  - propose an action other than the one the policy selected, or one that failed a hard check
  - propose a play above the cost cap (the stand-in for AgentCore Policy on propose_action)
  - decide an offer twice
"""
from pathlib import Path
import datetime as dt, json, os, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import business_time, drafts, signoffs  # noqa: E402
from audience import calendar_sends  # noqa: E402
from decision_core import cost_tiers, load, num, top_tier_min_inr  # noqa: E402
from run_offer import decide  # noqa: E402
from understand_offer import TZ, gather, understand  # noqa: E402

# Above this R01 needs the top tier, so the agent may not put the play forward itself. None: read the threshold from
# the approval matrix. MS_AGENT_COST_CAP_INR overrides it. AgentCore Policy holds the same number and is set by hand.
COST_CAP_INR = int(os.environ["MS_AGENT_COST_CAP_INR"]) if os.environ.get("MS_AGENT_COST_CAP_INR") else None
CONFIDENCE_WORDS = {"High": 3, "Medium": 2, "Low": 1}


def cost_cap():
    return COST_CAP_INR if COST_CAP_INR is not None else top_tier_min_inr()

SPECS = [
    ("list_new_offers", "List competitor offers that have no decision yet, oldest first.", {}),
    ("get_offer", "Read one offer: every message about it and the text extracted from its posters.", {"offer_id": "string"}),
    ("understand_offer", "Understand one offer and match it to a trigger. Returns the summary, trigger, route, relevance, "
     "whether one of our own campaigns already covers it, and flags.", {"offer_id": "string"}),
    ("evaluate_candidates", "Cost and check each candidate action for an understood offer and apply the selection policy. "
     "Returns the candidates with blocks and flags, the selected action with its reason code, and lessons from earlier approvals.",
     {"offer_id": "string"}),
    ("propose_action", "Record the decision. action_id and cost_inr must be the selected action's, from evaluate_candidates. "
     "justification: two plain sentences for the approver, using only facts from the tool results. "
     "concern: optional, one sentence, if something in the evidence looks wrong and a person should check it.",
     {"offer_id": "string", "action_id": "string", "cost_inr": "integer", "justification": "string", "concern": "string?"}),
    ("create_draft", "Write customer copy for an offer whose decision is pending approval.", {"offer_id": "string"}),
]


def tool_specs():
    """The chat-completions 'tools' list."""
    out = []
    for name, description, params in SPECS:
        props = {k: {"type": v[:-1] if v.endswith("?") else v} for k, v in params.items()}
        out.append({"type": "function", "function": {"name": name, "description": description, "parameters": {
            "type": "object", "properties": props, "required": [k for k, v in params.items() if not v.endswith("?")],
            "additionalProperties": False}}})
    return out


class Toolbox:
    def __init__(self, ctx, state):
        self.ctx, self.state = ctx, state
        ctx.state = state
        self.understood, self.evaluated = {}, {}
        self.offers = {o["offer_id"]: o for o in load("signals/offers.json")}
        if (ctx.config.get("frequency") or {}).get("seed_from_calendar"):     # R04: what our own campaigns already sent
            state.seed_sends(calendar_sends(load("reference/rules/campaign_calendar.json"), TZ))

    def call(self, name, args):
        """Run one tool. Errors come back as {"error": ...} so the model can read them and correct itself."""
        if name not in {s[0] for s in SPECS}:
            return {"error": f"unknown tool {name}"}
        offer_id = (args or {}).get("offer_id")
        if name != "list_new_offers" and offer_id not in self.offers:
            return {"error": f"unknown offer_id {offer_id!r}"}
        try:
            return getattr(self, name)(**(args or {}))
        except TypeError as e:
            return {"error": f"bad arguments for {name}: {e}"}

    # ---------- the tools ----------
    def list_new_offers(self):
        new = [o for o in self.offers.values() if self.state.offer_status(o["offer_id"]) is None]
        return {"offers": [{k: o[k] for k in ("offer_id", "brand", "first_seen", "channels", "n_signals")}
                           for o in sorted(new, key=lambda o: o["first_seen"])]}

    def get_offer(self, offer_id):
        offer, messages, posters, *_ = gather(offer_id)
        return {"offer": offer, "messages": messages, "posters": posters}

    def understand_offer(self, offer_id):
        u = self.understood[offer_id] = understand(offer_id, use_model=self.ctx.use_model)
        self.state.save_work(offer_id, understood=u)
        self.ctx.understandings.append(u)
        keep = ("offer_id", "brand", "summary", "mechanic", "terms", "offer_start", "offer_end", "metros", "trigger_id", "trigger_reason",
                "route", "relevance", "covered_by", "condition_checks", "evidence", "conflict", "flags", "produced_by", "reviewed_by_human")
        return {k: u.get(k) for k in keep}

    def evaluate_candidates(self, offer_id):
        understood = self.understood.get(offer_id) or self.state.load_work(offer_id).get("understood")
        if understood is None:
            return {"error": "call understand_offer for this offer first"}
        use_model, self.ctx.use_model = self.ctx.use_model, False          # the agent writes the justification itself
        try:
            d = self.evaluated[offer_id] = decide(offer_id, self.ctx, understood)
        finally:
            self.ctx.use_model = use_model
        self.state.save_work(offer_id, evaluated=d)
        slim = [{"action_id": c["action_id"], "name": c["name"], "ok": c["ok"], "blocks": c["blocks"], "flags": c["flags"],
                 "cost_inr": c["cost"]["total_inr"], "approval_tier": c["approval_tier"], "confidence_cap": c["confidence_cap"],
                 "confidence_score": c.get("confidence_score"),
                 "proposed_start": c["proposed_start"], "expected_return": c["expected_return"],
                 "required_signoffs": [f"{s['id']} ({s['party']})" for s in c.get("required_signoffs", [])],
                 "to_acknowledge": [a["rule"] for a in c.get("acknowledge", [])]} for c in d["candidates"]]
        return {"offer_id": offer_id, "trigger": f"{d['trigger_id']} {d['trigger_name']}", "audience": d["audience"], "candidates": slim,
                "selected": {"action_id": d["recommended_action_id"], "name": d["recommended_action_name"],
                             "reason_code": d["reason_code"], "note": d["reason_note"]},
                "lessons": d["lessons"]}

    def propose_action(self, offer_id, action_id, justification, cost_inr=None, concern=None):
        if self.state.offer_status(offer_id) is not None:
            return {"error": f"{offer_id} already has a decision with status '{self.state.offer_status(offer_id)}'"}
        d = self.evaluated.get(offer_id) or self.state.load_work(offer_id).get("evaluated")
        if d is None:
            return {"error": "call evaluate_candidates for this offer first"}
        if action_id != d["recommended_action_id"]:
            return {"error": f"the policy selected {d['recommended_action_id']} ({d['reason_code']}); propose that action. "
                             "If you disagree, say why in 'concern' and a person will see it."}
        if cost_inr is None:
            return {"error": "cost_inr is required: the selected action's cost from evaluate_candidates"}
        try:
            cost_matches = int(cost_inr) == int(d["cost_inr"])
        except (TypeError, ValueError):
            return {"error": f"cost_inr must be a whole number; got {cost_inr!r}"}
        if not cost_matches:
            return {"error": f"cost_inr must be the selected action's cost, {d['cost_inr']}"}
        if not (justification or "").strip():
            return {"error": "a justification is required"}
        claimed = re.search(r"\b(high|medium|low) confidence\b", justification.lower())          # R11
        if claimed and d.get("confidence") and CONFIDENCE_WORDS[claimed.group(1).title()] > CONFIDENCE_WORDS[d["confidence"]]:
            return {"error": f"R11: confidence for this action is capped at {d['confidence']}; do not state a higher one"}
        d = dict(d, justification=justification.strip()[:800], justification_source=getattr(self.ctx, "justification_source", "template"))
        if (concern or "").strip():
            d["flags"] = d["flags"] + [f"Agent concern: {concern.strip()[:300]}"]
        if d["cost_inr"] > cost_cap():
            d["status"] = "needs_review"
            d["flags"] = d["flags"] + [f"Policy: Rs {d['cost_inr']:,} is above the agent's cap of Rs {cost_cap():,}; a person must raise this play"]
        if d["status"] != "logged":
            self._set_due_times(d)
        self.state.save_decision(d)
        self.state.log({"at": self.ctx.now.isoformat(), "event": "proposal", "offer_id": offer_id, "by": "agent",
                        "action_id": d["recommended_action_id"], "reason_code": d["reason_code"], "cost_inr": d["cost_inr"],
                        "result": d["status"]})
        return {"offer_id": offer_id, "status": d["status"], "action_id": d["recommended_action_id"], "cost_inr": d["cost_inr"],
                "approval_tier": d["approval_tier"]}

    def _set_due_times(self, d):
        """Turnarounds from the approval matrix, counted from the proposal. Kept on the decision so the inbox can show
        what is overdue. ctx.now is the simulated business date; a live system would use the real time here."""
        hours = self.ctx.config.get("business_hours")
        tier = next((t for t in cost_tiers(self.ctx.matrix) if t["approver"] == d.get("approval_tier")), None)
        due = business_time.due(self.ctx.now, (tier or {}).get("turnaround"), hours)
        d["approval_due_at"] = d.get("approval_due_at") or (due.isoformat() if due else None)
        for s in d.get("signoffs", []):
            ready = business_time.due(self.ctx.now, s.get("turnaround"), hours)
            s["due_at"] = s.get("due_at") or (ready.isoformat() if ready else None)
        if d.get("proposed_start"):
            lead = dt.timedelta(hours=num(self.ctx.actions[d["recommended_action_id"]].get("min_lead_time_hours")))
            d["latest_approval_at"] = (dt.datetime.fromisoformat(d["proposed_start"]) - lead).isoformat()

    def create_draft(self, offer_id):
        d = self.state.decision(offer_id)
        if d is None or d["status"] != "pending_approval":
            return {"error": f"drafts are only written for decisions pending approval; {offer_id} is '{(d or {}).get('status')}'"}
        d["draft"] = drafts.create_draft(d, use_model=self.ctx.use_model)
        # the copy can add sign-offs the action alone did not need: registered templates, a stated price, goodwill points
        action = self.ctx.actions[d["recommended_action_id"]]
        reqs = signoffs.required(action, self.ctx.triggers.get(d["trigger_id"]), dt.datetime.fromisoformat(d["proposed_start"]),
                                 self.ctx.key_dates, d["approval_tier"], d["draft"]["copy"], self.ctx.matrix)
        d["signoffs"] = signoffs.merge(d.get("signoffs"), reqs)
        self._set_due_times(d)
        self.state.save_decision(d)
        self.state.log({"at": self.ctx.now.isoformat(), "event": "draft", "offer_id": offer_id, "by": "agent",
                        "result": d["draft"]["status"], "findings": d["draft"]["findings"]})
        return {k: d["draft"].get(k) for k in ("status", "copy", "findings", "attempts", "note")}
