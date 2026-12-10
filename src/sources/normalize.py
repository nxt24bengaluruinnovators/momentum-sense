"""RawItem -> a signal row shaped like data/signals/signals.json, plus live-only fields.

Rules:
- Brand by alias with word boundaries (English, romanized and Devanagari). No brand and no watch topic: dropped.
- Metros from text and location hints. Empty means unknown, not national (see README, Live sources).
- Language: Devanagari share > 0.5 is Hindi, any Devanagari or 2+ romanized Hinglish words is Hinglish.
- Tier: 1 for official accounts and competitor-domain email, 2 for news, 3 for everyone else; MCP may override.
- PII: non-official authors are hashed; email addresses (outside competitor domains) and phone numbers are masked.
"""
from __future__ import annotations

import hashlib
import re

from .base import iso, parse_time
from .domain import COMPETITOR_ALIASES, HINGLISH_WORDS, METRO_ALIASES

_B = r"(?<![A-Za-z0-9\u0900-\u097F])"
_E = r"(?![A-Za-z0-9\u0900-\u097F])"


def _pattern(aliases):
    alts = sorted({a.lower() for a in aliases}, key=len, reverse=True)
    return re.compile(_B + "(?:" + "|".join(re.escape(a) for a in alts) + ")" + _E, re.IGNORECASE)


BRAND_RE = {b: _pattern(a) for b, a in COMPETITOR_ALIASES.items()}
METRO_RE = {m: _pattern(a) for m, a in METRO_ALIASES.items()}
EMAIL_RE = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LETTER = re.compile(r"[A-Za-z\u0900-\u097F]")
WORD = re.compile(r"[a-z]+")


def find_brands(text):
    """Brands in order of first mention."""
    hits = []
    for b, rx in BRAND_RE.items():
        m = rx.search(text or "")
        if m:
            hits.append((m.start(), b))
    return [b for _, b in sorted(hits)]


def find_metros(*texts):
    blob = " ".join(t for t in texts if t)
    return [m for m, rx in METRO_RE.items() if rx.search(blob)]


def detect_language(text):
    text = text or ""
    letters = LETTER.findall(text)
    if letters:
        share = len(DEVANAGARI.findall(text)) / len(letters)
        if share > 0.5:
            return "Hindi"
        if share > 0:
            return "Hinglish"
    words = set(WORD.findall(text.lower()))
    return "Hinglish" if len(words & HINGLISH_WORDS) >= 2 else "English"


def matches_watch(text, topics):
    t = (text or "").lower()
    return any(all(w in t for w in topic.lower().split()) for topic in topics or ())


def _domain(addr):
    m = EMAIL_RE.search(addr or "")
    return m.group(1).lower() if m else ""


def _is_competitor_domain(domain, domains):
    return any(domain == d or domain.endswith("." + d) for d in domains or ())


def mask_pii(text, competitor_domains=()):
    def em(m):
        return m.group(0) if _is_competitor_domain(m.group(1).lower(), competitor_domains) else "[email]"
    return PHONE_RE.sub("[phone]", EMAIL_RE.sub(em, text or ""))


def author_key(author, official, channel=None):
    if not author:
        return None
    if official or channel == "news":   # brands and publishers are not private people
        return author
    return "user:" + hashlib.sha256(author.strip().lower().encode()).hexdigest()[:10]


def tier_for(item, official, competitor_domains):
    if item.raw.get("tier") in (1, 2, 3):
        return item.raw["tier"]
    if official:
        return 1
    if item.channel == "email" and _is_competitor_domain(_domain(item.author or ""), competitor_domains):
        return 1
    if item.channel == "news":
        return 2
    return 3


def signal_id(item):
    return "SIG-LIVE-" + hashlib.sha1(f"{item.source}:{item.id}".encode()).hexdigest()[:12]


def normalize(item, cfg, fetched_at=None):
    """Returns a signal dict, or None when the item mentions no competitor and no watch topic."""
    title, text = (item.title or "").strip(), (item.text or "").strip()
    blob = f"{title}\n{text}".strip()
    brand_hint = item.raw.get("brand_hint")
    brands = find_brands(blob)
    brand = brand_hint if brand_hint in COMPETITOR_ALIASES else (brands[0] if brands else None)
    watch = matches_watch(blob, cfg.watch_topics)
    if not brand and not watch:
        return None
    official = bool(item.raw.get("official"))
    if item.channel == "email" and _is_competitor_domain(_domain(item.author or ""), cfg.competitor_domains):
        official = True
    published = parse_time(item.published_at) or parse_time(fetched_at)
    clean = mask_pii(text, cfg.competitor_domains)
    sig = {
        "signal_id": signal_id(item),
        "channel": item.channel,
        "source_sheet": f"live:{item.source}",
        "received_at": iso(published),
        "brand": brand,
        "offer_id": None,
        "provenance": f"LIVE:{item.source}",
        "language": item.language or detect_language(blob),
        "metros": find_metros(blob, item.raw.get("location_hint")),
        "related_poster_id": None,
        "text": clean,
        "subject": mask_pii(title, cfg.competitor_domains) or None,
        "preheader": None,
        "call_to_action": None,
        "sender_name": item.author if official else None,
        "sender_address": None,
        "source": item.source,
        "source_url": item.url if (item.url or "").startswith(("http://", "https://")) else None,
        "source_item_id": item.id,
        "tier": tier_for(item, official, cfg.competitor_domains),
        "official": official,
        "author_key": author_key(item.author, official, item.channel),
        "image_urls": [u for u in item.image_urls or [] if str(u).startswith(("http://", "https://"))],
        "watch_only": brand is None,
        "other_brands": [b for b in brands if b != brand],
    }
    return sig
