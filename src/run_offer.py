"""Step 5: one offer, end to end, and a runner for all of them.

decide(offer_id) -> decision   (the shape the inbox reads; see DECISION SHAPE in the progress doc)

  understanding (step 3) -> audience (step 4) -> proposed start per action -> evaluate_candidates
  -> fixed selection policy -> reason code -> justification (model writes it, never changes the choice)

Selection policy, first match wins:
  needs_review / conflict / evidence routes          -> A00
  covered by a live Roast Republic campaign          -> A00, covered_by_baseline
  trigger time window not met (e.g. a teaser)        -> A00, outside_window
  relevance low                                      -> A00, low_relevance
  default action passes the hard checks              -> default, acted
  alternative passes                                 -> alternative, acted (default's blocks recorded)
  neither                                            -> A00, lead_time | budget | blocked_by_rule

Stateless on purpose: budget, contact counts and cooldowns are the step 6 state. Each decision is checked
against the month's remaining budget on its own, so the run total can exceed it (the summary shows by how much).

  .venv/bin/python src/run_offer.py                 # all 31 offers
  .venv/bin/python src/run_offer.py CH01 TW03       # some offers
  .venv/bin/python src/run_offer.py --no-model      # cached understanding, template justifications
  .venv/bin/python src/run_offer.py --samples       # also write 3 sample decisions for the inbox
"""
from pathlib import Path
from collections import Counter
import argparse, datetime as dt, json, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import business_time, llm, signoffs  # noqa: E402
from audience import audience_size, costing_size  # noqa: E402
from decision_core import (DATA, approval_matrix, by_id, confidence_score, evaluate_candidates, gross_margin,  # noqa: E402
                           load, num, sends_messages)
from understand_offer import TZ, now as runtime_now, understand  # noqa: E402

A00 = "A00"
REASON_CODES = ("acted", "needs_review", "conflict", "evidence", "covered_by_baseline", "outside_window",
                "low_relevance", "trigger_default", "lead_time", "budget", "blocked_by_rule")
JUSTIFY_SYSTEM = ("You write the internal reason for a marketing recommendation at Roast Republic, for the approver. "
                  "Two sentences, plain words, no marketing tone. State why this action was chosen and, if an action was "
                  "rejected, why. Use only the facts given. Do not change or question the choice.")


class Context:
    """Reference data loaded once per run."""
    def __init__(self, use_model=True, state=None):
        self.now = runtime_now()
        self.state = state                              # src/state.py State, or None for a stateless run
        self.actions = by_id(load("reference/actions/action_library.json"), "action_id")
        self.triggers = by_id(load("reference/actions/triggers.json"), "trigger_id")
        self.guardrails = by_id(load("reference/rules/guardrails.json"), "rule_id")
        self.budget = load("reference/rules/budget.json")
        self.key_dates = load("reference/rules/key_dates.json")
        self.history = load("reference/promotions/campaign_history.json")
        self.gross_margin = gross_margin(load("reference/loyalty/economics.json"))
        self.channels = load("reference/rules/channels_comms.json")          # allowed hours per channel (R05)
        self.matrix = approval_matrix()                                       # cost tiers and sign-offs (1.7 Org_Approvals)
        self.config = json.loads((DATA / "config/runtime.json").read_text(encoding="utf-8"))
        self.audience_basis = (self.config.get("costing") or {}).get("audience_basis", "segment")
        self.confidence_weights = (self.config.get("confidence") or {}).get("weights")
        self.use_model = use_model
        self.understandings = []                        # saved next to results.json


# ---------- proposed first send ----------
def next_allowed(t, key_dates):
    """Move t to the first moment a promotional send is allowed: 9am to 9pm IST, not on a freeze or
    remembrance day, not before the stated hour on Jan 1 and Jan 26. Moves go to 10:00."""
    for _ in range(90):
        day = t.date().isoformat()
        today = [k for k in key_dates if k["start"] <= day <= k["end"]]
        if any(k["rule"] in ("no_sends", "no_promotions") for k in today) or t.hour >= 21:
            t = dt.datetime.combine(t.date() + dt.timedelta(days=1), dt.time(10), t.tzinfo)
            continue
        if t.hour < 9:
            t = t.replace(hour=10, minute=0)
            continue
        floor = next((k["time"] for k in today if k["rule"] == "no_promo_sends_before" and t.strftime("%H:%M") < k["time"]), None)
        if floor:
            h, m = map(int, floor.split(":"))
            t = t.replace(hour=h, minute=m)
            continue
        return t
    raise ValueError("no allowed send time within 90 days")


def proposed_start(action, offer_start, now, key_dates):
    """Run alongside the competitor: on the offer's first day at 10:00, but never before now + lead time."""
    earliest = (now + dt.timedelta(hours=num(action.get("min_lead_time_hours")))).replace(second=0, microsecond=0)
    target = earliest
    if offer_start:
        target = max(earliest, dt.datetime.combine(dt.date.fromisoformat(offer_start), dt.time(10), TZ))
    if action["action_id"] in (A00, "A17") or not sends_messages(action):
        return target
    return next_allowed(target, key_dates)


# ---------- choice ----------
def blocked_reason(row):
    text = " ".join(row.get("blocks", []))
    if re.search(r"^Lead time|R10:", text) or "Lead time" in text:
        return "lead_time"
    return "budget" if "R02" in text else "blocked_by_rule"


def choose(u, trigger, rows, lesson=None):
    """(action_id, reason_code, note). The fixed policy in the module docstring.
    lesson: text of an earlier rejection of this trigger's default action (step 11); the alternative then goes first."""
    route = u.get("route")
    if route in ("needs_review", "conflict", "evidence"):
        return A00, route, None
    if u.get("covered_by"):
        return A00, "covered_by_baseline", None
    if route == "outside_window":
        return A00, "outside_window", None
    if (u.get("relevance") or {}).get("level") == "low":
        return A00, "low_relevance", None
    by = {r["action_id"]: r for r in rows}
    d, alt = trigger.get("default_action_id"), trigger.get("alternative_action_id")
    if d == A00:
        return A00, "trigger_default", None
    if lesson and alt and alt != A00 and by.get(alt, {}).get("ok"):
        return alt, "acted", f"default {d} set aside after an earlier rejection: {lesson}"
    if by.get(d, {}).get("ok"):
        return d, "acted", None
    note = f"default {d} blocked: " + "; ".join(by.get(d, {}).get("blocks", ["not in shortlist"]))
    if alt and alt != A00 and by.get(alt, {}).get("ok"):
        return alt, "acted", note
    return A00, blocked_reason(by.get(d, {})), note


# ---------- justification ----------
def template_justification(u, trigger, chosen, reason, note, audience):
    who = u.get("summary") or f"{u['brand']}: offer not understood."
    tname = f"{trigger['trigger_id']} {trigger['name']}" if trigger else "no trigger"
    if reason == "acted":
        er = chosen["expected_return"]
        roi = f", modelled ROI {er['roi_pct']}%" if "roi_pct" in er else ""
        # A17 (hold and escalate) sends nothing, so it has no start time
        when = f"from {dt.datetime.fromisoformat(chosen['proposed_start']):%d %b %H:%M} " if chosen.get("proposed_start") else ""
        text = (f"{who} It matches {tname}, so recommend {chosen['action_id']} {chosen['name']} "
                f"{when}for about {audience['size']:,} members at "
                f"Rs {chosen['cost']['total_inr']:,} ({chosen['approval_tier']}){roi}.")
        return text + (f" The {note}." if note else "")
    tail = {
        "covered_by_baseline": lambda: (f"Roast Republic's own {u['covered_by']['name']} ({u['covered_by']['start']} to "
                                        f"{u['covered_by']['end']}, {u['covered_by']['status'].lower()}) already answers it, so no reactive play."),
        "outside_window": lambda: "Outside the trigger window (" + "; ".join(
            f"{c['field']} {c['value']} against {c['limit']}" for c in u.get("condition_checks", []) if not c["ok"]) +
            "); log it and check again when it comes inside the window or final terms are published.",
        "low_relevance": lambda: f"Low relevance: {(u.get('relevance') or {}).get('reason', '')} Log and monitor.",
        "conflict": lambda: f"Sources disagree ({(u.get('conflict') or {}).get('detail', '')}); T30 says do nothing until the primary source is checked.",
        "evidence": lambda: "The evidence does not meet R08, so T27 applies: log as WATCH.",
        "needs_review": lambda: "The offer could not be understood automatically; a person must review it. " + "; ".join(u.get("flags", [])[:1]),
        "trigger_default": lambda: f"The trigger's default is to log and monitor.",
        "lead_time": lambda: f"No action fits the time left: {note}.",
        "budget": lambda: f"No action fits the remaining budget: {note}.",
        "blocked_by_rule": lambda: f"Every action is blocked by a rule: {note}.",
    }[reason]()
    return f"{who} It matches {tname}. {tail}"


def model_justification(u, trigger, chosen, reason, rows, audience, note=None, lessons=()):
    facts = {"note": note, "lessons_from_earlier_approvals": list(lessons),
             "offer": u.get("summary"), "brand": u["brand"], "trigger": f"{trigger['trigger_id']} {trigger['name']}",
             "relevance": u.get("relevance"), "covered_by": u.get("covered_by"), "reason_code": reason,
             "chosen": {k: chosen.get(k) for k in ("action_id", "name", "proposed_start", "approval_tier", "flags")} | {"cost_inr": chosen["cost"]["total_inr"]},
             "audience": audience, "rejected": [{"action_id": r["action_id"], "name": r["name"], "blocks": r["blocks"]}
                                                for r in rows if r["action_id"] != chosen["action_id"]]}
    return llm.ask(f"<data>{json.dumps(facts, ensure_ascii=False)}</data>\nWrite the two-sentence reason.", JUSTIFY_SYSTEM,
                   role="write", max_tokens=600).strip()


# ---------- one offer ----------
def decide(offer_id, ctx, u=None):
    """u: a precomputed understanding (what-if samples); normally computed here."""
    if u is None:
        u = understand(offer_id, use_model=ctx.use_model)
        ctx.understandings.append(u)
    trigger = ctx.triggers.get(u["trigger_id"]) if u.get("trigger_id") else None
    model_trigger = ctx.triggers.get(u.get("trigger_id_model")) or trigger
    shown = trigger if u.get("route") in ("conflict", "evidence") else model_trigger   # what was considered
    text = " ".join(filter(None, [u.get("summary"), u.get("mechanic")]))
    audience = audience_size(shown, u.get("metros") or [], text) if shown else {"segment_ids": [], "size": 0, "basis": "no trigger"}
    expiry = dt.datetime.fromisoformat(u["signal_expiry"]) if u.get("signal_expiry") else None
    rows, lesson, lessons = [], None, []
    if shown:
        start_of = lambda a: proposed_start(a, u.get("offer_start"), ctx.now, ctx.key_dates)
        budget, extra, default = ctx.budget, {}, ctx.actions.get(shown.get("default_action_id"))
        if ctx.state:                                   # step 6: what earlier approvals already used up
            budget = ctx.state.budget_rows(ctx.budget)
            ref = start_of(default or ctx.actions[A00])
            extra = {"last_fired": ctx.state.trigger_last_fired(shown["trigger_id"]),
                     "promo_msgs_last_7d": max([ctx.state.promo_messages_last_7d(s, ref) for s in audience["segment_ids"]] or [0])}
            lesson = ctx.state.rejected_default(shown["trigger_id"], shown.get("default_action_id"))
            lessons = [l["text"] for l in ctx.state.lessons_for(shown["trigger_id"])][-5:]
        when = lambda key: dt.datetime.fromisoformat(u[key]) if u.get(key) else None
        rows = evaluate_candidates(
            shown, ctx.actions, lambda a: costing_size(audience, a, ctx.audience_basis), start_of,
            ctx.now, budget, ctx.key_dates, ctx.guardrails, ctx.history, ctx.gross_margin,
            segment_id=(audience["segment_ids"] or [None])[0], signal_expiry=expiry,
            channel_rules=ctx.channels, reach=audience.get("reach"), alert=u.get("alert"),
            optin_deadline=when("optin_deadline"), confirmed_at=when("confirmed_at"), **extra)
    for r in rows:
        action, start = ctx.actions[r["action_id"]], dt.datetime.fromisoformat(r["proposed_start"])
        # sign-offs by other parties (approval matrix); one that cannot finish before the first send blocks the action
        r["required_signoffs"] = signoffs.required(action, shown, start, ctx.key_dates, r["approval_tier"], matrix=ctx.matrix)
        for s in r["required_signoffs"]:
            ready = business_time.due(ctx.now, s["turnaround"], ctx.config.get("business_hours"))
            if ready and ready > start:
                r["blocks"].append(f"{s['rule']}: {s['party']} needs until {ready:%d %b %H:%M}, after the first send")
                r["ok"] = False
        if r["action_id"] in (A00, "A17"):
            r["proposed_start"] = None                  # sends nothing
        roi, rpr = r["expected_return"].get("roi_pct"), r["expected_return"].get("revenue_per_cost_rupee")
        if roi is not None and roi < 0:
            text = (f"Modelled ROI {roi}%: past plays of {r['action_id']} returned about Rs {rpr} of revenue per rupee spent; "
                    f"at a {ctx.gross_margin:.0%} margin it takes Rs {1 / ctx.gross_margin:.2f} to break even inside the play's own window")
            r["flags"].append(text)
            r["acknowledge"].append({"rule": "ROI", "text": text})
    facts = {k: u.get(k) for k in ("evidence", "relevance", "condition_checks", "reviewed_by_human")}
    for r in rows:                                      # after the sign-off blocks: a blocked action has no score
        detail = confidence_score(r, ctx.actions[r["action_id"]], facts, ctx.gross_margin, ctx.confidence_weights)
        r["confidence_score"], r["confidence_detail"] = (detail or {}).get("score"), detail
    action_id, reason, note = choose(u, shown or {}, rows, lesson)
    chosen = next((r for r in rows if r["action_id"] == action_id), None) or {
        "action_id": A00, "name": ctx.actions[A00]["name"], "proposed_start": None, "approval_tier": None,
        "confidence_cap": None, "flags": [], "blocks": [], "cost": {"total_inr": 0}, "expected_return": {},
        "required_signoffs": [], "acknowledge": []}

    justification, source = template_justification(u, shown, chosen, reason, note, audience), "template"
    if ctx.use_model and shown:
        try:
            justification, source = model_justification(u, shown, chosen, reason, rows, audience, note, lessons), llm.label("write")
        except (llm.ModelUnavailable, llm.ModelRefused) as e:
            ctx.use_model = False                       # stop trying for the rest of the run
            print(f"model unavailable for justifications, using templates: {e}", file=sys.stderr)

    acting = action_id != A00
    return {
        "offer_id": offer_id, "brand": u["brand"], "status": "pending_approval" if acting else "logged",
        "summary": u.get("summary"),
        "evidence": u.get("evidence"),
        "trigger_id": shown["trigger_id"] if shown else None, "trigger_name": shown["name"] if shown else None,
        "trigger_id_final": u.get("trigger_id"), "route": u.get("route"),
        "relevance": u.get("relevance"), "covered_by": u.get("covered_by"),
        "offer_dates": {"start": u.get("offer_start"), "end": u.get("offer_end"), "signal_expiry": u.get("signal_expiry")},
        "condition_checks": u.get("condition_checks"),
        "candidates": rows,
        "recommended_action_id": action_id, "recommended_action_name": chosen["name"],
        "reason_code": reason, "reason_note": note,
        "justification": justification, "justification_source": source,
        "suggestion": u.get("suggestion"),              # the model's advice on what to watch next; not a play
        "audience": audience, "metros": u.get("metros") or [], "lessons": lessons,
        "proposed_start": chosen.get("proposed_start") if acting else None,
        "cost_inr": chosen["cost"]["total_inr"] if acting else 0,
        "approval_tier": chosen.get("approval_tier") if acting else None,
        "confidence": chosen.get("confidence_cap") if acting else None,
        # 0-100, ranks the inbox; "confidence" above is the R11 level it is capped by
        "confidence_score": chosen.get("confidence_score") if acting else None,
        "confidence_detail": chosen.get("confidence_detail") if acting else None,
        # what must be on record before approval: sign-offs by other parties, and soft rules to accept by name
        "signoffs": [signoffs.record(s) for s in chosen.get("required_signoffs", [])] if acting else [],
        "acknowledge": list(chosen.get("acknowledge", [])) if acting else [],
        "handoff": "Brand Protection and Comms" if (shown or {}).get("trigger_id") == "T16" else None,     # R18
        "flags": u.get("flags", []),
        "understanding": {"produced_by": u.get("produced_by"), "reviewed_by_human": u.get("reviewed_by_human"),
                          "mechanic": u.get("mechanic"), "terms": u.get("terms"), "trigger_reason": u.get("trigger_reason"),
                          "conflict": u.get("conflict")},
        "approval": {"outcome": None, "approver": None, "reason": None, "at": None},
        "feedback": {"source": None},
        "decided_at": dt.datetime.now(TZ).isoformat(timespec="seconds"), "as_of": ctx.now.isoformat(),
    }


# ---------- all offers ----------
def summarise(decisions, budget_rows):
    remaining = {b["month"]: num(b["remaining_inr"]) for b in budget_rows}
    by_month = Counter()
    for d in decisions:
        if d["cost_inr"]:
            by_month[d["proposed_start"][:7]] += d["cost_inr"]
    return {
        "offers": len(decisions),
        "by_action": dict(Counter(d["recommended_action_id"] for d in decisions).most_common()),
        "by_reason": dict(Counter(d["reason_code"] for d in decisions).most_common()),
        "cost_by_month": {m: {"recommended_inr": c, "remaining_inr": remaining.get(m), "over_by_inr": max(0, c - remaining.get(m, 0))}
                          for m, c in sorted(by_month.items())},
    }


SAMPLE_PICKS = [("acted", lambda d: d["reason_code"] == "acted" and not d["reason_note"]
                 and (d.get("relevance") or {}).get("level") == "high"),
                ("blocked_then_alternative", lambda d: d["reason_code"] == "acted" and d["reason_note"]),
                ("do_nothing", lambda d: d["recommended_action_id"] == A00)]


def what_if_blocked_default(ctx):
    """No offer in the pack has a blocked default with a passing alternative, so the inbox sample for that case is
    a labelled hypothetical: a competitor loyalty launch (T03 -> A01, alternative A12) with December's remaining
    budget cut to Rs 10 lakh, so A01 fails R02 and A12 is chosen."""
    import copy
    ctx2 = copy.copy(ctx)
    ctx2.budget = [{**b, "remaining_inr": "1000000"} if b["month"] == "2026-12" else b for b in ctx.budget]
    u = {"offer_id": "WHATIF-T03", "brand": "Hypothetical competitor", "route": None, "trigger_id": "T03", "trigger_id_model": "T03",
         "summary": "Hypothetical: a competitor relaunches its loyalty program in Delhi NCR, Mumbai and Bengaluru from December 14.",
         "mechanic": "loyalty_launch", "offer_start": "2026-12-14", "offer_end": "2027-01-31",
         "signal_expiry": "2027-01-31T23:59:59+05:30", "metros": ["Delhi NCR", "Mumbai", "Bengaluru"],
         "relevance": {"level": "high", "reason": "Hypothetical, for the inbox sample."}, "covered_by": None,
         "evidence": {"tier": 1, "ok": True, "signal_ids": [], "poster_ids": [], "n_channels": 2, "channels": ["email", "sms"]},
         "condition_checks": [], "flags": ["WHAT-IF SAMPLE: not a real offer; December budget set to Rs 10 lakh remaining"]}
    d = decide("WHATIF-T03", ctx2, u)
    d["what_if"] = True
    return d


def write_samples(decisions, out_dir, ctx):
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, pick in SAMPLE_PICKS:
        d = next((d for d in decisions if pick(d)), None)
        if d is None and name == "blocked_then_alternative":
            d = what_if_blocked_default(ctx)
        if d:
            (out_dir / f"{name}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"sample {name}: {d['offer_id']}")
        else:
            print(f"sample {name}: no decision of this kind in this run")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("offer_ids", nargs="*")
    ap.add_argument("--no-model", action="store_true", help="cached understanding only; template justifications")
    ap.add_argument("--samples", action="store_true", help="write sample decisions to data/eval/samples/")
    a = ap.parse_args()
    ctx = Context(use_model=not a.no_model)
    ids = a.offer_ids or [o["offer_id"] for o in load("signals/offers.json")]
    decisions = [decide(i, ctx) for i in ids]
    summary = summarise(decisions, ctx.budget)

    run = DATA / "eval/runs" / dt.datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
    run.mkdir(parents=True, exist_ok=True)
    (run / "results.json").write_text(json.dumps({"meta": {"as_of": ctx.now.isoformat(), "rows": len(decisions), "summary": summary},
                                                  "rows": decisions}, ensure_ascii=False, indent=2), encoding="utf-8")
    (run / "understanding.json").write_text(json.dumps({"meta": {"as_of": ctx.now.isoformat(), "rows": len(ctx.understandings)},
                                                        "rows": ctx.understandings}, ensure_ascii=False, indent=2), encoding="utf-8")
    for d in decisions:
        print(f"{d['offer_id']:<5} {d['trigger_id'] or '-':<4} {d['recommended_action_id']:<4} {d['reason_code']:<20} "
              f"Rs {d['cost_inr']:>10,}  {d['approval_tier'] or ''}")
    print(json.dumps(summary, indent=1))
    print(f"-> {run.relative_to(DATA.parent)}/results.json")
    if a.samples:
        write_samples(decisions, DATA / "eval/samples", ctx)


if __name__ == "__main__":
    main()
