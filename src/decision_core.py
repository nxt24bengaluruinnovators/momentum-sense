"""Decision core for Momentum Sense: costing, shortlist, guardrail checks, expected return.

Pure Python, no AWS. Reads the JSON files written by scripts/build_json.py.
Sheet values arrive as strings, so num() converts them. Rule ids (R01...) refer to 2.14 Guardrails.
"""
from functools import lru_cache
from pathlib import Path
from statistics import median
import json, os, re, datetime as dt

DATA = Path(os.environ["MS_DATA_DIR"]) if os.environ.get("MS_DATA_DIR") else next(
    (p / "data" for p in [Path.cwd(), *Path.cwd().parents] if (p / "data").is_dir()), Path("data"))
PROMO_CATEGORIES = {"Loyalty", "Content", "Engagement", "Partner", "Media"}   # Service and Governance are not promotional
MESSAGE_CHANNELS = ("whatsapp", "sms", "push", "email")
CAPACITY_DAYS = {f"2026-12-{d}" for d in (19, 20, 21, 22, 23, 24, 31)}        # R30
CULTURAL_TRIGGERS = {"T08", "T31"}                                            # R16 applies
# Triggers that never take a promotional action, and the guardrail that says so. Keyed by trigger, not read from
# blocked_if: T04, T05 and T31 also name R13 there, but for them it is a caution about copy, not a ban on acting.
NON_PROMOTIONAL_TRIGGERS = {"T16": "R18", "T17": "R13", "T26": "R13", "T32": "R13"}
RESTRICTED_HOURS_DEFAULT = (9, 21)                                            # R05, when channels_comms.json is not passed


def load(rel):
    return json.loads((DATA / rel).read_text(encoding="utf-8"))["rows"]


def num(value, default=0.0):
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def by_id(rows, key):
    return {r[key]: r for r in rows}


def is_promotional(action):
    return action.get("category") in PROMO_CATEGORIES


def sends_messages(action):
    return any(c in (action.get("channels") or "").lower() for c in MESSAGE_CHANNELS)


def add_working_days(start, days):
    d = start
    while days:
        d += dt.timedelta(days=1)
        days -= d.weekday() < 5
    return d


# ---------- 1. cost (README formula, R22, R23) ----------
def cost_action(action, audience_size, case="mid"):
    """Cost = fixed + audience x send cost per 1,000 / 1,000
            + audience x participation x reward cost per participant + media budget (A05 and A08 only).
    case "mid" uses the midpoint of the participation range, as the README says. Media uses the same case."""
    lo, hi = num(action["participation_low_pct"]), num(action["participation_high_pct"])
    m_lo, m_hi = num(action["media_budget_low_inr"]), num(action["media_budget_high_inr"])
    part_pct, media = {"low": (lo, m_lo), "mid": ((lo + hi) / 2, (m_lo + m_hi) / 2), "high": (hi, m_hi)}[case]
    participants = audience_size * part_pct / 100
    capped = action["action_id"] == "A05" and participants > 25_000            # R20: max 25,000 matches
    participants = min(participants, 25_000) if capped else participants
    fixed = num(action["fixed_cost_inr"])
    sends = audience_size * num(action["send_cost_per_1000_inr"]) / 1000
    rewards = participants * num(action["reward_cost_per_participant_inr"])
    return {"action_id": action["action_id"], "case": case, "audience_size": audience_size,
            "participation_pct": part_pct, "participants": round(participants), "participants_capped": capped,
            "fixed_inr": round(fixed), "sends_inr": round(sends), "rewards_inr": round(rewards), "media_inr": round(media),
            "total_inr": round(fixed + sends + rewards + media)}


# ---------- 2. shortlist (4.2 Triggers) ----------
def shortlist_actions(trigger, actions):
    """Default action, alternative action, and A00, which is always a valid answer."""
    out = []
    for i in (trigger.get("default_action_id"), trigger.get("alternative_action_id"), "A00"):
        if i and i in actions and actions[i] not in out:
            out.append(actions[i])
    return out


def audience_segments(text):
    """Segment ids in a text field, e.g. 'S07 and S09 in affected regions' -> ['S07', 'S09']."""
    return re.findall(r"\bS\d{2}\b", text or "")


# ---------- 3. evidence (R08) ----------
def evidence_ok(trigger, tier, n_sources=1, attributed=False, corroborated=False):
    """tier: best source tier (1-4). A competitor's own email, SMS, WhatsApp or page is Tier 1 (see T28, T30).
    R08: Tier 1; or Tier 2 with attribution; or two Tier 2; Tier 3/4 only with first-party or calendar corroboration."""
    base = tier == 1 or (tier == 2 and (attributed or n_sources >= 2)) or (tier >= 3 and corroborated)
    need = (trigger.get("min_evidence") or "").lower()
    if "any evidence" in need:
        return True
    if need.startswith("tier 1") and "tier 2" not in need:                     # e.g. "Tier 1", "Tier 1 only"
        return tier == 1
    return base


# ---------- 4. approval and confidence (R01, R11) ----------
@lru_cache(maxsize=None)
def approval_matrix():
    """reference/rules/approval_matrix.json: cost tiers and sign-offs, built from 1.7 Org_Approvals by build_json.py.
    No fallback: if the file is missing the thresholds are unknown, and guessing them would defeat the point."""
    return load("reference/rules/approval_matrix.json")


def cost_tiers(matrix=None):
    return [r for r in (matrix if matrix is not None else approval_matrix()) if r["kind"] == "cost_tier"]


def cost_roles(matrix=None):
    """Cost approvers, lowest tier first (R01)."""
    return [r["approver"] for r in cost_tiers(matrix)]


def top_tier_min_inr(matrix=None):
    """Above this a play needs the top tier; it is also the agent's cost cap."""
    return int(cost_tiers(matrix)[-1]["min_inr"])


def approval_tier(total_inr, matrix=None):
    tier = None
    for r in cost_tiers(matrix):                                               # ascending; the last tier that holds wins
        if total_inr > r["min_inr"] or (r["min_inclusive"] and total_inr >= r["min_inr"]):
            tier = r["approver"]
    return tier


def confidence_cap(action):
    n = num(action.get("past_plays_n"))
    return "Low" if n == 0 else ("Medium" if n < 5 else "High")


# ---------- 4a. relevance score: how much this offer matters to our members ----------
RELEVANCE_WEIGHTS = {"model": 40, "members": 25, "strength": 15, "channels": 10, "duration": 10}
RELEVANCE_BANDS = {"low": 44, "medium": 69, "high": 100}                      # the top score of each level
MODEL_RELEVANCE = {"high": 1.0, "medium": 0.6, "low": 0.2}


def relevance_score(model, metros, n_channels, start=None, end=None, terms=None, metro_rows=None):
    """How much an offer matters to Roast Republic members, 0 to 100, with the parts it is made of.

    model: {"level", "reason"} as the model gave it when it read the offer. That is one part of five; the other four
    are counted in code from facts about the offer. Each part is 0 to 1:
      model     the model's reading of the offer: high 1, medium 0.6, low 0.2
      members   the share of our active members who live in the cities the offer runs in
      strength  1 when the offer names a concrete reward (a points multiplier, a discount or a free item), else 0.4
      channels  how many of the competitor's channels carried it: one 0.4, two 0.7, three or more 1
      duration  days it runs: 1 to 2 days 0.4, up to a week 0.7, longer 1; 0.5 when the dates are not stated
    The weighted sum gives the score and its level (low up to 44, medium up to 69, high above).
    Two limits: the model's "low" holds the score in the low band, because only reading the text can tell that an item
    is not a competitor's offer at all; and the model's "high" cannot lift a small, weak offer, because its part is 40
    of 100. So the model can rule an offer out, but only the counted facts can carry it to the top."""
    model = model or {}
    rows = metro_rows if metro_rows is not None else load("reference/company/metros.json")
    by_metro = {r["metro"]: num(r.get("active_members")) for r in rows}
    total = sum(by_metro.values())
    inside = sum(by_metro.get(m, 0) for m in metros or [])
    share = inside / total if total else 0.0
    terms = terms or {}
    reward = next((f"{label} {terms[k]}" for k, label in (("multiplier", "points multiplier"), ("discount_pct", "discount %"),
                                                          ("discount_inr", "discount Rs"), ("free_item", "free item:"))
                   if terms.get(k)), None)
    try:
        days = (dt.date.fromisoformat(str(end)[:10]) - dt.date.fromisoformat(str(start)[:10])).days + 1 if start and end else None
    except ValueError:
        days = None
    n = int(num(n_channels))
    level = model.get("level")
    parts = {
        "model": {"value": MODEL_RELEVANCE.get(level, 0.0), "detail": f"the model rates it {level or 'unknown'}"},
        "members": {"value": round(share, 2), "detail": f"{share:.0%} of our active members are in its cities"},
        "strength": {"value": 1.0 if reward else 0.4, "detail": f"names a concrete reward ({reward})" if reward else "names no concrete reward"},
        "channels": {"value": 1.0 if n >= 3 else 0.7 if n == 2 else 0.4, "detail": f"seen on {n} channel{'' if n == 1 else 's'}"},
        "duration": {"value": 0.5 if days is None else 0.4 if days <= 2 else 0.7 if days <= 7 else 1.0,
                     "detail": "dates not stated" if days is None else f"runs {days} day{'' if days == 1 else 's'}"},
    }
    for k, p in parts.items():
        p["weight"], p["points"] = RELEVANCE_WEIGHTS[k], round(RELEVANCE_WEIGHTS[k] * p["value"], 1)
    raw = round(sum(p["points"] for p in parts.values()))
    held = level == "low" and raw > RELEVANCE_BANDS["low"]
    score = min(raw, RELEVANCE_BANDS["low"]) if level == "low" else raw
    return {"level": next(name for name, top in RELEVANCE_BANDS.items() if score <= top), "score": score, "before_cap": raw,
            "held_low_by_model": held, "model_level": level, "reason": model.get("reason"), "parts": parts}


def score_relevance(d):
    """Give a decision recorded before the relevance score existed its score, from the facts stored on it. Changes d.
    Its level is left as it was recorded, so a past decision still reads the way it was made."""
    rel = d.get("relevance")
    if not isinstance(rel, dict) or "score" in rel or not rel.get("level"):
        return d
    path = DATA / f"signals/understanding/{d.get('offer_id')}.json"
    try:
        terms = (json.loads(path.read_text(encoding="utf-8")).get("answer") or {}).get("terms") if path.exists() else None
    except ValueError:
        terms = None
    dates = d.get("offer_dates") or {}
    new = relevance_score(rel, d.get("metros"), (d.get("evidence") or {}).get("n_channels"), dates.get("start"), dates.get("end"), terms)
    d["relevance"] = {**new, "level": rel["level"], "scored_later": True}
    return d


# ---------- 4b. confidence score: ranks recommendations; R11 still caps it ----------
CONFIDENCE_WEIGHTS = {"evidence": 1, "trigger_fit": 1, "relevance": 1, "track_record": 1, "expected_return": 1}
CONFIDENCE_BANDS = {"Low": 39, "Medium": 69, "High": 100}                     # the top score of each level


def confidence_level(score):
    return next(level for level, top in CONFIDENCE_BANDS.items() if score <= top)


def gross_margin(economics):
    """'Incremental margin assumption on promo visits' = '30%' -> 0.30. None if the row is missing."""
    row = next((r for r in economics if "incremental margin" in (r.get("metric") or "").lower()), None)
    m = re.search(r"[\d.]+", (row or {}).get("value") or "")
    return float(m.group(0)) / 100 if m else None


def confidence_weights():
    """Weights from data/config/runtime.json ("confidence": {"weights": {...}}); equal weights when it has none."""
    try:
        config = json.loads((DATA / "config/runtime.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    return {**CONFIDENCE_WEIGHTS, **((config.get("confidence") or {}).get("weights") or {})}


def confidence_score(row, action, facts, margin=None, weights=None):
    """How sure we are of one candidate action for one offer, 0 to 100. Worked out in code from facts already on
    the decision; the model has no say. None for A00 and for a blocked action: neither is a recommendation.

    facts: evidence, relevance, condition_checks and reviewed_by_human, as the offer understanding gives them.
    Each part is 0 to 1:
      evidence         0.6 for a Tier 1 source (0.4 Tier 2, 0.2 below), +0.2 for a second channel, +0.2 once a
                       person has reviewed the understanding
      trigger_fit      1 when every numeric trigger condition was tested and met, 0.6 when one could not be tested
      relevance        the relevance score / 100 (see relevance_score); for a record without one, the model's level:
                       high 1, medium 0.6, low 0.2
      track_record     past plays of the action / 5, at most 1
      expected_return  modelled revenue per rupee against break-even (1 / margin), at most 1; 0.5 when unknown
    The weighted mean is then held to the top of the R11 level (no history: Low, under 5 plays: Medium), and to
    the top of Medium when the play is modelled to lose money (revenue per rupee below break-even)."""
    if not row.get("ok") or row["action_id"] == "A00":
        return None
    ev = facts.get("evidence") or {}
    evidence = 0.0
    if ev.get("ok"):
        evidence = min(1.0, {1: 0.6, 2: 0.4}.get(ev.get("tier"), 0.2) + 0.2 * (num(ev.get("n_channels")) >= 2)
                       + 0.2 * bool(facts.get("reviewed_by_human")))
    checks = facts.get("condition_checks") or []
    fit = 0.0 if any(not c.get("ok") for c in checks) else (0.6 if any(c.get("value") is None for c in checks) else 1.0)
    rel = facts.get("relevance") or {}
    relevance = rel["score"] / 100 if rel.get("score") is not None else MODEL_RELEVANCE.get(rel.get("level"), 0.0)
    rpr = (row.get("expected_return") or {}).get("revenue_per_cost_rupee")
    parts = {"evidence": evidence, "trigger_fit": fit, "relevance": relevance,
             "track_record": min(num(action.get("past_plays_n")) / 5, 1.0),
             "expected_return": min(rpr * margin, 1.0) if rpr is not None and margin else 0.5}
    w = {**CONFIDENCE_WEIGHTS, **(weights or {})}
    total = sum(num(w[k]) for k in parts)
    raw = round(100 * sum(num(w[k]) * parts[k] for k in parts) / total) if total else 0
    cap = row.get("confidence_cap") or confidence_cap(action)
    loss = rpr is not None and bool(margin) and rpr * margin < 1     # same test as the negative-ROI flag
    score = min(raw, CONFIDENCE_BANDS[cap], CONFIDENCE_BANDS["Medium"] if loss else 100)
    return {"score": score, "level": confidence_level(score), "before_cap": raw, "r11_cap": cap,
            "roi_cap": "Medium" if loss else None,
            "parts": {k: round(v, 2) for k, v in parts.items()}}


def score_decision(d, actions=None, margin=None, weights=None):
    """Give a decision recorded before the score existed its scores, from the facts stored on it. Changes d."""
    rows = d.get("candidates") or []
    if all("confidence_score" in c for c in rows) and d.get("confidence_score") is not None:
        return score_relevance(d)                       # a confidence score already recorded is not recomputed
    score_relevance(d)
    actions = actions or by_id(load("reference/actions/action_library.json"), "action_id")
    margin = margin if margin is not None else gross_margin(load("reference/loyalty/economics.json"))
    weights = weights or confidence_weights()
    facts = {"evidence": d.get("evidence"), "relevance": d.get("relevance"), "condition_checks": d.get("condition_checks"),
             "reviewed_by_human": (d.get("understanding") or {}).get("reviewed_by_human")}
    for c in rows:
        if "confidence_score" not in c and c["action_id"] in actions:
            detail = confidence_score(c, actions[c["action_id"]], facts, margin, weights)
            c["confidence_score"], c["confidence_detail"] = (detail or {}).get("score"), detail
    chosen = next((c for c in rows if c["action_id"] == d.get("recommended_action_id")), {})
    if d.get("confidence_score") is None:               # also an old record edited to an action that had no score yet
        d["confidence_score"], d["confidence_detail"] = chosen.get("confidence_score"), chosen.get("confidence_detail")
    return d


# ---------- 5. constraint checks ----------
def restricted_hours(action, channel_rules=None):
    """(first hour, last hour) of the promotional window that applies to this action, or None if none of its
    channels is restricted (R05). channel_rules: rows of channels_comms.json; without them every message channel
    is treated as restricted to 9am-9pm, which is the behaviour before the sheet was read."""
    used = (action.get("channels") or "").lower()
    if channel_rules is None:
        return RESTRICTED_HOURS_DEFAULT if sends_messages(action) else None
    windows = []
    for row in channel_rules:
        name = (row.get("channel") or "").lower()
        m = re.search(r"(\d{1,2})\s*am to (\d{1,2})\s*pm", (row.get("allowed_hours_ist") or "").lower())
        if name in MESSAGE_CHANNELS and name in used and m:
            windows.append((int(m.group(1)), int(m.group(2)) + 12))
    return (max(w[0] for w in windows), min(w[1] for w in windows)) if windows else None


def message_channels(action):
    used = (action.get("channels") or "").lower()
    return [c for c in MESSAGE_CHANNELS if c in used]


def check_constraints(action, cost, start, now, budget_rows, key_dates, trigger=None, guardrails=None,
                      segment_id=None, last_fired=None, signal_expiry=None, promo_msgs_last_7d=0,
                      pool="Reactive play budget", channel_rules=None, reach=None, alert=None,
                      optin_deadline=None, confirmed_at=None):
    """start = first send, now, last_fired, signal_expiry: timezone-aware datetimes.
    Returns blocks (hard rules, the action cannot be recommended), acknowledge (soft rules the approver must accept
    by name before approving) and flags (information for the approver).
    reach: opted-in members per message channel (audience.py); alert, optin_deadline, confirmed_at: facts from the
    offer understanding that R19, R27 and R28 need. A missing fact is treated as not confirmed."""
    aid, blocks, flags, acknowledge = action["action_id"], [], [], []
    if aid in ("A00", "A17"):                                                  # no customer-facing action
        return {"ok": True, "blocks": [], "flags": [], "acknowledge": [], "approval_tier": None,
                "confidence_cap": confidence_cap(action)}
    promo, messages = is_promotional(action), sends_messages(action)
    lead = dt.timedelta(hours=num(action["min_lead_time_hours"]))
    days = [start.date() + dt.timedelta(days=i) for i in range(max(1, int(num(action["typical_duration_days"], 1))))]
    iso = {d.isoformat() for d in days}

    # R02 budget, for the month of the first send
    month = start.strftime("%Y-%m")
    row = next((b for b in budget_rows if b["month"] == month and b["pool"] == pool), None)
    if row is None:
        blocks.append(f"R02: no '{pool}' budget row for {month}")
    elif cost["total_inr"] > num(row["remaining_inr"]):
        blocks.append(f"R02: cost Rs {cost['total_inr']:,} exceeds remaining budget Rs {num(row['remaining_inr']):,.0f}")

    # lead time, and R10 signal expiry
    if start < now + lead:
        blocks.append(f"Lead time: needs {num(action['min_lead_time_hours']):.0f}h, earliest start {now + lead:%d %b %H:%M}")
    if signal_expiry and now + lead > signal_expiry:
        blocks.append(f"R10: lead time ends after the signal expires ({signal_expiry:%d %b %H:%M})")

    # R18 and R13: some triggers never take a promotional action, whatever the sheet's default says
    tid = (trigger or {}).get("trigger_id")
    if promo and tid in NON_PROMOTIONAL_TRIGGERS:
        blocks.append(f"{NON_PROMOTIONAL_TRIGGERS[tid]}: trigger {tid} takes no promotional action")
    # R21: a trigger that names R21 is a competitor discount; a loyalty offer in reply would be matching it
    if trigger and "R21" in (trigger.get("blocked_if") or "") and action.get("category") == "Loyalty":
        blocks.append("R21: Roast Republic does not match competitor discounts; no loyalty offer in reply to a price cut")
    # R19: weather plays only under an active official alert
    if aid == "A09" and not ((alert or {}).get("official") and (alert or {}).get("pin_codes")):
        blocks.append("R19: weather plays need an active official alert with its pin codes; none is confirmed")
    # R27: a partner play whose opt-in deadline has passed
    if action.get("category") == "Partner" and optin_deadline and now > optin_deadline:
        blocks.append(f"R27: the partner opt-in closed on {optin_deadline:%d %b %H:%M}")
    # R28: an operational notice goes out within 24 hours of confirmation
    if action.get("category") == "Service" and confirmed_at and start > confirmed_at + dt.timedelta(hours=24):
        blocks.append(f"R28: the notice must go within 24 hours of confirmation ({confirmed_at:%d %b %H:%M})")
    # R26: nobody may be messaged without consent for the channel
    if messages and reach is not None and not any(reach.get(c, 0) > 0 for c in message_channels(action)):
        blocks.append("R26: no consented audience on " + ", ".join(message_channels(action)))

    # R05 promotional window (only for channels the sheet restricts), R04 frequency cap
    window = restricted_hours(action, channel_rules)
    if promo and messages and window and not (window[0] <= start.hour < window[1]):
        blocks.append("R05: promotional messages only between 9am and 9pm IST")
    if promo and messages and promo_msgs_last_7d >= 2:
        blocks.append("R04: audience already has 2 promotional messages in the last 7 days; sequence or merge")

    # R06 freezes, R15 remembrance, R29 baseline overlap, confidential date, cultural moments
    for k in key_dates:
        hit = [d for d in days if k["start"] <= d.isoformat() <= k["end"]]
        if not hit or not promo:
            continue
        first_day = start.date() in hit
        if k["rule"] == "no_sends":
            (blocks if first_day else flags).append(f"R06: {k['name']}, no promotional sends on {hit[0]:%d %b}")
        elif k["rule"] == "no_promo_sends_before" and first_day and start.strftime("%H:%M") < k["time"]:
            blocks.append(f"R06: {k['name']}, no promotional sends before {k['time']}")
        elif k["rule"] == "no_promotions":
            blocks.append(f"R15: {k['name']} on {hit[0]:%d %b} carries no promotions")
        elif k["rule"] == "planned_event":
            text = f"R29 (soft): overlaps {k['name']}; allowed only if incremental and approved"
            flags.append(text)
            acknowledge.append({"rule": "R29", "text": text})
        elif k["rule"] == "confidential":
            flags.append("R17: runs across the confidential Jan 11 price revision; copy must not reference it")
        elif k["rule"] == "cultural_event":
            flags.append(f"R16: {k['name']} in the window; Brand and Inclusion review, approved cultural content only")

    # R16 cultural review lead time for scheduled-moment triggers
    if trigger and trigger["trigger_id"] in CULTURAL_TRIGGERS and start < add_working_days(now, 5):
        blocks.append(f"R16: cultural review needs 5 working days; earliest start {add_working_days(now, 5):%d %b}")

    # R30 capacity (soft)
    if iso & CAPACITY_DAYS and num(action.get("lift_median_pct")) > 8:
        text = f"R30 (soft): median lift {action['lift_median_pct']}% may exceed the 8% capacity limit on peak days"
        flags.append(text)
        acknowledge.append({"rule": "R30", "text": text})

    # segment eligibility
    allowed = audience_segments(action.get("eligible_segments"))
    if segment_id and allowed and "any" not in (action.get("eligible_segments") or "").lower() and segment_id not in allowed:
        blocks.append(f"Segment {segment_id} is not eligible for {aid} ({action['eligible_segments']})")

    # trigger cooldown, the rules the trigger names, and its own checks
    if trigger:
        cooldown = num(trigger.get("cooldown_days"))
        if last_fired and (now - last_fired).days < cooldown:
            blocks.append(f"Trigger {trigger['trigger_id']} is in cooldown ({cooldown:.0f} days)")
        for rid in re.findall(r"\bR\d{2}\b", trigger.get("blocked_if") or ""):
            rule = (guardrails or {}).get(rid, {})
            flags.append(f"Verify {rid} ({rule.get('strength', '?')}): {rule.get('rule', 'rule text not loaded')}")
        if trigger.get("checks_before_recommending"):
            flags.append(f"Trigger checks: {trigger['checks_before_recommending']}")

    if cost.get("participants_capped"):
        flags.append("R20: participants capped at 25,000 matches")
    if messages:
        flags.append("R07: keep a random holdout of at least 10%")
    if (action.get("legal_review_required") or "").lower().startswith("y"):
        flags.append("Legal review required")
    if action.get("restrictions"):
        flags.append(f"Restrictions: {action['restrictions']}")
    seen, unique = set(), []
    for a in acknowledge:                                                      # one tick box per rule, not per key date
        if a["rule"] not in seen:
            seen.add(a["rule"])
            unique.append(a)
    return {"ok": not blocks, "blocks": blocks, "flags": flags, "acknowledge": unique,
            "approval_tier": approval_tier(cost["total_inr"]), "confidence_cap": confidence_cap(action)}


# ---------- 6. copy checks for drafts (R12, R14, R17, R24, R25) ----------
COPY_RULES = [
    ("R17", r"lowest price|price[- ]match|price freeze|price revision|jan(uary)?\.? 11|11(th)? jan"),
    ("R14", r"blue monday|mental health|depress|anxiety"),
    ("R24", r"lucky draw|scratch card|contest|raffle|sweepstake"),
]
PILOT_METROS = {"Mumbai", "Bengaluru", "Hyderabad", "Pune"}
# A floor under the reviewer model, not a replacement for it: words that have an exact answer.
R13_WORDS = (r"\b(death toll|fatalit|tragedy|massacre|riot|communal|terror attack|bomb blast|election result|"
             r"court verdict|labou?r strike|lockout|lay-?offs?)\b")
R34_WORDS = r"national flag|tiranga|tricolou?r flag|ashoka chakra|national emblem|\bflag\b"
SERVICE_PROMO_WORDS = r"% off|\boffer\b|\bdiscount\b|\bfree\b|bonus points|\b\dx\b|double points"


def _r21(low):
    """Discount depth is capped at 25% of ticket and a free add-on at Rs 60."""
    out = [f"R21: {m.group(1)}% off is above the 25% cap" for m in re.finditer(r"(\d{1,3})\s*% off", low) if int(m.group(1)) > 25]
    out += [f"R21: a free add-on worth Rs {m.group(1)} is above the Rs 60 cap"
            for m in re.finditer(r"free[^.]{0,40}?worth (?:rs\.?|₹)\s*(\d+)", low) if int(m.group(1)) > 60]
    return out


def _r28(low):
    """An operational notice carries no promotion, and goodwill is capped at 300 points per member."""
    out = [f"R28: an operational notice carries no promotion ('{m.group(0)}')"] if (m := re.search(SERVICE_PROMO_WORDS, low)) else []
    out += [f"R28: goodwill of {m.group(1)} points is above the 300-point cap"
            for m in re.finditer(r"(\d[\d,]*)\s*(?:republic )?points", low) if int(m.group(1).replace(",", "")) > 300]
    return out


def check_copy(text, competitor_names, metros=None, action=None):
    """Checks with an exact answer. A model review against Brand_Voice follows; this catches the hard breaches.
    action: the action the copy is for; some rules (R28) apply to one category only."""
    low, out = text.lower(), []
    out += [f"R12: names a competitor ({n})" for n in competitor_names if n.lower() in low]
    out += [f"{rid}: matches '{m.group(0)}'" for rid, pat in COPY_RULES if (m := re.search(pat, low))]
    if "protein cold foam" in low and metros is not None and not set(metros) <= PILOT_METROS:
        out.append("R25: Protein Cold Foam is limited to Mumbai, Bengaluru, Hyderabad and Pune")
    if m := re.search(R13_WORDS, low):
        out.append(f"R13: matches '{m.group(0)}'")
    if m := re.search(R34_WORDS, low):
        out.append(f"R34: matches '{m.group(0)}'; the tricolour is a colour palette only")
    out += _r21(low)
    if (action or {}).get("category") == "Service":
        out += _r28(low)
    return out


# ---------- 7. expected return (3.3 Campaign_History, measured against holdouts) ----------
def return_per_rupee(history, action_id, pooling=3):
    """Median revenue per cost rupee for this action, pulled toward the all-action median when plays are few."""
    def plays(aid=None):
        return [num(r["revenue_per_cost_rupee"]) for r in history
                if r.get("revenue_per_cost_rupee") and (aid is None or r.get("action_id") == aid)]
    own, everyone = plays(action_id), plays()
    if not everyone:
        return {"action_id": action_id, "n_plays": 0, "estimate": None}
    overall = median(everyone)
    est = (len(own) * median(own) + pooling * overall) / (len(own) + pooling) if own else overall
    return {"action_id": action_id, "n_plays": len(own), "own_median": median(own) if own else None,
            "overall_median": overall, "estimate": round(est, 2)}


def expected_return(cost, rpr, gross_margin=None):
    """A modelled estimate, never a measured outcome. gross_margin (0-1) turns revenue into profit when known."""
    if not rpr.get("estimate") or cost["total_inr"] == 0:
        return {"incremental_revenue_inr": 0, "label": "modelled estimate"}
    revenue = cost["total_inr"] * rpr["estimate"]
    out = {"incremental_revenue_inr": round(revenue), "revenue_per_cost_rupee": rpr["estimate"],
           "based_on_plays": rpr["n_plays"], "label": "modelled estimate"}
    if gross_margin is not None:
        out["net_profit_inr"] = round(revenue * gross_margin - cost["total_inr"])
        out["roi_pct"] = round(out["net_profit_inr"] / cost["total_inr"] * 100, 1)
    return out


# ---------- 8. everything for one trigger in one call ----------
def evaluate_candidates(trigger, actions, audience_size, start, now, budget_rows, key_dates,
                        guardrails=None, history=None, gross_margin=None, **context):
    """One row per shortlisted action: cost, checks, confidence cap and expected return.
    The model then chooses among the rows with ok == True; A00 is always among them.
    start: one datetime for every action, or a function action -> datetime (lead times differ by action).
    audience_size: one number, or a function action -> number (the costing basis can depend on the action's channels)."""
    rows = []
    for a in shortlist_actions(trigger, actions):
        s = start(a) if callable(start) else start
        cost = cost_action(a, audience_size(a) if callable(audience_size) else audience_size)
        checks = check_constraints(a, cost, s, now, budget_rows, key_dates, trigger, guardrails, **context)
        ret = expected_return(cost, return_per_rupee(history or [], a["action_id"]), gross_margin)
        rows.append({"action_id": a["action_id"], "name": a["name"], "proposed_start": s.isoformat(), "cost": cost, **checks,
                     "lift_median_pct": a.get("lift_median_pct"), "primary_kpi": a.get("primary_kpi"), "expected_return": ret})
    return rows
