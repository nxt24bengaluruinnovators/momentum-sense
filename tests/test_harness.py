"""Tests for the constraint harness (work packages WP1 to WP8 in the constraints implementation guide):
approval matrix from data, sign-offs, acknowledgements, turnaround, reach and holdout, frequency inputs,
route and copy rules, and the state rules on both backends.
Run from the repo root:  .venv/bin/python -m pytest -q
No model is called and no AWS account is touched: DynamoDB is mocked by moto (see conftest.py).
"""
import datetime as dt, json
import pytest

import approval, business_time, inbox_api, run_offer as ro, signoffs, tools  # noqa: E402  (src/ is on the path via conftest)
from audience import audience_size, calendar_sends, costing_size
from decision_core import (approval_matrix, approval_tier, by_id, check_constraints, check_copy, cost_action,
                           cost_roles, load, restricted_hours, top_tier_min_inr)
from state import StaleDecision
from test_agent import DIRECTOR, MANAGER, ok, propose, sign_all
from understand_offer import TZ

A = by_id(load("reference/actions/action_library.json"), "action_id")
T = by_id(load("reference/actions/triggers.json"), "trigger_id")
KEY_DATES = load("reference/rules/key_dates.json")
BUDGET = load("reference/rules/budget.json")
NOW = dt.datetime(2026, 12, 10, 7, 0, tzinfo=TZ)
VP = "VP Marketing and Finance"


def at(month, day, hour=10, year=2026):
    return dt.datetime(year, month, day, hour, 0, tzinfo=TZ)


def check(action_id, start, trigger=None, **kw):
    return check_constraints(A[action_id], cost_action(A[action_id], 10_000), start, NOW, BUDGET, KEY_DATES, trigger, **kw)


# ---------- WP1: the approval matrix is data ----------
@pytest.mark.parametrize("cost, role", [(0, MANAGER), (499_999, MANAGER), (500_000, DIRECTOR), (2_500_000, DIRECTOR), (2_500_001, VP)])
def test_tiers_come_from_the_matrix_with_the_same_boundaries(cost, role):
    assert approval_tier(cost) == role


def test_a_changed_threshold_in_the_sheet_changes_the_tier():
    matrix = json.loads(json.dumps(approval_matrix()))
    next(r for r in matrix if r["approver"] == DIRECTOR)["min_inr"] = 300_000
    assert approval_tier(400_000, matrix) == DIRECTOR and approval_tier(400_000) == MANAGER


def test_roles_and_the_agent_cost_cap_follow_the_matrix():
    assert cost_roles() == [MANAGER, DIRECTOR, VP] == list(approval.ROLES)
    assert tools.cost_cap() == top_tier_min_inr() == 2_500_000


def test_every_signing_role_is_a_role_in_the_org_sheet():
    sheet = " | ".join(r["role_or_approver"] or "" for r in load("reference/rules/org_approvals.json"))
    assert all(role in sheet for role in signoffs.signer_roles())
    assert not set(signoffs.signer_roles()) & set(cost_roles())              # a cost approver never signs for a party


# ---------- WP2: sign-offs ----------
def needed(action_id, trigger_id=None, start=None, tier=MANAGER, copy=None):
    return [s["id"] for s in signoffs.required(A[action_id], T.get(trigger_id), start or at(12, 14), KEY_DATES, tier, copy)]


@pytest.mark.parametrize("kw, expected", [
    (dict(action_id="A06", trigger_id="T21"), []),                                        # nothing special
    (dict(action_id="A05", trigger_id="T01", start=dt.datetime(2026, 11, 2, 10, tzinfo=TZ)), ["legal_terms"]),   # legal_review_required
    (dict(action_id="A06", trigger_id="T21", copy={"push": "Win in our lucky draw"}), ["legal_terms"]),
    (dict(action_id="A07", trigger_id="T31"), ["brand_inclusion"]),                       # cultural trigger
    (dict(action_id="A06", trigger_id="T21", start=dt.datetime(2026, 12, 25, 10, tzinfo=TZ)), ["brand_inclusion"]),
    (dict(action_id="A12", trigger_id="T02"), ["finance_price"]),                         # price trigger
    (dict(action_id="A06", trigger_id="T21", copy={"push": "Chai at Rs 99"}), ["finance_price"]),
    (dict(action_id="A13", trigger_id="T12"), ["operations_notice"]),
    (dict(action_id="A13", trigger_id="T12", copy={"push": "Sorry. 100 points added."}), ["operations_notice", "cx_goodwill"]),
    (dict(action_id="A06", trigger_id="T21", copy={"whatsapp": "2X points"}), ["template_registration"]),
    (dict(action_id="A06", trigger_id="T21", copy={"push": "2X points"}), []),            # push needs no template
    (dict(action_id="A06", trigger_id="T21", tier=VP), ["finance_cosign"]),               # "VP Marketing plus Finance"
    (dict(action_id="A15", trigger_id="T14"), ["partner_agreement"]),
    (dict(action_id="A00", trigger_id="T02"), []),
])
def test_required_signoffs_are_derived_from_named_fields(kw, expected):
    assert needed(**kw) == expected


def test_a_play_cannot_be_approved_until_every_signoff_is_recorded(box):
    propose(box, "CS01")                                   # T02 -> A12: Finance must sign the price communication
    assert [s["id"] for s in box.state.decision("CS01")["signoffs"]] == ["finance_price"]
    with pytest.raises(approval.ApprovalError, match="R17: Finance sign-off not recorded"):
        ok(box, "CS01", role=MANAGER, ready=False, acknowledged=["ROI"])
    assert box.state.read_log()[-1]["result"] == "refused" and box.state.committed("2026-12") == 0
    approval.sign_off(box.state, "CS01", "finance_price", "sign", "Asha", "Pricing and FP&A", "no price claim in the copy")
    assert ok(box, "CS01", role=MANAGER, ready=False, acknowledged=["ROI"])["status"] == "approved"
    events = [(e["event"], e["result"]) for e in box.state.read_log() if e["event"] in ("signoff", "approval")]
    assert events == [("approval", "refused"), ("signoff", "signed"), ("approval", "approved")]


@pytest.mark.parametrize("role, note, message", [
    (DIRECTOR, "looks fine", "cannot"),                   # a cost approver cannot sign for Finance, however senior
    ("Marketing counsel", "looks fine", "cannot"),        # nor can another party
    ("Pricing and FP&A", " ", "R03"),                     # a note is required
])
def test_only_the_named_party_can_sign_and_refusals_are_logged(box, role, note, message):
    propose(box, "CS01")
    with pytest.raises(approval.ApprovalError, match=message):
        approval.sign_off(box.state, "CS01", "finance_price", "sign", "Someone", role, note)
    last = box.state.read_log()[-1]
    assert last["event"] == "signoff" and last["result"] == "refused"
    assert box.state.decision("CS01")["signoffs"][0]["status"] == "pending"


def test_a_signer_cannot_approve_and_an_unknown_signoff_is_refused(box):
    propose(box, "CS01")
    with pytest.raises(approval.ApprovalError, match="role must be"):
        ok(box, "CS01", role="Pricing and FP&A")
    with pytest.raises(approval.ApprovalError, match="needs no 'legal_terms'"):
        approval.sign_off(box.state, "CS01", "legal_terms", "sign", "Lee", "Marketing counsel", "ok")


def test_a_declined_signoff_blocks_approval_but_not_rejection(box):
    propose(box, "CS01")
    approval.sign_off(box.state, "CS01", "finance_price", "decline", "Asha", "Pricing and FP&A", "this reads as a price claim")
    with pytest.raises(approval.ApprovalError, match="declined"):
        ok(box, "CS01", role=MANAGER, ready=False, acknowledged=["ROI"])
    assert ok(box, "CS01", "reject", role=MANAGER, reason="Finance declined")["status"] == "rejected"


def test_template_signoff_needs_the_template_ids_and_lapses_when_the_copy_changes(box):
    d, = propose(box, "CH01")                              # A06: the draft has WhatsApp and SMS text
    assert "template_registration" in [s["id"] for s in d["signoffs"]]
    with pytest.raises(approval.ApprovalError, match="R31"):
        approval.sign_off(box.state, "CH01", "template_registration", "sign", "Ravi", "Campaign Ops lead", "registered")
    sign_all(box, "CH01")
    d = box.state.decision("CH01")
    assert not signoffs.outstanding(d)
    d["draft"]["copy"]["whatsapp"] += " Aaj hi!"           # the copy is edited after the template was registered
    box.state.save_decision(d)
    assert [s["id"] for s in signoffs.outstanding(box.state.decision("CH01"))] == ["template_registration"]
    with pytest.raises(approval.ApprovalError, match="R31"):
        ok(box, "CH01", role=MANAGER, ready=False, acknowledged=["ROI", "R29", "R30", "R04"])


def test_an_edit_brings_the_new_actions_signoffs_and_one_can_be_signed_ahead(box):
    d, = propose(box, "CH01")                              # T21: default A06, alternative A08
    alt = next(c for c in d["candidates"] if c["action_id"] == "A08")
    if not alt["ok"]:
        pytest.skip("the alternative does not pass its checks in this pack")
    acks = ["R04"] + [a["rule"] for c in d["candidates"] for a in c["acknowledge"]]
    sign_all(box, "CH01")                                  # everything the default needs
    extra = [s["id"] for s in alt["required_signoffs"] if s["id"] not in [x["id"] for x in d["signoffs"]]]
    edited = approval.approve(box.state, "CH01", "edit", "Uma", DIRECTOR, "media fits better", {"action_id": "A08"},
                              acknowledged=acks) if not extra else None
    if extra:                                              # the alternative needs a sign-off the default did not
        with pytest.raises(approval.ApprovalError, match="sign-off not recorded"):
            approval.approve(box.state, "CH01", "edit", "Uma", DIRECTOR, "media fits better", {"action_id": "A08"}, acknowledged=acks)
        sign_all(box, "CH01", "A08")
        edited = approval.approve(box.state, "CH01", "edit", "Uma", DIRECTOR, "media fits better", {"action_id": "A08"}, acknowledged=acks)
    assert edited["recommended_action_id"] == "A08" and all(s["status"] == "signed" for s in edited["signoffs"])
    assert [s["id"] for s in edited["signoffs"]] == [s["id"] for s in alt["required_signoffs"]]


def test_do_nothing_decisions_need_no_signoff_and_the_agent_has_no_tool_for_one(box):
    d, = propose(box, "TW02")                              # covered by Festive Gifting -> A00
    assert d["status"] == "logged" and d["signoffs"] == [] and d["acknowledge"] == []
    names = {t["function"]["name"] for t in tools.tool_specs()}
    assert not any(w in n for n in names for w in ("sign", "acknowledge", "ack"))
    assert "error" in box.call("sign_off", {"offer_id": "CS01"})


def test_an_older_pending_decision_gains_its_signoffs_before_it_can_be_approved(box):
    propose(box, "CS01")
    d = box.state.decision("CS01")
    for key in ("signoffs", "acknowledge"):                # as recorded before the harness existed
        d.pop(key)
    d["audience"].pop("holdout")
    box.state.save_decision(d)
    with pytest.raises(approval.ApprovalError, match="Finance sign-off not recorded"):
        ok(box, "CS01", role=MANAGER, ready=False, acknowledged=["ROI"])
    shown = inbox_api.get_decision(box.state, "CS01")
    assert [s["id"] for s in shown["signoffs"]] == ["finance_price"] and [a["rule"] for a in shown["acknowledge"]] == ["ROI"]


# ---------- WP3: soft rules are accepted by name ----------
def test_soft_rules_must_be_acknowledged_by_name(box):
    d, = propose(box, "CC03")                              # A06 on Dec 31: overlaps a baseline promotion, negative ROI
    assert {a["rule"] for a in d["acknowledge"]} == {"R29", "ROI"}
    sign_all(box, "CC03")
    with pytest.raises(approval.ApprovalError, match="R29: not acknowledged"):
        ok(box, "CC03", ready=False, acknowledged=["ROI"])
    assert box.state.read_log()[-1]["result"] == "refused" and box.state.committed("2026-12") == 0
    done = ok(box, "CC03", ready=False, acknowledged=["ROI", "R29"])
    assert done["status"] == "approved" and done["approval"]["acknowledged"] == ["R29", "ROI"]
    assert box.state.read_log()[-1]["acknowledged"] == ["R29", "ROI"]


def test_capacity_and_overlap_are_returned_once_per_rule():
    r = check("A09", at(12, 19), alert={"official": True, "pin_codes": ["560001"]})     # Dec 19: capacity day and Double Points
    assert [a["rule"] for a in r["acknowledge"]] == ["R29", "R30"] and r["ok"]


def test_two_pending_plays_on_one_segment_must_be_sequenced_or_merged(box):
    propose(box, "CH01", "CS04")                           # both T21 -> A06 to S07, different weeks
    one, two = box.state.decision("CH01"), box.state.decision("CS04")
    gap = abs(dt.datetime.fromisoformat(one["proposed_start"]) - dt.datetime.fromisoformat(two["proposed_start"]))
    overlap = [a["rule"] for a in approval.pending_overlaps(box.state, one)]
    assert overlap == (["R04"] if gap < dt.timedelta(days=7) else [])
    propose(box, "SB01", "CC03")                           # Dec 24 and Dec 31, the same segments, exactly 7 days apart
    sb01 = box.state.decision("SB01")
    two["proposed_start"] = sb01["proposed_start"]         # a what-if: the second play moved onto the first one's day
    two["audience"]["segment_ids"] = sb01["audience"]["segment_ids"][:1]
    box.state.save_decision(two)
    assert "CS04" in approval.pending_overlaps(box.state, sb01)[0]["text"]
    sign_all(box, "SB01")
    with pytest.raises(approval.ApprovalError, match="R04: not acknowledged"):
        ok(box, "SB01", ready=False, acknowledged=["ROI", "R29", "R30"])


# ---------- WP4: turnaround ----------
HOURS = {"start": "09:30", "end": "18:30", "weekdays": [0, 1, 2, 3, 4]}


@pytest.mark.parametrize("start, turnaround, expected", [
    (at(12, 10, 7), {"value": 4, "unit": "business_hours"}, dt.datetime(2026, 12, 10, 13, 30, tzinfo=TZ)),   # before opening
    (at(12, 10, 17), {"value": 4, "unit": "business_hours"}, dt.datetime(2026, 12, 11, 12, 0, tzinfo=TZ)),   # over the evening
    (at(12, 11, 17), {"value": 4, "unit": "business_hours"}, dt.datetime(2026, 12, 14, 12, 0, tzinfo=TZ)),   # over a weekend
    (at(12, 11, 16), {"value": 1, "unit": "business_days"}, at(12, 14, 16)),
    (at(12, 10, 7), {"value": 5, "unit": "business_days"}, at(12, 17, 7)),
    (at(12, 10, 7), {"value": 72, "unit": "hours"}, at(12, 13, 7)),
    (at(12, 10, 7), None, None),
])
def test_turnaround_arithmetic(start, turnaround, expected):
    assert business_time.due(start, turnaround, HOURS) == expected


def test_a_proposal_carries_its_due_times_and_the_inbox_reports_what_is_late(box):
    d, = propose(box, "SB01")                              # Director tier: 1 business day
    assert d["approval_due_at"] == "2026-12-11T07:00:00+05:30" and d["latest_approval_at"] == "2026-12-23T10:00:00+05:30"
    due = {s["id"]: s["due_at"] for s in d["signoffs"]}
    assert due["brand_inclusion"] == "2026-12-17T07:00:00+05:30" and due["template_registration"] is None
    on_time, late = inbox_api.waiting(d, NOW), inbox_api.waiting(d, at(12, 18))
    assert on_time == {"overdue": False, "escalate_to": None, "overdue_signoffs": []}
    assert late == {"overdue": True, "escalate_to": VP, "overdue_signoffs": ["brand_inclusion"]}
    d["approval_tier"] = VP
    assert inbox_api.waiting(d, at(12, 18))["escalate_to"] is None             # nobody above the top tier


def test_a_signoff_that_cannot_finish_before_the_first_send_blocks_the_action(box):
    box.call("understand_offer", {"offer_id": "SB01"})
    box.ctx.now = at(12, 22)                               # two days before the offer: 5 working days of review will not fit
    d = ro.decide("SB01", box.ctx, box.understood["SB01"])
    a06 = next(c for c in d["candidates"] if c["action_id"] == "A06")
    assert not a06["ok"] and any(b.startswith("R16: Brand and Inclusion review needs until") for b in a06["blocks"])
    assert d["recommended_action_id"] == "A00"


# ---------- WP5: reach, consent, holdout ----------
def test_reach_and_holdout_are_counted_and_capped_by_all_active_members():
    r = audience_size(T["T28"], ["Delhi NCR", "Mumbai", "Bengaluru"])
    assert all(0 < n <= r["size"] for n in r["reach"].values()) and set(r["reach"]) == {"whatsapp", "sms", "push", "email"}
    assert r["holdout"] == {"pct": 10, "size": -(-r["size"] // 10)} and r["send_size"] == r["size"] - r["holdout"]["size"]
    assert "consent" in r["consent_basis"]
    segments = by_id(load("reference/company/segments.json"), "segment_id")
    everything = {"trigger_id": "TX", "default_audience": " and ".join(segments)}        # every segment at once
    assert audience_size(everything, [])["size"] == int(float(segments["S01"]["members"]))


def test_the_cost_basis_is_a_setting_and_the_default_is_the_published_formula(box):
    r = audience_size(T["T28"], ["Delhi NCR"])
    assert costing_size(r, A["A06"]) == r["size"]
    assert costing_size(r, A["A06"], "reach") == max(r["reach"]["whatsapp"], r["reach"]["push"]) < r["size"]
    assert costing_size(r, A["A06"], "reach_less_holdout") < costing_size(r, A["A06"], "reach")
    assert box.ctx.audience_basis == "segment"
    assert propose(box, "SB01")[0]["cost_inr"] == 1_906_373                     # the checkpoint used across the documents


def test_no_consented_audience_blocks_a_messaging_play_and_hours_follow_the_channel_sheet():
    none = {"whatsapp": 0, "sms": 0, "push": 0, "email": 0}
    assert any(b.startswith("R26") for b in check("A06", at(12, 14), reach=none)["blocks"])
    assert not any(b.startswith("R26") for b in check("A06", at(12, 14), reach={**none, "push": 5})["blocks"])
    channels = load("reference/rules/channels_comms.json")
    assert restricted_hours(A["A06"], channels) == (9, 21)
    assert restricted_hours({"channels": "Email"}, channels) is None             # the sheet allows email at any hour
    assert restricted_hours({"channels": "Email"}) == (9, 21)                    # without the sheet: the old behaviour
    late = dt.datetime(2026, 12, 14, 22, 0, tzinfo=TZ)
    email_only = {**A["A14"], "channels": "Email"}
    cost = cost_action(email_only, 1000)
    assert not any(b.startswith("R05") for b in check_constraints(email_only, cost, late, NOW, BUDGET, KEY_DATES, channel_rules=channels)["blocks"])
    assert any(b.startswith("R05") for b in check("A06", late, channel_rules=channels)["blocks"])


def test_a_messaging_play_without_a_holdout_is_refused(box):
    propose(box, "CH01")
    d = box.state.decision("CH01")
    d["audience"]["holdout"] = {"pct": 5, "size": 1}
    box.state.save_decision(d)
    with pytest.raises(approval.ApprovalError, match="R07"):
        ok(box, "CH01", role=MANAGER)


# ---------- WP6: what the frequency cap counts ----------
def test_a_send_to_all_members_counts_against_every_segment(box):
    when = at(12, 20)
    box.state.record_send("S01", when, "campaign-a")
    box.state.record_send("S07", when, "play-b")
    assert box.state.promo_messages_last_7d("S07", when) == 2 and box.state.promo_messages_last_7d("S09", when) == 1
    assert box.state.promo_messages_last_7d("S01", when) == 1                    # a segment send is not a send to everyone


def test_calendar_seed_is_live_message_campaigns_only_and_is_not_duplicated(box):
    calendar = load("reference/rules/campaign_calendar.json")
    sends = calendar_sends(calendar, TZ)
    live = {c["campaign_id"] for c in calendar if c["status"] in ("Running", "Scheduled")}
    assert sends and {s[2] for s in sends} <= live and all(s[0].startswith("S") for s in sends)
    assert box.state.seed_sends(sends) == len(sends) and box.state.seed_sends(sends) == 0
    assert (box.ctx.config.get("frequency") or {}).get("seed_from_calendar") is False       # off until the business agrees


# ---------- WP7: route and copy rules ----------
@pytest.mark.parametrize("trigger_id, rule", [("T16", "R18"), ("T17", "R13"), ("T26", "R13"), ("T32", "R13")])
def test_some_triggers_never_take_a_promotional_action(trigger_id, rule):
    r = check("A07", at(12, 14), T[trigger_id])
    assert not r["ok"] and any(b.startswith(f"{rule}: trigger {trigger_id}") for b in r["blocks"])
    for aid in (T[trigger_id]["default_action_id"], T[trigger_id]["alternative_action_id"]):
        assert aid in ("A00", "A17")                       # and the sheet does not attach one today


def test_route_rules_for_discounts_weather_partners_and_notices():
    assert any(b.startswith("R21") for b in check("A01", at(12, 14), T["T02"])["blocks"])          # no loyalty offer to a price cut
    assert not any(b.startswith("R21") for b in check("A12", at(12, 14), T["T02"])["blocks"])
    assert any(b.startswith("R19") for b in check("A09", at(12, 14))["blocks"])                    # no confirmed alert
    assert any(b.startswith("R19") for b in check("A09", at(12, 14), alert={"official": True, "pin_codes": []})["blocks"])
    assert not any(b.startswith("R19") for b in check("A09", at(12, 14), alert={"official": True, "pin_codes": ["400001"]})["blocks"])
    assert any(b.startswith("R27") for b in check("A15", at(12, 14), optin_deadline=at(12, 9))["blocks"])
    assert not any(b.startswith("R27") for b in check("A15", at(12, 14), optin_deadline=at(12, 12))["blocks"])
    assert any(b.startswith("R28") for b in check("A13", at(12, 14), confirmed_at=at(12, 10))["blocks"])
    assert not any(b.startswith("R28") for b in check("A13", at(12, 10, 14), confirmed_at=at(12, 10, 6))["blocks"])


@pytest.mark.parametrize("text, action_id, rule", [
    ("Flat 40% off on all drinks today", "A06", "R21"),
    ("Free cookie worth Rs 90 with any latte", "A02", "R21"),
    ("Republic Day special with the national flag on every cup", "A07", "R34"),
    ("Standing with the city after the tragedy, 2X points", "A06", "R13"),
    ("Sorry for the outage. 2X bonus points this weekend", "A13", "R28"),
    ("Sorry for the outage. We have added 500 points", "A13", "R28"),
])
def test_copy_rules_with_an_exact_answer(text, action_id, rule):
    assert any(f.startswith(rule) for f in check_copy(text, [], action=A[action_id]))


@pytest.mark.parametrize("text, action_id", [
    ("Flat 20% off on all drinks today", "A06"), ("Free cookie worth Rs 50 with any latte", "A02"),
    ("Tricolour sprinkles on every cappuccino", "A07"), ("Sorry for the outage. We have added 200 points", "A13"),
    ("2X Republic Points on every order till 8pm", "A06"),
])
def test_copy_inside_the_limits_passes(text, action_id):
    assert check_copy(text, [], action=A[action_id]) == []


def test_every_report_belongs_to_one_offer_and_one_source_is_primary(box):
    offers = load("signals/offers.json")
    seen = [s for o in offers for s in o["signal_ids"]]
    assert len(seen) == len(set(seen))                                           # R09: no message is decided twice
    u = box.call("understand_offer", {"offer_id": "SB01"})
    e = u["evidence"]
    assert e["primary_signal_id"] == e["signal_ids"][0] and [e["primary_signal_id"], *e["corroborating_signal_ids"]] == e["signal_ids"]
    assert "error" in (box.call("evaluate_candidates", {"offer_id": "SB01"}) and
                       box.call("propose_action", {"offer_id": "SB01", "action_id": "A06", "cost_inr": 1, "justification": "x"}))


def test_the_agent_cannot_state_more_confidence_than_the_cap(box):
    box.call("understand_offer", {"offer_id": "SB01"})
    res = box.call("evaluate_candidates", {"offer_id": "SB01"})
    cost = next(c["cost_inr"] for c in res["candidates"] if c["action_id"] == "A06")
    box.evaluated["SB01"]["confidence"] = "Medium"
    r = box.call("propose_action", {"offer_id": "SB01", "action_id": "A06", "cost_inr": cost, "justification": "We have high confidence in this."})
    assert r["error"].startswith("R11")
    assert box.call("propose_action", {"offer_id": "SB01", "action_id": "A06", "cost_inr": cost,
                                       "justification": "Medium confidence; it matches the trigger."})["status"] == "pending_approval"


# ---------- WP8: state rules hold on both backends ----------
def test_two_people_saving_the_same_decision_cannot_overwrite_each_other(box):
    propose(box, "CS01")
    first, second = box.new_state(), box.new_state()
    mine, theirs = json.loads(json.dumps(first.decision("CS01"))), json.loads(json.dumps(second.decision("CS01")))
    mine["flags"] = mine["flags"] + ["first writer"]
    first.save_decision(mine)
    theirs["flags"] = theirs["flags"] + ["second writer"]
    with pytest.raises(StaleDecision):
        second.save_decision(theirs)
    assert "first writer" in box.new_state().decision("CS01")["flags"]


def test_the_budget_cap_holds_on_a_months_first_commit_and_on_the_one_that_would_pass_it(box):
    if box.backend != "dynamodb":
        pytest.skip("the conditional write is the DynamoDB backend's; the local store is checked in approval")
    from state import BudgetExceeded
    with pytest.raises(BudgetExceeded):
        box.state.commit_budget("2026-12", 7_000_001, "too-big", NOW, base_rows=BUDGET)
    box.state.commit_budget("2026-12", 6_000_000, "first", NOW, base_rows=BUDGET)
    with pytest.raises(BudgetExceeded):
        box.state.commit_budget("2026-12", 1_000_001, "second", NOW, base_rows=BUDGET)
    assert box.state.committed("2026-12") == 6_000_000


def test_entries_written_at_the_same_instant_are_all_kept_and_in_order(box):
    for i in range(5):                                     # ctx.now is fixed for a run, so `at` is the same for all of these
        box.state.log({"at": NOW.isoformat(), "event": "proposal" if i % 2 else "draft", "offer_id": "SB01", "n": i})
        box.state.add_lesson("T28", "A06", "approve", f"lesson {i}", NOW)
    box.state.record_send("S07", NOW, "play-a")
    box.state.record_send("S07", NOW, "play-b")
    assert [e["n"] for e in box.state.read_log()] == [0, 1, 2, 3, 4]
    assert [l["text"] for l in box.state.lessons_for("T28")] == [f"lesson {i}" for i in range(5)]
    assert box.state.promo_messages_last_7d("S07", NOW) == 2


# ---------- the inbox API routes, as API Gateway calls them ----------
def event(method, path, role=None, who="tester", body=None):
    claims = {"cognito:username": who, "custom:role": role} if role else {}
    return {"rawPath": path, "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": claims}}},
            "body": json.dumps(body) if body is not None else None}


def call(box, monkeypatch, *args, **kw):
    monkeypatch.setattr(inbox_api, "State", box.new_state)
    monkeypatch.delenv("MS_BUCKET", raising=False)
    r = inbox_api.handler(event(*args, **kw), None)
    return r["statusCode"], json.loads(r["body"])


def test_the_card_carries_its_evidence_and_the_reference_route_serves_the_playbook(box, monkeypatch):
    propose(box, "SB01")
    status, card = call(box, monkeypatch, "GET", "/decisions/SB01", MANAGER)
    assert status == 200 and card["posters_detail"][0]["extracted"]["headline"]
    assert {e["signal_id"] for e in card["evidence_items"]} == set(card["evidence"]["signal_ids"]) and card["evidence_items"][0]["text"]
    assert card["geo"]["rr_stores_overlap"] == sum(m["rr_stores"] for m in card["geo"]["breakdown"]) > 0
    status, ref = call(box, monkeypatch, "GET", "/reference", MANAGER)
    assert status == 200 and {a["action_id"] for a in ref["action_library"]} >= {"A00", "A06"} and ref["rr_calendar"]


def test_inbox_routes_enforce_signoffs_acknowledgements_and_roles(box, monkeypatch):
    propose(box, "CS01", "SB01")
    status, card = call(box, monkeypatch, "GET", "/decisions/CS01", MANAGER)
    assert status == 200 and card["signoffs"][0]["signed_by_roles"] == ["Pricing and FP&A"] and card["overdue"] is False
    status, summary = call(box, monkeypatch, "GET", "/summary", MANAGER)
    assert summary["waiting_on_signoffs"] == ["CS01", "SB01"] and "Pricing and FP&A" in summary["signer_roles"]

    approve = dict(body={"outcome": "approve", "reason": "fits", "acknowledged": ["ROI"]})
    status, r = call(box, monkeypatch, "POST", "/decisions/CS01/approval", MANAGER, **approve)
    assert status == 409 and "Finance sign-off not recorded" in r["error"]
    sign = dict(body={"outcome": "sign", "note": "no price claim"})
    assert call(box, monkeypatch, "POST", "/decisions/CS01/signoffs/finance_price", MANAGER, **sign)[0] == 403      # not a signing role
    assert call(box, monkeypatch, "POST", "/decisions/CS01/signoffs/finance_price", "Marketing counsel", **sign)[0] == 409
    assert call(box, monkeypatch, "POST", "/decisions/CS01/signoffs/finance_price", None, **sign)[0] == 403         # no token
    status, r = call(box, monkeypatch, "POST", "/decisions/CS01/signoffs/finance_price", "Pricing and FP&A", **sign)
    assert status == 200 and r["signoffs"][0]["status"] == "signed" and r["signoffs"][0]["by"] == "tester"
    assert call(box, monkeypatch, "POST", "/decisions/CS01/approval", "Pricing and FP&A", **approve)[0] == 403      # a signer cannot approve
    status, r = call(box, monkeypatch, "POST", "/decisions/CS01/approval", MANAGER, body={"outcome": "approve", "reason": "fits"})
    assert status == 409 and "ROI: not acknowledged" in r["error"]
    status, r = call(box, monkeypatch, "POST", "/decisions/CS01/approval", MANAGER, **approve)
    assert status == 200 and r["status"] == "approved"

    r = inbox_api.handler({**event("POST", "/decisions/SB01/approval", DIRECTOR), "body": "{not json"}, None)
    assert r["statusCode"] == 400
    assert call(box, monkeypatch, "POST", "/decisions/SB01/approval", DIRECTOR, body=["a list"])[0] == 400
    assert call(box, monkeypatch, "GET", "/decisions/NOPE", MANAGER)[0] == 404
    log = call(box, monkeypatch, "GET", "/log", MANAGER)[1]
    assert [e["result"] for e in log if e["event"] == "signoff"] == ["refused", "signed"]


def test_the_feed_ranks_waiting_plays_by_confidence_and_scores_older_records(box, monkeypatch):
    propose(box, "CS01", "SB01", "TW02")
    old = box.state.decision("SB01")                                           # a record saved before the score existed
    for key in ("confidence_score", "confidence_detail"):
        old.pop(key)
        [c.pop(key) for c in old["candidates"]]
    box.state.save_decision(old)
    status, feed = call(box, monkeypatch, "GET", "/decisions", MANAGER)
    rows = {r["offer_id"]: r for r in feed}
    waiting = [r for r in feed if r["status"] == "pending_approval"]
    assert status == 200 and feed[:len(waiting)] == waiting                    # waiting plays first, logged ones after
    assert [r["confidence_score"] for r in waiting] == sorted((r["confidence_score"] for r in waiting), reverse=True)
    assert rows["SB01"]["confidence_score"] == rows["SB01"]["confidence_score"] // 1 >= rows["CS01"]["confidence_score"] > 0
    ids = [r["offer_id"] for r in waiting]                  # both lose money, so both stop at 69; the surer one leads
    assert ids.index("SB01") < ids.index("CS01")
    assert rows["TW02"]["confidence_score"] is None and rows["TW02"]["relevance"] == "low"
    assert rows["SB01"]["roi_pct"] < 0 and "Mumbai" in rows["SB01"]["metros"] and "West" in rows["SB01"]["regions"]
    card = call(box, monkeypatch, "GET", "/decisions/SB01", MANAGER)[1]
    assert card["confidence_score"] == rows["SB01"]["confidence_score"] and card["confidence_detail"]["parts"]["relevance"] == 0.87
    rel = card["relevance"]                                 # the model's "high" is 40 of the 87; the rest is counted
    assert rel["score"] == 87 and rel["level"] == "high" and rel["parts"]["model"]["points"] == 40
    assert rows["SB01"]["relevance_score"] == 87
