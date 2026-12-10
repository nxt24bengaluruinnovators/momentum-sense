"""Step 4: size the audience for a trigger, from the Segments, Regions_Stores and Metros sheets.

audience_size(trigger, offer_metros, offer_text="") -> {"segment_ids", "size", "basis"}

1. Segment ids come from the trigger's default_audience ("S07 and S09 in affected regions").
   Plain-word audiences are mapped by WORD_SEGMENTS; "narrow segment" is chosen from the offer text by NARROW_RULES.
2. Member counts of those segments are summed. Segments overlap (a morning commuter can also be app-heavy),
   so a sum is an upper bound; the basis says so.
3. "in the metro" scales by the offer metros' share of active members (Metros sheet).
   "region" scales by the share of members in the regions of those metros (Regions_Stores sheet).
4. Audiences with no customer target (None, Prospects) give size 0 and say why.
5. The sum is capped at S01 (all active members) x the same geographic share: no audience in a geography can be
   larger than every active member there. A tighter upper bound, not a de-duplication; the pack has no overlap data.
6. reach: opted-in members per message channel, from each segment's opt-in rates (R26). holdout: the R07 control
   group. send_size: size less the holdout. Per-member consent and STOP are applied by the send system, not here.
"""
import datetime as dt, json, math, re
from decision_core import DATA, audience_segments, by_id, load, num

OPTIN_FIELDS = {"whatsapp": "whatsapp_optin_pct", "sms": "sms_optin_pct", "push": "push_optin_pct", "email": "email_optin_pct"}
CONSENT_BASIS = "segment opt-in rates; the send list must be filtered by per-member consent and STOP at send time"
LIVE_STATUSES = {"Running", "Scheduled"}


def holdout_pct():
    path = DATA / "config/runtime.json"
    return num((json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}).get("holdout_pct"), 10)

WORD_SEGMENTS = [                       # plain words in default_audience -> segment ids
    (r"lapsing", "S05"), (r"lapsed", "S06"), (r"cross-shopp", "S13"), (r"mobile-order-heavy|app and mobile", "S09"),
    (r"members in the (region|state)|members near|affected members|affected stores|affected region|relevant segment|^members", "S01"),
]
NARROW_RULES = [                        # "narrow segment": the closest segment for the offer, first match wins
    (r"\bchai\b|kulhad|filter coffee", "S15", "chai offer -> S15 chai and filter coffee drinkers"),
    (r"delivery|zepto pass|surge", "S14", "delivery offer -> S14 delivery app orderers"),
    (r"\bapp\b", "S09", "app-order offer -> S09 app and mobile-order heavy"),
    (r"cold coffee|cold brew|frappe", "S12", "cold coffee offer -> S12 cold coffee loyalists"),
    (r"gift", "S11", "gifting offer -> S11 gift voucher buyers"),
    (r".", "S13", "no closer fit -> S13 cross-shoppers"),
]


def _shares():
    segments = by_id(load("reference/company/segments.json"), "segment_id")
    metros = by_id(load("reference/company/metros.json"), "metro")
    regions = by_id(load("reference/company/regions_stores.json"), "region_code")
    total = sum(num(m["active_members"]) for m in metros.values())
    return segments, metros, regions, total


def geo_share(scope, offer_metros):
    """(share 0-1, text). scope is 'metro', 'region' or None (national)."""
    _, metros, regions, total = _shares()
    known = [m for m in offer_metros if m in metros]
    if scope is None or not known:
        return 1.0, "national" if scope is None else "no known metro, national"
    if scope == "metro":
        share = sum(num(metros[m]["active_members"]) for m in known) / total
        return share, f"{share:.0%} of members live in {', '.join(known)}"
    codes = sorted({metros[m]["region_code"] for m in known})
    share = sum(num(regions[c]["share_of_members_pct"]) for c in codes) / 100
    return share, f"{share:.0%} of members are in regions {', '.join(regions[c]['region'] for c in codes)}"


def audience_size(trigger, offer_metros, offer_text=""):
    segments, *_ = _shares()
    text = trigger.get("default_audience") or ""
    low = text.lower()
    if not text or low in {"none", "null"}:
        return {"segment_ids": [], "size": 0, "basis": "trigger names no customer audience"}

    ids, notes = audience_segments(text), []
    for pattern, sid in WORD_SEGMENTS:
        if re.search(pattern, low) and sid not in ids:
            ids.append(sid)
    if "narrow segment" in low:
        sid, why = next((s, w) for p, s, w in NARROW_RULES if re.search(p, offer_text.lower()))
        ids, notes = [sid], [f"'narrow segment' chosen by rule: {why}"]
    if "S01" in ids and len(ids) > 1:
        ids.remove("S01")                                                  # a named segment is narrower than all members
    if not ids:
        return {"segment_ids": [], "size": 0, "basis": f"'{text}' names no member segment (prospects or paid media only)"}

    scope = "metro" if re.search(r"metro|near affected|trade area", low) else ("region" if re.search(r"region|state", low) else None)
    share, where = geo_share(scope, offer_metros)
    members = sum(num(segments[s]["members"]) for s in ids)
    everyone = num(segments["S01"]["members"]) if "S01" in segments else members
    capped = members > everyone
    size = round(min(members, everyone) * share)
    reach = {}
    for channel, field in OPTIN_FIELDS.items():
        opted = sum(num(segments[s]["members"]) * num(segments[s].get(field)) / 100 for s in ids)
        ceiling = everyone * num(segments.get("S01", {}).get(field), 100) / 100
        reach[channel] = round(min(opted, ceiling) * share)
    pct = holdout_pct()
    holdout = math.ceil(size * pct / 100)
    named = " + ".join("{} {} ({:,.0f})".format(s, segments[s]["name"], num(segments[s]["members"])) for s in ids)
    parts = [named, f"x {where}"]
    if len(ids) > 1:
        notes.append("segments overlap, so the sum is an upper bound")
    if capped:
        notes.append("capped at all active members (S01)")
    if "prospect" in low:
        notes.append("non-member prospects are not counted")
    return {"segment_ids": ids, "size": size, "basis": "; ".join([" ".join(parts), *notes]) + f" = {size:,}",
            "reach": reach, "holdout": {"pct": pct, "size": holdout}, "send_size": size - holdout,
            "consent_basis": CONSENT_BASIS}


def costing_size(audience, action, basis="segment"):
    """The audience size the cost formula is given. "segment" is the README formula and the default.
    "reach": the largest opted-in reach among the action's message channels (still an upper bound across channels).
    "reach_less_holdout": that, less the R07 holdout. Both lower every cost, so the business must choose them."""
    if basis == "segment" or not audience.get("reach"):
        return audience["size"]
    used = [c for c in OPTIN_FIELDS if c in (action.get("channels") or "").lower()]
    size = max((audience["reach"][c] for c in used), default=audience["size"])
    if basis == "reach_less_holdout":
        size -= math.ceil(size * audience["holdout"]["pct"] / 100)
    return size


def calendar_sends(calendar, tz):
    """One promotional send per live Roast Republic campaign that uses a message channel: (segment_id, at, campaign_id).
    A lower bound on what members have already received, used to seed the R04 count when the setting is on."""
    out = []
    for c in calendar:
        channels = (c.get("channels") or "").lower()
        if c.get("status") not in LIVE_STATUSES or not any(ch in channels for ch in OPTIN_FIELDS):
            continue
        try:
            day = dt.datetime.strptime(c["start"], "%b %d, %Y").date()
        except (TypeError, ValueError):
            continue
        text = c.get("audience") or ""
        ids = audience_segments(text) or [sid for pattern, sid in WORD_SEGMENTS if re.search(pattern, text.lower())]
        if not ids and re.search(r"all (active )?members", text.lower()):
            ids = ["S01"]
        at = dt.datetime.combine(day, dt.time(10), tz)
        out += [(sid, at, c["campaign_id"]) for sid in ids]
    return out
