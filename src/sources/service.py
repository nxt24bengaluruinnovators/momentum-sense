"""Poll -> store -> images -> group -> overlays -> (optional) decide, and the effective-mode decision.

Effective mode falls back to replay (with a banner reason and a live_fallback event) when live is switched off,
no source is configured, every source failed on the last poll, or there is no READY live offer yet.
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
import threading

from . import grouping, media, overlay, registry
from .base import iso
from .config import ROOT, LiveConfig
from .store import LiveStore

BANNER = "Live sources unavailable, showing replay data"


class LiveService:
    def __init__(self, cfg=None, store=None):
        self.cfg = cfg or LiveConfig.from_env()
        self.store = store or LiveStore(self.cfg.store_path)
        self._lock = threading.Lock()
        self._adapters = None

    def adapters(self):
        if self._adapters is None:
            self._adapters = registry.build_adapters(self.cfg, self.store)
        return self._adapters

    # ---------- pipeline ----------
    def poll(self, decide=None):
        with self._lock:
            now = dt.datetime.now(dt.timezone.utc)
            counts = registry.poll_all(self.cfg, self.store, self.adapters(), now) if self.cfg.live_enabled else {}
            self.store.put("last_poll", {"at": iso(now), "counts": counts})
            images = media.process_images(self.cfg, self.store) if self.cfg.live_enabled else 0
            offers = self.regroup()
            built = self.build_overlays(offers)
            self.store.event("poll", counts=counts, images=images, offers=len(offers),
                             ready=sum(o["status"] == "READY" for o in offers))
            decided = {}
            if (self.cfg.auto_decide if decide is None else decide) and any(o["status"] == "READY" for o in offers):
                for mode in ("hybrid", "live"):
                    decided[mode] = self.decide(mode)
            return {"at": iso(now), "counts": counts, "images_read": images, "offers": len(offers),
                    "ready": sum(o["status"] == "READY" for o in offers), "overlays": built, "decided": decided}

    def regroup(self):
        signals = self.store.items()
        offers = grouping.group_signals(signals, self.store, media.posters(self.store))
        for s in signals:
            self.store.update_item(s)
        self.store.put("offers", offers)
        return offers

    def offers(self):
        return self.store.get("offers", [])

    def build_overlays(self, offers=None):
        offers = self.offers() if offers is None else offers
        signals = self.store.items()
        posters = media.posters(self.store)
        return {m: overlay.build(self.cfg.overlay_root, m, offers, signals, posters, self.store) for m in ("hybrid", "live")}

    def overlay_dir(self, mode):
        return self.cfg.overlay_root / mode

    def child_env(self, mode):
        env = {k: v for k, v in os.environ.items() if k not in ("MS_TABLE", "AGENT_RUNTIME_ARN", "MS_BUCKET")}
        if mode in ("hybrid", "live"):
            env["MS_DATA_DIR"] = str(self.overlay_dir(mode))
        else:
            env.pop("MS_DATA_DIR", None)
        return env

    def decide(self, mode, offer_ids=None, timeout=900):
        """Run the unchanged src/agent.py against the overlay, on live offers that have no decision yet."""
        if not (self.overlay_dir(mode) / "signals/offers.json").exists():
            self.build_overlays()
        sys.path.insert(0, str(ROOT / "src"))
        from state import State
        st = State(self.overlay_dir(mode) / "state")
        ids = offer_ids or [o["offer_id"] for o in self.offers() if o["status"] == "READY" and st.offer_status(o["offer_id"]) is None]
        if not ids:
            return {"ran": [], "output": ""}
        cmd = [sys.executable, str(ROOT / "src/agent.py"), *ids] + ([] if self.cfg.use_model else ["--no-model"])
        p = subprocess.run(cmd, cwd=str(ROOT), env=self.child_env(mode), capture_output=True, text=True, timeout=timeout)
        out = (p.stdout + ("\n" + p.stderr if p.returncode else "")).strip()
        self.store.event("auto_decide", mode=mode, offers=ids, returncode=p.returncode)
        return {"ran": ids, "returncode": p.returncode, "output": out[-4000:]}

    # ---------- mode and health ----------
    def enabled_sources(self):
        out = []
        for a in self.adapters():
            try:
                if a.enabled():
                    out.append(a.name)
            except Exception:
                pass
        return out

    def fallback_reason(self, requested):
        if requested == "replay":
            return None
        if not self.cfg.live_enabled:
            return "LIVE_ENABLED is false"
        enabled = self.enabled_sources()
        if not enabled:
            return "no live source is configured"
        counts = (self.store.get("last_poll") or {}).get("counts") or {}
        tried = [c for n, c in counts.items() if c.get("enabled")]
        if tried and all(c["errors"] for c in tried):
            return "every live source failed on the last poll"
        if not any(o["status"] == "READY" for o in self.offers()):
            return "no live offers yet"
        return None

    def effective_mode(self, requested):
        reason = self.fallback_reason(requested)
        last = self.store.get("last_fallback")
        if reason and (last or {}).get("reason") != reason:
            self.store.event("live_fallback", requested=requested, reason=reason)
        self.store.put("last_fallback", {"requested": requested, "reason": reason})
        return ("replay", reason) if reason else (requested, None)

    def status(self):
        rows = []
        last = self.store.get("last_poll") or {}
        for a in self.adapters():
            try:
                on = bool(a.enabled())
            except Exception:
                on = False
            st = self.store.get(f"status:{a.name}") or {}
            rows.append({"source": a.name, "kind": a.kind, "enabled": on, "ok": st.get("ok"), "last_poll": st.get("at"),
                         "last_error": st.get("error"), "cursor": self.store.cursor(a.name), "quota_used": st.get("quota_used"),
                         "last_counts": (last.get("counts") or {}).get(a.name)})
        offers = self.offers()
        return {"live_enabled": self.cfg.live_enabled, "sensing_mode": self.cfg.sensing_mode, "poll_seconds": self.cfg.poll_seconds,
                "use_model": self.cfg.use_model, "auto_decide": self.cfg.auto_decide, "vision_provider": self.cfg.vision_provider,
                "sources": rows, "items": self.store.count_items(), "offers_ready": sum(o["status"] == "READY" for o in offers),
                "offers_quarantined": sum(o["status"] == "QUARANTINED" for o in offers), "last_poll": last.get("at"),
                "poster_reads": self.store.get("live_poster_reads", 0), "events": self.store.events(30)}
