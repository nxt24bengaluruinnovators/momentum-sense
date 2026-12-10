"""Tests for steps 6 to 8, 10 and 11: state, approval, drafts, the agent's tools and the learning loop.
Run from the repo root:  .venv/bin/python -m pytest -q
No model is called: llm.ask and llm.chat are replaced where a test needs them. State lives in a temp folder.
"""
import sys, json, datetime as dt
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import llm, agent, approval, drafts, run_offer as ro, signoffs, tools  # noqa: E402
from state import State  # noqa: E402

DIRECTOR, MANAGER = "Director of Marketing", "Loyalty Marketing Manager"


# `box` comes from conftest.py and runs each test on the local JSON store and on a mocked DynamoDB table.


def propose(box, *offer_ids):
    for i in offer_ids:
        agent.run_scripted(i, box)
    return [box.state.decision(i) for i in offer_ids]


def sign_all(box, offer_id, action_id=None):
    """Every party signs what the play (or the alternative an edit switches to) needs."""
    d = box.state.decision(offer_id)
    row = next((c for c in d["candidates"] if c["action_id"] == action_id), None)
    ids = [s["id"] for s in (row["required_signoffs"] if row else signoffs.outstanding(d))]
    for sid in ids:
        party = next(s["party"] for c in d["candidates"] for s in c["required_signoffs"] + d["signoffs"] if s["id"] == sid)
        approval.sign_off(box.state, offer_id, sid, "sign", "Signer", signoffs.PARTY_ROLES[party][0], "checked",
                          {"dlt_template_id": "DLT-1", "whatsapp_template": "wa_1"})


def ok(box, offer_id, outcome="approve", role=DIRECTOR, reason="fits the plan", ready=True, **kw):
    """ready: sign-offs recorded and every soft rule acknowledged first, so the test reaches the rule it is about."""
    if ready and outcome != "reject" and box.state.offer_status(offer_id) == "pending_approval":
        sign_all(box, offer_id, (kw.get("edits") or {}).get("action_id"))
        d = box.state.decision(offer_id)
        kw.setdefault("acknowledged", ["R04"] + [a["rule"] for c in d["candidates"] for a in c["acknowledge"]])
    return approval.approve(box.state, offer_id, outcome, "Uma", role, reason, **kw)


# ---------- step 6: state ----------
def test_state_survives_a_reload_and_budget_is_only_committed_on_approval(box):
    sb01, = propose(box, "SB01")
    assert sb01["status"] == "pending_approval" and box.state.committed("2026-12") == 0
    ok(box, "SB01")
    again = box.new_state()
    assert again.committed("2026-12") == sb01["cost_inr"] and again.offer_status("SB01") == "approved"
    assert again.budget_remaining("2026-12", box.ctx.budget) == 7_000_000 - sb01["cost_inr"]


def test_second_play_is_blocked_when_the_budget_is_used_up(box):
    propose(box, "SB01", "CH01")
    box.state.commit_budget("2026-12", 6_800_000, "earlier-play", box.ctx.now)
    with pytest.raises(approval.ApprovalError, match="R02"):
        ok(box, "CH01", role=MANAGER)
    assert box.state.offer_status("CH01") == "pending_approval"
    # and a new recommendation made after that sees the smaller budget
    d = ro.decide("CS04", box.ctx)
    assert d["recommended_action_id"] == "A00" and d["reason_code"] == "budget"


def test_second_menu_spotlight_is_blocked_by_the_trigger_cooldown(box):
    propose(box, "TW01", "SB03")                           # both T22 -> A07
    ok(box, "TW01", role=MANAGER)
    with pytest.raises(approval.ApprovalError, match="cooldown"):
        ok(box, "SB03", role=MANAGER)
    later = ro.decide("TW02", box.ctx, {**box.understood["SB03"], "offer_id": "TW02"})
    assert later["recommended_action_id"] == "A00" and "cooldown" in later["reason_note"]


def test_frequency_cap_counts_sends_near_the_start(box):
    start = dt.datetime.fromisoformat(propose(box, "CH01")[0]["proposed_start"])
    seg = box.state.decision("CH01")["audience"]["segment_ids"][0]
    for days in (1, 3):
        box.state.record_send(seg, start - dt.timedelta(days=days), "x")
    box.state.record_send(seg, start - dt.timedelta(days=9), "old")
    assert box.state.promo_messages_last_7d(seg, start) == 2
    with pytest.raises(approval.ApprovalError, match="R04"):
        ok(box, "CH01", role=MANAGER)


# ---------- step 7: approval and the log ----------
def test_all_three_outcomes_are_recorded_and_read_back(box):
    propose(box, "SB01", "CH01", "CS01")
    assert ok(box, "SB01")["status"] == "approved"
    edited = ok(box, "CH01", "edit", edits={"action_id": "A08"}) if any(
        c["action_id"] == "A08" and c["ok"] for c in box.state.decision("CH01")["candidates"]) else None
    assert ok(box, "CS01", "reject", role=MANAGER, reason="value message already live")["status"] == "rejected"
    log = [e for e in box.state.read_log() if e["event"] == "approval"]
    assert [e["outcome"] for e in log if e["result"] != "refused"][-1] == "reject"
    assert all(e["approver"] == "Uma" and e["reason"] for e in log)
    if edited:
        assert edited["recommended_action_id"] == "A08" and edited["edited_from"] == "A06"
        with pytest.raises(approval.ApprovalError, match="not pending"):
            ok(box, "CH01")
    assert box.state.committed("2026-12") == sum(box.state.decision(i)["cost_inr"] for i in ("SB01", "CH01") if box.state.offer_status(i) == "approved")


@pytest.mark.parametrize("kw, message", [
    (dict(reason=" "), "R03"), (dict(role="Intern"), "role must be"),
    (dict(role=MANAGER), "R01"), (dict(outcome="edit", edits={"action_id": "A00"}), "edit must switch"),
])
def test_approval_refusals_are_logged(box, kw, message):
    propose(box, "SB01")                                   # Rs 19 lakh: Director tier
    with pytest.raises(approval.ApprovalError, match=message):
        ok(box, "SB01", **kw)
    assert box.state.read_log()[-1]["result"] == "refused" and box.state.committed("2026-12") == 0


def test_a_logged_do_nothing_cannot_be_approved_and_feedback_needs_a_source(box):
    propose(box, "TW02", "CS01")
    with pytest.raises(approval.ApprovalError, match="not pending"):
        ok(box, "TW02")
    ok(box, "CS01", role=MANAGER)
    with pytest.raises(approval.ApprovalError, match="source"):
        approval.record_feedback(box.state, "CS01", "guess", {"lift_pct": 1})
    assert approval.record_feedback(box.state, "CS01", "simulated", {"lift_pct": 1.1})["feedback"]["source"] == "simulated"


# ---------- step 11: learning loop ----------
def test_a_rejection_moves_the_alternative_ahead_for_the_same_trigger(box):
    propose(box, "CH01")                                   # T21 -> default A06
    ok(box, "CH01", "reject", role=MANAGER, reason="overlaps Double Points Weekend audience")
    d = ro.decide("CS04", box.ctx)                         # also T21
    alt = box.ctx.triggers["T21"]["alternative_action_id"]
    assert any("overlaps Double Points Weekend" in l for l in d["lessons"])
    if next(c for c in d["candidates"] if c["action_id"] == alt)["ok"]:
        assert d["recommended_action_id"] == alt and "earlier rejection" in d["reason_note"]
    else:
        assert d["recommended_action_id"] == "A06"


def test_choose_uses_a_lesson_only_when_the_alternative_passes():
    t = {"default_action_id": "A06", "alternative_action_id": "A08"}
    u = {"relevance": {"level": "high"}}
    rows = [{"action_id": "A06", "ok": True, "blocks": []}, {"action_id": "A08", "ok": True, "blocks": []}]
    assert ro.choose(u, t, rows)[0] == "A06"
    assert ro.choose(u, t, rows, lesson="rejected before")[0] == "A08"
    rows[1]["ok"] = False
    assert ro.choose(u, t, rows, lesson="rejected before")[0] == "A06"


# ---------- step 8: drafts ----------
def test_template_draft_passes_the_code_checks(box):
    d, = propose(box, "SB01")
    assert d["draft"]["status"] == "draft" and d["draft"]["written_by"] == "template" and d["draft"]["copy"]["whatsapp"]
    assert "not reviewed by a model" in d["draft"]["note"]


def test_competitor_names_include_short_forms():
    names = drafts.competitor_names()
    assert {"Starbucks", "CCD", "Third Wave", "Chaayos", "Zepto", "Chai Sutta Bar"} <= set(names)


@pytest.mark.parametrize("bad, rule", [
    ("Starbucks se behtar! 2X Republic Points subah 7 se 10.", "R12"),
    ("2X points this week, before prices change on Jan 11.", "R17"),
])
def test_a_draft_naming_a_competitor_or_the_price_revision_is_stopped(box, monkeypatch, bad, rule):
    d, = propose(box, "SB01")
    monkeypatch.setattr(llm, "ask", lambda *a, **k: json.dumps({"whatsapp": bad, "push": "2X points, 7 to 10am", "in_app": "2X points"}))
    out = drafts.create_draft(d, use_model=True)
    assert out["status"] == "blocked" and out["attempts"] == 3 and any(f.startswith(rule) for f in out["findings"])


def test_writer_is_retried_with_the_reviewers_findings(box, monkeypatch):
    d, = propose(box, "SB01")
    seen, good = [], json.dumps({"whatsapp": "Subah 7 se 10 baje 2X Republic Points. 24 Dec ko.", "push": "2X points, 7 to 10am", "in_app": "2X points"})
    reviews = iter(['{"pass": false, "findings": [{"rule_id": "VOICE", "channel": "push", "detail": "too flat"}]}', '{"pass": true, "findings": []}'])

    def fake(prompt, system, role="reason", **k):
        seen.append((role, "too flat" in prompt))
        return good if role == "draft" else next(reviews)
    monkeypatch.setattr(llm, "ask", fake)
    out = drafts.create_draft(d, use_model=True)
    assert out["status"] == "draft" and out["attempts"] == 2 and out["reviewed_by"]
    assert seen == [("draft", False), ("review", False), ("draft", True), ("review", False)]


def test_format_rules():
    f = drafts.format_checks({"sms": "2X points today!! Wow!", "whatsapp": "x" * 300})
    assert len(f) == 4 and any("ROASTR" in x for x in f) and any("300" in x for x in f)


# ---------- step 10: the agent and its tools ----------
def test_the_agent_has_no_approval_tool():
    names = {t["function"]["name"] for t in tools.tool_specs()}
    assert names == {"list_new_offers", "get_offer", "understand_offer", "evaluate_candidates", "propose_action", "create_draft"}
    assert not any(w in n for n in names for w in ("approve", "reject", "commit", "budget"))


def test_tools_refuse_what_the_agent_may_not_do(box):
    assert "error" in box.call("evaluate_candidates", {"offer_id": "SB01"})            # before understanding
    assert "error" in box.call("get_offer", {"offer_id": "NOPE"})
    assert "error" in box.call("approve", {"offer_id": "SB01"})
    box.call("understand_offer", {"offer_id": "SB01"})
    res = box.call("evaluate_candidates", {"offer_id": "SB01"})
    sel = res["selected"]
    assert sel["action_id"] == "A06"
    cost = next(c["cost_inr"] for c in res["candidates"] if c["action_id"] == "A06")
    assert "policy selected" in box.call("propose_action", {"offer_id": "SB01", "action_id": "A11", "justification": "x"})["error"]
    assert "error" in box.call("create_draft", {"offer_id": "SB01"})                   # nothing proposed yet
    r = box.call("propose_action", {"offer_id": "SB01", "action_id": "A06", "cost_inr": cost,
                                     "justification": "Two sentences.", "concern": "poster date differs"})
    assert r["status"] == "pending_approval"
    assert any(f.startswith("Agent concern") for f in box.state.decision("SB01")["flags"])
    assert "already has a decision" in box.call("propose_action", {"offer_id": "SB01", "action_id": "A06", "cost_inr": cost, "justification": "x"})["error"]
    assert box.call("list_new_offers", {})["offers"][0]["offer_id"] != "SB01" and len(box.call("list_new_offers", {})["offers"]) == len(json.loads((ROOT / "data/signals/offers.json").read_text(encoding="utf-8"))["rows"]) - 1


def test_cost_cap_sends_a_large_play_to_a_person(box, monkeypatch):
    monkeypatch.setattr(tools, "COST_CAP_INR", 1_000_000)
    d, = propose(box, "SB01")
    assert d["status"] == "needs_review" and any(f.startswith("Policy:") for f in d["flags"]) and "draft" not in d


def test_agent_loop_runs_the_tools_the_model_asks_for(tmp_path, monkeypatch):
    box = tools.Toolbox(ro.Context(use_model=True), State(tmp_path))
    box.ctx.use_model = False                              # cached understanding; only the loop is under test

    def call(i, name, **args):
        return {"role": "assistant", "content": None, "tool_calls": [{"id": f"c{i}", "type": "function",
                "function": {"name": name, "arguments": json.dumps({"offer_id": "TW02", **args})}}]}
    script = iter([call(1, "get_offer"), call(2, "understand_offer"), call(3, "evaluate_candidates"),
                   call(4, "propose_action", action_id="A06", justification="wrong"),
                   call(5, "propose_action", action_id="A00", cost_inr=0, justification="Our Festive Gifting campaign already answers this. No play."),
                   {"role": "assistant", "content": "Logged TW02 as do nothing."}])
    sent = []
    monkeypatch.setattr(llm, "chat", lambda messages, specs, **k: (sent.append(len(messages)), next(script))[1])
    steps = agent.run_agent("TW02", box)
    assert [s["tool"] for s in steps] == ["get_offer", "understand_offer", "evaluate_candidates", "propose_action", "propose_action"]
    assert "error" in steps[3] and "error" not in steps[4]
    d = box.state.decision("TW02")
    assert d["status"] == "logged" and d["justification"].startswith("Our Festive Gifting") and sent == [2, 4, 6, 8, 10, 12]


def test_handle_falls_back_to_the_fixed_order_without_a_model(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("MS_PROVIDER", "openrouter")
    box = tools.Toolbox(ro.Context(use_model=True), State(tmp_path))
    d, steps, mode = agent.handle("CS01", box)
    assert mode == "scripted" and d["status"] == "pending_approval" and d["justification_source"] == "template"


# ---------- model wrapper ----------
def test_models_per_role_and_provider(monkeypatch):
    monkeypatch.setenv("MS_PROVIDER", "openrouter")
    assert llm.model_id("reason") == "anthropic/claude-opus-5.5" and llm.model_id("write") == "anthropic/claude-haiku-5.5"
    assert llm.label("vision") == "anthropic/claude-sonnet-5.5 via OpenRouter"
    monkeypatch.setenv("MS_DRAFT_MODEL", "x/y")
    assert llm.model_id("draft") == "x/y"
    monkeypatch.setenv("MS_PROVIDER", "bedrock")
    assert llm.model_id("agent") == "us.anthropic.claude-sonnet-5-5"


def test_openrouter_request_and_errors(monkeypatch):
    import requests
    monkeypatch.setenv("MS_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    sent = {}

    class Reply:
        def __init__(self, status, body):
            self.status_code, self._body, self.text = status, body, ""
        def json(self):
            return self._body

    def post(url, headers, json, timeout):
        sent.update(url=url, auth=headers["Authorization"], body=json)
        return Reply(200, {"choices": [{"message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.001}})
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(llm, "USAGE", {})
    assert llm.ask("hi", "sys", role="vision", images=[b"\xff\xd8"]) == "hello"
    assert sent["auth"] == "Bearer test-key" and sent["body"]["model"] == "anthropic/claude-sonnet-5.5"
    assert sent["body"]["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert llm.USAGE["vision"] == {"calls": 1, "input_tokens": 10, "output_tokens": 2, "cost_usd": 0.001}
    monkeypatch.setattr(requests, "post", lambda *a, **k: Reply(401, {"error": {"message": "No auth credentials found"}}))
    with pytest.raises(llm.ModelUnavailable, match="401"):
        llm.ask("hi", "sys")
    monkeypatch.setattr(requests, "post", lambda *a, **k: Reply(200, {"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}))
    with pytest.raises(llm.ModelRefused):
        llm.chat([], [])


def test_a_refused_edit_leaves_the_decision_unchanged(box):
    propose(box, "CH01")
    alt = next(c for c in box.state.decision("CH01")["candidates"] if c["action_id"] == "A08")
    if alt["ok"] and alt["approval_tier"] != MANAGER:
        with pytest.raises(approval.ApprovalError, match="R01"):
            ok(box, "CH01", "edit", role=MANAGER, edits={"action_id": "A08"})
        assert box.state.decision("CH01")["recommended_action_id"] == "A06"
