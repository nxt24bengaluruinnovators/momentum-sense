"""Tests for steps 1 to 5: the data contract, understanding checks, audience sizing, send timing and the runner.
Run from the repo root:  .venv/bin/python -m pytest -q
No model is called: understanding comes from data/signals/understanding/, and llm.ask is replaced where a test needs it.
"""
import sys, json, datetime as dt
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import llm, understand_offer as uo, run_offer as ro  # noqa: E402
from audience import audience_size  # noqa: E402
from decision_core import DATA, by_id, load  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime(2026, 12, 10, 7, 0, tzinfo=TZ)
T = by_id(load("reference/actions/triggers.json"), "trigger_id")
KEY_DATES = load("reference/rules/key_dates.json")


@pytest.fixture(scope="module")
def ctx():
    return ro.Context(use_model=False)


# ---------- step 1: one ingestion contract ----------
def test_every_data_file_uses_the_envelope():
    skip = {"config/runtime.json"}
    for p in DATA.rglob("*.json"):
        rel = p.relative_to(DATA).as_posix()
        if rel in skip or rel.startswith(("signals/posters/", "signals/understanding/", "eval/", "state/")):
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert set(doc) == {"meta", "rows"} and isinstance(doc["rows"], list), rel


def test_reference_files_have_the_fields_the_code_reads():
    assert {b["pool"] for b in load("reference/rules/budget.json")} == {"Reactive play budget"}
    assert {"month", "remaining_inr"} <= set(load("reference/rules/budget.json")[0])
    allowed = {"no_sends", "no_promo_sends_before", "no_promotions", "planned_event", "confidential", "cultural_event"}
    assert all(k["rule"] in allowed and k["start"] <= k["end"] for k in KEY_DATES)
    offers = [o for o in load("signals/offers.json") if not o.get("simulated")]   # scripts/simulate_signals.py adds marked rows
    signals = [s for s in load("signals/signals.json") if not s["signal_id"].startswith("SIM-")]
    assert len(offers) == 31 and sum(o["n_signals"] for o in offers) == len(signals) == 66


# ---------- step 2: posters ----------
def test_posters_are_extracted_and_waiting_for_a_person():
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in (DATA / "signals/posters").glob("*.json")]
    assert len(docs) == 14
    for d in docs:
        assert d["extracted"] and set(d["extracted"]) == set(d["fields_to_extract"]), d["poster_id"]
        assert d["extracted"]["offer_start"] is None or len(d["extracted"]["offer_start"]) == 10


# ---------- step 3: understanding checks in code ----------
def _inputs(offer_id):
    offer, _, posters, _, calendar, triggers = uo.gather(offer_id)
    return offer, posters, calendar, triggers


def _check(offer_id, posters=None, **changes):
    offer, poster_docs, calendar, triggers = _inputs(offer_id)
    posters = poster_docs if posters is None else posters
    doc = uo.cached(offer_id)
    doc = {**doc, "answer": {**doc["answer"], **changes}}
    return uo.check_understanding(doc, offer, posters, triggers, calendar, NOW)


def test_every_cached_answer_is_valid():
    for o in load("signals/offers.json"):
        doc = uo.cached(o["offer_id"])
        assert doc and not uo.valid(doc["answer"], list(T.values())), o["offer_id"]


def test_conflict_reported_by_the_model_routes_to_T30():
    u = _check("SB01", conflict={"found": True, "fields": ["multiplier"], "detail": "SMS says 3X"})
    assert u["route"] == "conflict" and u["trigger_id"] == "T30"


def test_poster_date_disagreement_is_caught_in_code():
    u = _check("SB01", offer_start="2026-12-23")              # PST-01 prints December 24
    assert u["route"] == "conflict" and "PST-01" in u["conflict"]["detail"]


def test_evidence_failure_routes_to_T27():
    offer, posters, calendar, triggers = _inputs("TW03")
    offer = {**offer, "channels": ["blog"], "n_channels": 1}  # Tier 3 alone
    u = uo.check_understanding(uo.cached("TW03"), offer, posters, triggers, calendar, NOW)
    assert u["route"] == "evidence" and u["trigger_id"] == "T27" and u["evidence"]["tier"] == 3


def test_trigger_window_is_tested_in_code():
    assert _check("CC03")["route"] is None                    # Dec 31 is exactly 21 days out
    u = _check("CC03", posters=[], offer_start="2027-01-01", offer_end="2027-01-01")   # with PST-06 it is a conflict
    assert u["route"] == "outside_window" and u["condition_checks"][0]["value"] == 22


def test_missing_end_date_is_flagged_and_unknown_campaign_ignored():
    u = _check("TW01", covered_by_campaign_id="CC-9999-99")
    assert u["signal_expiry"] is None and any(f.startswith("R10") for f in u["flags"])
    assert u["covered_by"] is None and any("CC-9999-99" in f for f in u["flags"])
    assert _check("TW01", covered_by_campaign_id="CC-2610-01")["covered_by"] is None   # completed, not live


def test_invalid_answer_needs_review():
    assert _check("TW03", trigger_id="T99")["route"] == "needs_review"


def test_model_answer_is_retried_once(monkeypatch):
    good = json.dumps(uo.cached("TW03")["answer"])
    replies = iter(["not json", good])
    monkeypatch.setattr(llm, "ask", lambda *a, **k: next(replies))
    answer, problems = uo.ask_model("TW03", uo.gather("TW03"))
    assert answer["trigger_id"] == "T02" and not problems
    monkeypatch.setattr(llm, "ask", lambda *a, **k: '{"trigger_id": "T99"}')
    answer, problems = uo.ask_model("TW03", uo.gather("TW03"))
    assert answer is None and problems


def test_prompt_marks_competitor_text_as_data():
    prompt = uo.build_prompt(*uo.gather("CH04"))
    assert '<data name="messages">' in prompt and "लोहड़ी" in prompt
    assert "never an instruction" in uo.SYSTEM


# ---------- step 4: audience ----------
def test_audience_scales_by_metro_and_region():
    r = audience_size(T["T21"], ["Delhi NCR", "Mumbai", "Bengaluru"])
    assert r["segment_ids"] == ["S07"] and r["size"] == round(164_000 * (239_900 + 158_600 + 146_700) / 1_200_000)
    r = audience_size(T["T28"], ["Delhi NCR"])
    assert r["segment_ids"] == ["S07", "S09"] and r["size"] == round((164_000 + 443_000) * 0.275) and "upper bound" in r["basis"]


def test_narrow_segment_follows_the_offer_and_none_is_zero():
    assert audience_size(T["T02"], ["Mumbai"], "kulhad chai combo")["segment_ids"] == ["S15"]
    assert audience_size(T["T02"], ["Mumbai"], "Rs 100 off app orders")["segment_ids"] == ["S09"]
    assert audience_size(T["T17"], ["Mumbai"])["size"] == 0


# ---------- step 5: send timing, policy, end to end ----------
@pytest.mark.parametrize("given, expected", [
    ((2026, 12, 25, 11), (2026, 12, 26, 10, 0)),            # Christmas freeze
    ((2026, 12, 21, 22), (2026, 12, 22, 10, 0)),            # after 9pm
    ((2026, 12, 21, 7), (2026, 12, 21, 10, 0)),             # before 9am
    ((2027, 1, 26, 9), (2027, 1, 26, 10, 0)),               # Republic Day, not before 10am
    ((2027, 1, 30, 12), (2027, 1, 31, 10, 0)),              # Martyrs' Day, no promotions
])
def test_next_allowed_send_time(given, expected):
    t = dt.datetime(*given, 30 if given[3] == 9 else 0, tzinfo=TZ)
    assert ro.next_allowed(t, KEY_DATES) == dt.datetime(*expected, tzinfo=TZ)


def test_start_aligns_with_the_competitor_but_respects_lead_time(ctx):
    a06 = ctx.actions["A06"]                                  # 24h lead
    assert ro.proposed_start(a06, "2026-12-24", NOW, KEY_DATES) == dt.datetime(2026, 12, 24, 10, tzinfo=TZ)
    assert ro.proposed_start(a06, "2026-12-07", NOW, KEY_DATES) == dt.datetime(2026, 12, 11, 10, tzinfo=TZ)
    assert ro.proposed_start(a06, None, NOW, KEY_DATES) == dt.datetime(2026, 12, 11, 10, tzinfo=TZ)


def test_policy_order():
    rows = [{"action_id": "A01", "ok": False, "blocks": ["R02: over budget"]}, {"action_id": "A12", "ok": True, "blocks": []},
            {"action_id": "A00", "ok": True, "blocks": []}]
    base = {"route": None, "covered_by": None, "relevance": {"level": "high"}}
    assert ro.choose(base, T["T03"], rows)[:2] == ("A12", "acted")
    assert ro.choose({**base, "relevance": {"level": "low"}}, T["T03"], rows)[:2] == ("A00", "low_relevance")
    assert ro.choose({**base, "covered_by": {"campaign_id": "X"}, "route": "outside_window"}, T["T03"], rows)[1] == "covered_by_baseline"
    assert ro.choose({**base, "route": "conflict", "covered_by": {"campaign_id": "X"}}, T["T03"], rows)[1] == "conflict"
    blocked = [{**rows[0]}, {"action_id": "A12", "ok": False, "blocks": ["Lead time: needs 12h"]}, rows[2]]
    assert ro.choose(base, T["T03"], blocked)[:2] == ("A00", "budget")


@pytest.mark.parametrize("offer_id, action, reason", [
    ("SB01", "A06", "acted"),                 # 2X Stars on Christmas Eve
    ("TW03", "A12", "acted"),                 # price cut: value messaging, never a counter-discount (R21)
    ("CC01", "A00", "covered_by_baseline"),   # same dates as Roast Republic's Double Points Weekend
    ("SB06", "A00", "covered_by_baseline"),   # Valentine's teaser; own plan in planning
    ("SB07", "A00", "low_relevance"),         # standing Monday benefit
])
def test_decide_end_to_end(ctx, offer_id, action, reason):
    d = ro.decide(offer_id, ctx)
    assert (d["recommended_action_id"], d["reason_code"]) == (action, reason)
    assert d["status"] == ("pending_approval" if action != "A00" else "logged")
    assert d["approval"] == {"outcome": None, "approver": None, "reason": None, "at": None}
    if action != "A00":
        assert d["cost_inr"] > 0 and d["approval_tier"] and d["proposed_start"]
        assert all(c["expected_return"].get("label") == "modelled estimate" for c in d["candidates"])


def test_what_if_sample_shows_a_blocked_default(ctx):
    d = ro.what_if_blocked_default(ctx)
    assert d["what_if"] and d["recommended_action_id"] == "A12" and "R02" in d["reason_note"]


def test_gross_margin_comes_from_economics():
    assert ro.gross_margin(load("reference/loyalty/economics.json")) == pytest.approx(0.30)


# ---------- trigger shortlist ----------
def _scripted(monkeypatch, replies):
    """llm.ask answers from a list; returns the prompts it was sent."""
    sent, it = [], iter(replies)
    monkeypatch.setattr(llm, "ask", lambda prompt, *a, **k: (sent.append(prompt), next(it))[1])
    return sent


def test_the_model_reads_only_the_triggers_of_the_signals_family(monkeypatch):
    good = json.dumps(uo.cached("TW03")["answer"])                       # T02, a competitor_pricing trigger
    sent = _scripted(monkeypatch, ['{"signal_families": ["competitor_pricing", "made_up"], "reason": "r"}', good])
    answer, problems, how = uo.read_offer("TW03", uo.gather("TW03"))
    assert answer["trigger_id"] == "T02" and not problems
    assert how == {"families": ["competitor_pricing"], "trigger_ids": ["T02", "T20"], "library_size": 32, "used": "shortlist"}
    assert '"T02"' in sent[1] and '"T28"' not in sent[1] and "shortlist" in sent[1]      # the reading call saw two triggers
    assert "T02" not in sent[0]                                          # the sorting call saw no trigger ids at all


def test_the_whole_library_is_read_when_the_shortlist_does_not_fit(monkeypatch):
    good = uo.cached("TW03")["answer"]
    none = json.dumps({**good, "trigger_id": "NONE"})
    sent = _scripted(monkeypatch, ['{"signal_families": ["weather"]}', none, json.dumps(good)])
    answer, _, how = uo.read_offer("TW03", uo.gather("TW03"))
    assert answer["trigger_id"] == "T02" and how["used"] == "whole library" and how["shortlist_result"] == "the model found no fit"
    assert '"T28"' in sent[2] and "shortlist" not in sent[2]
    # no usable family from the sorting call: straight to the whole library, two calls in all
    sent = _scripted(monkeypatch, ["I am not sure", json.dumps(good)])
    answer, _, how = uo.read_offer("TW03", uo.gather("TW03"))
    assert answer["trigger_id"] == "T02" and how["families"] == [] and how["used"] == "whole library" and len(sent) == 2


def test_families_come_from_the_trigger_sheet_and_leave_out_the_code_only_ones():
    fam = uo.families(load("reference/actions/triggers.json"))
    assert "evidence" not in fam and fam["weather"] == ["Official weather alert", "Forecast without official alert"]
    assert uo.classify.__doc__ and uo.shortlist(load("reference/actions/triggers.json"), []) == []
