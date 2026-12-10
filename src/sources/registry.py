"""Build the enabled adapters and poll each one in isolation: one failing source never stops the others,
and a source's cursor advances only after its items are stored."""
from __future__ import annotations

import datetime as dt

from .adapters.apify_instagram import ApifyInstagram
from .adapters.fixture import Fixture
from .adapters.gmail_imap import GmailIMAP
from .adapters.google_news_rss import GoogleNewsRSS
from .adapters.mcp_generic import build as build_mcp
from .adapters.reddit import Reddit
from .adapters.x_api import XApi
from .adapters.youtube import YouTube
from .base import SourceError, iso, parse_time, redact
from .normalize import normalize

BUILTIN = (GmailIMAP, GoogleNewsRSS, Reddit, YouTube, ApifyInstagram, XApi, Fixture)


def build_adapters(cfg, store):
    adapters = [cls(cfg, store) for cls in BUILTIN]
    try:
        adapters += build_mcp(cfg, store)
    except SourceError as e:
        store.event("source_error", source="mcp", error=str(e))
    return adapters


def _count(enabled):
    return {"enabled": enabled, "fetched": 0, "new": 0, "duplicate": 0, "filtered_out": 0, "errors": 0, "last_error": None}


def poll_all(cfg, store, adapters=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    adapters = build_adapters(cfg, store) if adapters is None else adapters
    results = {}
    for a in adapters:
        on = False
        try:
            on = bool(a.enabled())
        except Exception:
            on = False
        c = results[a.name] = _count(on)
        if not on:
            continue
        since = parse_time(store.cursor(a.name)) or now - dt.timedelta(hours=cfg.lookback_hours)
        try:
            items = a.fetch(since)
            newest = since
            for item in items[: cfg.max_items_per_source]:
                c["fetched"] += 1
                sig = normalize(item, cfg, fetched_at=iso(now))
                if sig is None:
                    c["filtered_out"] += 1
                    continue
                c[store.add_item(sig, fetched_at=iso(now))] += 1
                t = parse_time(sig["received_at"])
                if t and t > newest:
                    newest = t
            store.set_cursor(a.name, iso(newest))
            store.put(f"status:{a.name}", {"ok": True, "at": iso(now), "error": None, "quota_used": a.quota_used()})
        except Exception as e:  # noqa: BLE001 - isolate every adapter
            msg = redact(str(e) if isinstance(e, SourceError) else f"{type(e).__name__}: {e}", cfg.secrets())
            c["errors"] += 1
            c["last_error"] = msg
            store.put(f"status:{a.name}", {"ok": False, "at": iso(now), "error": msg, "quota_used": a.quota_used()})
            store.event("source_error", source=a.name, error=msg)
    return results
