"""Simulated signals, so the demo shows more of the playbook than the sample pack reaches.

The sample pack's 31 offers only ever lead to five plays, and most end in "do nothing". This script adds a small set
of SIMULATED signals that match other triggers (a loyalty launch, a store opening, a weather alert, a lapsing cohort,
a partner promotion, a spoofed message ...), and can then run the agent and record simulated approvals and rejections
so the inbox, the audit log and the override rate have something to show.

Only the INPUT is simulated: the competitor messages. The agent's output is not. This script writes no reading of an
offer; the model reads the simulated messages like any others (src/understand_offer.py), and the decision follows from
that reading. The "reading" kept beside each offer below is only what the message was written to trigger, printed by
--expect so a different answer from the model is noticed, never stored as the agent's answer.

What it writes is marked: offer ids start with SIM-, signals carry provenance SIMULATED, and the sample approvals are
recorded under the role that decided, with no person named.

  .venv/bin/python scripts/simulate_signals.py --data            # add the simulated rows under data/signals (repeatable)
  .venv/bin/python scripts/simulate_signals.py --remove          # take them out again
  .venv/bin/python src/understand_offer.py SIM-CH-01 ...         # the model reads them (needs a model key; costs a little)
  .venv/bin/python scripts/simulate_signals.py --expect          # what the model read against what each was written to trigger
  .venv/bin/python scripts/simulate_signals.py --run             # run the agent on every offer with no decision, then
                                                                 # record the simulated approvals and rejections
  .venv/bin/python scripts/simulate_signals.py --run --folder /tmp/try    # the same against a scratch state folder
"""
from pathlib import Path
import argparse, datetime as dt, json, sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from decision_core import DATA  # noqa: E402

NOW = dt.datetime.fromisoformat(json.loads((DATA / "config/runtime.json").read_text())["now"])


def reading(offer_id, summary, mechanic, trigger_id, trigger_reason, relevance, why, start=None, end=None, metros=(),
            condition_fields=None, next_step=None, **extra):
    return {"offer_id": offer_id, "summary": summary, "mechanic": mechanic,
            "terms": {"multiplier": None, "discount_pct": None, "discount_inr": None, "price_inr": None, "free_item": None,
                      "min_spend_inr": None, "exclusions": []},
            "offer_start": start, "offer_end": end, "metros": list(metros), "conflict": {"found": False, "fields": [], "detail": ""},
            "trigger_id": trigger_id, "trigger_reason": trigger_reason, "condition_fields": condition_fields or {},
            "covered_by_campaign_id": None, "relevance": {"level": relevance, "reason": why}, "alert": None,
            "optin_deadline": None, "confirmed_at": None, "next_step": next_step, **extra}


# offer_id, brand, [(channel, hours before now, subject, text)], metros, reading
SIMULATED = [
    ("SIM-CH-01", "Chaayos", [
        ("email", 20, "Introducing Chaayos Circle", "Chaayos Circle is here. Earn 1 Leaf for every Rs 20 you spend and get a free chai at 50 Leaves. Join free in the Chaayos app from December 15. Launch bonus: 25 Leaves on your first order. T&C apply."),
        ("whatsapp", 18, None, "Chaayos Circle launches Dec 15! Earn Leaves on every order, free chai at 50 Leaves. Join in the app. Reply STOP to opt out."),
     ], ["Delhi NCR", "Mumbai", "Bengaluru", "Pune"],
     dict(summary="Chaayos launches a loyalty program, Chaayos Circle, on December 15 with a free chai at 50 Leaves and a 25-Leaf joining bonus.",
          mechanic="loyalty_launch", trigger_id="T03", trigger_reason="A competitor launches a loyalty program in metros where Roast Republic has stores.",
          relevance="high", why="A new rival loyalty program in four of our largest metros competes directly for our members' daily visits.",
          start="2026-12-15", condition_fields={"signal_type": "competitor_loyalty", "change": "launch"},
          next_step="Watch for the earn rate on delivery orders and whether the joining bonus is extended past launch week.")),
    ("SIM-SB-01", "Starbucks India", [
        ("email", 30, "Changes to Starbucks Rewards", "From December 22, 2026, Stars will expire 6 months after they are earned, instead of 12 months. A free handcrafted beverage will need 30 Stars instead of 25. Your existing Stars keep their current expiry date. T&C apply."),
        ("sms", 28, None, "Starbucks Rewards update: from 22 Dec 2026 Stars expire in 6 months and a free beverage needs 30 Stars. Details in the app."),
     ], ["Delhi NCR", "Mumbai", "Bengaluru", "Hyderabad", "Chennai", "Pune"],
     dict(summary="Starbucks India will halve Stars expiry to 6 months and raise the free-drink threshold from 25 to 30 Stars from December 22, 2026.",
          mechanic="loyalty_devaluation", trigger_id="T01", trigger_reason="A competitor announces a loyalty change that lowers member value, effective in 12 days.",
          relevance="high", why="A devaluation gives Starbucks Rewards members a reason to try another program in the weeks before it takes effect.",
          start="2026-12-22", condition_fields={"signal_type": "competitor_loyalty", "change": "devaluation", "effective_within_days": 12},
          next_step="Check whether Gold members are exempt before the change takes effect.")),
    ("SIM-TW-01", "Third Wave Coffee", [
        ("email", 26, "Six new cafes this month", "We are opening six new Third Wave Coffee cafes in Pune and Hyderabad between December 18 and December 22. Visit in opening week for a free cookie with any coffee."),
     ], ["Pune", "Hyderabad"],
     dict(summary="Third Wave Coffee opens six new cafes in Pune and Hyderabad between December 18 and 22, with a free cookie in opening week.",
          mechanic="store_opening", trigger_id="T04", trigger_reason="A competitor opens stores in metros where Roast Republic has stores.",
          relevance="medium", why="Six openings in two metros will pull trial visits from nearby Roast Republic stores for a few weeks.",
          start="2026-12-18", end="2026-12-22", condition_fields={"signal_type": "competitor_ops", "change": "opening"},
          next_step="Find which of the six sites are within walking distance of a Roast Republic store.")),
    ("SIM-CC-01", "Cafe Coffee Day", [
        ("email", 22, "Meet the Winter Mocha range", "Our new Winter Mocha range is in cafes from December 16: Hazelnut Mocha, Orange Mocha and a Mocha Frappe. Try all three this season."),
     ], ["Bengaluru", "Chennai", "Hyderabad", "Mumbai"],
     dict(summary="Cafe Coffee Day launches a Winter Mocha range (Hazelnut Mocha, Orange Mocha, Mocha Frappe) in cafes from December 16.",
          mechanic="product_launch", trigger_id="T22", trigger_reason="A competitor launches a seasonal range where Roast Republic has an equivalent winter menu.",
          relevance="medium", why="A seasonal range in four metros competes with our own winter lattes during the same weeks.",
          start="2026-12-16", condition_fields={"signal_type": "competitor_product", "roast_republic_equivalent": True},
          next_step="Watch for an introductory price on the range.")),
    ("SIM-TW-02", "Third Wave Coffee", [
        ("whatsapp", 16, None, "Year-end treat: earn 2X Beans on every order on December 28 and 29. Only on the Third Wave Coffee app. T&C apply. Reply STOP to opt out."),
        ("sms", 15, None, "Third Wave Coffee: 2X Beans on all app orders, 28-29 Dec. T&C apply."),
     ], ["Bengaluru", "Delhi NCR", "Mumbai", "Pune", "Hyderabad"],
     dict(summary="Third Wave Coffee gives 2X Beans on every app order on December 28 and 29.",
          mechanic="festival_points", trigger_id="T28", trigger_reason="A competitor announces a points multiplier for the year-end weekend, starting in 18 days.",
          relevance="high", why="A two-day points multiplier in five metros targets the same year-end visits our members make.",
          start="2026-12-28", end="2026-12-29",
          condition_fields={"signal_type": "competitor_promo", "change": "festival_points", "start_within_days": 18},
          next_step="Check whether the multiplier also applies to in-store orders.")),
    ("SIM-WX-01", "India Meteorological Department", [
        ("sms", 6, None, "IMD ORANGE ALERT: cold wave to severe cold wave conditions over Delhi NCR from 11 Dec to 13 Dec. Minimum temperature 3-4 C. Pin codes 110001, 110017, 122002, 201301."),
     ], ["Delhi NCR"],
     dict(summary="The India Meteorological Department has issued an orange cold wave alert for Delhi NCR from December 11 to 13.",
          mechanic="other", trigger_id="T05", trigger_reason="An official cold wave alert covers pin codes where Roast Republic has stores, starting within 72 hours.",
          relevance="high", why="A three-day cold wave in our largest metro raises demand for hot drinks and is a natural moment for a warm-up offer.",
          start="2026-12-11", end="2026-12-13", condition_fields={"signal_type": "weather", "official_alert": True, "start_within_hours": 17},
          alert={"official": True, "level": "orange", "pin_codes": ["110001", "110017", "122002", "201301"]},
          next_step="Confirm the alert is still in force on the morning of December 11 before any send.")),
    ("SIM-RR-01", "Roast Republic", [
        ("email", 10, "Weekly loyalty health: lapsing members up 19% in West", "CRM analytics, week ending December 6: members 30 to 60 days since their last visit rose 19% over four weeks in the West region (Mumbai, Pune, Ahmedabad). Other regions are within 4%."),
     ], ["Mumbai", "Pune", "Ahmedabad"],
     dict(summary="Our own CRM data shows members 30 to 60 days since their last visit rose 19% over four weeks in the West region.",
          mechanic="other", trigger_id="T10", trigger_reason="The share of lapsing members rose 19% over 4 weeks in one region, above the 15% threshold.",
          relevance="high", why="A fast-growing lapsing cohort in three metros is cheaper to win back now than after it lapses fully.",
          condition_fields={"signal_type": "own_data", "lapsing_growth_pct_min": 19, "window_weeks": 4},
          next_step="Check whether the rise is concentrated in stores near the new competitor openings.")),
    ("SIM-ZE-01", "ZoomEats", [
        ("email", 12, "Partner invite: Zero Delivery Fee Weekend, Dec 19-21", "ZoomEats invites Roast Republic to the Zero Delivery Fee Weekend, December 19 to 21. ZoomEats waives the delivery fee on partner orders above Rs 299. Opt in by December 15, 6pm IST, through the partner portal."),
     ], ["Delhi NCR", "Mumbai", "Bengaluru", "Hyderabad", "Pune", "Chennai"],
     dict(summary="ZoomEats invites Roast Republic to a zero delivery fee weekend on December 19 to 21, with opt-in closing December 15 at 6pm.",
          mechanic="other", trigger_id="T14", trigger_reason="A delivery partner offers a fee waiver with an opt-in deadline.",
          relevance="medium", why="A fee waiver funded by the partner lifts delivery orders at little cost to us, if we opt in before the deadline.",
          start="2026-12-19", end="2026-12-21", condition_fields={"signal_type": "partner_ecosystem", "opt_in_deadline": True},
          optin_deadline="2026-12-15T18:00:00+05:30", next_step="Confirm store capacity for the weekend before opting in.")),
    ("SIM-RR-02", "Roast Republic", [
        ("whatsapp", 5, None, "ROAST REPUBLIC ANNIVERSARY! Every member gets a FREE Rs 2,000 gift card. Claim now: http://roast-republic-gift.example/claim . Share with 10 friends to activate."),
        ("sms", 4, None, "Roast Republic: you have won a Rs 2000 gift card. Verify your card details at roast-republic-gift.example to claim."),
     ], ["Delhi NCR", "Mumbai", "Bengaluru"],
     dict(summary="Messages using the Roast Republic name promise a free Rs 2,000 gift card and ask people to enter card details on a fake site.",
          mechanic="other", trigger_id="T16", trigger_reason="Messages using the Roast Republic name are spoofed and fraudulent.",
          relevance="high", why="A phishing message in our name puts members' money at risk and damages trust until it is taken down.",
          condition_fields={"signal_type": "misinformation", "own_brand": True},
          next_step="Report the domain for takedown and check whether any member has contacted support about it.")),
    ("SIM-NG-01", "Akshara Foundation", [
        ("email", 14, "Winter blanket drive: Bengaluru", "Akshara Foundation is collecting funds for 5,000 blankets for night-shelter residents in Bengaluru this December. Roast Republic partnered with us in 2025. Would you run a round-up at the till from December 17 to 31?"),
     ], ["Bengaluru"],
     dict(summary="Akshara Foundation asks Roast Republic to run a till round-up from December 17 to 31 for a winter blanket drive in Bengaluru.",
          mechanic="other", trigger_id="T18", trigger_reason="A local charitable need aligned to the Community pillar in a state where Roast Republic has stores.",
          relevance="medium", why="A partner charity we worked with before has a time-bound need in a metro where we have many stores.",
          start="2026-12-17", end="2026-12-31", condition_fields={"signal_type": "cultural_trend", "pillar": "Community"},
          next_step="Confirm with Legal that the foundation's registration is current.")),
]


# ---------- data/signals ----------
def _rows(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc, (doc["rows"] if isinstance(doc, dict) else doc)


def _save(path, doc, rows):
    if isinstance(doc, dict):
        doc["rows"] = rows
        if isinstance(doc.get("meta"), dict) and "rows" in doc["meta"]:
            doc["meta"]["rows"] = len(rows)
    path.write_text(json.dumps(doc if isinstance(doc, dict) else rows, ensure_ascii=False, indent=2), encoding="utf-8")


def write_data(remove=False):
    sig_path, off_path = DATA / "signals/signals.json", DATA / "signals/offers.json"
    sig_doc, signals = _rows(sig_path)
    off_doc, offers = _rows(off_path)
    signals = [s for s in signals if s.get("provenance") != "SIMULATED"]
    offers = [o for o in offers if not o.get("simulated")]
    if remove:
        for path in (DATA / "signals/understanding").glob("SIM-*.json"):
            path.unlink()
    n = 0
    for offer_id, brand, messages, metros, r in ([] if remove else SIMULATED):
        ids, seen = [], []
        for channel, hours_ago, subject, text in messages:
            n += 1
            at = NOW - dt.timedelta(hours=hours_ago)
            sid = f"SIM-{n:03d}"
            ids.append(sid)
            seen.append(at)
            signals.append({"signal_id": sid, "channel": channel, "source_sheet": "Simulated", "received_at": at.isoformat(),
                            "age_hours": float(hours_ago), "brand": brand, "offer_id": offer_id, "provenance": "SIMULATED",
                            "language": "English", "metros": metros, "related_poster_id": None, "text": text,
                            **({"subject": subject} if subject else {}), "sender_name": brand})
        channels = sorted({m[0] for m in messages})
        offers.append({"offer_id": offer_id, "brand": brand, "signal_ids": ids, "channels": channels, "metros": metros,
                       "poster_ids": [], "first_seen": min(seen).isoformat(), "last_seen": max(seen).isoformat(),
                       "n_signals": len(ids), "n_channels": len(channels), "simulated": True})
    _save(sig_path, sig_doc, signals)
    _save(off_path, off_doc, offers)
    print(("removed the simulated rows" if remove else f"wrote {len(SIMULATED)} simulated offers ({n} signals)") + f"; {len(offers)} offers in all")


def expect():
    """What the model read against what each simulated message was written to trigger. Prints only."""
    for offer_id, brand, _, _, r in SIMULATED:
        path = DATA / f"signals/understanding/{offer_id}.json"
        doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        got = ((doc or {}).get("answer") or {})
        rel = (got.get("relevance") or {}).get("level")
        mark = "not read yet" if doc is None else ("same" if got.get("trigger_id") == r["trigger_id"] else "DIFFERENT")
        print(f"  {offer_id:10} written for {r['trigger_id']} {r['relevance']:6}  model read {got.get('trigger_id') or '-':4} {rel or '-':6}  {mark}"
              f"  [{(doc or {}).get('produced_by', '')}]")


# ---------- the agent, then simulated approvals ----------
def run(folder=None):
    import agent, approval, signoffs
    from run_offer import Context
    from state import State
    from tools import Toolbox
    state = State(folder) if folder else State()
    box = Toolbox(Context(use_model=False), state)
    offers = json.loads((DATA / "signals/offers.json").read_text(encoding="utf-8"))
    offers = offers["rows"] if isinstance(offers, dict) else offers
    pack = [o["offer_id"] for o in offers if not o.get("simulated")]
    sim = [o["offer_id"] for o in offers if o.get("simulated")]

    def read(ids):
        for i in ids:
            if state.decision(i) is None:
                agent.run_scripted(i, box)

    def decide(offer_id, outcome, reason):
        """Sign what the play needs, accept its soft rules, then approve or reject as the lowest role allowed to."""
        d = state.decision(offer_id)
        if d is None or d["status"] != "pending_approval":
            return None
        try:
            if outcome != "reject":
                for s in signoffs.outstanding(d):
                    approval.sign_off(state, offer_id, s["id"], "sign", signoffs.PARTY_ROLES[s["party"]][0], signoffs.PARTY_ROLES[s["party"]][0],
                                      "Checked", {"dlt_template_id": "DLT-SIM", "whatsapp_template": "wa_sim"})
                d = state.decision(offer_id)
            acks = sorted({"R04"} | {a["rule"] for a in d.get("acknowledge", [])} | {a["rule"] for c in d["candidates"] for a in c.get("acknowledge", [])})
            approval.approve(state, offer_id, outcome, d.get("approval_tier") or approval.ROLES[0], d.get("approval_tier") or approval.ROLES[0], reason,
                             acknowledged=acks if outcome != "reject" else None)
            return outcome
        except approval.ApprovalError as e:
            return f"refused: {e}"

    # 1. the sample pack, as it comes
    read(pack)
    # 2. two rejections a marketer could plausibly make; each teaches the agent to try the alternative next time
    results = {}
    for offer_id, reason in (("SB01", "Loses money at this size; try a play that rewards repeat visits instead"),
                             ("TW01", "Our winter menu is already in the app hero this week; a second spotlight adds nothing")):
        results[offer_id] = decide(offer_id, "reject", reason)
    # 3. the simulated signals, read after those lessons
    read(sim)
    # 4. approve what pays for itself, reject what clearly does not, and leave the rest for a person
    waiting = sorted((d for d in state.all_decisions() if d["status"] == "pending_approval" and d["offer_id"] not in results),
                     key=lambda d: d["offer_id"])
    def modelled_roi(d):
        ret = next((c for c in d["candidates"] if c["action_id"] == d["recommended_action_id"]), {}).get("expected_return") or {}
        return ret.get("roi_pct")

    deciding = [d for n, d in enumerate(waiting) if n % 3 != 2]  # every third one stays in the inbox
    known = sorted(r for r in map(modelled_roi, deciding) if r is not None)
    cut = known[len(known) // 2] if known else 0                 # the weaker half by modelled return is turned down
    for d in deciding:
        roi = modelled_roi(d)
        if roi is not None and roi < cut:
            results[d["offer_id"]] = decide(d["offer_id"], "reject", f"Modelled ROI {roi}% is too far below break-even for a defensive play")
        else:
            results[d["offer_id"]] = decide(d["offer_id"], "approve", f"Approved as recommended: {d['recommended_action_name']}")

    from collections import Counter
    rows = state.all_decisions()
    print(f"{len(rows)} decisions:", dict(Counter(d["status"] for d in rows)))
    print("by play:", dict(sorted(Counter(d["recommended_action_id"] for d in rows).items())))
    for d in sorted(rows, key=lambda d: d["offer_id"]):
        if d["recommended_action_id"] != "A00" or d["offer_id"].startswith("SIM-"):
            print(f"  {d['offer_id']:<10} {d.get('trigger_id') or '-':<4} {d['recommended_action_id']} {d['recommended_action_name'][:34]:<34} "
                  f"{d['status']:<17} Rs {d['cost_inr']:>9,}  {d['reason_code']}{'  <- ' + str(results[d['offer_id']]) if d['offer_id'] in results else ''}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", action="store_true", help="add the simulated rows under data/signals")
    ap.add_argument("--remove", action="store_true", help="take the simulated rows out of data/signals")
    ap.add_argument("--expect", action="store_true", help="compare the model's readings with what each message was written to trigger")
    ap.add_argument("--run", action="store_true", help="run the agent on undecided offers, then record simulated approvals")
    ap.add_argument("--folder", help="with --run: a scratch state folder instead of data/state")
    a = ap.parse_args()
    if a.data or a.remove:
        write_data(remove=a.remove)
    if a.expect:
        expect()
    if a.run:
        run(a.folder)
    if not (a.data or a.remove or a.run or a.expect):
        ap.print_help()
