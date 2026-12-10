"""Live signals -> offers.

- extract_offer() pulls the mechanic and the numbers (multiplier, % off, Rs amounts, end date) out of the text.
- fingerprint_offer() = brand|mechanic|end date (or ISO week)|main number. Items with the same key within 3 days
  are one offer; items of one brand whose words overlap (Jaccard >= 0.6) within 3 days merge too, and a different
  number between them is recorded as a conflict (shown to the model, which routes real conflicts to T30).
- Offer ids are stable (LIVE-<BRAND>-<hash6>) and evidence_version goes up whenever the set of signals changes.
- R08: a group made only of unverified Tier 3 posts from fewer than 2 distinct authors is QUARANTINED.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re

from .base import parse_time

WINDOW = dt.timedelta(days=3)
JACCARD = 0.6
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
STOP = {"the", "a", "an", "and", "or", "of", "on", "in", "at", "to", "for", "with", "is", "are", "this", "that", "your",
        "you", "our", "we", "from", "by", "it", "be", "get", "all", "now", "only"}

RX_MULT = re.compile(r"\b(\d)\s*x\b|\b(double|triple)\b", re.I)
RX_PCT = re.compile(r"(\d{1,2})\s*%\s*(?:off|discount|cashback)?", re.I)
RX_RS = re.compile(r"(?:rs\.?|inr|₹)\s*(\d[\d,]*)", re.I)
RX_BOGO = re.compile(r"\bbogo\b|buy\s*(?:1|one)\s*get\s*(?:1|one)", re.I)
RX_END = re.compile(r"(?:till|until|ends?|valid\s+(?:till|until|through)|last\s+date|upto|up\s+to)\s+"
                    r"(?:(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*|([a-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?|(\d{4}-\d{2}-\d{2}))", re.I)
RX_WORD = re.compile(r"[a-z0-9\u0900-\u097F%₹]+", re.I)


def _end_date(text, ref):
    m = RX_END.search(text or "")
    if not m:
        return None
    if m.group(5):
        return m.group(5)
    day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
    mi = MONTHS.get((mon or "").lower()[:3])
    if not mi:
        return None
    year = ref.year + (1 if mi < ref.month - 6 else 0)
    try:
        return dt.date(year, mi, int(day)).isoformat()
    except ValueError:
        return None


def extract_offer(text, ref=None):
    ref = ref or dt.date.today()
    t = text or ""
    low = t.lower()
    mult = None
    m = RX_MULT.search(t)
    if m:
        mult = int(m.group(1)) if m.group(1) else {"double": 2, "triple": 3}[m.group(2).lower()]
    pct = RX_PCT.search(t)
    rs = [int(x.replace(",", "")) for x in RX_RS.findall(t) if x.replace(",", "").isdigit()]
    if RX_BOGO.search(t):
        mech = "bogo"
    elif mult and re.search(r"points|stars|rewards|loyalty|स्टार्स|पॉइंट्स|रिवॉर्ड्स", low):
        mech = "points_multiplier"
    elif pct:
        mech = "percent_off"
    elif rs and re.search(r"\bflat\b|\boff\b", low):
        mech = "flat_off"
    elif re.search(r"\bfree\b|मुफ्त", low):
        mech = "free_item"
    elif re.search(r"\blaunch|new menu|introducing|now available", low):
        mech = "launch"
    elif re.search(r"membership|subscription|pass\b", low):
        mech = "membership"
    else:
        mech = "other"
    return {"mechanic": mech, "multiplier": mult, "percent_off": int(pct.group(1)) if pct else None,
            "rs_amounts": rs, "price_inr": min(rs) if rs else None, "end_date": _end_date(t, ref)}


def main_number(o):
    return o["multiplier"] or o["percent_off"] or o["price_inr"]


def fingerprint_offer(brand, text, received_at):
    t = parse_time(received_at) or dt.datetime.now(dt.timezone.utc)
    o = extract_offer(text, t.date())
    y, w, _ = t.isocalendar()
    when = o["end_date"] or f"{y}-W{w:02d}"
    return f"{brand}|{o['mechanic']}|{when}|{main_number(o) or '-'}", o


def compatible(a, b):
    """Same brand, mechanic and main number, and the same end date (or one side only knows the week)."""
    ba, ma, wa, na = a.split("|")
    bb, mb, wb, nb = b.split("|")
    if (ba, ma, na) != (bb, mb, nb) or ma == "other":
        return False
    return wa == wb or "-W" in wa or "-W" in wb


def tokens(text):
    return {w for w in RX_WORD.findall((text or "").lower()) if w not in STOP and len(w) > 1}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def slug(brand):
    return re.sub(r"[^A-Z0-9]", "", (brand or "X").upper())[:10] or "X"


def _text(sig, posters):
    extra = ""
    pid = sig.get("related_poster_id")
    if pid and pid in posters:
        from .media import poster_text
        extra = poster_text(posters[pid])
    return f"{sig.get('subject') or ''} {sig.get('text') or ''} {extra}"


def group_signals(signals, store, posters=None):
    """Returns offer rows (READY and QUARANTINED). Updates stable ids and evidence versions in the store."""
    posters = posters or {}
    sigs = sorted((s for s in signals if s.get("brand") and not s.get("watch_only")), key=lambda s: s.get("received_at") or "")
    groups = []
    for s in sigs:
        text = _text(s, posters)
        key, terms = fingerprint_offer(s["brand"], text, s["received_at"])
        at = parse_time(s["received_at"])
        toks = tokens(text)
        target = None
        for g in groups:
            if g["brand"] != s["brand"] or at - g["last"] > WINDOW:
                continue
            if key in g["keys"] or any(compatible(key, k) for k in g["keys"]):
                target = g
                break
        if target is None:
            for g in groups:
                if g["brand"] == s["brand"] and at - g["last"] <= WINDOW and jaccard(toks, g["tokens"]) >= JACCARD:
                    target = g
                    n_new, n_old = main_number(terms), main_number(g["terms"])
                    if n_new and n_old and n_new != n_old:
                        g["conflicts"].append(f"{s['signal_id']} says {n_new}, earlier evidence says {n_old}")
                    break
        if target is None:
            target = {"brand": s["brand"], "keys": set(), "tokens": set(), "members": [], "first": at, "last": at,
                      "terms": terms, "conflicts": []}
            groups.append(target)
        target["keys"].add(key)
        target["tokens"] |= toks
        target["members"].append(s)
        target["last"] = max(target["last"], at)
        if terms.get("end_date") and not target["terms"].get("end_date"):
            target["terms"]["end_date"] = terms["end_date"]

    ids = store.get("group_ids", {})
    versions = store.get("offer_versions", {})
    offers = []
    for g in groups:
        member_ids = [m["signal_id"] for m in g["members"]]
        known = [ids[i] for i in member_ids if i in ids]
        oid = min(known) if known else f"LIVE-{slug(g['brand'])}-{hashlib.sha1(member_ids[0].encode()).hexdigest()[:6]}"
        for i in member_ids:
            ids[i] = oid
        v = versions.get(oid, {"version": 0, "members": []})
        if sorted(member_ids) != v["members"]:
            v = {"version": v["version"] + 1, "members": sorted(member_ids)}
            versions[oid] = v
        tiers = [m.get("tier", 3) for m in g["members"]]
        authors = {m.get("author_key") or m["signal_id"] for m in g["members"]}
        quarantined = min(tiers) >= 3 and not any(m.get("official") for m in g["members"]) and len(authors) < 2
        channels = sorted({m["channel"] for m in g["members"]})
        poster_ids = sorted({m["related_poster_id"] for m in g["members"] if m.get("related_poster_id")})
        for m in g["members"]:
            m["offer_id"] = oid
        offers.append({
            "offer_id": oid, "brand": g["brand"], "signal_ids": member_ids, "channels": channels,
            "metros": sorted({x for m in g["members"] for x in m.get("metros") or []}),
            "poster_ids": poster_ids,
            "first_seen": min(m["received_at"] for m in g["members"]),
            "last_seen": max(m["received_at"] for m in g["members"]),
            "n_signals": len(member_ids), "n_channels": len(channels),
            "live": True, "status": "QUARANTINED" if quarantined else "READY",
            "quarantine_reason": "R08: only unverified user posts" if quarantined else None,
            "evidence_version": v["version"], "live_tier": min(tiers),
            "sources": sorted({m.get("source") for m in g["members"]}),
            "source_urls": [m["source_url"] for m in g["members"] if m.get("source_url")][:10],
            "terms_extracted": g["terms"], "conflicts": g["conflicts"],
        })
    store.put("group_ids", ids)
    store.put("offer_versions", versions)
    return offers
