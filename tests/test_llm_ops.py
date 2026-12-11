"""LLM ops: a trace per model call, the override rate, and the golden-set score of the understanding step.
No network and no model: the provider call is replaced."""
import pytest

import eval_understanding as ev, llm, llm_ops  # noqa: E402  (src/ is on the path via conftest)
from state import State
from test_agent import MANAGER
from test_harness import call


def test_every_model_call_is_traced_with_its_offer_cost_and_outcome(tmp_path, monkeypatch):
    state = State(tmp_path)
    monkeypatch.setattr(llm, "_sink", state.trace)
    monkeypatch.setattr(llm, "TRACES", [])
    monkeypatch.setattr(llm, "provider", lambda: "openrouter")
    usage = {"input_tokens": 100, "output_tokens": 20, "cost_usd": 0.01}
    monkeypatch.setattr(llm, "_openrouter", lambda role, messages, max_tokens, tools=None: ({"message": {"content": "hi"}}, usage))
    llm.context(offer_id="SB01", tool="understand_offer")
    assert llm.ask("q", "system text", role="reason", prompt_version="abc12345") == "hi"

    def down(*a, **k):
        raise llm.ModelUnavailable("no key")
    monkeypatch.setattr(llm, "_openrouter", down)
    with pytest.raises(llm.ModelUnavailable):
        llm.ask("q", "system text", role="write")
    llm.context()

    ok, failed = State(tmp_path).read_traces()
    assert (ok["offer_id"], ok["role"], ok["prompt_version"], ok["outcome"], ok["cost_usd"]) == ("SB01", "reason", "abc12345", "ok", 0.01)
    assert failed["outcome"] == "unavailable" and failed["prompt_version"] == llm.fingerprint("system text")
    s = llm_ops.trace_summary([ok, failed])
    assert (s["calls"], s["failed"], s["offers"], s["calls_per_offer"]) == (2, 1, 1, 2.0)
    assert s["by_role"]["reason"]["cost_usd"] == 0.01 and s["cost_usd"] is None        # one call carried no cost


def test_a_failing_trace_store_never_breaks_the_model_call(monkeypatch):
    def broken(entry):
        raise OSError("disk full")
    monkeypatch.setattr(llm, "_sink", broken)
    monkeypatch.setattr(llm, "provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "_openrouter", lambda *a, **k: ({"message": {"content": "hi"}}, {}))
    assert llm.ask("q", "s") == "hi"


def test_the_override_rate_counts_only_what_a_person_decided():
    e = lambda outcome, result: {"event": "approval", "outcome": outcome, "result": result}
    log = [e("approve", "approved"), e("approve", "approved"), e("edit", "approved"), e("reject", "rejected"),
           e("approve", "refused"), {"event": "signoff"}]
    assert llm_ops.override_rate(log) == {"decided": 4, "accepted": 2, "switched": 1, "rejected": 1,
                                          "override_rate_pct": 50.0, "refused_attempts": 1}
    assert llm_ops.override_rate([])["override_rate_pct"] is None


def test_the_golden_set_score_catches_a_wrong_reading_and_fails_the_gate():
    answer = {"trigger_id": "T28", "mechanic": "festival_points", "relevance": {"level": "high"}, "offer_start": "2026-12-24",
              "offer_end": "2026-12-24", "metros": ["Pune", "Mumbai"], "covered_by_campaign_id": None, "conflict": {"found": False}}
    golden = [{"offer_id": i, "expected": ev.expected_from(answer)} for i in ("A", "B", "C", "D")]
    assert ev.evaluate(golden, lambda oid: answer)["passed"]
    wrong = {**answer, "trigger_id": "T21", "metros": ["Mumbai"]}
    r = ev.evaluate(golden, lambda oid: wrong if oid == "A" else None if oid == "B" else answer)
    assert r["accuracy_pct"]["trigger_id"] == 50.0 and r["accuracy_pct"]["mechanic"] == 75.0 and r["answered"] == 3
    assert {"offer_id": "A", "field": "trigger_id", "expected": "T28", "got": "T21"} in r["mismatches"]
    assert not r["passed"] and "trigger_id" in r["failed_thresholds"]


def test_the_summary_carries_the_llm_ops_numbers(box, monkeypatch):
    status, summary = call(box, monkeypatch, "GET", "/summary", MANAGER)
    assert status == 200 and set(summary["llm_ops"]) == {"override", "model_calls", "understanding_eval"}
