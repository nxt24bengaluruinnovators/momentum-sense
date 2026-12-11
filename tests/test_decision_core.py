"""Tests for src/decision_core.py. Run from the repo root:  pytest -q

Uses the real action, trigger and guardrail files under data/reference/.
Budget rows and key dates are typed here so the tests do not depend on other generated files.
"""
import sys, datetime as dt
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from decision_core import (add_working_days, by_id, check_constraints, check_copy, confidence_cap, confidence_score, cost_action,
                           evaluate_candidates, evidence_ok, load, approval_tier, shortlist_actions)

TZ = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime(2026, 12, 10, 7, 0, tzinfo=TZ)
A = by_id(load("reference/actions/action_library.json"), "action_id")
T = by_id(load("reference/actions/triggers.json"), "trigger_id")
G = by_id(load("reference/rules/guardrails.json"), "rule_id")
BUDGET = [{"month": "2026-12", "pool": "Reactive play budget", "remaining_inr": "7000000"},
          {"month": "2027-01", "pool": "Reactive play budget", "remaining_inr": "10000000"}]
KEY_DATES = [
    {"start": "2026-12-19", "end": "2026-12-20", "name": "Double Points Weekend", "rule": "planned_event"},
    {"start": "2026-12-25", "end": "2026-12-25", "name": "Christmas send freeze", "rule": "no_sends"},
    {"start": "2027-01-01", "end": "2027-01-01", "name": "New Year's Day", "rule": "no_promo_sends_before", "time": "10:00"},
    {"start": "2027-01-11", "end": "2027-01-11", "name": "Price revision", "rule": "confidential"},
    {"start": "2027-01-13", "end": "2027-01-13", "name": "Lohri", "rule": "cultural_event"},
    {"start": "2027-01-30", "end": "2027-01-30", "name": "Martyrs' Day", "rule": "no_promotions"},
]


def at(month, day, hour):
    return dt.datetime(2026 if month == 12 else 2027, month, day, hour, 0, tzinfo=TZ)


def check(action_id, start, audience=200_000, **kwargs):
    return check_constraints(A[action_id], cost_action(A[action_id], audience), start, NOW, BUDGET, KEY_DATES, **kwargs)


@pytest.mark.parametrize("action_id, audience, total", [
    ("A01", 10_000, 168_500), ("A06", 200_000, 730_000), ("A12", 200_000, 110_000),
    ("A11", 200_000, 1_500_000), ("A08", 200_000, 850_000), ("A00", 200_000, 0), ("A17", 200_000, 0)])
def test_cost_midpoint(action_id, audience, total):
    assert cost_action(A[action_id], audience)["total_inr"] == total


def test_cost_low_and_high_cases_bracket_the_midpoint():
    low, mid, high = (cost_action(A["A01"], 100_000, c)["total_inr"] for c in ("low", "mid", "high"))
    assert low < mid < high


def test_points_match_is_capped_at_25000_participants():      # R20
    cost = cost_action(A["A05"], 5_000_000)
    assert cost["participants"] == 25_000 and cost["participants_capped"]


def test_shortlist_is_default_alternative_and_do_nothing():
    assert [a["action_id"] for a in shortlist_actions(T["T03"], A)] == ["A01", "A12", "A00"]
    assert [a["action_id"] for a in shortlist_actions(T["T06"], A)] == ["A00"]


@pytest.mark.parametrize("cost, role", [(499_999, "Loyalty Marketing Manager"), (500_000, "Director of Marketing"),
                                        (2_500_000, "Director of Marketing"), (2_500_001, "VP Marketing and Finance")])
def test_approval_tier(cost, role):                           # R01
    assert approval_tier(cost) == role


def test_budget_block():                                      # R02
    cost = dict(cost_action(A["A05"], 100_000), total_inr=8_000_000)
    result = check_constraints(A["A05"], cost, at(12, 16, 10), NOW, BUDGET, KEY_DATES)
    assert any(b.startswith("R02") for b in result["blocks"])


def test_lead_time_block_and_pass():
    assert not check("A11", at(12, 11, 10))["ok"]              # A11 needs 48h
    assert check("A11", at(12, 12, 10))["ok"]


def test_promotional_window():                                # R05
    assert any(b.startswith("R05") for b in check("A06", at(12, 12, 7))["blocks"])


def test_frequency_cap():                                     # R04
    assert any(b.startswith("R04") for b in check("A06", at(12, 12, 10), promo_msgs_last_7d=2)["blocks"])


def test_christmas_freeze_blocks_a_send_on_the_day_and_flags_a_window_that_spans_it():   # R06
    assert any(b.startswith("R06") for b in check("A01", at(12, 25, 10))["blocks"])
    spanning = check("A01", at(12, 23, 10))
    assert spanning["ok"] and any(f.startswith("R06") for f in spanning["flags"])


def test_new_year_morning_block():                            # R06
    assert any(b.startswith("R06") for b in check("A06", at(1, 1, 9))["blocks"])
    assert not any(b.startswith("R06") for b in check("A06", at(1, 1, 10))["blocks"])


def test_remembrance_day_block():                             # R15
    assert any(b.startswith("R15") for b in check("A01", at(1, 28, 10))["blocks"])


def test_signal_expiry_block():                               # R10
    assert any(b.startswith("R10") for b in check("A06", at(12, 12, 10), signal_expiry=at(12, 10, 20))["blocks"])


def test_cultural_review_lead_time():                         # R16
    assert add_working_days(NOW, 5).date() == dt.date(2026, 12, 17)
    assert any(b.startswith("R16") for b in check("A07", at(12, 14, 10), trigger=T["T31"])["blocks"])


def test_soft_flags_for_baseline_overlap_and_capacity():      # R29, R30
    assert any("R29" in f for f in check("A06", at(12, 18, 10))["flags"])
    assert any("R30" in f for f in check("A09", at(12, 19, 10))["flags"])


def test_service_notice_is_exempt_from_promotional_rules():
    assert check("A13", at(12, 25, 7))["ok"]


def test_do_nothing_and_escalate_always_pass():
    assert check("A00", at(12, 25, 3))["ok"] and check("A17", at(12, 25, 3))["ok"]


def test_evidence_rule():                                     # R08 and trigger min_evidence
    assert evidence_ok(T["T28"], 1)
    assert not evidence_ok(T["T05"], 2, attributed=True)       # "Tier 1 only"
    assert evidence_ok(T["T02"], 2, attributed=True)
    assert evidence_ok(T["T02"], 2, n_sources=2)
    assert not evidence_ok(T["T02"], 3)
    assert evidence_ok(T["T17"], 4)                            # "Any evidence tier"


def test_confidence_cap():                                    # R11
    assert (confidence_cap(A["A16"]), confidence_cap(A["A05"]), confidence_cap(A["A01"])) == ("Low", "Medium", "High")


FACTS = {"evidence": {"ok": True, "tier": 1, "n_channels": 2}, "relevance": {"level": "high"}, "condition_checks": [],
         "reviewed_by_human": True}


def scored(action_id, rpr, facts=FACTS, ok=True, **kw):
    row = {"action_id": action_id, "ok": ok, "confidence_cap": confidence_cap(A[action_id]),
           "expected_return": {"revenue_per_cost_rupee": rpr}}
    return confidence_score(row, A[action_id], facts, 0.30, **kw)


def test_confidence_score_is_the_weighted_mean_of_its_parts():
    best = scored("A01", 4.0)                                  # 6 past plays, pays back at a 30% margin
    assert best["score"] == 100 and best["level"] == "High" and set(best["parts"].values()) == {1.0}
    weak = scored("A01", 1.0, {**FACTS, "relevance": {"level": "medium"}, "reviewed_by_human": False})
    assert weak["parts"] == {"evidence": 0.8, "trigger_fit": 1.0, "relevance": 0.6, "track_record": 1.0, "expected_return": 0.3}
    assert weak["before_cap"] == 74                            # (0.8 + 1 + 0.6 + 1 + 0.3) / 5
    assert scored("A01", 4.0, {**FACTS, "relevance": {"level": "low"}}, weights={"relevance": 0})["score"] == 100


def test_confidence_score_never_passes_the_r11_cap():
    few = scored("A05", 4.0)                                   # fewer than 5 past plays: Medium at most
    assert few["r11_cap"] == "Medium" and few["score"] == 69 and few["before_cap"] > 69 and few["level"] == "Medium"
    assert scored("A16", 4.0)["score"] == 39                   # no history: Low


def test_a_play_modelled_to_lose_money_is_never_high_confidence():
    loss = scored("A01", 1.76)                                 # Rs 1.76 back per rupee; break-even is Rs 3.33 at 30%
    assert loss["before_cap"] > 69 and loss["score"] == 69 and loss["level"] == "Medium" and loss["roi_cap"] == "Medium"
    assert scored("A16", 1.76)["score"] == 39                  # the lower cap still wins
    assert scored("A01", 4.0)["roi_cap"] is None
    row = {"action_id": "A01", "ok": True, "confidence_cap": "High", "expected_return": {}}
    assert confidence_score(row, A["A01"], FACTS, 0.30)["roi_cap"] is None      # return unknown: not a known loss


def test_only_an_action_that_can_be_recommended_has_a_score():
    assert scored("A01", 4.0, ok=False) is None                # blocked
    assert scored("A00", None) is None                         # do nothing


def test_copy_checks():                                       # R12, R17, R25
    found = check_copy("Better than Starbucks India, lowest price guaranteed. Try Protein Cold Foam",
                       ["Starbucks India", "Chaayos"], ["Delhi NCR"])
    assert {f.split(":")[0] for f in found} == {"R12", "R17", "R25"}
    assert check_copy("2X points this weekend on handcrafted drinks", ["Starbucks India"]) == []


def test_evaluate_candidates_for_festival_points_trigger():
    rows = evaluate_candidates(T["T28"], A, 200_000, at(12, 11, 10), NOW, BUDGET, KEY_DATES, G)
    assert [(r["action_id"], r["ok"]) for r in rows] == [("A06", True), ("A11", False), ("A00", True)]
    assert rows[0]["approval_tier"] == "Director of Marketing"


# ---------- relevance score ----------
import decision_core as dc  # noqa: E402

METROS = [{"metro": "A", "active_members": "600"}, {"metro": "B", "active_members": "300"}, {"metro": "C", "active_members": "100"}]


def rel(level, metros, n_channels, start=None, end=None, terms=None):
    return dc.relevance_score({"level": level, "reason": "r"}, metros, n_channels, start, end, terms, metro_rows=METROS)


def test_relevance_is_the_models_level_plus_facts_counted_from_the_offer():
    r = rel("high", ["A", "B"], 3, "2026-12-10", "2026-12-20", {"multiplier": 2})
    assert {k: p["points"] for k, p in r["parts"].items()} == {"model": 40, "members": 22.5, "strength": 15, "channels": 10, "duration": 10}
    assert r["score"] == 98 and r["level"] == "high" and r["reason"] == "r" and not r["held_low_by_model"]
    assert sum(dc.RELEVANCE_WEIGHTS.values()) == 100


def test_the_model_cannot_lift_a_small_weak_offer_to_high():
    r = rel("high", ["C"], 1, "2026-12-10", "2026-12-10")           # one small city, one channel, one day, no reward
    assert r["score"] == 56 and r["level"] == "medium" and r["model_level"] == "high"


def test_the_models_low_holds_the_score_in_the_low_band():
    r = rel("low", ["A", "B", "C"], 3, "2026-12-01", "2026-12-31", {"discount_pct": 20})
    assert r["before_cap"] == 68 and r["score"] == 44 and r["level"] == "low" and r["held_low_by_model"]


def test_a_medium_reading_of_a_tiny_offer_scores_low():
    r = rel("medium", ["C"], 1, "2026-12-10", "2026-12-10")
    assert r["score"] == 40 and r["level"] == "low" and not r["held_low_by_model"]


def test_confidence_uses_the_relevance_score_when_there_is_one():
    row = {"action_id": "A06", "ok": True, "expected_return": {"revenue_per_cost_rupee": 5.0}}
    facts = {"evidence": {"ok": True, "tier": 1, "n_channels": 2}, "condition_checks": []}
    with_score = dc.confidence_score(row, {"action_id": "A06", "past_plays_n": "5"}, {**facts, "relevance": {"level": "high", "score": 50}}, 0.3)
    by_level = dc.confidence_score(row, {"action_id": "A06", "past_plays_n": "5"}, {**facts, "relevance": {"level": "high"}}, 0.3)
    assert with_score["parts"]["relevance"] == 0.5 and by_level["parts"]["relevance"] == 1.0


def test_an_older_decision_gains_a_score_and_keeps_its_recorded_level():
    d = {"offer_id": "NONE", "relevance": {"level": "medium", "reason": "r"}, "metros": [], "evidence": {"n_channels": 1}}
    dc.score_relevance(d)
    assert d["relevance"]["level"] == "medium" and d["relevance"]["scored_later"] and isinstance(d["relevance"]["score"], int)
