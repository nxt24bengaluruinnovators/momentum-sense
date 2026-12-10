"""Step 6: state. What has been approved so far: budget commitments, sends per segment, when each trigger
last fired, every decision, and the lessons from approvals. Plus an append-only decision log.

Local JSON file (data/state/state.json) by default; DynamoDB when MS_TABLE is set and no folder is given
(the Lambda sets MS_TABLE; tests pass an explicit tmp_path folder, so they always use local JSON).
Budget is deducted on approval, never on recommendation.

  .venv/bin/python src/state.py            # show a summary
  .venv/bin/python src/state.py --reset    # start again (keeps nothing)
"""
from decimal import Decimal
from pathlib import Path
import datetime as dt, json, os, sys, time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_core import DATA, num  # noqa: E402

EMPTY = {"budget_commits": [], "sends": [], "triggers": {}, "decisions": {}, "lessons": [], "work": {}, "replay_lock": None}


def _seq():
    """A zero-padded wall-clock nanosecond stamp, for a sort-key suffix that breaks ties between entries
    sharing the same logical `at` (ctx.now is fixed for a whole run) in actual write order. A random
    uuid suffix (the previous approach) sorts entries with the same `at` in random order instead of the
    order they were written in - wrong for a log or a lesson history that two approvals can both touch
    within the same run."""
    return f"{time.time_ns():020d}"


class BudgetExceeded(RuntimeError):
    """Raised by the DynamoDB backend when a conditional budget commit fails (R02, race-safe)."""


class State:
    def __init__(self, folder=None):
        self.table_name = None if folder else os.environ.get("MS_TABLE")
        if self.table_name:
            import boto3
            self._table = boto3.resource("dynamodb").Table(self.table_name)
            return
        self.folder = Path(folder) if folder else DATA / "state"
        self.path, self.log_path = self.folder / "state.json", self.folder / "decision_log.jsonl"
        self.d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else json.loads(json.dumps(EMPTY))
        self.d.setdefault("work", {})
        self.d.setdefault("replay_lock", None)

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.d, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset(self):
        if self.table_name:
            raise NotImplementedError("reset the DynamoDB table directly; this is a local-only convenience")
        self.d = json.loads(json.dumps(EMPTY))
        self.save()
        self.log_path.unlink(missing_ok=True)

    # ---------- budget (R02) ----------
    def committed(self, month):
        if self.table_name:
            item = self._table.get_item(Key={"pk": "BUDGET", "sk": month}).get("Item")
            return num((item or {}).get("committed_inr"))
        return sum(c["amount_inr"] for c in self.d["budget_commits"] if c["month"] == month)

    def budget_rows(self, base_rows):
        """The rows of budget.json with what was approved here taken off remaining_inr."""
        return [{**b, "remaining_inr": str(num(b["remaining_inr"]) - self.committed(b["month"]))} for b in base_rows]

    def budget_remaining(self, month, base_rows, pool="Reactive play budget"):
        row = next((b for b in self.budget_rows(base_rows) if b["month"] == month and b["pool"] == pool), None)
        return num(row["remaining_inr"]) if row else 0.0

    def _budget_limit(self, month, base_rows, pool="Reactive play budget"):
        row = next((b for b in base_rows if b["month"] == month and b["pool"] == pool), None)
        return num((row or {}).get("remaining_inr"))

    def commit_budget(self, month, amount_inr, offer_id, at, base_rows=None):
        if self.table_name:
            from botocore.exceptions import ClientError
            amount = Decimal(str(amount_inr))
            limit = Decimal(str(self._budget_limit(month, base_rows or [])))
            try:                                      # lazy-init so the condition below always sees a real value
                self._table.put_item(Item={"pk": "BUDGET", "sk": month, "committed_inr": Decimal(0)},
                                     ConditionExpression="attribute_not_exists(pk)")
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
            try:
                self._table.update_item(
                    Key={"pk": "BUDGET", "sk": month},
                    UpdateExpression="SET committed_inr = committed_inr + :amt",
                    ConditionExpression="committed_inr <= :max_before",       # enforced even on the first commit
                    ExpressionAttributeValues={":amt": amount, ":max_before": limit - amount},
                )
            except ClientError as e:
                if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    raise BudgetExceeded(f"R02: committing Rs {amount_inr:,} for {month} would exceed the budget")
                raise
            return
        self.d["budget_commits"].append({"month": month, "amount_inr": amount_inr, "offer_id": offer_id, "at": at.isoformat()})
        self.save()

    # ---------- sends per segment (R04) ----------
    def promo_messages_last_7d(self, segment_id, at):
        """Promotional sends to this segment within 7 days either side of `at` (a rolling 7 days, R04)."""
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk AND begins_with(sk, :prefix)",
                                      ExpressionAttributeValues={":pk": "SEND", ":prefix": f"{segment_id}#"})
            return sum(1 for i in resp.get("Items", [])
                       if abs(dt.datetime.fromisoformat(i["at"]) - at) < dt.timedelta(days=7))
        return sum(1 for s in self.d["sends"] if s["segment_id"] == segment_id
                   and abs(dt.datetime.fromisoformat(s["at"]) - at) < dt.timedelta(days=7))

    def record_send(self, segment_id, at, offer_id):
        if self.table_name:          # offer_id in the sort key: two sends to one segment at the same instant must not collide
            self._table.put_item(Item={"pk": "SEND", "sk": f"{segment_id}#{at.isoformat()}#{offer_id}",
                                        "segment_id": segment_id, "at": at.isoformat(), "offer_id": offer_id})
            return
        self.d["sends"].append({"segment_id": segment_id, "at": at.isoformat(), "offer_id": offer_id})
        self.save()

    # ---------- trigger cooldowns ----------
    def trigger_last_fired(self, trigger_id):
        if self.table_name:
            item = self._table.get_item(Key={"pk": "TRIGGER", "sk": trigger_id}).get("Item")
            return dt.datetime.fromisoformat(item["at"]) if item else None
        t = self.d["triggers"].get(trigger_id)
        return dt.datetime.fromisoformat(t) if t else None

    def record_trigger(self, trigger_id, at):
        if self.table_name:
            self._table.put_item(Item={"pk": "TRIGGER", "sk": trigger_id, "at": at.isoformat()})
            return
        self.d["triggers"][trigger_id] = at.isoformat()
        self.save()

    # ---------- decisions ----------
    def decision(self, offer_id):
        if self.table_name:
            item = self._table.get_item(Key={"pk": "DECISION", "sk": offer_id}).get("Item")
            return json.loads(item["doc"]) if item else None
        return self.d["decisions"].get(offer_id)

    def offer_status(self, offer_id):
        """None until the offer has a decision; then logged, needs_review, pending_approval, approved or rejected."""
        return (self.decision(offer_id) or {}).get("status")

    def all_decisions(self):
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk", ExpressionAttributeValues={":pk": "DECISION"})
            return [json.loads(i["doc"]) for i in resp.get("Items", [])]
        return list(self.d["decisions"].values())

    def save_decision(self, decision):
        if self.table_name:
            self._table.put_item(Item={"pk": "DECISION", "sk": decision["offer_id"], "doc": json.dumps(decision, ensure_ascii=False)})
            return
        self.d["decisions"][decision["offer_id"]] = decision
        self.save()

    # ---------- work-in-progress, cached across tool calls (step 10 on Lambda) ----------
    def save_work(self, offer_id, understood=None, evaluated=None):
        work = self.load_work(offer_id)
        if understood is not None:
            work["understood"] = understood
        if evaluated is not None:
            work["evaluated"] = evaluated
        if self.table_name:
            self._table.put_item(Item={"pk": "WORK", "sk": offer_id, "doc": json.dumps(work, ensure_ascii=False)})
            return
        self.d["work"][offer_id] = work
        self.save()

    def load_work(self, offer_id):
        if self.table_name:
            item = self._table.get_item(Key={"pk": "WORK", "sk": offer_id}).get("Item")
            return json.loads(item["doc"]) if item else {}
        return self.d["work"].get(offer_id, {})

    # ---------- replay lock: one run at a time, auto-expiring (no explicit unlock needed) ----------
    def try_start_replay(self, ttl_seconds=600):
        """True if this call started a replay; False if one (started within the last ttl_seconds) is
        already running. The only client-side guard before this was a flag in the browser tab's own
        memory, which does nothing against a second tab, a second signed-in user, or a page reload.

        Deliberately uses the real wall clock, never `ctx.now`/`runtime_now()`: those are the fixed
        simulated "now" from config/runtime.json, the same value on every call for the life of this demo,
        so a lock timed against it would compare "fixed now + 10 minutes" against that same fixed "now"
        forever and never expire - exactly the bug this replaced. A mutex needs real elapsed time; the
        business date used everywhere else in this codebase is a different thing entirely."""
        now = dt.datetime.now(dt.timezone.utc)
        expires_at = (now + dt.timedelta(seconds=ttl_seconds)).isoformat()
        if self.table_name:
            from botocore.exceptions import ClientError
            try:
                self._table.put_item(Item={"pk": "REPLAY", "sk": "LOCK", "expires_at": expires_at},
                                     ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",
                                     ExpressionAttributeValues={":now": now.isoformat()})
                return True
            except ClientError as e:
                if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    return False
                raise
        current = self.d.get("replay_lock")
        if current and current > now.isoformat():
            return False
        self.d["replay_lock"] = expires_at
        self.save()
        return True

    # ---------- lessons (step 11) ----------
    def add_lesson(self, trigger_id, action_id, outcome, text, at, source="simulated"):
        lesson = {"trigger_id": trigger_id, "action_id": action_id, "outcome": outcome, "text": text,
                  "at": at.isoformat(), "source": source}
        if self.table_name:          # action_id + a write-order suffix: two lessons for one trigger at the same instant must not collide or reorder
            sk = f"{trigger_id}#{at.isoformat()}#{action_id}#{_seq()}"
            self._table.put_item(Item={"pk": "LESSON", "sk": sk, **lesson})
        else:
            self.d["lessons"].append(lesson)
            self.save()
        # order 7: side channel only (DynamoDB above is what decide() and rejected_default() read from);
        # see src/memory_store.py for why. Never let a Memory outage block a lesson being recorded.
        from memory_store import write_lesson_event
        write_lesson_event(trigger_id, action_id, outcome, text, at)

    def lessons_for(self, trigger_id, action_id=None):
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk AND begins_with(sk, :prefix)",
                                      ExpressionAttributeValues={":pk": "LESSON", ":prefix": f"{trigger_id}#"})
            items = sorted(resp.get("Items", []), key=lambda i: i["sk"])
            return [i for i in items if action_id in (None, i["action_id"])]
        return [l for l in self.d["lessons"] if l["trigger_id"] == trigger_id and action_id in (None, l["action_id"])]

    def rejected_default(self, trigger_id, action_id):
        """The latest lesson for this trigger and action, if it is a rejection; an approval since then clears it."""
        last = self.lessons_for(trigger_id, action_id)[-1:]
        return last[0]["text"] if last and last[0]["outcome"] == "reject" else None

    # ---------- decision log (append only) ----------
    def log(self, entry):
        if self.table_name:
            # read_log() sorts by the whole sk, so the write-order stamp must sit right after `at` -
            # not after offer_id/event - or entries sharing a (fixed) `at` sort by offer id and then
            # event name first and only fall back to write order as the last tiebreak, which is wrong
            # for a log where `at` is the same for most of a run. offer_id/event stay in the key only
            # to keep it unique and readable; they no longer affect the sort.
            sk = f"{entry['at']}#{_seq()}#{entry.get('offer_id', '')}#{entry.get('event', '')}"
            self._table.put_item(Item={"pk": "LOG", "sk": sk, "doc": json.dumps(entry, ensure_ascii=False)})
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_log(self):
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk", ExpressionAttributeValues={":pk": "LOG"})
            return [json.loads(i["doc"]) for i in sorted(resp.get("Items", []), key=lambda i: i["sk"])]
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    s = State()
    if "--reset" in sys.argv:
        s.reset()
    by_status = {}
    for d in s.all_decisions():
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
    if s.table_name:
        print(json.dumps({"decisions": by_status, "log_entries": len(s.read_log())}, indent=1))
    else:
        months = sorted({c["month"] for c in s.d["budget_commits"]})
        print(json.dumps({"decisions": by_status, "committed_inr": {m: s.committed(m) for m in months},
                          "triggers_fired": s.d["triggers"], "sends": len(s.d["sends"]), "lessons": len(s.d["lessons"]),
                          "log_entries": len(s.read_log())}, indent=1))
