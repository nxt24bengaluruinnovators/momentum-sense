"""Step 9: evaluate. The numbers for one slide, each traceable to a file.

Reads the decisions in data/state/state.json (run src/agent.py first) and writes data/eval/report.json.

  1. Actions chosen by type, do-nothing share with reason codes, cost against the remaining budget, flags.
  2. Low, mid and high cases for every recommended play: cost from the action's participation range,
     return from the spread of that action's own past plays in Campaign_History.
  3. Why modelled ROI is negative for most plays: the break-even revenue per rupee against history.
  4. A consistency check: each action's lift_median_pct in the Action Library against Campaign_History.

  .venv/bin/python src/evaluate.py
"""
from pathlib import Path
from collections import Counter
from statistics import median
import json, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import DATA, by_id, cost_action, load, num, return_per_rupee  # noqa: E402
import llm_ops  # noqa: E402
from run_offer import A00, gross_margin  # noqa: E402
from state import State  # noqa: E402


def play_range(decision, action, history, margin):
    """Low, mid and high: cost by participation (low, midpoint, high), return by this action's worst, pooled and best past play."""
    own = sorted(num(r["revenue_per_cost_rupee"]) for r in history if r.get("action_id") == action["action_id"] and r.get("revenue_per_cost_rupee"))
    mid_rpr = return_per_rupee(history, action["action_id"])["estimate"]
    rprs = {"low": own[0] if own else mid_rpr, "mid": mid_rpr, "high": own[-1] if own else mid_rpr}
    out = {}
    for case in ("low", "mid", "high"):
        cost = cost_action(action, decision["audience"]["size"], case)["total_inr"]
        revenue = cost * rprs[case]
        out[case] = {"cost_inr": cost, "revenue_per_cost_rupee": rprs[case], "incremental_revenue_inr": round(revenue),
                     "net_profit_inr": round(revenue * margin - cost), "roi_pct": round((rprs[case] * margin - 1) * 100, 1)}
    return {"offer_id": decision["offer_id"], "action_id": action["action_id"], "past_plays": len(own), **out}


def roi_explanation(history, margin):
    plays = [r for r in history if r.get("revenue_per_cost_rupee")]
    break_even = 1 / margin
    by_action = {}
    for a in sorted({r["action_id"] for r in plays}):
        v = [num(r["revenue_per_cost_rupee"]) for r in plays if r["action_id"] == a]
        by_action[a] = {"plays": len(v), "median_revenue_per_cost_rupee": round(median(v), 2), "pays_back_in_window": median(v) >= break_even}
    paid = sum(num(r["revenue_per_cost_rupee"]) >= break_even for r in plays)
    return {"margin": margin, "break_even_revenue_per_cost_rupee": round(break_even, 2),
            "past_plays_with_revenue": len(plays), "past_plays_above_break_even": paid, "by_action": by_action,
            "reading": (f"At the pack's {margin:.0%} incremental margin a play must bring Rs {break_even:.2f} of revenue per rupee of cost "
                        f"to pay for itself inside its own window. {paid} of {len(plays)} past reactive plays did. "
                        "Campaign_History measures revenue during the play against a holdout; it holds no figure for visits kept "
                        "from a competitor afterwards, so a negative figure means 'does not pay back in its own window', not 'loses money overall'.")}


def lift_check(actions, history):
    out = []
    for a in actions.values():
        v = [num(r["lift_vs_holdout_pct"]) for r in history if r.get("action_id") == a["action_id"] and r.get("lift_vs_holdout_pct")]
        if v:
            out.append({"action_id": a["action_id"], "library_lift_median_pct": num(a["lift_median_pct"]), "library_past_plays_n": int(num(a["past_plays_n"])),
                        "history_lift_median_pct": round(median(v), 1), "history_plays": len(v),
                        "match": abs(num(a["lift_median_pct"]) - median(v)) < 0.11 and int(num(a["past_plays_n"])) == len(v)})
    return out


def report(state):
    decisions = state.all_decisions()
    actions = by_id(load("reference/actions/action_library.json"), "action_id")
    history, budget = load("reference/promotions/campaign_history.json"), load("reference/rules/budget.json")
    margin = gross_margin(load("reference/loyalty/economics.json"))
    acted = [d for d in decisions if d["recommended_action_id"] != A00]
    by_month = Counter()
    for d in acted:
        by_month[d["proposed_start"][:7]] += d["cost_inr"]
    flags = Counter(re.match(r"[^:(]+", f).group(0).strip() for d in decisions for f in d.get("flags", []))
    ranges = [play_range(d, actions[d["recommended_action_id"]], history, margin) for d in acted]
    total = lambda case, key: sum(r[case][key] for r in ranges)
    return {
        "offers": len(decisions),
        "by_action": dict(Counter(d["recommended_action_id"] for d in decisions).most_common()),
        "do_nothing_share_pct": round(100 * (len(decisions) - len(acted)) / max(1, len(decisions))),
        "do_nothing_by_reason": dict(Counter(d["reason_code"] for d in decisions if d["recommended_action_id"] == A00).most_common()),
        "by_status": dict(Counter(d["status"] for d in decisions)),
        "by_approval_tier": dict(Counter(d["approval_tier"] for d in acted)),
        "cost_by_month": {m: {"recommended_inr": c, "remaining_before_inr": num(next(b["remaining_inr"] for b in budget if b["month"] == m)),
                              "approved_inr": state.committed(m)} for m, c in sorted(by_month.items())},
        "decisions_by_flag": dict(flags.most_common()),
        "drafts": dict(Counter((d.get("draft") or {}).get("status") for d in acted)),
        "justifications_by_source": dict(Counter(d["justification_source"] for d in decisions)),
        "understandings_reviewed_by_a_person": sum(bool(d["understanding"]["reviewed_by_human"]) for d in decisions),
        "portfolio_low_mid_high": {case: {"cost_inr": total(case, "cost_inr"), "incremental_revenue_inr": total(case, "incremental_revenue_inr"),
                                          "net_profit_inr": total(case, "net_profit_inr")} for case in ("low", "mid", "high")},
        "plays_low_mid_high": ranges,
        "roi": roi_explanation(history, margin),
        "lift_check": lift_check(actions, history),
        "approvals": dict(Counter(f"{e['outcome']}:{e['result']}" for e in state.read_log() if e["event"] == "approval")),
        "llm_ops": llm_ops.ops(state),
        "sources": {"decisions": "data/state/state.json", "history": "data/reference/promotions/campaign_history.json",
                    "margin": "data/reference/loyalty/economics.json", "budget": "data/reference/rules/budget.json",
                    "costs and lifts": "data/reference/actions/action_library.json"},
    }


def main():
    state = State()
    if not state.all_decisions():
        sys.exit("no decisions in data/state; run src/agent.py first")
    r = report(state)
    out = DATA / "eval/report.json"
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{r['offers']} offers: {r['by_action']}; do nothing {r['do_nothing_share_pct']}% {r['do_nothing_by_reason']}")
    for m, c in r["cost_by_month"].items():
        print(f"{m}: recommended Rs {c['recommended_inr']:,} of Rs {c['remaining_before_inr']:,.0f} remaining; approved so far Rs {c['approved_inr']:,}")
    print(f"{'offer':<6}{'action':<7}{'plays':>5}  {'cost low / mid / high (Rs)':<36}{'ROI low / mid / high':<24}")
    for p in r["plays_low_mid_high"]:
        print(f"{p['offer_id']:<6}{p['action_id']:<7}{p['past_plays']:>5}  "
              f"{' / '.join(format(p[c]['cost_inr'], ',') for c in ('low', 'mid', 'high')):<36}"
              f"{' / '.join(str(p[c]['roi_pct']) + '%' for c in ('low', 'mid', 'high'))}")
    print("portfolio:", {c: v["net_profit_inr"] for c, v in r["portfolio_low_mid_high"].items()})
    print(r["roi"]["reading"])
    print("pays back in window:", [a for a, v in r["roi"]["by_action"].items() if v["pays_back_in_window"]])
    bad = [l["action_id"] for l in r["lift_check"] if not l["match"]]
    print(f"lift check: {len(r['lift_check']) - len(bad)} of {len(r['lift_check'])} actions match Campaign_History" + (f"; differ: {bad}" if bad else ""))
    print(f"-> {out.relative_to(DATA.parent)}")


if __name__ == "__main__":
    main()
