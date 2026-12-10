"""Regression guard for the live-sources feature: the replay demo must not change.

Runs every offer in data/signals/offers.json through the tools in the fixed order (no model), approves three
plays, and compares the result with a golden snapshot in tests/fixtures/replay_snapshot.json:
  - per offer: trigger_id, action_id, cost, modelled net value, status
  - decision counts by status
  - draft copy of every pending play, and the outcome of approving TW01, CS02 and SB01

If this test fails, fix the code, never the snapshot. Regenerate only for a deliberate change to the replay:
  UPDATE_REPLAY_SNAPSHOT=1 .venv/bin/python -m pytest -q tests/test_replay_snapshot.py
"""
import json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import agent, approval, run_offer as ro, tools  # noqa: E402
from state import State  # noqa: E402

SNAPSHOT = ROOT / "tests/fixtures/replay_snapshot.json"
APPROVE = [("TW01", "VP Marketing and Finance"), ("CS02", "VP Marketing and Finance"), ("SB01", "VP Marketing and Finance")]


def _net(d):
    row = next((c for c in d["candidates"] if c["action_id"] == d["recommended_action_id"]), None)
    return ((row or {}).get("expected_return") or {}).get("net_profit_inr")


def run_replay(folder):
    box = tools.Toolbox(ro.Context(use_model=False), State(folder))
    for o in box.list_new_offers()["offers"]:
        agent.handle(o["offer_id"], box)
    decisions = sorted(box.state.all_decisions(), key=lambda d: d["offer_id"])
    counts = {}
    for d in decisions:
        counts[d["status"]] = counts.get(d["status"], 0) + 1
    snap = {
        "offers": [{"offer_id": d["offer_id"], "trigger_id": d["trigger_id"], "action_id": d["recommended_action_id"],
                    "cost_inr": d["cost_inr"], "net_value_inr": _net(d), "status": d["status"]} for d in decisions],
        "counts": dict(sorted(counts.items())),
        "drafts": {d["offer_id"]: (d.get("draft") or {}).get("copy") for d in decisions if d["status"] == "pending_approval"},
        "approvals": {},
    }
    for offer_id, role in APPROVE:
        try:
            d = approval.approve(box.state, offer_id, "approve", "Snapshot", role, "regression snapshot")
            snap["approvals"][offer_id] = {"status": d["status"], "cost_inr": d["cost_inr"]}
        except approval.ApprovalError as e:
            snap["approvals"][offer_id] = {"refused": str(e)}
    return json.loads(json.dumps(snap, ensure_ascii=False, default=str))


def test_replay_matches_the_golden_snapshot(tmp_path):
    got = run_replay(tmp_path)
    if os.environ.get("UPDATE_REPLAY_SNAPSHOT") == "1":
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert SNAPSHOT.exists(), "golden snapshot missing; generate it once with UPDATE_REPLAY_SNAPSHOT=1"
    want = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert got["counts"] == want["counts"]
    assert got["offers"] == want["offers"]
    assert got["drafts"] == want["drafts"]
    assert got["approvals"] == want["approvals"]
