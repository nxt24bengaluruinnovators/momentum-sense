"""Step 4: size the audience for a trigger, from the Segments, Regions_Stores and Metros sheets.

audience_size(trigger, offer_metros, offer_text="") -> {"segment_ids", "size", "basis"}

1. Segment ids come from the trigger's default_audience ("S07 and S09 in affected regions").
   Plain-word audiences are mapped by WORD_SEGMENTS; "narrow segment" is chosen from the offer text by NARROW_RULES.
2. Member counts of those segments are summed. Segments overlap (a morning commuter can also be app-heavy),
   so a sum is an upper bound; the basis says so.
3. "in the metro" scales by the offer metros' share of active members (Metros sheet).
   "region" scales by the share of members in the regions of those metros (Regions_Stores sheet).
4. Audiences with no customer target (None, Prospects) give size 0 and say why.
"""
import re
from decision_core import audience_segments, by_id, load, num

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
    size = round(members * share)
    named = " + ".join("{} {} ({:,.0f})".format(s, segments[s]["name"], num(segments[s]["members"])) for s in ids)
    parts = [named, f"x {where}"]
    if len(ids) > 1:
        notes.append("segments overlap, so the sum is an upper bound")
    if "prospect" in low:
        notes.append("non-member prospects are not counted")
    return {"segment_ids": ids, "size": size, "basis": "; ".join([" ".join(parts), *notes]) + f" = {size:,}"}
