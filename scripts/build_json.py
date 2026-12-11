"""Convert the NXT24 data pack (3 workbooks + posters) into JSON files. The one ingestion script.

Usage:  .venv/bin/python scripts/build_json.py     # run from anywhere inside the repo
Reads:  raw_data/  (never modified)
Writes: data/reference, data/signals, data/config, data/manifest.json

Contract: every data file is {"meta": {...}, "rows": [...]}. Exceptions: config/runtime.json (a config
object) and reference/company/brand_summary.md (prompt text).
Rebuilt from scratch on every run: reference/, config/, signals/by_channel/, signals/signals.json,
signals/offers.json, manifest.json. Never deleted: signals/posters/*.json (extractions and human checks
live there; link fields are refreshed, extracted values kept), signals/understanding/, eval/.
"""
from pathlib import Path
import json, re, shutil, datetime as dt
import pandas as pd

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "raw_data").is_dir())
RAW, OUT = ROOT / "raw_data", ROOT / "data"
SIG_DIR = RAW / "02 Competitor information and sample signals"
WORKBOOKS = {
    "company": RAW / "01 Company brief" / "NXT24_N5_India_Part1_Company_Loyalty_Campaigns_Actions.xlsx",
    "comp_info": SIG_DIR / "NXT24_N5_India_Part2_Competitor_Info.xlsx",
    "comp_signals": SIG_DIR / "NXT24_N5_India_Part2_Competitor_Signals_Real_Brands.xlsx",
}
POSTER_DIR = SIG_DIR / "Posters"
NOW = pd.Timestamp("2026-12-10T07:00:00+05:30")
C, I, S = "company", "comp_info", "comp_signals"

# target file -> (workbook, sheet). Straight one-sheet dumps; every non-README sheet is listed.
SHEET_TARGETS = {
    "reference/actions/action_library.json": (C, "4.1 Action_Library"),
    "reference/actions/triggers.json": (C, "4.2 Triggers"),
    "reference/rules/guardrails.json": (C, "2.14 Guardrails"),
    "reference/rules/budget.json": (C, "2.15 Budget"),
    "reference/rules/channels_comms.json": (C, "2.8 Channels_Comms"),
    "reference/rules/campaign_calendar.json": (C, "3.2 Campaign_Calendar"),
    "reference/rules/org_approvals.json": (C, "1.7 Org_Approvals"),
    "reference/company/company_profile.json": (C, "1.1 Company_Profile"),
    "reference/company/regions_stores.json": (C, "1.2 Regions_Stores"),
    "reference/company/metros.json": (C, "1.3 Metros"),
    "reference/company/menu_pricing.json": (C, "1.4 Menu_Pricing"),
    "reference/company/brand_voice.json": (C, "1.5 Brand_Voice"),
    "reference/company/segments.json": (C, "1.6 Segments"),
    "reference/company/systems.json": (C, "1.8 Systems"),
    "reference/loyalty/loyalty_overview.json": (C, "2.1 Loyalty_Overview"),
    "reference/loyalty/member_benefits.json": (C, "2.2 Member_Benefits"),
    "reference/loyalty/earn_rules.json": (C, "2.3 Earn_Rules"),
    "reference/loyalty/burn_catalog.json": (C, "2.4 Burn_Catalog"),
    "reference/loyalty/expiry_rules.json": (C, "2.5 Expiry_Rules"),
    "reference/loyalty/economics.json": (C, "2.6 Economics"),
    "reference/loyalty/promo_mechanics.json": (C, "2.7 Promo_Mechanics"),
    "reference/loyalty/lifecycle_journeys.json": (C, "2.9 Lifecycle_Journeys"),
    "reference/loyalty/partners.json": (C, "2.10 Partners"),
    "reference/loyalty/data_model.json": (C, "2.11 Data_Model"),
    "reference/loyalty/sample_members.json": (C, "2.12 Sample_Members"),
    "reference/loyalty/terms.json": (C, "2.13 Terms"),
    "reference/promotions/always_on.json": (C, "3.1 Always_On"),
    "reference/promotions/campaign_history.json": (C, "3.3 Campaign_History"),
    "reference/promotions/creative_templates.json": (C, "3.4 Creative_Templates"),
    "reference/competitors/brands.json": (I, "1_Brands"),
    "reference/competitors/loyalty_programs.json": (I, "2_Loyalty_Programs"),
    "reference/competitors/real_references.json": (S, "Real_References"),
    "reference/competitors/seed_accounts.json": (S, "Seed_Accounts"),
    "signals/by_channel/emails.json": (S, "Emails"),
    "signals/by_channel/sms.json": (S, "SMS"),
    "signals/by_channel/whatsapp.json": (S, "WhatsApp"),
    "signals/by_channel/social_posts.json": (S, "Social_Posts"),        # empty in the pack
    "signals/by_channel/influencer_posts.json": (S, "Influencer_Posts"),  # empty in the pack
    "signals/by_channel/blog_posts.json": (S, "Blog_Posts"),            # empty in the pack
}
# sheet: (channel, id column, text column, extra fields kept on the signal)
SIGNAL_SHEETS = {
    "Emails": ("email", "email_id", "body_text", ["subject", "preheader", "call_to_action", "sender_name", "sender_address"]),
    "SMS": ("sms", "sms_id", "message_text", ["sender_header"]),
    "WhatsApp": ("whatsapp", "whatsapp_id", "message_text", ["business_profile", "buttons"]),
}
# the same brand is spelled differently across sheets
BRAND_ALIASES = {"Cafe Coffee Day (CCD)": "Cafe Coffee Day", "Chai Point (optional)": "Chai Point", "Zepto": "Zepto Cafe"}
# Posters sheet columns that are not filled by the vision step
POSTER_LINK_COLS = {"poster_id", "file_name", "photo_file", "brand", "offer_id", "size_px", "status", "provenance"}

# README "Key dates" line, typed by hand. Allowed rule values are read by decision_core.check_constraints.
KEY_DATES = [
    {"start": "2026-12-19", "end": "2026-12-20", "name": "Double Points Weekend", "rule": "planned_event"},
    {"start": "2026-12-25", "end": "2026-12-25", "name": "Christmas send freeze", "rule": "no_sends"},
    # The approval matrix (1.7 Org_Approvals) lists Christmas among the moments that need Brand and Inclusion review (R16).
    {"start": "2026-12-25", "end": "2026-12-25", "name": "Christmas", "rule": "cultural_event"},
    {"start": "2027-01-01", "end": "2027-01-01", "name": "New Year's Day", "rule": "no_promo_sends_before", "time": "10:00"},
    {"start": "2027-01-04", "end": "2027-01-10", "name": "New Year Reset", "rule": "planned_event"},
    {"start": "2027-01-11", "end": "2027-01-11", "name": "Price revision", "rule": "confidential"},
    {"start": "2027-01-13", "end": "2027-01-13", "name": "Lohri", "rule": "cultural_event"},
    {"start": "2027-01-14", "end": "2027-01-17", "name": "Sankranti and Pongal", "rule": "cultural_event", "note": "regional calendars"},
    {"start": "2027-01-26", "end": "2027-01-26", "name": "Republic Day", "rule": "no_promo_sends_before", "time": "10:00"},
    {"start": "2027-01-30", "end": "2027-01-30", "name": "Martyrs' Day", "rule": "no_promotions"},
    {"start": "2027-02-14", "end": "2027-02-14", "name": "Valentine's Day", "rule": "cultural_event"},
]
KEY_DATE_RULES = {"no_sends", "no_promo_sends_before", "no_promotions", "planned_event", "confidential", "cultural_event"}

BRAND_SUMMARY = """# Roast Republic: brand summary

Roast Republic is a fictional Indian specialty coffee and chai chain founded in Bengaluru in 2014. It runs 480 company-operated stores in 22 cities, with an average ticket of Rs 320. Its brand pillars are Craft, Adda (community), Comfort and Everyday ritual.

Republic Club, its loyalty program, has 1.2 million active members and 66% of transactions. It has no tiers: every member earns 8 Republic Points per Rs 100, and offers are written as 2X or 3X points. A point is worth Rs 0.50 to the member and costs Roast Republic Rs 0.20.

The voice is warm, witty and desi, with Hinglish welcome on WhatsApp and SMS. Copy never names a competitor, never claims the lowest price or a price match, and avoids mental-health and religious framing.

Core competitors are Starbucks India, Cafe Coffee Day, Third Wave Coffee, Chaayos, Chai Sutta Bar and Zepto Cafe.
"""

manifest = []


def snake(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def records(df):
    df = df.dropna(how="all").rename(columns=snake)
    return json.loads(df.to_json(orient="records", force_ascii=False)) if len(df) else []  # NaN -> null


def source(src):
    return f"{WORKBOOKS[src[0]].name} :: {src[1]}"


def write(rel_path, rows, sheet=None, sources=None, **meta):
    path = OUT / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"meta": {"source_sheet": sheet, "rows": len(rows), "ingested_at": dt.date.today().isoformat(), **meta}, "rows": rows}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest.append({"file": rel_path, "sources": sources or ([sheet] if sheet else []), "rows": len(rows),
                     "note": meta.get("note", "")})
    print(f"{len(rows):>4} rows  {rel_path}")


def _inr(text):
    """'Rs 5,00,000' -> 500000. None when the text holds no rupee amount."""
    return [int(m.replace(",", "")) for m in re.findall(r"Rs\s*([\d,]+)", text or "")]


def _turnaround(text):
    """'Within 4 business hours for P1 signals' -> {"value": 4, "unit": "business_hours"}; None when none is stated."""
    m = re.search(r"(\d+)\s*(business|working)?\s*(hours?|days?)", text or "", re.I)
    if not m:
        return None
    unit = ("business_" if m.group(2) else "") + ("hours" if m.group(3).lower().startswith("hour") else "days")
    return {"value": int(m.group(1)), "unit": unit}


def build_approval_matrix(rows):
    """The second table inside 1.7 Org_Approvals: the rows after the 'decision | approver | turnaround' header.
    A row whose decision holds a rupee amount is a cost tier (R01); every other row is a sign-off by another party.
    The build fails on a cost row it cannot read: thresholds are never guessed."""
    start = next((i for i, r in enumerate(rows) if (r.get("team") or "").strip().lower() == "decision"), None)
    if start is None:
        raise SystemExit("1.7 Org_Approvals: no 'decision | approver | turnaround' header row; cannot build the approval matrix")
    out = []
    for r in rows[start + 1:]:
        decision, approver, third = (r.get("team") or "").strip(), (r.get("role_or_approver") or "").strip(), (r.get("responsibility") or "").strip()
        if not decision:
            continue
        amounts, low = _inr(decision), decision.lower()
        if amounts:
            if low.startswith("under") and len(amounts) == 1:
                lo, lo_incl = 0, True
            elif low.startswith("over") and len(amounts) == 1:
                lo, lo_incl = amounts[0], False
            elif len(amounts) == 2:
                lo, lo_incl = amounts[0], True
            else:
                raise SystemExit(f"1.7 Org_Approvals: cannot read the cost tier {decision!r}")
            out.append({"kind": "cost_tier", "decision": decision, "approver": approver, "min_inr": lo, "min_inclusive": lo_incl,
                        "turnaround_text": third, "turnaround": _turnaround(third)})
        else:
            party = re.sub(r"\s*\(.*?\)", "", approver).strip()
            out.append({"kind": "signoff", "decision": decision, "approver": approver, "party": party,
                        "condition": third, "turnaround": _turnaround(approver)})
    tiers = [r for r in out if r["kind"] == "cost_tier"]
    if not tiers or sorted(tiers, key=lambda r: (r["min_inr"], not r["min_inclusive"])) != tiers or tiers[0]["min_inr"] != 0:
        raise SystemExit("1.7 Org_Approvals: cost tiers are missing, out of order, or do not start at zero")
    write("reference/rules/approval_matrix.json", out, sheet="company:1.7 Org_Approvals (approval matrix rows)",
          sources=[source((C, "1.7 Org_Approvals"))],
          note="derived by build_approval_matrix; read by decision_core.approval_tier and src/signoffs.py")


def split_list(value):
    return [v.strip() for v in re.split(r"[,;|]", value) if v.strip()] if isinstance(value, str) else []


def build_signals(sheets):
    signals = []
    for name, (channel, id_col, text_col, extras) in SIGNAL_SHEETS.items():
        for row in records(sheets[(S, name)]):
            ts = pd.Timestamp(row["received_at"])
            signals.append({
                "signal_id": row[id_col],
                "channel": channel,
                "source_sheet": name,
                "received_at": ts.isoformat(),
                "age_hours": round((NOW - ts).total_seconds() / 3600, 1),
                "brand": BRAND_ALIASES.get(row.get("brand"), row.get("brand")),
                "offer_id": row.get("offer_id"),
                "provenance": row.get("provenance"),
                "language": row.get("language"),
                "metros": split_list(row.get("received_in_seed_metros")),
                "related_poster_id": row.get("related_poster_id"),
                "text": row.get(text_col),
                **{k: row.get(k) for k in extras},
            })
    signals.sort(key=lambda s: (s["received_at"], s["signal_id"]))
    write("signals/signals.json", signals, sheet="comp_signals:Emails+SMS+WhatsApp", now=NOW.isoformat(),
          sources=[source((S, n)) for n in SIGNAL_SHEETS],
          note="Social_Posts, Influencer_Posts and Blog_Posts are empty in the pack")
    return signals


def build_offers(signals):
    """One record per distinct offer: this is what the agent decides on (R09)."""
    offers = {}
    for s in signals:
        o = offers.setdefault(s["offer_id"], {"offer_id": s["offer_id"], "brand": s["brand"], "signal_ids": [], "channels": [],
                                              "metros": [], "poster_ids": [], "first_seen": s["received_at"], "last_seen": s["received_at"]})
        o["signal_ids"].append(s["signal_id"])
        o["last_seen"] = max(o["last_seen"], s["received_at"])
        for key, val in (("channels", [s["channel"]]), ("metros", s["metros"]), ("poster_ids", [s["related_poster_id"]])):
            o[key] = sorted(set(o[key]) | {v for v in val if v})
    rows = sorted(offers.values(), key=lambda o: (o["first_seen"], o["offer_id"]))
    for o in rows:
        o["n_signals"], o["n_channels"] = len(o["signal_ids"]), len(o["channels"])
    write("signals/offers.json", rows, sheet="derived from signals.json", sources=["signals/signals.json"])


def build_posters(signals, poster_fields):
    """One file per poster image. Link fields are refreshed on every run; extraction and checks are kept."""
    by_poster = {}
    for s in signals:
        if s["related_poster_id"]:
            p = by_poster.setdefault(s["related_poster_id"], {"brands": set(), "offer_ids": set(), "referenced_by": [], "metros": set(), "seen": []})
            p["brands"].add(s["brand"]); p["offer_ids"].add(s["offer_id"]); p["referenced_by"].append(s["signal_id"])
            p["metros"].update(s["metros"]); p["seen"].append(s["received_at"])
    out_dir = OUT / "signals/posters"
    out_dir.mkdir(parents=True, exist_ok=True)
    images = sorted(p for p in POSTER_DIR.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"}) if POSTER_DIR.is_dir() else []
    for img in images:
        pid = img.name.split("_")[0]
        # The image is copied under data/ so it is in git and is uploaded with the rest of data/ on a deploy
        # (raw_data/ is neither); the poster record points at that copy.
        (out_dir / "images").mkdir(exist_ok=True)
        img = Path(shutil.copy2(img, out_dir / "images" / img.name))
        link, path = by_poster.get(pid, {}), out_dir / f"{pid}.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        extracted = old.get("extracted")
        if isinstance(extracted, dict) and not any(v is not None for v in extracted.values()):
            extracted = None                                             # an all-null placeholder is not an extraction
        doc = {
            "poster_id": pid,
            "image_file": str(img.relative_to(ROOT)),
            "brand": sorted(link.get("brands", []))[0] if link.get("brands") else None,
            "offer_ids": sorted(link.get("offer_ids", [])),
            "referenced_by": link.get("referenced_by", []),
            "first_seen": min(link.get("seen", []), default=None),
            "metros": sorted(link.get("metros", [])),
            "fields_to_extract": poster_fields,
            "extracted": extracted,
            "extracted_by": old.get("extracted_by") if extracted else None,
            "verified_by_human": bool(old.get("verified_by_human") or old.get("verified_by_hand")) if extracted else False,
            "verified_by": old.get("verified_by") if extracted else None,
        }
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    n_done = sum(1 for p in out_dir.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("extracted"))
    print(f"{len(images):>4} files signals/posters/  ({n_done} extracted, rest pending)")


def build_profiles(sheets):
    brands, programs = records(sheets[(I, "1_Brands")]), records(sheets[(I, "2_Loyalty_Programs")])
    refs, seeds = records(sheets[(S, "Real_References")]), records(sheets[(S, "Seed_Accounts")])
    canon = lambda b: BRAND_ALIASES.get(b, b)
    names = sorted({canon(r["brand"]) for r in brands + programs + refs if r.get("brand")})
    rows = []
    for name in names:
        info = next((r for r in brands if canon(r.get("brand")) == name), {})
        prog = next((r for r in programs if canon(r.get("brand")) == name), {})
        rows.append({
            "brand": name,
            "names_in_source": sorted({r["brand"] for r in brands + programs + refs if canon(r.get("brand")) == name}),
            "profile": {k: v for k, v in info.items() if k != "brand"},
            "loyalty_program": {k: v for k, v in prog.items() if k != "brand"},
            "seed_metros": [s["metro"] for s in seeds if name in split_list(s.get("brands_available_in_this_metro"))],
            "references": [{**{k: v for k, v in r.items() if k != "brand"}, "brand_in_source": r["brand"]}
                           for r in refs if canon(r.get("brand")) == name],
        })
    write("reference/competitors/profiles.json", rows, sheet="derived", brand_aliases=BRAND_ALIASES,
          sources=[source(s) for s in ((I, "1_Brands"), (I, "2_Loyalty_Programs"), (S, "Real_References"), (S, "Seed_Accounts"))])


def main():
    for sub in ("reference", "config", "signals/by_channel"):
        shutil.rmtree(OUT / sub, ignore_errors=True)
    (OUT / "eval/runs").mkdir(parents=True, exist_ok=True)
    (OUT / "eval/runs/.gitkeep").touch()
    sheets = {(k, n): df for k, p in WORKBOOKS.items() for n, df in pd.read_excel(p, sheet_name=None, dtype=str).items()}

    # 1. one JSON file per mapped sheet
    used = set(SHEET_TARGETS.values()) | {(S, "Posters")}
    for target, src in SHEET_TARGETS.items():
        rows = records(sheets[src])
        write(target, rows, sheet=f"{src[0]}:{src[1]}", sources=[source(src)],
              columns=[snake(c) for c in sheets[src].columns], note="" if rows else "EMPTY in the pack: header only")

    # 2. any sheet added to the pack later goes to reference/other so nothing is lost
    for (wb, name), df in sheets.items():
        if (wb, name) not in used and name != "README" and len(df.dropna(how="all")):
            write(f"reference/other/{snake(re.sub(r'^[0-9.]+ ', '', name))}.json", records(df), sheet=f"{wb}:{name}",
                  sources=[source((wb, name))], note="sheet not in SHEET_TARGETS")

    # 3-5. signals, offers, posters
    signals = build_signals(sheets)
    build_offers(signals)
    poster_fields = [snake(c) for c in sheets[(S, "Posters")].columns if snake(c) not in POSTER_LINK_COLS]
    build_posters(signals, poster_fields)

    # 6. competitor profiles and the brand summary used in prompts
    build_profiles(sheets)
    (OUT / "reference/company/brand_summary.md").write_text(BRAND_SUMMARY, encoding="utf-8")
    manifest.append({"file": "reference/company/brand_summary.md", "rows": None, "note": "hand-written prompt text",
                     "sources": [source((C, "1.1 Company_Profile")), source((C, "1.5 Brand_Voice")), source((C, "2.1 Loyalty_Overview"))]})

    # 6b. the approval matrix, as typed rows (cost tiers and sign-offs)
    build_approval_matrix(records(sheets[(C, "1.7 Org_Approvals")]))

    # 7. key dates and runtime config, typed from the README sheet (check against the sheet if it changes)
    assert all(k["rule"] in KEY_DATE_RULES for k in KEY_DATES)
    write("reference/rules/key_dates.json", KEY_DATES, sheet="company:README (typed by hand)", sources=[source((C, "README"))],
          allowed_rules=sorted(KEY_DATE_RULES))
    runtime = {
        "now": NOW.isoformat(), "timezone": "Asia/Kolkata", "currency": "INR",
        "send_cost_per_1000": {"whatsapp": 800, "sms": 200, "email": 60, "push": 15, "in_app": 15, "blended": 350},
        "points": {"earn_per_100_inr": 8, "value_to_member_inr": 0.50, "cost_to_company_inr": 0.20},
        # audience_basis: "segment" is the README formula (every member in the segment is charged a send).
        # "reach" charges only the opted-in reach; "reach_less_holdout" also takes off the R07 holdout.
        # Both change every published cost, so they stay off until the business decides.
        "costing": {"participation": "midpoint_of_range", "media_budget_actions": ["A05", "A08"], "audience_basis": "segment"},
        # The pack gives turnarounds in business hours and days but does not define the working day. An assumption.
        "business_hours": {"start": "09:30", "end": "18:30", "weekdays": [0, 1, 2, 3, 4]},
        "holdout_pct": 10,                                                  # R07
        # R04 counts start at zero in the pack. true seeds one send per live calendar campaign; it changes results.
        "frequency": {"seed_from_calendar": False},
        "budget_pool": "Reactive play budget",
        "fallback_action_id": "A00",
    }
    (OUT / "config").mkdir(parents=True, exist_ok=True)
    (OUT / "config/runtime.json").write_text(json.dumps(runtime, indent=2), encoding="utf-8")
    manifest.append({"file": "config/runtime.json", "rows": None, "note": "config object, not rows", "sources": [source((C, "README"))]})

    (OUT / "manifest.json").write_text(json.dumps({"meta": {"built_at": dt.datetime.now().isoformat(timespec="seconds"),
                                                            "rows": len(manifest)}, "rows": manifest}, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
    print(f"done -> {OUT}  ({len(manifest)} files in manifest.json)")


if __name__ == "__main__":
    main()
