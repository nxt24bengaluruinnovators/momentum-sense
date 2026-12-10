"""Step 6: state. What has been approved so far: budget commitments, sends per segment, when each trigger
last fired, every decision, and the lessons from approvals. Plus an append-only decision log.

One local JSON file now (data/state/state.json); DynamoDB later behind the same functions.
Budget is deducted on approval, never on recommendation.

  .venv/bin/python src/state.py            # show a summary
  .venv/bin/python src/state.py --reset    # start again (keeps nothing)
"""
from pathlib import Path
import datetime as dt, json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import DATA, num  # noqa: E402

EMPTY = {"budget_commits": [], "sends": [], "triggers": {}, "decisions": {}, "lessons": []}


class State:
    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else DATA / "state"
        self.path, self.log_path = self.folder / "state.json", self.folder / "decision_log.jsonl"
        self.d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else json.loads(json.dumps(EMPTY))

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.d, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset(self):
        self.d = json.loads(json.dumps(EMPTY))
        self.save()
        self.log_path.unlink(missing_ok=True)

    # ---------- budget (R02) ----------
    def committed(self, month):
        return sum(c["amount_inr"] for c in self.d["budget_commits"] if c["month"] == month)

    def budget_rows(self, base_rows):
        """The rows of budget.json with what was approved here taken off remaining_inr."""
        return [{**b, "remaining_inr": str(num(b["remaining_inr"]) - self.committed(b["month"]))} for b in base_rows]

    def budget_remaining(self, month, base_rows, pool="Reactive play budget"):
        row = next((b for b in self.budget_rows(base_rows) if b["month"] == month and b["pool"] == pool), None)
        return num(row["remaining_inr"]) if row else 0.0

    def commit_budget(self, month, amount_inr, offer_id, at):
        self.d["budget_commits"].append({"month": month, "amount_inr": amount_inr, "offer_id": offer_id, "at": at.isoformat()})
        self.save()

    # ---------- sends per segment (R04) ----------
    def promo_messages_last_7d(self, segment_id, at):
        """Promotional sends to this segment within 7 days either side of `at` (a rolling 7 days, R04)."""
        return sum(1 for s in self.d["sends"] if s["segment_id"] == segment_id
                   and abs(dt.datetime.fromisoformat(s["at"]) - at) < dt.timedelta(days=7))

    def record_send(self, segment_id, at, offer_id):
        self.d["sends"].append({"segment_id": segment_id, "at": at.isoformat(), "offer_id": offer_id})
        self.save()

    # ---------- trigger cooldowns ----------
    def trigger_last_fired(self, trigger_id):
        t = self.d["triggers"].get(trigger_id)
        return dt.datetime.fromisoformat(t) if t else None

    def record_trigger(self, trigger_id, at):
        self.d["triggers"][trigger_id] = at.isoformat()
        self.save()

    # ---------- decisions ----------
    def decision(self, offer_id):
        return self.d["decisions"].get(offer_id)

    def offer_status(self, offer_id):
        """None until the offer has a decision; then logged, needs_review, pending_approval, approved or rejected."""
        return (self.decision(offer_id) or {}).get("status")

    def save_decision(self, decision):
        self.d["decisions"][decision["offer_id"]] = decision
        self.save()

    # ---------- lessons (step 11) ----------
    def add_lesson(self, trigger_id, action_id, outcome, text, at, source="simulated"):
        self.d["lessons"].append({"trigger_id": trigger_id, "action_id": action_id, "outcome": outcome, "text": text,
                                  "at": at.isoformat(), "source": source})
        self.save()

    def lessons_for(self, trigger_id, action_id=None):
        return [l for l in self.d["lessons"] if l["trigger_id"] == trigger_id and action_id in (None, l["action_id"])]

    def rejected_default(self, trigger_id, action_id):
        """The latest lesson for this trigger and action, if it is a rejection; an approval since then clears it."""
        last = self.lessons_for(trigger_id, action_id)[-1:]
        return last[0]["text"] if last and last[0]["outcome"] == "reject" else None

    # ---------- decision log (append only) ----------
    def log(self, entry):
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_log(self):
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    s = State()
    if "--reset" in sys.argv:
        s.reset()
    by_status = {}
    for d in s.d["decisions"].values():
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
    months = sorted({c["month"] for c in s.d["budget_commits"]})
    print(json.dumps({"decisions": by_status, "committed_inr": {m: s.committed(m) for m in months},
                      "triggers_fired": s.d["triggers"], "sends": len(s.d["sends"]), "lessons": len(s.d["lessons"]),
                      "log_entries": len(s.read_log())}, indent=1))
