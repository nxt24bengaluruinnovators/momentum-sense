"""The overlay: a separate copy of data/ that the unchanged pipeline reads through MS_DATA_DIR.

  <LIVE_STATE_DIR>/overlay/hybrid/   replay offers + READY live offers; state seeded from data/state on first build
  <LIVE_STATE_DIR>/overlay/live/     READY live offers only; empty state; runtime "now" is the real time

data/ itself is never written. Copies (not symlinks) are used so nothing can write through to replay files.
When a live offer's evidence changes after it was decided, its cached understanding is removed, the decision gets
a review flag and a live_evidence_changed log entry; status, approvals and budget commits are left as they are.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

from .base import IST
from .config import ROOT

BASE = ROOT / "data"
SKIP = {"state", "eval", "live_media"}


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _rows(path):
    return json.loads(path.read_text(encoding="utf-8"))["rows"] if path.exists() else []


def ensure_base(target, mode, base=BASE):
    if (target / "manifest.json").exists() or (target / "config/runtime.json").exists():
        return False
    target.mkdir(parents=True, exist_ok=True)
    for child in base.iterdir():
        if child.name in SKIP:
            continue
        dest = target / child.name
        if child.is_dir():
            shutil.copytree(child, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(child, dest)
    (target / "state").mkdir(exist_ok=True)
    if mode == "hybrid":
        for f in ("state.json", "decision_log.jsonl"):
            if (base / "state" / f).exists():
                shutil.copy2(base / "state" / f, target / "state" / f)
    return True


def _state(target):
    sys.path.insert(0, str(ROOT / "src"))
    from state import State
    return State(target / "state")


def flag_changed(target, oid, version, at):
    """Invalidate the cached understanding and flag an existing decision for review. Never re-spends."""
    (target / f"signals/understanding/{oid}.json").unlink(missing_ok=True)
    st = _state(target)
    d = st.decision(oid)
    work = st.d.get("work", {}) if hasattr(st, "d") else {}
    if oid in work:
        work.pop(oid, None)
        st.save()
    if not d:
        return False
    flag = f"Live evidence changed (version {version}) after this decision; review the new evidence before acting"
    d["flags"] = [f for f in d.get("flags") or [] if not f.startswith("Live evidence changed")] + [flag]
    d["evidence_changed"] = {"version": version, "at": at, "status_when_changed": d.get("status")}
    st.save_decision(d)
    st.log({"at": at, "event": "live_evidence_changed", "offer_id": oid, "evidence_version": version, "status": d.get("status")})
    return True


def build(root, mode, live_offers, live_signals, posters, store=None, base=BASE, now=None):
    """Write the overlay for one mode. Returns {"path", "offers", "changed"}."""
    assert mode in ("hybrid", "live")
    target = Path(root) / mode
    ensure_base(target, mode, base)
    ready = [o for o in live_offers if o.get("status") == "READY"]
    ready_ids = {o["offer_id"] for o in ready}
    sig_ids = {s for o in ready for s in o["signal_ids"]}
    sigs = [s for s in live_signals if s["signal_id"] in sig_ids]

    base_offers = _rows(base / "signals/offers.json") if mode == "hybrid" else []
    base_signals = _rows(base / "signals/signals.json") if mode == "hybrid" else []
    _write(target / "signals/offers.json", {"meta": {"source_sheet": f"overlay:{mode}", "rows": len(base_offers) + len(ready),
                                                     "built_at": dt.datetime.now(IST).isoformat(timespec="seconds")},
                                            "rows": base_offers + ready})
    _write(target / "signals/signals.json", {"meta": {"source_sheet": f"overlay:{mode}", "rows": len(base_signals) + len(sigs)},
                                             "rows": base_signals + sigs})
    for pid, p in posters.items():
        doc = dict(p, offer_ids=sorted({o["offer_id"] for o in ready if pid in o["poster_ids"]}))
        _write(target / f"signals/posters/{pid}.json", doc)

    runtime = json.loads((base / "config/runtime.json").read_text(encoding="utf-8"))
    if mode == "live":
        runtime["now"] = (now or dt.datetime.now(IST)).astimezone(IST).isoformat(timespec="seconds")
    runtime["sensing_mode"] = mode
    _write(target / "config/runtime.json", runtime)

    changed = []
    if store is not None:
        key = f"overlay_versions:{mode}"
        seen = store.get(key, {})
        at = runtime["now"]
        for o in ready:
            old = seen.get(o["offer_id"])
            if old is not None and old != o["evidence_version"]:
                flag_changed(target, o["offer_id"], o["evidence_version"], at)
                changed.append(o["offer_id"])
                store.event("live_evidence_changed", mode=mode, offer_id=o["offer_id"], evidence_version=o["evidence_version"])
            seen[o["offer_id"]] = o["evidence_version"]
        store.put(key, seen)
    return {"path": str(target), "offers": sorted(ready_ids), "changed": changed}
