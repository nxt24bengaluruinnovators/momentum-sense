"""LLM operations: the numbers that say whether the model side of Momentum Sense is healthy.

  trace_summary(traces)   cost, latency and failures of the model calls (State.read_traces(), or llm.TRACES)
  override_rate(log)      how often a person rejected or changed the play the agent recommended (State.read_log())
  latest_eval()           the last golden-set score of the offer-understanding step (src/eval_understanding.py)

  .venv/bin/python src/llm_ops.py            # print all three for the local state
"""
from pathlib import Path
import json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import DATA  # noqa: E402


def _pct(sorted_values, p):
    """Nearest-rank percentile of an already sorted list; None when it is empty."""
    return sorted_values[min(len(sorted_values) - 1, int(round(p / 100 * (len(sorted_values) - 1))))] if sorted_values else None


def _group(rows):
    ok = sorted(r["latency_ms"] for r in rows if r.get("outcome") == "ok" and r.get("latency_ms") is not None)
    costs = [r["cost_usd"] for r in rows if r.get("cost_usd") is not None]
    return {"calls": len(rows), "failed": sum(r.get("outcome") != "ok" for r in rows),
            "latency_ms_p50": _pct(ok, 50), "latency_ms_p95": _pct(ok, 95),
            "input_tokens": sum(r.get("input_tokens") or 0 for r in rows),
            "output_tokens": sum(r.get("output_tokens") or 0 for r in rows),
            # Bedrock reports tokens only, so a cost is shown only when every call carried one
            "cost_usd": round(sum(costs), 4) if costs and len(costs) == len(rows) else None}


def trace_summary(traces):
    """Totals, then the same per role, per model and prompt version, and per offer."""
    rows = [t for t in traces if t.get("event") == "model_call"]
    by = lambda key: {str(k): _group([r for r in rows if key(r) == k]) for k in sorted({key(r) for r in rows}, key=str)}
    offers = by(lambda r: r.get("offer_id"))
    offers.pop("None", None)
    costs = [o["cost_usd"] for o in offers.values() if o["cost_usd"] is not None]
    return {**_group(rows),
            "by_outcome": {k: sum(r.get("outcome") == k for r in rows) for k in sorted({r.get("outcome") for r in rows})},
            "by_role": by(lambda r: r.get("role")),
            "by_model_and_prompt": by(lambda r: f"{r.get('role')} | {r.get('model')} | prompt {r.get('prompt_version')}"),
            "offers": len(offers),
            "calls_per_offer": round(sum(o["calls"] for o in offers.values()) / len(offers), 1) if offers else None,
            "cost_usd_per_offer": round(sum(costs) / len(costs), 4) if costs else None}


def override_rate(log):
    """Of the plays a person decided on, the share they did not take as recommended.
    approve = accepted as recommended, edit = switched to another play, reject = turned down. An attempt the
    server refused (wrong role, a missing sign-off) decided nothing and is only counted."""
    rows = [e for e in log if e.get("event") == "approval"]
    decided = [e for e in rows if e.get("result") != "refused"]
    n = {k: sum(e.get("outcome") == k for e in decided) for k in ("approve", "edit", "reject")}
    total = sum(n.values())
    return {"decided": total, "accepted": n["approve"], "switched": n["edit"], "rejected": n["reject"],
            "override_rate_pct": round(100 * (n["edit"] + n["reject"]) / total, 1) if total else None,
            "refused_attempts": len(rows) - len(decided)}


def latest_eval():
    """The headline of the last golden-set run, or None if it has never been run."""
    path = DATA / "eval/understanding_eval.json"
    if not path.exists():
        return None
    r = json.loads(path.read_text(encoding="utf-8"))
    return {k: r.get(k) for k in ("meta", "cases", "accuracy_pct", "all_fields_correct_pct", "decision_fields_correct_pct",
                                   "passed", "failed_thresholds")} | {"mismatches": len(r.get("mismatches") or [])}


def ops(state):
    return {"override": override_rate(state.read_log()), "model_calls": trace_summary(state.read_traces()),
            "understanding_eval": latest_eval()}


if __name__ == "__main__":
    from state import State
    print(json.dumps(ops(State()), ensure_ascii=False, indent=1))
