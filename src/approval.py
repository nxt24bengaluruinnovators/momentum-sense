"""Step 7: approval, sign-offs and the decision log. Only a person calls this; nothing here is in the agent's tool list.

approve(state, offer_id, outcome, approver, role, reason, edits=None, acknowledged=None)
  outcome       approve | edit | reject.  A named approver and a reason are required for all three (R03).
  role          must be the decision's approval tier or a higher one (R01). Tiers come from the approval matrix.
  edits         for "edit": {"action_id": "A12"}, another candidate that passed its checks.
  acknowledged  the soft rules the approver accepts by name, e.g. ["R29", "ROI"]. Approve and edit are refused
                until every rule in the decision's `acknowledge` list is named.

sign_off(state, offer_id, signoff_id, outcome, signer, role, note, details=None)
  A party other than the cost approver records its sign-off (Legal, Brand and Inclusion, Finance, Operations,
  Compliance and Campaign Ops, Customer Care). outcome: sign | decline. A cost approver cannot sign for a party.

On approve or edit, in this order: the role (R01), every required sign-off is signed, every soft rule is
acknowledged, the holdout is in place (R07), then the state rules again because other plays may have been approved
since the recommendation: remaining budget (R02), 2 promotional messages in 7 days (R04), trigger cooldown.
Then budget is committed, the sends and the trigger date are recorded, and one lesson line is written.
Every call, refused ones included, is appended to the decision log.

  .venv/bin/python src/approval.py SB01 approve --by "Director" --role "Director of Marketing" --reason "Matches our Dec 24 plan" --ack R29 R30 ROI
  .venv/bin/python src/approval.py SB01 sign template_registration --by "Ops lead" --role "Campaign Ops lead" --note "registered" --detail whatsapp_template=wa_2x_dec24
  .venv/bin/python src/approval.py CH01 edit --action A11 --by ... --role ... --reason ...
  .venv/bin/python src/approval.py --log
"""
from collections.abc import Sequence
from pathlib import Path
import argparse, copy, datetime as dt, json, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signoffs  # noqa: E402
from decision_core import by_id, cost_roles, is_promotional, load, num, sends_messages  # noqa: E402
from state import BudgetExceeded, StaleDecision, State  # noqa: E402
from understand_offer import now as runtime_now  # noqa: E402


class _Roles(Sequence):
    """Cost approvers, lowest tier first (R01), read from the approval matrix when first used.
    Read lazily: on Lambda the data is synced from S3 after this module is imported."""
    def __getitem__(self, i):
        return cost_roles()[i]

    def __len__(self):
        return len(cost_roles())


ROLES = _Roles()
OUTCOMES = ("approve", "edit", "reject")
SIGN_OUTCOMES = ("sign", "decline")
OPEN_STATUSES = ("pending_approval", "needs_review")
FEEDBACK_SOURCES = ("simulated", "measured")
MIN_HOLDOUT_PCT = 10                                     # R07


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


# ---------- what must be on record before a play can be approved ----------
def pending_overlaps(state, d):
    """R04 ends "plays that overlap in audience must be sequenced or merged". Other plays still waiting for approval
    that message the same segment within 7 days of this one. Worked out when asked, because it depends on the others."""
    if d.get("status") not in OPEN_STATUSES or not d.get("proposed_start"):
        return []
    mine, start = set(d["audience"]["segment_ids"]), dt.datetime.fromisoformat(d["proposed_start"])
    hits = []
    for other in state.all_decisions():
        if other["offer_id"] == d["offer_id"] or other.get("status") not in OPEN_STATUSES or not other.get("proposed_start"):
            continue
        theirs = set(other["audience"]["segment_ids"])
        shared = mine & theirs or ({"S01"} if "S01" in mine | theirs and mine and theirs else set())
        if shared and abs(dt.datetime.fromisoformat(other["proposed_start"]) - start) < dt.timedelta(days=7):
            hits.append(f"{other['offer_id']} ({', '.join(sorted(shared))})")
    if not hits:
        return []
    return [{"rule": "R04", "text": f"R04: also waiting for approval and messaging the same audience within 7 days: "
                                    f"{'; '.join(sorted(hits))}. Sequence or merge."}]


def acknowledgements(state, d):
    """Every soft rule the approver must accept by name: those recorded with the decision, plus R04 overlaps now."""
    action = by_id(load("reference/actions/action_library.json"), "action_id").get(d.get("recommended_action_id"), {})
    out = list(d.get("acknowledge") or [])
    if is_promotional(action) and sends_messages(action):
        out += [a for a in pending_overlaps(state, d) if a["rule"] not in {x["rule"] for x in out}]
    return out


def upgrade(d, actions=None, trigger=None, key_dates=None):
    """A decision recorded before sign-offs and acknowledgements existed is brought up to date before anyone can
    act on it, so an old pending play is never approvable without them."""
    if d.get("status") not in OPEN_STATUSES:
        return d
    actions = actions or by_id(load("reference/actions/action_library.json"), "action_id")
    trigger = trigger or by_id(load("reference/actions/triggers.json"), "trigger_id").get(d.get("trigger_id"))
    key_dates = key_dates if key_dates is not None else load("reference/rules/key_dates.json")
    action = actions[d["recommended_action_id"]]
    start = dt.datetime.fromisoformat(d["proposed_start"]) if d.get("proposed_start") else None
    row = next((c for c in d.get("candidates", []) if c["action_id"] == d["recommended_action_id"]), {})
    if "signoffs" not in d:
        reqs = signoffs.required(action, trigger, start, key_dates, d.get("approval_tier"), (d.get("draft") or {}).get("copy"))
        d["signoffs"] = [signoffs.record(r) for r in reqs]
    if "acknowledge" not in d:
        acks = []
        for flag in row.get("flags", []):
            m = re.match(r"(R29|R30) \(soft\)|(Modelled ROI) -", flag)
            if m and (m.group(1) or "ROI") not in {a["rule"] for a in acks}:
                acks.append({"rule": m.group(1) or "ROI", "text": flag})
        d["acknowledge"] = acks
    if sends_messages(action) and "holdout" not in d.get("audience", {}):
        import math
        size = d["audience"].get("size", 0)
        d["audience"]["holdout"] = {"pct": MIN_HOLDOUT_PCT, "size": math.ceil(size * MIN_HOLDOUT_PCT / 100)}
        d["audience"]["send_size"] = size - d["audience"]["holdout"]["size"]
    return d


# ---------- sign-offs ----------
def sign_off(state, offer_id, signoff_id, outcome, signer, role, note, details=None, at=None):
    at = at or runtime_now()
    entry = {"at": at.isoformat(), "event": "signoff", "offer_id": offer_id, "signoff_id": signoff_id, "outcome": outcome,
             "signer": signer, "role": role, "note": note, "details": details, "by": "human"}
    try:
        d = _sign_off(state, offer_id, signoff_id, outcome, signer, role, note, details, at)
    except ApprovalError as e:
        state.log({**entry, "result": "refused", "detail": str(e)})
        raise
    state.log({**entry, "result": "signed" if outcome == "sign" else "declined"})
    return d


def _sign_off(state, offer_id, signoff_id, outcome, signer, role, note, details, at):
    if outcome not in SIGN_OUTCOMES:
        raise ApprovalError(f"outcome must be one of {', '.join(SIGN_OUTCOMES)}")
    if not (signer or "").strip() or not (note or "").strip():
        raise ApprovalError("R03: a named signer and a note are required")
    d = copy.deepcopy(state.decision(offer_id))
    if d is None:
        raise ApprovalError(f"no decision for {offer_id}")
    if d["status"] not in OPEN_STATUSES:
        raise ApprovalError(f"{offer_id} is '{d['status']}'; sign-offs are only recorded while a play is waiting")
    upgrade(d)
    s = next((x for x in d["signoffs"] if x["id"] == signoff_id), None)
    if s is None:
        # A sign-off that only an alternative needs can be recorded ahead of an edit to that alternative;
        # otherwise the edit could never pass, because nothing could be signed until it had.
        s = next((x for x in d.setdefault("alt_signoffs", []) if x["id"] == signoff_id), None)
        req = next((r for c in d.get("candidates", []) if c.get("ok") and c["action_id"] not in ("A00", d["recommended_action_id"])
                    for r in c.get("required_signoffs", []) if r["id"] == signoff_id), None)
        if s is None and req is not None:
            s = signoffs.record(req)
            d["alt_signoffs"].append(s)
    if s is None:
        raise ApprovalError(f"{offer_id} needs no '{signoff_id}' sign-off; it needs: {[x['id'] for x in d['signoffs']] or 'none'}")
    allowed = signoffs.PARTY_ROLES.get(s["party"], [])
    if role not in allowed:
        raise ApprovalError(f"{s['rule']}: the {s['party']} sign-off is recorded by {' or '.join(allowed) or 'nobody yet'}; {role} cannot")
    details, copy_now = dict(details or {}), (d.get("draft") or {}).get("copy") or {}
    if signoff_id == "template_registration" and outcome == "sign":
        missing = [k for k, ch in (("dlt_template_id", "sms"), ("whatsapp_template", "whatsapp"))
                   if copy_now.get(ch) and not str(details.get(k) or "").strip()]
        if missing:
            raise ApprovalError(f"R31: give {' and '.join(missing)} for the text being registered")
    s.update(status="signed" if outcome == "sign" else "declined", by=signer.strip(), role=role, at=at.isoformat(),
             note=note.strip(), details=details or None, copy_hash=signoffs.copy_hash(copy_now))
    try:
        state.save_decision(d)
    except StaleDecision as e:
        raise ApprovalError(str(e))
    return d


# ---------- approval ----------
def approve(state, offer_id, outcome, approver, role, reason, edits=None, at=None, acknowledged=None):
    at = at or runtime_now()
    entry = {"at": at.isoformat(), "event": "approval", "offer_id": offer_id, "outcome": outcome, "approver": approver,
             "role": role, "reason": reason, "edits": edits, "acknowledged": sorted(set(acknowledged or [])), "by": "human"}
    try:
        d = _approve(state, offer_id, outcome, approver, role, reason, edits, at, set(acknowledged or []))
    except ApprovalError as e:
        state.log({**entry, "result": "refused", "detail": str(e)})
        raise
    state.log({**entry, "result": d["status"], "action_id": d["recommended_action_id"], "cost_inr": d["cost_inr"]})
    return d


def _approve(state, offer_id, outcome, approver, role, reason, edits, at, acknowledged):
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
    key_dates = load("reference/rules/key_dates.json")
    upgrade(d, actions, trigger, key_dates)

    if outcome == "edit":
        row = next((c for c in d["candidates"] if c["action_id"] == (edits or {}).get("action_id")), None)
        if row is None or not row["ok"] or row["action_id"] in ("A00", d["recommended_action_id"]):
            ok = [c["action_id"] for c in d["candidates"] if c["ok"] and c["action_id"] not in ("A00", d["recommended_action_id"])]
            raise ApprovalError(f"an edit must switch to another candidate that passed its checks: {ok or 'none available'}")
        d.update(recommended_action_id=row["action_id"], recommended_action_name=row["name"], cost_inr=row["cost"]["total_inr"],
                 proposed_start=row["proposed_start"], approval_tier=row["approval_tier"], confidence=row["confidence_cap"],
                 confidence_score=row.get("confidence_score"), confidence_detail=row.get("confidence_detail"),
                 edited_from=d["recommended_action_id"])
        # the new action brings its own sign-offs and soft rules; a sign-off already recorded under the same id is kept
        new_action, new_start = actions[row["action_id"]], dt.datetime.fromisoformat(row["proposed_start"])
        reqs = row.get("required_signoffs")
        if reqs is None:
            reqs = signoffs.required(new_action, trigger, new_start, key_dates, row["approval_tier"])
        d["signoffs"] = signoffs.merge((d.get("alt_signoffs") or []) + (d.get("signoffs") or []), reqs)
        d["acknowledge"] = list(row.get("acknowledge") or [])
    # A17 (hold and escalate) costs nothing and sends nothing: it has no cost tier and no start time of its own,
    # so the lowest cost approver may decide it and it takes effect when it is approved.
    if ROLES.index(role) < ROLES.index(d["approval_tier"] or ROLES[0]):
        raise ApprovalError(f"R01: Rs {d['cost_inr']:,} needs {d['approval_tier']}; {role} cannot decide it")

    action = actions[d["recommended_action_id"]]
    start = dt.datetime.fromisoformat(d["proposed_start"]) if d.get("proposed_start") else at
    if outcome != "reject":
        waiting = signoffs.outstanding(d)
        if waiting:
            raise ApprovalError("; ".join(f"{s['rule']}: {s['party']} sign-off not recorded ({s['id']}"
                                          f"{', declined' if s['status'] == 'declined' else ''})" for s in waiting))
        unaccepted = [a for a in acknowledgements(state, d) if a["rule"] not in acknowledged]
        if unaccepted:
            raise ApprovalError("; ".join(f"{a['rule']}: not acknowledged" for a in unaccepted)
                                + ". Name each rule you accept: " + ", ".join(a["rule"] for a in unaccepted))
        if sends_messages(action) and num((d["audience"].get("holdout") or {}).get("pct")) < MIN_HOLDOUT_PCT:
            raise ApprovalError(f"R07: a messaging play keeps a random holdout of at least {MIN_HOLDOUT_PCT}%")
        budget_rows = load("reference/rules/budget.json")
        blocks = _state_blocks(state, d, action, trigger, start, at, budget_rows)
        if blocks:
            raise ApprovalError("; ".join(blocks))
        if (state.decision(offer_id) or {}).get("version") != d.get("version"):      # before any money is committed
            raise ApprovalError(f"{offer_id} was changed by someone else; reload it and try again")
        try:
            state.commit_budget(start.strftime("%Y-%m"), d["cost_inr"], offer_id, at, base_rows=budget_rows)
        except BudgetExceeded as e:
            raise ApprovalError(str(e))
        if is_promotional(action) and sends_messages(action):
            for seg in d["audience"]["segment_ids"]:
                state.record_send(seg, start, offer_id)
        state.record_trigger(trigger["trigger_id"], at)

    d["status"] = "rejected" if outcome == "reject" else "approved"
    d["approval"] = {"outcome": outcome, "approver": approver.strip(), "role": role, "reason": reason.strip(), "at": at.isoformat(),
                     "acknowledged": sorted(acknowledged) if outcome != "reject" else []}
    try:
        state.save_decision(d)
    except StaleDecision as e:
        raise ApprovalError(str(e))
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
    ap.add_argument("outcome", nargs="?", choices=OUTCOMES + ("sign", "decline"))
    ap.add_argument("signoff_id", nargs="?", help="for sign and decline: which sign-off")
    ap.add_argument("--by"), ap.add_argument("--role"), ap.add_argument("--reason"), ap.add_argument("--action")
    ap.add_argument("--note", help="for sign and decline")
    ap.add_argument("--detail", nargs="*", default=[], help="for sign: key=value, e.g. dlt_template_id=1107...")
    ap.add_argument("--ack", nargs="*", default=[], help="soft rules accepted by name, e.g. R29 R30 ROI")
    ap.add_argument("--log", action="store_true", help="print the decision log")
    a = ap.parse_args()
    state = State()
    if a.log or not a.offer_id:
        for e in state.read_log():
            print(json.dumps(e, ensure_ascii=False))
        return
    try:
        if a.outcome in SIGN_OUTCOMES:
            d = sign_off(state, a.offer_id, a.signoff_id, a.outcome, a.by, a.role, a.note, dict(x.split("=", 1) for x in a.detail))
            print(f"{d['offer_id']}: " + ", ".join(f"{s['id']} {s['status']}" for s in d["signoffs"]))
            return
        d = approve(state, a.offer_id, a.outcome, a.by, a.role, a.reason, {"action_id": a.action} if a.action else None,
                    acknowledged=a.ack)
    except ApprovalError as e:
        sys.exit(f"refused: {e}")
    print(f"{d['offer_id']}: {d['status']}, {d['recommended_action_id']} Rs {d['cost_inr']:,}")


if __name__ == "__main__":
    main()
