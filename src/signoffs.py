"""Sign-offs by parties other than the cost approver (the non-cost rows of the approval matrix, 1.7 Org_Approvals).

required(...) derives, in code, which sign-offs a play needs. approval.sign_off() records one; approval.approve()
refuses a play until every one of them is signed. The agent has no tool for any of this.

  id                     party (matrix row)                 needed when
  legal_terms            Legal                              the action needs legal review (A05, A16), or copy uses a chance mechanic
  brand_inclusion        Brand and Inclusion review         trigger T08/T31, or a cultural key date falls inside the play
  finance_price          Finance                            the trigger names R17, the action is A12, or the copy states a price
  operations_notice      Operations                         a Service action (A13)
  template_registration  Compliance and Campaign Ops        the draft has SMS or WhatsApp text
  finance_cosign         Finance                            the cost is in the top tier ("VP Marketing plus Finance" is two parties)
  partner_agreement      Legal (provisional, see PARTNER)   a Partner action (A15, A16)
  cx_goodwill            Customer Care                      a Service action whose copy offers points
"""
import datetime as dt, hashlib, json, re
from decision_core import CULTURAL_TRIGGERS, approval_matrix, cost_tiers, num

# Who may sign for each party: role names from the team rows of 1.7 Org_Approvals. A cost approver, however
# senior, is deliberately not on any of these lists. For the team to confirm.
PARTY_ROLES = {
    "Legal": ["Marketing counsel"],
    "Brand and Inclusion review": ["Creative director"],
    "Finance": ["Pricing and FP&A"],
    "Operations": ["Regional ops heads"],
    "Compliance and Campaign Ops": ["Campaign Ops lead"],
    "Customer Care": ["Care lead"],
}
# R27 asks for a signed agreement, but the sheet has no partnerships role. Legal is a stand-in until the team decides.
PARTNER_PARTY = "Legal"
MATRIX_ROW = {"legal_terms": "Points match terms", "brand_inclusion": "Festival and cultural moments",
              "finance_price": "Price communications", "operations_notice": "Operational notices",
              "template_registration": "WhatsApp and SMS templates"}
PRICE = r"(?:rs\.?|₹)\s*\d"
CHANCE = r"lucky draw|scratch card|contest|raffle|sweepstake"


def signer_roles():
    return sorted({r for roles in PARTY_ROLES.values() for r in roles})


def _row(signoff_id, matrix):
    name = MATRIX_ROW.get(signoff_id)
    return next((r for r in matrix if r["kind"] == "signoff" and r["decision"] == name), None) or {}


def copy_hash(copy):
    """A sign-off on templates is only valid for the text that was registered."""
    return hashlib.sha256(json.dumps(copy or {}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def required(action, trigger, start, key_dates, tier, copy=None, matrix=None):
    """-> [{"id", "party", "rule", "reason", "turnaround"}], in a fixed order. Pure: same inputs, same list.
    start: the play's first send (datetime) or None. tier: the cost approver's role. copy: {channel: text} or None."""
    matrix = matrix if matrix is not None else approval_matrix()
    aid, category = action["action_id"], action.get("category")
    if aid in ("A00", "A17"):
        return []
    text = " ".join((copy or {}).values()).lower()
    days = []
    if start is not None:
        days = [(start.date() + dt.timedelta(days=i)).isoformat() for i in range(max(1, int(num(action.get("typical_duration_days"), 1))))]
    cultural = [k["name"] for k in key_dates if k["rule"] == "cultural_event" and any(k["start"] <= d <= k["end"] for d in days)]
    tid, blocked_if = (trigger or {}).get("trigger_id"), (trigger or {}).get("blocked_if") or ""
    out = []

    def need(signoff_id, rule, reason, party=None):
        row = _row(signoff_id, matrix)
        out.append({"id": signoff_id, "party": party or row.get("party"), "rule": rule, "reason": reason,
                    "turnaround": row.get("turnaround")})

    if (action.get("legal_review_required") or "").lower().startswith("y"):
        need("legal_terms", "R20", f"{aid} needs Legal-approved terms before launch")
    elif re.search(CHANCE, text):
        need("legal_terms", "R24", "the copy uses a chance-based mechanic; Legal review is required")
    if tid in CULTURAL_TRIGGERS or cultural:
        why = f"trigger {tid} is a cultural moment" if tid in CULTURAL_TRIGGERS else f"{', '.join(cultural)} falls inside the play"
        need("brand_inclusion", "R16", f"{why}; Brand and Inclusion review, approved cultural content only")
    if "R17" in blocked_if or aid == "A12" or re.search(PRICE, text):
        why = (f"trigger {tid} is about price" if "R17" in blocked_if else
               "value messaging is a price communication" if aid == "A12" else "the copy states a price")
        need("finance_price", "R17", f"{why}; no price claims without Finance sign-off")
    if category == "Service":
        need("operations_notice", "R28", "an operational notice must be approved by Operations")
    if copy and (copy.get("sms") or copy.get("whatsapp")):
        need("template_registration", "R31", "SMS needs a DLT-registered template id and WhatsApp an approved template, for this exact text")
    if tier and tier == cost_tiers(matrix)[-1]["approver"]:
        need("finance_cosign", "R01", "a top-tier play needs Finance as well as the VP Marketing", party="Finance")
    if category == "Partner":
        need("partner_agreement", "R27", "a partner play needs a signed agreement", party=PARTNER_PARTY)
    if category == "Service" and re.search(r"\bpoints\b", text):
        need("cx_goodwill", "R28", "goodwill points need Customer Care approval (at most 300 per member)", party="Customer Care")
    return out


def record(req):
    return {**req, "status": "pending", "by": None, "role": None, "at": None, "note": None, "details": None,
            "copy_hash": None, "due_at": None}


def merge(existing, reqs):
    """The sign-offs a decision should carry now: what is required, keeping any entry already acted on."""
    have = {s["id"]: s for s in existing or []}
    return [have[r["id"]] if r["id"] in have else record(r) for r in reqs]


def status(signoff, copy=None):
    """signed | declined | pending. A template sign-off lapses when the copy it was given for has changed."""
    if signoff["id"] == "template_registration" and signoff["status"] == "signed" and signoff.get("copy_hash") != copy_hash(copy):
        return "pending"
    return signoff["status"]


def outstanding(decision):
    copy = (decision.get("draft") or {}).get("copy")
    return [s for s in decision.get("signoffs") or [] if status(s, copy) != "signed"]
