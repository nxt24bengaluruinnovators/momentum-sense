"""Turn the @starbucksindia Instagram feed into eval cases, re-dated into the pack's scenario.

Usage:  .venv/bin/python scripts/build_instagram.py
Reads:  raw_data/02 Competitor information and sample signals/Instagram/starbucksindia_business_discovery.json
Writes: data/eval/cases/instagram_starbucks.json   ({"meta", "rows"}; columns follow the pack's Social_Posts sheet)

Why eval and not signals.json: pack signals arrive with an offer_id. These posts do not, and most are not offers,
so they test what the pack cannot: is this post an offer, and which posts describe the same offer (R09).

Re-dating. The real posts run Oct 31 to Dec 10, 2026, so every dated offer in them has ended by the scenario's
"now" (Dec 10, 07:00 IST). Two offers are moved forward, with every date in their captions shifted by CAPTION_SHIFT:
  Reserve Ceramic Mug  "from 5th November"   -> "from 5th December"   (posts Dec 3, 5, 9)
  Red Cup              "21st to 23rd November" -> "21st to 23rd December" (announced Dec 8 and 9)
The Red Cup "day one" recap post cannot move before an offer it says is already running, so it keeps its real
date and text: an expired signal. The one post dated after "now" moves back one day. Everything else keeps its
real date. Each moved post keeps original_posted_at and original_caption; provenance says REAL_REDATED.

draft_label is a first guess by Claude for the human labellers, not gold. Set verified_by_human after checking.
"""
from pathlib import Path
import json, re, datetime as dt

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "raw_data").is_dir())
SRC = ROOT / "raw_data/02 Competitor information and sample signals/Instagram/starbucksindia_business_discovery.json"
OUT = ROOT / "data/eval/cases/instagram_starbucks.json"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime(2026, 12, 10, 7, 0, tzinfo=IST)
CAPTION_SHIFT_DAYS = 30

# shortcode -> (new posted_at in IST or None to keep, [(old caption text, new caption text)], note)
REDATE = {
    "DfQ6kdistIL": ("2026-12-03T08:59:26", [("Coming 5th November", "Coming 5th December")], "Reserve mug teaser, +30 days"),
    "DfWx_EqsWFr": ("2026-12-05T15:38:52", [("from 5th November", "from 5th December")], "Reserve mug launch, +30 days"),
    "DfrHuNXDI6N": ("2026-12-09T13:12:44", [], "Reserve mug reminder; +30 days would pass 'now', so Dec 9"),
    "Df_RNdDu-KL": ("2026-12-08T09:00:05", [("From 21st to 23rd November", "From 21st to 23rd December")],
                    "Red Cup announcement; offer +30 days, posted ahead of it"),
    "DgB2CuQO285": ("2026-12-09T18:00:02", [("From 21st to 23rd November", "From 21st to 23rd December")],
                    "Red Cup announcement; offer +30 days, posted ahead of it"),
    "DgAmdlQMuQy": (None, [], "Red Cup day-one recap; describes the offer as running, so kept at its real date (expired)"),
    "DgwMWp-jIed": ("2026-12-09T09:00:01", [], "Real date is after 'now'; moved back one day"),
}

# Draft labels: kind is offer (a deal or reward), product (launch or collection, no deal) or brand (no offer).
GROUPS = {
    "IG-RESERVE-MUG": ("offer", "Reserve Ceramic Mug for 1,500 Stars, Reserve tier only, from Dec 5, while stocks last",
                       ["DfQ6kdistIL", "DfWx_EqsWFr", "DfrHuNXDI6N"]),
    "IG-RED-CUP": ("offer", "Free reusable Red Cup with any 2 Holiday items, Rewards members, Dec 21 to 23",
                   ["Df_RNdDu-KL", "DgB2CuQO285"]),
    "IG-RED-CUP-NOV": ("offer", "The same Red Cup offer as originally run, Nov 21 to 23: expired",
                       ["DgAmdlQMuQy"]),
    "IG-SIGNATURE-IRISH": ("product", "Baileys-flavoured Signature Irish drinks, no end date; may be part of SB03 (festive menu)",
                           ["Df3i1AzjIH0", "DgsNNf-yCn1", "DgwMWp-jIed"]),
    "IG-HOLIDAY-MENU": ("product", "Toffee nut holiday drink", ["DgjUVXtjHZp"]),
    "IG-CHRISTMAS-BLEND": ("product", "Christmas Blend coffee beans", ["Df6LBPQDHQz"]),
    "IG-HOLIDAY-GIFTING": ("product", "Holiday gifting and merch collection, no deal", ["DgIEpy5jCHJ", "DgPrxtauPjp"]),
    "IG-DIWALI-GIFTING": ("product", "Diwali gifting collection: stale, Diwali was Nov 8",
                          ["DfZADc2jPIU", "DfgbzA5DBd8", "DfjANmjM9tK"]),
}
GROUP_OF = {code: g for g, (_, _, codes) in GROUPS.items() for code in codes}


def shortcode(permalink):
    return permalink.rstrip("/").rsplit("/", 1)[-1]


def main():
    raw = json.loads(SRC.read_text(encoding="utf-8"))
    bd = raw["business_discovery"]
    posts = sorted(bd["media"]["data"], key=lambda m: m["timestamp"])
    assert set(REDATE) | set(GROUP_OF) <= {shortcode(m["permalink"]) for m in posts}, "a shortcode in the tables is not in the feed"
    rows = []
    for i, m in enumerate(posts, 1):
        code = shortcode(m["permalink"])
        real = dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(IST)
        new_at, swaps, note = REDATE.get(code, (None, [], ""))
        caption = m["caption"]
        for old, new in swaps:
            assert caption.count(old) == 1, f"{code}: expected '{old}' once"
            caption = caption.replace(old, new)
        posted = dt.datetime.fromisoformat(new_at).replace(tzinfo=IST) if new_at else real
        assert posted <= NOW, f"{code} is after now"
        tags = re.search(r"\[([^\]]+)\]\s*$", m["caption"])
        group = GROUP_OF.get(code)
        kind, summary, _ = GROUPS[group] if group else ("brand", "No offer or product", [])
        rows.append({
            "post_id": f"IG-SB-{i:02d}",
            "platform": "Instagram",
            "account": "@" + bd["username"],
            "brand": "Starbucks India",
            "posted_at": posted.isoformat(),
            "post_type": {"VIDEO": "reel", "CAROUSEL_ALBUM": "carousel", "IMAGE": "image"}.get(m["media_type"], m["media_type"]),
            "language": "English",
            "caption_or_text": caption,
            "hashtags": [t.strip() for t in tags.group(1).split(",")] if tags else [],
            "media_description": None,
            "poster_id": None,
            "likes_or_reactions": m.get("like_count"),
            "comments": m.get("comments_count"),
            "shares_reposts_or_forwards": None,
            "views": m.get("view_count"),
            "extra": {"ig_media_id": m["id"], "permalink": m["permalink"], "followers_count": bd["followers_count"]},
            "offer_id": None,                                 # unknown on arrival; grouping is what the eval tests
            "provenance": "REAL_REDATED" if (new_at or swaps) else "REAL",
            "original_posted_at": real.isoformat() if new_at else None,
            "original_caption": m["caption"] if swaps else None,
            "redate_note": note or None,
            "age_hours": round((NOW - posted).total_seconds() / 3600, 1),
            "draft_label": {"kind": kind, "offer_group": group, "summary": summary,
                            "labelled_by": "Claude (draft)", "verified_by_human": False, "verified_by": None},
        })
    OUT.parent.mkdir(parents=True, exist_ok=True)
    old = {r["post_id"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))["rows"]} if OUT.exists() else {}
    for r in rows:                                            # keep a person's checked label across reruns
        if old.get(r["post_id"], {}).get("draft_label", {}).get("verified_by_human"):
            r["draft_label"] = old[r["post_id"]]["draft_label"]
    meta = {"source": str(SRC.relative_to(ROOT)), "rows": len(rows), "now": NOW.isoformat(),
            "caption_shift_days": CAPTION_SHIFT_DAYS, "columns_from": "comp_signals:Social_Posts",
            "counts": {k: sum(r["draft_label"]["kind"] == k for r in rows) for k in ("offer", "product", "brand")},
            "redated": sum(r["provenance"] == "REAL_REDATED" for r in rows),
            "note": "Real @starbucksindia posts; some re-dated into the scenario (see redate_note). Labels are drafts."}
    OUT.write_text(json.dumps({"meta": meta, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(rows)} posts -> {OUT.relative_to(ROOT)}  {meta['counts']}  redated={meta['redated']}")


if __name__ == "__main__":
    main()
