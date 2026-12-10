"""The live feed: a feed item becomes an offer, is read like a pack offer, and is never run twice. No network, no model."""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import inbox_api, live_feed, understand_offer  # noqa: E402
from decision_core import load  # noqa: E402
from run_offer import Context  # noqa: E402
from state import State  # noqa: E402
from tools import Toolbox, tool_specs  # noqa: E402

ROW = {"id": "IG-1", "source": "instagram", "tier": None, "brand": "Starbucks India", "account": "@starbucksindia",
       "at": "2026-12-08T19:52:00+05:30", "text": "Meet the Signature Irish range.", "media_type": "VIDEO",
       "url": "https://www.instagram.com/p/x/", "likes": 10, "comments": 1}
NEWS = {**ROW, "id": "NEWS-1", "source": "news", "tier": 2, "account": "Trade Paper", "text": "Starbucks India plans an offer"}
ANSWER = {"offer_id": "x", "summary": "s", "mechanic": "product_launch", "terms": {}, "offer_start": None, "offer_end": None,
          "metros": [], "conflict": {"found": False}, "trigger_id": "T22", "trigger_reason": "r", "condition_fields": {},
          "covered_by_campaign_id": None, "relevance": {"level": "medium", "reason": "r"}}


def fake_feed(monkeypatch, rows):
    monkeypatch.setattr(live_feed, "feed", lambda limit=5, fresh=False: {"fetched_at": "2026-12-10T00:00:00+00:00", "rows": rows,
                                                                        "counts": {}, "errors": [], "cache_seconds": 60})


def understood(row, offer_id="LIVE-SB-01"):
    offer, _ = live_feed.make_offer(row, [])
    return understand_offer.check_understanding({"answer": ANSWER}, offer, [], load("reference/actions/triggers.json"),
                                                load("reference/rules/campaign_calendar.json"), understand_offer.now())


def test_make_offer_has_the_pack_shape_and_numbers_per_brand():
    offer, signals = live_feed.make_offer(ROW, ["LIVE-SB-01", "LIVE-TW-01"])
    pack = load("signals/offers.json")[0]
    assert offer["offer_id"] == "LIVE-SB-02" and set(pack) <= set(offer)
    assert offer["signal_ids"] == [signals[0]["signal_id"]] == ["IG-1"] and offer["channels"] == ["instagram"]


def test_own_instagram_account_is_tier_1_and_can_trigger():
    u = understood(ROW)
    assert u["evidence"]["tier"] == 1 and u["evidence"]["ok"] and u["route"] is None and u["trigger_id"] == "T22"


def test_one_news_report_is_tier_2_and_is_only_logged():                # R08: a single Tier 2 source never acts
    u = understood(NEWS)
    assert u["evidence"]["tier"] == 2 and not u["evidence"]["ok"] and u["route"] == "evidence" and u["trigger_id"] == "T27"


def test_a_feed_item_is_started_once(tmp_path, monkeypatch):
    fake_feed(monkeypatch, [ROW])
    state = State(tmp_path)
    status, body, offer_id = inbox_api.start_live(state, "IG-1")
    assert (status, offer_id) == (202, "LIVE-SB-01") and "LIVE-SB-01" in State(tmp_path).live()
    status, body, offer_id = inbox_api.start_live(State(tmp_path), "IG-1")
    assert status == 409 and offer_id is None                            # the agent is already reading it
    assert inbox_api.start_live(State(tmp_path), "IG-gone")[0] == 404


def test_the_tools_read_a_live_offer_and_leave_a_step_trail(tmp_path, monkeypatch):
    fake_feed(monkeypatch, [NEWS])
    state = State(tmp_path)
    _, _, offer_id = inbox_api.start_live(state, "NEWS-1")
    box = Toolbox(Context(use_model=False), state)
    got = box.call("get_offer", {"offer_id": offer_id})
    assert got["messages"][0]["text"] == NEWS["text"] and got["messages"][0]["account"] == "Trade Paper"
    monkeypatch.setattr(understand_offer, "get_answer", lambda *a, **k: {"answer": ANSWER, "produced_by": "test"})
    box.call("understand_offer", {"offer_id": offer_id})
    box.call("evaluate_candidates", {"offer_id": offer_id})
    d = box.evaluated[offer_id]
    r = box.call("propose_action", {"offer_id": offer_id, "action_id": d["recommended_action_id"], "cost_inr": d["cost_inr"],
                                     "justification": d["justification"]})
    assert r["status"] == "logged" and r["action_id"] == "A00"
    steps = state.load_work(offer_id)["steps"]
    assert [s["tool"] for s in steps] == ["get_offer", "understand_offer", "evaluate_candidates", "propose_action"]
    assert all(s["status"] == "done" and s["result"] for s in steps)
    row = inbox_api.feed_view(state)["rows"][0]
    assert row["run"] == "done" and row["decision"]["recommended_action_id"] == "A00" and len(row["steps"]) == 4
    assert row["decision"]["reason_code"] == "evidence"                    # one news report: logged, never a play
    assert not list((Path(understand_offer.CACHE)).glob("LIVE-*"))          # a live offer writes nothing under data/signals


def test_a_live_item_the_model_could_not_read_gets_no_decision_and_can_be_run_again(tmp_path, monkeypatch):
    import agent
    fake_feed(monkeypatch, [ROW])
    state = State(tmp_path)
    _, _, offer_id = inbox_api.start_live(state, "IG-1")
    box = Toolbox(Context(use_model=False), state)                        # no model and nothing cached
    assert "error" in box.call("understand_offer", {"offer_id": offer_id})
    d, _, mode = agent.handle(offer_id, box)
    assert d is None and mode == "failed" and state.offer_status(offer_id) is None
    row = inbox_api.feed_view(State(tmp_path))["rows"][0]
    assert row["run"] == "stalled" and row["steps"][-1]["status"] == "failed"
    status, _, again = inbox_api.start_live(State(tmp_path), "IG-1")       # at once, not after ten minutes
    assert status == 202 and again == offer_id and State(tmp_path).load_work(offer_id)["steps"] == []


def test_the_models_next_step_is_kept_as_a_suggestion_only():
    offer, _ = live_feed.make_offer(ROW, [])
    u = understand_offer.check_understanding({"answer": {**ANSWER, "next_step": "Check the app for the end date."}}, offer, [],
                                             load("reference/actions/triggers.json"),
                                             load("reference/rules/campaign_calendar.json"), understand_offer.now())
    assert u["suggestion"] == "Check the app for the end date." and understood(ROW)["suggestion"] is None


def test_the_agent_has_no_feed_tool():
    assert not [t for t in tool_specs() if "feed" in t["function"]["name"] or "live" in t["function"]["name"]]


def test_news_keeps_only_headlines_that_name_the_competitor(monkeypatch):
    item = lambda n, title: (f"<item><title>{title} - Paper</title><source>Paper</source><guid>{n}</guid><link>https://x/{n}</link>"
                             f"<pubDate>Mon, 0{n} Dec 2026 10:00:00 GMT</pubDate></item>")
    xml = ("<rss><channel>" + item(7, "Resin Geode Art Workshop in Chennai") + item(1, "Third Wave Coffee opens in Pune")
           + item(2, "Chaayos and Starbucks cut prices") + "</channel></rss>").encode()
    monkeypatch.setattr(live_feed, "_get", lambda url, params=None: xml)
    rows, errors = live_feed.news(limit=1)
    assert not errors and {r["brand"]: r["text"] for r in rows} == {                # the newer workshop listing takes no slot
        "Third Wave Coffee": "Third Wave Coffee opens in Pune", "Starbucks India": "Chaayos and Starbucks cut prices",
        "Chaayos": "Chaayos and Starbucks cut prices"}
