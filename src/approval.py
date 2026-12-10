"""Step 7: approval and the decision log. Only a person calls this; it is not in the agent's tool list.

approve(state, offer_id, outcome, approver, role, reason, edits=None)
  outcome   approve | edit | reject.  A named approver and a reason are required for all three (R03).
  role      must be the decision's approval tier or a higher one (R01).
  edits     for "edit": {"action_id": "A12"}, another candidate that passed its checks.

On approve or edit the state rules are checked again, because other plays may have been approved since the
recommendation was made: remaining budget (R02), 2 promotional messages in 7 days (R04), trigger cooldown.
Then budget is committed, the sends and the trigger date are recorded, and one lesson line is written.
Every call, refused ones included, is appended to the decision log.

  .venv/bin/python src/approval.py SB01 approve --by "Uma" --role "Director of Marketing" --reason "Matches our Dec 24 plan"
  .venv/bin/python src/approval.py CH01 edit --action A11 --by ... --role ... --reason ...
  .venv/bin/python src/approval.py --log
"""
from pathlib import Path
import argparse, copy, datetime as dt, json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import by_id, is_promotional, load, num, sends_messages  # noqa: E402
from state import BudgetExceeded, State  # noqa: E402
from understand_offer import now as runtime_now  # noqa: E402

ROLES = ["Loyalty Marketing Manager", "Director of Marketing", "VP Marketing and Finance"]      # R01, lowest first
OUTCOMES = ("approve", "edit", "reject")
FEEDBACK_SOURCES = ("simulated", "measured")


class ApprovalError(ValueError):
    """The approval was refused; the message says which rule."""


def _state_blocks(state, d, action, trigger, start, at, budget_rows):
    """R02, R04 and cooldown against the state as it is now."""
    blocks, month = [], start.strftime("%Y-%m")
    remaining = state.budget_remaining(month, budget_rows)
    if d["cost_inr"] > remaining:
        blocks.append(f"R02: cost Rs {d['cost_inr']:,} exceeds the Rs {remaining:,.0f} left for {month}")
    if is_promotional(action) and sends_messages(action):
        for seg in d["audience"]["segment_ids"]:
            if state.promo_messages_last_7d(seg, start) >= 2:
                blocks.append(f"R04: segment {seg} already has 2 promotional messages within 7 days of {start:%d %b}")
    last = state.trigger_last_fired(trigger["trigger_id"])
    if last and (at - last).days < num(trigger.get("cooldown_days")):
        blocks.append(f"Trigger {trigger['trigger_id']} is in cooldown ({num(trigger['cooldown_days']):.0f} days, last fired {last:%d %b})")
    return blocks


def approve(state, offer_id, outcome, approver, role, reason, edits=None, at=None):
    at = at or runtime_now()
    entry = {"at": at.isoformat(), "event": "approval", "offer_id": offer_id, "outcome": outcome, "approver": approver,
             "role": role, "reason": reason, "edits": edits, "by": "human"}
    try:
        d = _approve(state, offer_id, outcome, approver, role, reason, edits, at)
    except ApprovalError as e:
        state.log({**entry, "result": "refused", "detail": str(e)})
        raise
    state.log({**entry, "result": d["status"], "action_id": d["recommended_action_id"], "cost_inr": d["cost_inr"]})
    return d


def _approve(state, offer_id, outcome, approver, role, reason, edits, at):
    if outcome not in OUTCOMES:
        raise ApprovalError(f"outcome must be one of {', '.join(OUTCOMES)}")
    if not (approver or "").strip() or not (reason or "").strip():
        raise ApprovalError("R03: a named approver and a reason are required")
    if role not in ROLES:
        raise ApprovalError(f"role must be one of: {'; '.join(ROLES)}")
    d = copy.deepcopy(state.decision(offer_id))          # nothing changes in state unless every check passes
    if d is None:
        raise ApprovalError(f"no decision for {offer_id}")
    if d["status"] != "pending_approval":
        raise ApprovalError(f"{offer_id} is '{d['status']}', not pending approval")
    actions = by_id(load("reference/actions/action_library.json"), "action_id")
    trigger = by_id(load("reference/actions/triggers.json"), "trigger_id")[d["trigger_id"]]

    if outcome == "edit":
        row = next((c for c in d["candidates"] if c["action_id"] == (edits or {}).get("action_id")), None)
        if row is None or not row["ok"] or row["action_id"] in ("A00", d["recommended_action_id"]):
            ok = [c["action_id"] for c in d["candidates"] if c["ok"] and c["action_id"] not in ("A00", d["recommended_action_id"])]
            raise ApprovalError(f"an edit must switch to another candidate that passed its checks: {ok or 'none available'}")
        d.update(recommended_action_id=row["action_id"], recommended_action_name=row["name"], cost_inr=row["cost"]["total_inr"],
                 proposed_start=row["proposed_start"], approval_tier=row["approval_tier"], confidence=row["confidence_cap"],
                 edited_from=d["recommended_action_id"])
    if ROLES.index(role) < ROLES.index(d["approval_tier"]):
        raise ApprovalError(f"R01: Rs {d['cost_inr']:,} needs {d['approval_tier']}; {role} cannot decide it")

    action, start = actions[d["recommended_action_id"]], dt.datetime.fromisoformat(d["proposed_start"])
    if outcome != "reject":
        budget_rows = load("reference/rules/budget.json")
        blocks = _state_blocks(state, d, action, trigger, start, at, budget_rows)
        if blocks:
            raise ApprovalError("; ".join(blocks))
        try:
            state.commit_budget(start.strftime("%Y-%m"), d["cost_inr"], offer_id, at, base_rows=budget_rows)
        except BudgetExceeded as e:
            raise ApprovalError(str(e))
        if is_promotional(action) and sends_messages(action):
            for seg in d["audience"]["segment_ids"]:
                state.record_send(seg, start, offer_id)
        state.record_trigger(trigger["trigger_id"], at)

    d["status"] = "rejected" if outcome == "reject" else "approved"
    d["approval"] = {"outcome": outcome, "approver": approver.strip(), "role": role, "reason": reason.strip(), "at": at.isoformat()}
    state.save_decision(d)
    # step 11: one lesson line per outcome. A rejection is recorded against the action that was rejected.
    verb = {"approve": "approved", "edit": f"changed from {d.get('edited_from')} and approved", "reject": "rejected"}[outcome]
    lesson_action = d.get("edited_from") if outcome == "edit" else d["recommended_action_id"]
    state.add_lesson(trigger["trigger_id"], lesson_action, "reject" if outcome != "approve" else "approve",
                     f"{trigger['trigger_id']} with {lesson_action} {verb} ({offer_id}, {role}): {reason.strip()}", at)
    return d


def record_feedback(state, offer_id, source, result, at=None):
    """What happened after an approved play. source says whether the numbers are simulated or measured against a holdout."""
    if source not in FEEDBACK_SOURCES:
        raise ApprovalError(f"feedback source must be one of {', '.join(FEEDBACK_SOURCES)}")
    d = state.decision(offer_id)
    if d is None or d["status"] != "approved":
        raise ApprovalError(f"{offer_id} has no approved play")
    d["feedback"] = {"source": source, **result}
    state.save_decision(d)
    state.log({"at": (at or runtime_now()).isoformat(), "event": "feedback", "offer_id": offer_id, "source": source, **result})
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("offer_id", nargs="?")
    ap.add_argument("outcome", nargs="?", choices=OUTCOMES)
    ap.add_argument("--by"), ap.add_argument("--role"), ap.add_argument("--reason"), ap.add_argument("--action")
    ap.add_argument("--log", action="store_true", help="print the decision log")
    a = ap.parse_args()
    state = State()
    if a.log or not a.offer_id:
        for e in state.read_log():
            print(json.dumps(e, ensure_ascii=False))
        return
    try:
        d = approve(state, a.offer_id, a.outcome, a.by, a.role, a.reason, {"action_id": a.action} if a.action else None)
    except ApprovalError as e:
        sys.exit(f"refused: {e}")
    print(f"{d['offer_id']}: {d['status']}, {d['recommended_action_id']} Rs {d['cost_inr']:,}")


if __name__ == "__main__":
    main()
