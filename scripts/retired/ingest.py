"""Split the NXT24 N5 data pack (raw_data/) into the Momentum Sense data layout (data/).

Each sheet becomes one JSON file that records which workbook and sheet it came from.
A few files are derived (signals.json, posters/, profiles.json, key_dates.json,
runtime.json, brand_summary.md). data/manifest.json lists every output and its sources.

Run from the repo root:  .venv/bin/python scripts/ingest.py
The script rebuilds data/reference, data/signals and data/config from scratch.
data/eval is left alone.
"""

import json
import re
import shutil
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw_data"
OUT = ROOT / "data"

WB = {
    "company": RAW / "01 Company brief" / "NXT24_N5_India_Part1_Company_Loyalty_Campaigns_Actions.xlsx",
    "comp_info": RAW / "02 Competitor information and sample signals" / "NXT24_N5_India_Part2_Competitor_Info.xlsx",
    "comp_signals": RAW / "02 Competitor information and sample signals" / "NXT24_N5_India_Part2_Competitor_Signals_Real_Brands.xlsx",
}
POSTER_DIR = RAW / "02 Competitor information and sample signals" / "Posters"

C, I, S = "company", "comp_info", "comp_signals"

# target file (under data/) -> (workbook, sheet). One sheet per file.
SHEET_FILES = {
    # the layout you asked for
    "reference/actions/action_library.json": (C, "4.1 Action_Library"),
    "reference/actions/triggers.json": (C, "4.2 Triggers"),
    "reference/rules/guardrails.json": (C, "2.14 Guardrails"),
    "reference/rules/budget.json": (C, "2.15 Budget"),
    "reference/rules/channels_comms.json": (C, "2.8 Channels_Comms"),
    "reference/rules/campaign_calendar.json": (C, "3.2 Campaign_Calendar"),
    "reference/rules/org_approvals.json": (C, "1.7 Org_Approvals"),
    "reference/company/segments.json": (C, "1.6 Segments"),
    "reference/company/regions_stores.json": (C, "1.2 Regions_Stores"),
    "reference/company/menu_pricing.json": (C, "1.4 Menu_Pricing"),
    "reference/company/brand_voice.json": (C, "1.5 Brand_Voice"),
    "reference/loyalty/economics.json": (C, "2.6 Economics"),
    "reference/promotions/always_on.json": (C, "3.1 Always_On"),
    "reference/promotions/campaign_history.json": (C, "3.3 Campaign_History"),
    "reference/promotions/creative_templates.json": (C, "3.4 Creative_Templates"),
    "reference/competitors/real_references.json": (S, "Real_References"),
    "signals/by_channel/emails.json": (S, "Emails"),
    "signals/by_channel/sms.json": (S, "SMS"),
    "signals/by_channel/whatsapp.json": (S, "WhatsApp"),
    "signals/by_channel/social_posts.json": (S, "Social_Posts"),  # empty in the pack
    "signals/by_channel/influencer_posts.json": (S, "Influencer_Posts"),  # empty in the pack
    "signals/by_channel/blog_posts.json": (S, "Blog_Posts"),  # empty in the pack
    # sheets that had no place in the layout: added so no sheet is lost
    "reference/company/company_profile.json": (C, "1.1 Company_Profile"),
    "reference/company/metros.json": (C, "1.3 Metros"),
    "reference/company/systems.json": (C, "1.8 Systems"),
    "reference/loyalty/overview.json": (C, "2.1 Loyalty_Overview"),
    "reference/loyalty/member_benefits.json": (C, "2.2 Member_Benefits"),
    "reference/loyalty/earn_rules.json": (C, "2.3 Earn_Rules"),
    "reference/loyalty/burn_catalog.json": (C, "2.4 Burn_Catalog"),
    "reference/loyalty/expiry_rules.json": (C, "2.5 Expiry_Rules"),
    "reference/loyalty/promo_mechanics.json": (C, "2.7 Promo_Mechanics"),
    "reference/loyalty/lifecycle_journeys.json": (C, "2.9 Lifecycle_Journeys"),
    "reference/loyalty/partners.json": (C, "2.10 Partners"),
    "reference/loyalty/data_model.json": (C, "2.11 Data_Model"),
    "reference/loyalty/sample_members.json": (C, "2.12 Sample_Members"),
    "reference/loyalty/terms.json": (C, "2.13 Terms"),
    "reference/competitors/brands.json": (I, "1_Brands"),
    "reference/competitors/loyalty_programs.json": (I, "2_Loyalty_Programs"),
    "reference/competitors/seed_accounts.json": (S, "Seed_Accounts"),
}

# channel sheets that feed signals.json: sheet -> (channel, id column, timestamp column)
SIGNAL_SHEETS = {
    "Emails": ("email", "email_id", "received_at"),
    "SMS": ("sms", "sms_id", "received_at"),
    "WhatsApp": ("whatsapp", "whatsapp_id", "received_at"),
    "Social_Posts": ("social", "post_id", "posted_at"),
    "Influencer_Posts": ("influencer", "post_id", "posted_at"),
    "Blog_Posts": ("blog", "blog_id", "published_at"),
}

# brand names differ between sheets; profiles.json and signals.json use the name on the left
BRAND_ALIASES = {
    "Cafe Coffee Day (CCD)": "Cafe Coffee Day",
    "Chai Point (optional)": "Chai Point",
    "Zepto": "Zepto Cafe",  # RR09 and RR10 are about the parent; Zepto Pass is Zepto Cafe's program
}

NOW = "2026-12-10T07:00:00+05:30"

manifest = []


# ---------------------------------------------------------------- helpers

def read_sheet(wb, sheet):
    df = pd.read_excel(WB[wb], sheet_name=sheet, dtype=str).dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def to_number(value):
    """'10000000' -> 10000000, '27.5' -> 27.5, anything else unchanged."""
    if value is None:
        return None
    try:
        f = float(value.replace(",", "")) if re.fullmatch(r"-?[\d,]*\.?\d+", value) else None
    except ValueError:
        f = None
    if f is None:
        return value
    return int(f) if f.is_integer() else f


def records(df):
    """DataFrame -> list of dicts: NaN to null, numeric text to numbers, id columns kept as text."""
    out = []
    for row in df.to_dict(orient="records"):
        clean = {}
        for k, v in row.items():
            if v is None or (isinstance(v, float) and pd.isna(v)):
                clean[k] = None
            elif k.endswith("_id") or k.endswith("_ids") or k.endswith("_template_id"):
                clean[k] = v.strip()
            else:
                clean[k] = to_number(v.strip())
        out.append(clean)
    return out


def split_list(value):
    return [x.strip() for x in re.split(r"[,|]", value) if x.strip()] if value else []


def write_json(rel, payload, sources, rows=None, note=""):
    path = OUT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    manifest.append({"file": rel, "sources": sources, "rows": rows, "note": note})


def src(wb, sheet):
    return f"{WB[wb].name} :: {sheet}"


# ---------------------------------------------------------------- 1. one file per sheet

def write_sheet_files():
    for rel, (wb, sheet) in SHEET_FILES.items():
        df = read_sheet(wb, sheet)
        rows = records(df)
        payload = {
            "source": {"workbook": WB[wb].name, "sheet": sheet},
            "columns": list(df.columns),
            "rows": rows,
        }
        write_json(rel, payload, [src(wb, sheet)], len(rows), "EMPTY in the pack: header only" if not rows else "")


# ---------------------------------------------------------------- 2. signals.json (all channels, one format)

TEXT_FIELDS = ["body_text", "message_text", "caption_or_text", "caption_or_transcript"]
TITLE_FIELDS = ["subject", "title"]
COMMON = {"brand", "language", "offer_id", "provenance", "related_poster_id", "poster_id",
          "received_in_seed_metros", "call_to_action"}


def build_signals():
    signals = []
    for sheet, (channel, id_col, ts_col) in SIGNAL_SHEETS.items():
        for row in records(read_sheet(S, sheet)):
            title = next((row[f] for f in TITLE_FIELDS if row.get(f)), None)
            text = next((row[f] for f in TEXT_FIELDS if row.get(f)), None)
            used = {id_col, ts_col, *TITLE_FIELDS, *TEXT_FIELDS, *COMMON}
            brand = row.get("brand")
            signals.append({
                "signal_id": row[id_col],
                "channel": channel,
                "source_sheet": sheet,
                "brand": BRAND_ALIASES.get(brand, brand),
                "observed_at": pd.Timestamp(row[ts_col]).isoformat() if row.get(ts_col) else None,
                "title": title,
                "text": text,
                "call_to_action": row.get("call_to_action"),
                "language": row.get("language"),
                "metros": split_list(row.get("received_in_seed_metros")),
                "offer_id": row.get("offer_id"),
                "poster_id": row.get("related_poster_id") or row.get("poster_id"),
                "provenance": row.get("provenance"),
                "channel_fields": {k: v for k, v in row.items() if k not in used},
            })
    signals.sort(key=lambda s: (s["observed_at"] or "", s["signal_id"]))

    # same offer on several channels = corroboration (rule R09, +1 point in evidence scoring)
    by_offer = {}
    for s in signals:
        if s["offer_id"]:
            by_offer.setdefault(s["offer_id"], []).append(s)
    for s in signals:
        group = by_offer.get(s["offer_id"], [s])
        s["corroborating_signal_ids"] = [g["signal_id"] for g in group if g is not s]
        s["channels_seen"] = sorted({g["channel"] for g in group})

    sheets_used = [src(S, n) for n in SIGNAL_SHEETS]
    write_json("signals/signals.json",
               {"generated_from": sheets_used, "as_of": NOW, "count": len(signals), "signals": signals},
               sheets_used, len(signals), "Emails, SMS and WhatsApp hold all rows; the other channel sheets are empty")
    return signals


# ---------------------------------------------------------------- 3. one JSON per poster

def build_posters(signals):
    sheet = read_sheet(S, "Posters")
    meta = {r["poster_id"]: r for r in records(sheet)}
    extract_fields = [c for c in sheet.columns if c not in {"poster_id", "file_name", "photo_file"}]
    images = {p.name.split("_")[0]: p for p in sorted(POSTER_DIR.glob("*.jpg"))}

    for pid, image in images.items():
        linked = [s for s in signals if s["poster_id"] == pid]
        row = meta.get(pid, {})
        payload = {
            "poster_id": pid,
            "image_file": str(image.relative_to(ROOT)),
            "brand": sorted({s["brand"] for s in linked})[0] if linked else row.get("brand"),
            "offer_ids": sorted({s["offer_id"] for s in linked if s["offer_id"]}),
            "referenced_by": [s["signal_id"] for s in linked],
            "first_seen": min((s["observed_at"] for s in linked), default=None),
            "metros": sorted({m for s in linked for m in s["metros"]}),
            # Posters sheet columns; filled by the vision step, then checked by hand
            "extracted": {f: row.get(f) for f in extract_fields},
            "extraction_status": "from_sheet" if row else "pending_vision",
            "verified_by_hand": False,
        }
        write_json(f"signals/posters/{pid}.json", payload,
                   [src(S, "Posters"), *(src(S, s["source_sheet"]) for s in linked[:1])],
                   1, "Posters sheet is empty: brand and offer come from the messages that link to this poster")


# ---------------------------------------------------------------- 4. competitor profiles

def build_profiles():
    brands = records(read_sheet(I, "1_Brands"))
    programs = records(read_sheet(I, "2_Loyalty_Programs"))
    refs = records(read_sheet(S, "Real_References"))
    seeds = records(read_sheet(S, "Seed_Accounts"))

    canon = lambda b: BRAND_ALIASES.get(b, b)
    names = sorted({canon(r["brand"]) for r in brands + programs + refs})
    profiles = []
    for name in names:
        info = next((r for r in brands if canon(r["brand"]) == name), {})
        prog = next((r for r in programs if canon(r["brand"]) == name), {})
        profiles.append({
            "brand": name,
            "names_in_source": sorted({r["brand"] for r in brands + programs + refs if canon(r["brand"]) == name}),
            "profile": {k: v for k, v in info.items() if k != "brand"},
            "loyalty_program_name": prog.get("program_name"),
            "seed_metros": [s["metro"] for s in seeds if name in split_list(s["brands_available_in_this_metro"])],
            "references": [{k: v for k, v in r.items() if k != "brand"} | {"brand_in_source": r["brand"]}
                           for r in refs if canon(r["brand"]) == name],
        })
    write_json("reference/competitors/profiles.json", {"brand_aliases": BRAND_ALIASES, "profiles": profiles},
               [src(I, "1_Brands"), src(I, "2_Loyalty_Programs"), src(S, "Real_References"), src(S, "Seed_Accounts")],
               len(profiles))


# ---------------------------------------------------------------- 5. key dates (README sheet, transcribed)

KEY_DATES = [
    {"start": "2026-12-19", "end": "2026-12-20", "name": "Double Points Weekend", "type": "baseline_promotion",
     "rule_refs": ["R29"], "note": "Reactive plays must not overlap its audience and window"},
    {"start": "2026-12-25", "end": "2026-12-25", "name": "Christmas send freeze", "type": "send_freeze",
     "rule_refs": ["R06"], "note": "No promotional sends all day"},
    {"start": "2027-01-01", "end": "2027-01-01", "name": "New Year's Day", "type": "send_restriction",
     "rule_refs": ["R06"], "note": "No promotional sends before 10am IST"},
    {"start": "2027-01-04", "end": "2027-01-10", "name": "New Year Reset", "type": "baseline_promotion",
     "rule_refs": ["R29"], "note": ""},
    {"start": "2027-01-11", "end": "2027-01-11", "name": "Price revision", "type": "confidential",
     "rule_refs": ["R17"], "note": "Confidential; never reference prices, freezes or matching"},
    {"start": "2027-01-13", "end": "2027-01-13", "name": "Lohri", "type": "cultural_moment",
     "rule_refs": ["R16"], "note": "Brand and Inclusion review"},
    {"start": "2027-01-14", "end": "2027-01-17", "name": "Makar Sankranti and Pongal", "type": "cultural_moment",
     "rule_refs": ["R16"], "note": "Dates follow regional calendars; verify"},
    {"start": "2027-01-26", "end": "2027-01-26", "name": "Republic Day", "type": "send_restriction",
     "rule_refs": ["R06", "R34"], "note": "No promotional sends before 10am IST; tricolour palette only"},
    {"start": "2027-01-30", "end": "2027-01-30", "name": "Martyrs' Day", "type": "no_promotions",
     "rule_refs": ["R15"], "note": "Day of remembrance"},
    {"start": "2027-02-14", "end": "2027-02-14", "name": "Valentine's Day", "type": "cultural_moment",
     "rule_refs": [], "note": ""},
]


def build_key_dates():
    write_json("reference/rules/key_dates.json",
               {"source": {"workbook": WB[C].name, "sheet": "README", "line": "Key dates"}, "dates": KEY_DATES},
               [src(C, "README")], len(KEY_DATES), "Transcribed by hand from the README key-dates line; rule ids from 2.14 Guardrails")


# ---------------------------------------------------------------- 6. runtime config

RUNTIME = {
    "now": NOW,
    "timezone": "Asia/Kolkata",
    "currency": "INR",
    "evidence_scoring": {
        "note": "Starting values from the plan; tune against Campaign_History",
        "freshness_points": [
            {"max_age_days": 14, "points": 3},
            {"max_age_days": 60, "points": 2},
            {"max_age_days": 365, "points": 1},
            {"max_age_days": None, "points": 0, "note": "over a year, or undated"},
        ],
        "source_strength_points": {"competitor_own_channel": 3, "established_press": 2,
                                   "third_party_listing": 1, "unknown": 0},
        "multi_channel_bonus": 1,
        "thresholds": {"strong_min": 5, "moderate_min": 3, "weak_max": 2},
        "moderate_flag": "verify before spending",
    },
    "budget": {"reserve_pct": 20, "monthly_reactive_budget_inr": 10000000},
    "costing": {
        "formula": "fixed + audience * send_cost_per_1000 / 1000 + audience * participation_mid * reward_cost + media (A05, A08 only)",
        "participation": "midpoint of low and high",
        "send_cost_per_1000_inr": {"blended": 350, "whatsapp": 800, "sms": 200, "push": 15, "email": 60, "in_app": 15},
        "point_cost_inr": 0.20,
        "point_face_value_inr": 0.50,
    },
    "agent": {"max_constraint_retries": 3, "fallback_action_id": "A00"},
    "sources": ["README sheet", "2.14 Guardrails (R02, R22, R23)", "Momentum Sense plan and architecture.md"],
}


def build_runtime():
    write_json("config/runtime.json", RUNTIME, [src(C, "README"), src(C, "2.14 Guardrails"), "Momentum Sense plan and architecture.md"])


# ---------------------------------------------------------------- 7. brand summary for the prompt

BRAND_SUMMARY = """# Roast Republic: brand summary

Roast Republic is a fictional Indian specialty coffee and chai chain founded in Bengaluru in 2014. It runs 480 company-operated stores in 22 cities, with an average ticket of Rs 320. Its brand pillars are Craft, Adda (community), Comfort and Everyday ritual.

Republic Club, its loyalty program, has 1.2 million active members and 66% of transactions. It has no tiers: every member earns 8 Republic Points per Rs 100, and offers are written as 2X or 3X points. A point is worth Rs 0.50 to the member and costs Roast Republic Rs 0.20.

The voice is warm, witty and desi, with Hinglish welcome on WhatsApp and SMS. Copy never names a competitor, never claims the lowest price or a price match, and avoids mental-health and religious framing.

Core competitors are Starbucks India, Cafe Coffee Day, Third Wave Coffee, Chaayos, Chai Sutta Bar and Zepto Cafe.
"""


def build_brand_summary():
    path = OUT / "reference/company/brand_summary.md"
    path.write_text(BRAND_SUMMARY, encoding="utf-8")
    manifest.append({"file": "reference/company/brand_summary.md",
                     "sources": [src(C, "1.1 Company_Profile"), src(C, "1.5 Brand_Voice"), src(C, "2.1 Loyalty_Overview")],
                     "rows": None, "note": f"Hand-written, {len(BRAND_SUMMARY.split())} words"})


# ---------------------------------------------------------------- main

def main():
    for sub in ["reference", "signals", "config"]:
        shutil.rmtree(OUT / sub, ignore_errors=True)
    (OUT / "eval" / "runs").mkdir(parents=True, exist_ok=True)
    (OUT / "eval" / "runs" / ".gitkeep").touch()

    write_sheet_files()
    signals = build_signals()
    build_posters(signals)
    build_profiles()
    build_key_dates()
    build_runtime()
    build_brand_summary()

    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(manifest)} files under {OUT.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
