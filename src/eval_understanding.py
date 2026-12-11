"""Golden-set evaluation of step 3, the one model step whose answer changes the decision.

The golden set (data/eval/golden/understanding.json) holds, per offer, the reading we expect: trigger, mechanic,
relevance, dates, metros, covering campaign and whether the sources conflict. This script reads each offer again and
scores the new reading against it, field by field, so a change of prompt or model can be checked before it ships.

  .venv/bin/python src/eval_understanding.py --build     # (re)make the golden set from the stored readings
  .venv/bin/python src/eval_understanding.py             # score the stored readings (no model call, no cost)
  .venv/bin/python src/eval_understanding.py --live      # ask the model again for every offer and score that
  .venv/bin/python src/eval_understanding.py --live SB01 CH04

It exits with status 1 when an accuracy falls below its threshold, so it can gate a deploy.

The labels are SIMULATED: they are copied from the stored model readings, which no person has checked yet. Until a
row is marked checked_by_person, a score says "the new reading agrees with the old one" (a regression check), not
"the reading is right". --build never overwrites a row a person has checked.
"""
from pathlib import Path
import argparse, datetime as dt, json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402
from decision_core import DATA, load  # noqa: E402
from llm_ops import trace_summary  # noqa: E402
from understand_offer import PROMPT_VERSION, TZ, cached, gather, read_offer  # noqa: E402

GOLDEN = DATA / "eval/golden/understanding.json"
FIELDS = ("trigger_id", "mechanic", "relevance", "offer_start", "offer_end", "metros", "covered_by_campaign_id", "conflict")
# The fields that pick the route and so the decision: the trigger, low relevance, an own campaign, a conflict.
DECISION_FIELDS = ("trigger_id", "relevance", "covered_by_campaign_id", "conflict")
THRESHOLDS = {"trigger_id": 90, "relevance": 80, "decision_fields_correct": 80}      # percent; runtime.json may override


def expected_from(answer):
    """The scored fields of one reading, in a comparable form."""
    a = answer or {}
    return {"trigger_id": a.get("trigger_id"), "mechanic": a.get("mechanic"),
            "relevance": (a.get("relevance") or {}).get("level"), "offer_start": a.get("offer_start"),
            "offer_end": a.get("offer_end"), "metros": sorted(a.get("metros") or []),
            "covered_by_campaign_id": a.get("covered_by_campaign_id"),
            "conflict": bool((a.get("conflict") or {}).get("found"))}


def build_golden(offer_ids=None):
    """Golden rows from the stored readings. A row a person has checked is kept as it is."""
    old = {r["offer_id"]: r for r in (json.loads(GOLDEN.read_text(encoding="utf-8"))["rows"] if GOLDEN.exists() else [])}
    rows = []
    for offer in load("signals/offers.json"):
        oid, doc = offer["offer_id"], cached(offer["offer_id"])
        if offer_ids and oid not in offer_ids:
            continue
        if old.get(oid, {}).get("checked_by_person"):
            rows.append(old[oid])
        elif doc and doc.get("answer"):
            rows.append({"offer_id": oid, "brand": offer["brand"], "expected": expected_from(doc["answer"]),
                         "label_source": f"simulated: copied from the stored reading ({doc.get('produced_by')})",
                         "checked_by_person": bool(doc.get("reviewed_by_human")), "checked_by": doc.get("reviewed_by")})
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    doc = {"meta": {"built_at": dt.datetime.now(TZ).isoformat(timespec="seconds"), "rows": len(rows),
                    "checked_by_person": sum(r["checked_by_person"] for r in rows),
                    "note": "Simulated labels. To make a row real ground truth, correct its 'expected' values against the "
                            "source messages and set checked_by_person to true and checked_by to your name."},
           "rows": rows}
    GOLDEN.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def score_case(expected, answer):
    """{field: True/False} for one offer. No usable answer scores every field wrong."""
    got = expected_from(answer) if answer else {}
    return {f: bool(answer) and got.get(f) == (sorted(expected[f]) if f == "metros" else expected[f]) for f in FIELDS}, got


def evaluate(golden_rows, read, thresholds=None):
    """read(offer_id) -> the model's answer dict, or None. Returns the report."""
    thresholds = {**THRESHOLDS, **(thresholds or {})}
    cases, mismatches = [], []
    for row in golden_rows:
        answer = read(row["offer_id"])
        marks, got = score_case(row["expected"], answer)
        cases.append({"offer_id": row["offer_id"], "answered": bool(answer), "checked_by_person": row.get("checked_by_person", False), **marks})
        mismatches += [{"offer_id": row["offer_id"], "field": f, "expected": row["expected"][f], "got": got.get(f)}
                       for f in FIELDS if not marks[f]]
    n = len(cases)
    pct = lambda hits: round(100 * hits / n, 1) if n else None
    accuracy = {f: pct(sum(c[f] for c in cases)) for f in FIELDS}
    report = {"cases": n, "answered": sum(c["answered"] for c in cases),
              "labels_checked_by_person": sum(c["checked_by_person"] for c in cases),
              "accuracy_pct": accuracy,
              "all_fields_correct_pct": pct(sum(all(c[f] for f in FIELDS) for c in cases)),
              "decision_fields_correct_pct": pct(sum(all(c[f] for f in DECISION_FIELDS) for c in cases)),
              "mismatches": mismatches, "thresholds_pct": thresholds}
    measured = {**accuracy, "decision_fields_correct": report["decision_fields_correct_pct"]}
    report["failed_thresholds"] = sorted(k for k, floor in thresholds.items() if measured.get(k) is None or measured[k] < floor)
    report["passed"] = n > 0 and not report["failed_thresholds"]
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("offer_ids", nargs="*")
    ap.add_argument("--build", action="store_true", help="(re)make the golden set from the stored readings, then stop")
    ap.add_argument("--live", action="store_true", help="ask the model again; the stored readings are not touched")
    a = ap.parse_args()
    if a.build:
        doc = build_golden(a.offer_ids)
        print(f"{doc['meta']['rows']} golden rows ({doc['meta']['checked_by_person']} checked by a person) -> {GOLDEN.relative_to(DATA.parent)}")
        return
    if not GOLDEN.exists():
        sys.exit("no golden set yet; run with --build first")
    rows = [r for r in json.loads(GOLDEN.read_text(encoding="utf-8"))["rows"] if not a.offer_ids or r["offer_id"] in a.offer_ids]

    def read_live(offer_id):
        llm.context(offer_id=offer_id, tool="eval_understanding")
        return read_offer(offer_id, gather(offer_id))[0]

    first = len(llm.TRACES)
    try:
        report = evaluate(rows, read_live if a.live else lambda oid: (cached(oid) or {}).get("answer"),
                          (json.loads((DATA / "config/runtime.json").read_text()).get("eval") or {}).get("understanding_thresholds_pct"))
    except llm.ModelUnavailable as e:
        sys.exit(f"the model is not available, so nothing was scored: {e}")
    at = dt.datetime.now(TZ)
    report = {"meta": {"at": at.isoformat(timespec="seconds"), "mode": "live" if a.live else "stored readings",
                       "model": llm.label("reason") if a.live else "the stored readings (no model call)",
                       "prompt_version": PROMPT_VERSION, "golden_set": str(GOLDEN.relative_to(DATA.parent)),
                       "labels": "simulated" if report["labels_checked_by_person"] < report["cases"] else "checked by a person"},
              **report, "model_calls": trace_summary(llm.TRACES[first:]) if a.live else None}
    run = DATA / "eval/runs" / at.strftime("%Y%m%d-%H%M%S")
    run.mkdir(parents=True, exist_ok=True)
    for path in (run / "understanding_eval.json", DATA / "eval/understanding_eval.json"):
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{report['cases']} offers, {report['meta']['mode']}, prompt {PROMPT_VERSION}, labels {report['meta']['labels']}")
    for f, v in report["accuracy_pct"].items():
        print(f"  {f:<24} {v}%")
    print(f"  every field right        {report['all_fields_correct_pct']}%\n  decision fields right    {report['decision_fields_correct_pct']}%")
    for m in report["mismatches"][:20]:
        print(f"  x {m['offer_id']} {m['field']}: expected {m['expected']!r}, got {m['got']!r}")
    print(("PASSED" if report["passed"] else f"FAILED: below threshold on {', '.join(report['failed_thresholds'])}")
          + f" -> {(run / 'understanding_eval.json').relative_to(DATA.parent)}")
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
