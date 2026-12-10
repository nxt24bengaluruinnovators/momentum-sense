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
from decision_core import DATA, load, num  # noqa: E402

EMPTY = {"budget_commits": [], "sends": [], "triggers": {}, "decisions": {}, "lessons": [], "work": {}, "replay_lock": None, "live": {}}


def _seq():
    """A zero-padded wall-clock nanosecond stamp, for a sort-key suffix that breaks ties between entries
    sharing the same logical `at` (ctx.now is fixed for a whole run) in actual write order. A random
    uuid suffix (the previous approach) sorts entries with the same `at` in random order instead of the
    order they were written in - wrong for a log or a lesson history that two approvals can both touch
    within the same run."""
    return f"{time.time_ns():020d}"


class BudgetExceeded(RuntimeError):
    """Raised by the DynamoDB backend when a conditional budget commit fails (R02, race-safe)."""


class StaleDecision(RuntimeError):
    """The decision was changed by someone else since it was read. Reload and try again.
    A decision is one document, rewritten whole on save; without this check two people recording different
    sign-offs at the same moment would each overwrite the other's."""


class State:
    def __init__(self, folder=None):
        self.table_name = None if folder else os.environ.get("MS_TABLE")
        if self.table_name:
            import boto3
            self._table = boto3.resource("dynamodb").Table(self.table_name)
            return
        self.folder = Path(folder) if folder else DATA / "state"
        self.path, self.log_path = self.folder / "state.json", self.folder / "decision_log.jsonl"
        self.trace_path = self.folder / "model_calls.jsonl"
        self.d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else json.loads(json.dumps(EMPTY))
        self.d.setdefault("work", {})
        self.d.setdefault("replay_lock", None)
        self.d.setdefault("live", {})

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.d, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset(self):
        if self.table_name:
            raise NotImplementedError("reset the DynamoDB table directly; this is a local-only convenience")
        self.d = json.loads(json.dumps(EMPTY))
        self.save()
        self.log_path.unlink(missing_ok=True)
        self.trace_path.unlink(missing_ok=True)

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
            if base_rows is None:                     # no rows given: the limit is the budget sheet's, never zero
                base_rows = load("reference/rules/budget.json")
            limit = Decimal(str(self._budget_limit(month, base_rows)))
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
        """Promotional sends to this segment within 7 days either side of `at` (a rolling 7 days, R04).
        A send to S01 (all active members) counts against every segment, because every member is in S01.
        A send to one named segment does not count against another: that would need overlap data the pack lacks."""
        segments = {segment_id, "S01"}
        if self.table_name:
            items = []
            for seg in sorted(segments):
                resp = self._table.query(KeyConditionExpression="pk = :pk AND begins_with(sk, :prefix)",
                                         ExpressionAttributeValues={":pk": "SEND", ":prefix": f"{seg}#"})
                items += resp.get("Items", [])
            return sum(1 for i in items if abs(dt.datetime.fromisoformat(i["at"]) - at) < dt.timedelta(days=7))
        return sum(1 for s in self.d["sends"] if s["segment_id"] in segments
                   and abs(dt.datetime.fromisoformat(s["at"]) - at) < dt.timedelta(days=7))

    def seed_sends(self, sends):
        """Record (segment_id, at, source_id) sends that are not there yet. Safe to call on every start."""
        added = 0
        for segment_id, at, source_id in sends:
            if self.table_name:
                sk = f"{segment_id}#{at.isoformat()}#{source_id}"
                if self._table.get_item(Key={"pk": "SEND", "sk": sk}).get("Item"):
                    continue
            elif any(s["segment_id"] == segment_id and s["offer_id"] == source_id for s in self.d["sends"]):
                continue
            self.record_send(segment_id, at, source_id)
            added += 1
        return added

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
        """Writes the decision only if nobody else has written it since this copy was read (`version`).
        Raises StaleDecision otherwise. A decision saved before versions existed has none and is accepted once."""
        read_version = int(decision.get("version") or 0)
        decision["version"] = read_version + 1
        if self.table_name:
            from botocore.exceptions import ClientError
            try:
                self._table.put_item(
                    Item={"pk": "DECISION", "sk": decision["offer_id"], "version": decision["version"],
                          "doc": json.dumps(decision, ensure_ascii=False)},
                    ConditionExpression="attribute_not_exists(pk) OR attribute_not_exists(version) OR version = :read",
                    ExpressionAttributeValues={":read": read_version})
            except ClientError as e:
                decision["version"] = read_version
                if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    raise StaleDecision(f"{decision['offer_id']} was changed by someone else; reload it and try again")
                raise
            return
        # Compare with what is on disk, not with this object's own copy: another State (another request) may have
        # written since this one loaded the file. Taking the file's other records also stops this save from
        # putting back an older copy of them.
        if self.path.exists():
            self.d = {**json.loads(json.dumps(EMPTY)), **json.loads(self.path.read_text(encoding="utf-8"))}
        stored = self.d["decisions"].get(decision["offer_id"])
        if stored is not None and int(stored.get("version") or 0) != read_version:
            decision["version"] = read_version
            raise StaleDecision(f"{decision['offer_id']} was changed by someone else; reload it and try again")
        self.d["decisions"][decision["offer_id"]] = decision
        self.save()

    # ---------- work-in-progress, cached across tool calls (step 10 on Lambda) ----------
    def save_work(self, offer_id, understood=None, evaluated=None, steps=None):
        """steps: the agent's tool calls on this offer so far, for the page to show while it works (tools.py)."""
        work = self.load_work(offer_id)
        if steps is not None:
            work["steps"] = steps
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

    # ---------- live offers: made from a feed item when a person asks the agent to read it ----------
    def save_live(self, offer, signals, feed_id, started_at):
        """One offer and its messages, in the pack's own shapes, so every tool reads it like a pack offer."""
        doc = {"offer": offer, "signals": signals, "feed_id": feed_id, "started_at": started_at}   # real time: see try_start_replay
        if self.table_name:
            self._table.put_item(Item={"pk": "LIVE", "sk": offer["offer_id"], "doc": json.dumps(doc, ensure_ascii=False)})
            return
        self.d["live"][offer["offer_id"]] = doc
        self.save()

    def live(self):
        """{offer_id: {"offer", "signals", "feed_id", "started_at"}}"""
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk", ExpressionAttributeValues={":pk": "LIVE"})
            return {i["sk"]: json.loads(i["doc"]) for i in resp.get("Items", [])}
        return self.d["live"]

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

    # ---------- model calls (append only; kept apart from the decision log, which people read) ----------
    def trace(self, entry):
        if self.table_name:
            self._table.put_item(Item={"pk": "TRACE", "sk": f"{entry['at']}#{_seq()}", "doc": json.dumps(entry, ensure_ascii=False)})
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.trace_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_traces(self):
        if self.table_name:
            resp = self._table.query(KeyConditionExpression="pk = :pk", ExpressionAttributeValues={":pk": "TRACE"})
            return [json.loads(i["doc"]) for i in sorted(resp.get("Items", []), key=lambda i: i["sk"])]
        if not self.trace_path.exists():
            return []
        return [json.loads(line) for line in self.trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]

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
