"""Step 12: the decision inbox API. Reads decisions and calls approval; never talks to the agent's tools
(see section 7 of the deployment guide). Pure functions below are what the AWS routes and a local dev
server both call, so the same logic runs locally (against data/state/state.json) and on Lambda (against
DynamoDB, set by MS_TABLE).

Routes (API Gateway HTTP API, Lambda proxy v2):
  GET  /decisions                     all decisions: those waiting for a person first, highest confidence score
                                      first, then the rest newest first; ?status=pending_approval to filter
  GET  /decisions/{offer_id}          one decision, with a signed poster link if MS_BUCKET is set
  POST /decisions/{offer_id}/approval {"outcome": "approve|edit|reject", "reason": "...", "action_id": "...",
                                       "acknowledged": ["R29", "ROI"]}
  POST /decisions/{offer_id}/signoffs/{signoff_id}   {"outcome": "sign|decline", "note": "...", "details": {...}}
                                      a party other than the cost approver; the role must be allowed to sign for it
  GET  /log                           the decision log
  GET  /summary                       as_of, budget left by month, the next calendar rule, counts by status, and
                                      llm_ops: the override rate, model-call cost and latency, the last eval score
  GET  /reference                     our own campaign calendar and the action library
  GET  /feed                          live competitor Instagram posts and news headlines (src/live_feed.py); read-only,
                                      cached for a minute, ?fresh=1 to fetch again now; each row says whether the
                                      agent has read it and what it decided
  POST /feed/run                      {"id": "<feed row id>"}: an approver asks the agent to read one feed item. It
                                      becomes an offer (LIVE-<brand>-<n>) and goes through the same tools and rules
  POST /replay                        Director of Marketing or above only, one at a time (State.try_start_replay
                                       refuses a second call for 10 minutes); fans out one async invocation per
                                       new offer (never one invocation looping over all of them - each offer's
                                       `invoke_agent_runtime` call is itself synchronous and can take minutes)

The approver's name and role come from the Cognito sign-in token (the `custom:role` and `cognito:username`
claims), never from the request body - see deploy_inbox.py for why a custom attribute is used instead of
groups. Refusals from approval.ApprovalError come back as HTTP 409 so the inbox card can show the rule name.

  .venv/bin/python src/inbox_api.py --serve 8501      # local dev server, no AWS, no auth (see DevAuth below)
"""
from pathlib import Path
import datetime as dt, json, os, re, sys, threading, uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_feed, llm_ops, signoffs  # noqa: E402
from approval import ROLES, ApprovalError, acknowledgements, approve, sign_off, upgrade  # noqa: E402
from decision_core import DATA, by_id, confidence_weights, gross_margin, load, num, score_decision, score_relevance  # noqa: E402
from state import State  # noqa: E402
from understand_offer import now as runtime_now  # noqa: E402


def replay_min_role():
    """Director of Marketing or above: replay spends real Bedrock calls. Read when used, not at import: on Lambda the
    approval matrix is only on disk after the first request has synced data/ from S3."""
    return ROLES[1]

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "authorization,content-type",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
}


# ---------- pure functions: no AWS, no HTTP, easy to test ----------
def all_offers(state):
    """The pack's offers plus those a person raised from the live feed."""
    return {**{o["offer_id"]: o for o in load("signals/offers.json")}, **{i: doc["offer"] for i, doc in state.live().items()}}


def list_decisions(state, status=None):
    offers = all_offers(state)
    rows = state.all_decisions()
    if status:
        rows = [d for d in rows if d["status"] == status]
    rows.sort(key=lambda d: offers.get(d["offer_id"], {}).get("first_seen", ""), reverse=True)  # newest first
    refs = (by_id(load("reference/actions/action_library.json"), "action_id"),
            gross_margin(load("reference/loyalty/economics.json")), confidence_weights())
    rows = [score_decision(json.loads(json.dumps(d)), *refs) for d in rows]   # a copy; an older record gains its score
    # recommendations waiting for a person come first, surest first; the sort is stable, so the rest stay newest first
    ranked = lambda d: d["status"] in ("pending_approval", "needs_review") and d.get("confidence_score") is not None
    # plays held to the same cap tie on the score; the score before the cap then keeps the surer one first
    before = lambda d: (d.get("confidence_detail") or {}).get("before_cap") or d["confidence_score"]
    rows.sort(key=lambda d: (0, -d["confidence_score"], -before(d)) if ranked(d) else (1, 0, 0))
    keep = ("offer_id", "brand", "summary", "status", "trigger_name", "recommended_action_id",
            "recommended_action_name", "cost_inr", "approval_tier", "confidence", "confidence_score", "flags")
    metro_rows = {m["metro"]: m for m in load("reference/company/metros.json")}
    region_names = {r["region_code"]: r["region"] for r in load("reference/company/regions_stores.json")}

    def row(d):
        metros = d.get("metros") or offers.get(d["offer_id"], {}).get("metros") or []
        codes = {metro_rows[m]["region_code"] for m in metros if m in metro_rows}
        chosen = next((c for c in d.get("candidates") or [] if c["action_id"] == d.get("recommended_action_id")), {})
        ret = chosen.get("expected_return") or {}
        return {**{k: d.get(k) for k in keep}, "first_seen": offers.get(d["offer_id"], {}).get("first_seen"),
                "relevance": (d.get("relevance") or {}).get("level"),
                "relevance_score": (d.get("relevance") or {}).get("score"),
                "metros": metros, "regions": sorted(region_names.get(c, c) for c in codes),      # for the feed's filters
                "proposed_start": d.get("proposed_start"), "offer_start": (d.get("offer_dates") or {}).get("start"),
                "roi_pct": ret.get("roi_pct"), "net_profit_inr": ret.get("net_profit_inr")}   # modelled, recommended action
    return [row(d) for d in rows]


LOCAL_POSTERS = False                                    # set by --serve: the dev server hands out the image files itself


def poster_file(poster_id):
    """The poster's image on this machine, or None. The path comes from our own poster record, never from the request."""
    path = DATA / f"signals/posters/{poster_id}.json"
    if not re.fullmatch(r"PST-\d+", poster_id or "") or not path.exists():
        return None
    image = (json.loads(path.read_text(encoding="utf-8")) or {}).get("image_file")
    f = DATA.parent / image if image else None
    return f if f and f.is_file() else None


def poster_url(poster_id, expires=3600):
    bucket, prefix = os.environ.get("MS_BUCKET"), os.environ.get("MS_BUCKET_PREFIX", "data/")
    if not bucket:
        return f"/posters/{poster_id}" if LOCAL_POSTERS and poster_file(poster_id) else None
    path = DATA / f"signals/posters/{poster_id}.json"
    if not path.exists():
        return None
    p = json.loads(path.read_text(encoding="utf-8"))
    image = (p or {}).get("image_file")
    if not image:
        return None
    import boto3
    s3 = boto3.client("s3")
    key = prefix.rstrip("/") + "/" + image if not image.startswith(prefix) else image
    return s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires)


def get_decision(state, offer_id):
    d = state.decision(offer_id)
    if d is None:
        return None
    d = upgrade(json.loads(json.dumps(d)))               # a copy; an older record gains its sign-offs and soft rules
    score_decision(d)
    d["poster_urls"] = {pid: poster_url(pid) for pid in d.get("evidence", {}).get("poster_ids", [])}
    d.update(evidence_detail(d, state))
    copy = (d.get("draft") or {}).get("copy")
    for s in d.get("signoffs") or []:                    # a template sign-off lapses when the copy changes
        s["status"] = signoffs.status(s, copy)
        s["signed_by_roles"] = signoffs.PARTY_ROLES.get(s["party"], [])
    d["acknowledge"] = acknowledgements(state, d)        # recorded soft rules plus R04 overlaps with other pending plays
    d.update(waiting(d, runtime_now()))
    return d


def evidence_detail(d, state=None):
    """What the card shows beside the decision: the messages and posters it rests on, and our stores and members
    in the offer's metros. Read from the reference files on each request, never stored with the decision."""
    ev = d.get("evidence") or {}
    signals = by_id(load("signals/signals.json"), "signal_id")
    if state is not None:
        signals.update({s["signal_id"]: s for doc in state.live().values() for s in doc["signals"]})
    keep = ("signal_id", "channel", "received_at", "subject", "text", "account", "source_url")
    items = [{k: signals[i].get(k) for k in keep} for i in ev.get("signal_ids") or [] if i in signals]
    posters = []
    for pid in ev.get("poster_ids") or []:
        path = DATA / f"signals/posters/{pid}.json"
        if path.exists():
            p = json.loads(path.read_text(encoding="utf-8"))
            posters.append({"poster_id": pid, "extracted": p.get("extracted") or {}, "verified_by_human": p.get("verified_by_human")})
    metro_rows = by_id(load("reference/company/metros.json"), "metro")
    breakdown = [{"metro": m, "region": metro_rows[m]["region_code"], "rr_stores": int(num(metro_rows[m]["stores"])),
                  "rr_members": int(num(metro_rows[m]["active_members"]))} for m in d.get("metros") or [] if m in metro_rows]
    breakdown.sort(key=lambda r: -r["rr_stores"])
    return {"evidence_items": items, "posters_detail": posters,
            "geo": {"metros": d.get("metros") or [], "breakdown": breakdown,
                    "rr_stores_overlap": sum(r["rr_stores"] for r in breakdown),
                    "rr_members_overlap": sum(r["rr_members"] for r in breakdown)}}


def reference():
    """Our own calendar and the action library, for the page's calendar and playbook views."""
    return {"rr_calendar": load("reference/rules/campaign_calendar.json"),
            "action_library": load("reference/actions/action_library.json")}


def waiting(d, now):
    """What a pending decision is waiting on and whether it is late. Worked out on read, so nothing needs scheduling.
    `now` is the simulated business date; see the note on clocks in the implementation progress document."""
    if d.get("status") not in ("pending_approval", "needs_review"):
        return {"overdue": False, "escalate_to": None, "overdue_signoffs": []}
    late = lambda iso: bool(iso) and dt.datetime.fromisoformat(iso) < now
    copy = (d.get("draft") or {}).get("copy")
    roles, tier = list(ROLES), d.get("approval_tier")
    higher = roles[roles.index(tier) + 1:] if tier in roles else []
    overdue = late(d.get("approval_due_at"))
    return {"overdue": overdue, "escalate_to": higher[0] if overdue and higher else None,
            "overdue_signoffs": [s["id"] for s in d.get("signoffs") or [] if signoffs.status(s, copy) != "signed" and late(s.get("due_at"))]}


def decision_summary(state):
    now = runtime_now()
    budget = load("reference/rules/budget.json")
    key_dates = load("reference/rules/key_dates.json")
    rows = state.all_decisions()
    by_status = {}
    for d in rows:
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
    upcoming = sorted((k for k in key_dates if dt.date.fromisoformat(k["start"]) >= now.date()), key=lambda k: k["start"])
    open_rows = [d for d in rows if d["status"] in ("pending_approval", "needs_review")]
    return {
        "waiting_on_signoffs": sorted(d["offer_id"] for d in open_rows if signoffs.outstanding(d)),
        "overdue": sorted(d["offer_id"] for d in open_rows if waiting(d, now)["overdue"] or waiting(d, now)["overdue_signoffs"]),
        "signer_roles": signoffs.signer_roles(),
        "as_of": now.isoformat(),
        "budget_remaining_inr": {b["month"]: state.budget_remaining(b["month"], budget, b["pool"]) for b in budget},
        "next_calendar_rule": upcoming[0] if upcoming else None,
        "by_status": by_status,
        "roles": list(ROLES),
        # how often people overrule the agent, what the model calls cost, and the last golden-set score
        "llm_ops": llm_ops.ops(state),
    }


def do_approval(state, offer_id, outcome, approver, role, reason, action_id=None, acknowledged=None):
    try:
        d = approve(state, offer_id, outcome, approver, role, reason, {"action_id": action_id} if action_id else None,
                    acknowledged=acknowledged if isinstance(acknowledged, list) else None)
        return 200, d
    except ApprovalError as e:
        return 409, {"error": str(e)}


def do_signoff(state, offer_id, signoff_id, outcome, signer, role, note, details=None):
    try:
        return 200, sign_off(state, offer_id, signoff_id, outcome, signer, role, note, details if isinstance(details, dict) else None)
    except ApprovalError as e:
        return 409, {"error": str(e)}


def signoff_path(route):
    """'/decisions/SB01/signoffs/finance_price' -> ('SB01', 'finance_price'), else None."""
    parts = route.strip("/").split("/")
    return (parts[1], parts[3]) if len(parts) == 4 and parts[0] == "decisions" and parts[2] == "signoffs" else None


def decision_log(state):
    return state.read_log()


# ---------- replay: run the agent on every offer with no decision yet ----------
def new_offer_ids(state):
    offers = {o["offer_id"]: o for o in load("signals/offers.json")}
    return [oid for oid in offers if state.offer_status(oid) is None]


def run_replay_one(state, offer_id):
    """Invoke the deployed Strands agent on exactly one offer. Called once per new offer, each in its
    own async Lambda invocation (see handler's REPLAY_MARKER) - never one invocation looping over all of
    them, because `invoke_agent_runtime` is synchronous and a single offer can itself take minutes; looping
    inside one invocation would exceed the Lambda timeout long before reaching the later offers."""
    import boto3
    from botocore.config import Config
    arn = os.environ.get("AGENT_RUNTIME_ARN")
    if not arn:
        os.system(f"{sys.executable} {Path(__file__).parent / 'agent.py'} {offer_id}")  # local fallback, no Runtime deployed
        return
    # boto3's default read_timeout is 60s with up to 2 retries; invoke_agent_runtime blocks until the
    # agent finishes, which the docstring above says can take minutes, so the default would time out,
    # retry, and invoke the agent again for the same offer - more than once, inside this one 300-second
    # Lambda invocation. 290s (just under the Lambda timeout) and no retries means it fails once, cleanly,
    # instead of silently running the offer two or three times.
    dp = boto3.client("bedrock-agentcore", config=Config(read_timeout=290, retries={"max_attempts": 0}))
    dp.invoke_agent_runtime(agentRuntimeArn=arn, qualifier="DEFAULT",
                            runtimeSessionId=str(uuid.uuid4()) + "-ms-replay",
                            payload=json.dumps({"offer_id": offer_id}).encode())


REPLAY_MARKER = "_async_replay"


# ---------- live feed: a person picks one item and the agent reads it ----------
LIVE_STALLED_SECONDS = 600


def feed_view(state, fresh=False):
    """The feed, each row with what became of it: nothing yet, the agent is reading it, or the decision."""
    f = json.loads(json.dumps(live_feed.feed(fresh=fresh)))
    by_feed = {doc["feed_id"]: (offer_id, doc) for offer_id, doc in state.live().items()}
    now = dt.datetime.now(dt.timezone.utc)
    for r in f["rows"]:
        offer_id, doc = by_feed.get(r["id"], (None, None))
        r["offer_id"], r["run"], r["decision"], r["steps"] = offer_id, None, None, []
        if not offer_id:
            continue
        r["steps"] = state.load_work(offer_id).get("steps", [])   # the agent's tool calls so far
        d = state.decision(offer_id)
        if d is None:
            age = (now - dt.datetime.fromisoformat(doc["started_at"])).total_seconds()
            failed = bool(r["steps"]) and r["steps"][-1]["status"] == "failed"
            r["run"] = "stalled" if failed or age >= LIVE_STALLED_SECONDS else "running"
            continue
        chosen = next((c for c in d.get("candidates") or [] if c["action_id"] == d.get("recommended_action_id")), {})
        r["run"] = "done"
        score_relevance(d)                                # a decision recorded before the relevance score gains one
        r["decision"] = {**{k: d.get(k) for k in ("status", "summary", "trigger_id", "trigger_name", "recommended_action_id",
                                                 "recommended_action_name", "reason_code", "reason_note", "cost_inr",
                                                 "approval_tier", "justification", "justification_source", "suggestion",
                                                 "confidence_score")},
                         "audience_size": (d.get("audience") or {}).get("size"),
                         "evidence_tier": (d.get("evidence") or {}).get("tier"),
                         "relevance": (d.get("relevance") or {}).get("level"),
                         "relevance_reason": (d.get("relevance") or {}).get("reason"),     # the model's one sentence
                         "relevance_score": (d.get("relevance") or {}).get("score"),
                         "relevance_parts": (d.get("relevance") or {}).get("parts"),
                         "cost": chosen.get("cost"), "expected_return": chosen.get("expected_return"),
                         # the plays it weighed and did not choose, so a do-nothing still shows its arithmetic
                         "considered": [{"action_id": c["action_id"], "name": c.get("name"), "ok": c.get("ok"),
                                         "blocks": c.get("blocks") or [], "cost_inr": (c.get("cost") or {}).get("total_inr"),
                                         "roi_pct": (c.get("expected_return") or {}).get("roi_pct"),
                                         "net_profit_inr": (c.get("expected_return") or {}).get("net_profit_inr")}
                                        for c in d.get("candidates") or []
                                        if c["action_id"] not in (d.get("recommended_action_id"), "A00")]}
    return f


def start_live(state, feed_id):
    """(status, body, offer_id to run or None). Makes the offer for one feed item, once. An item whose run stopped
    without a decision may be started again; one that has a decision, or is being read now, is not run twice."""
    live = state.live()
    offer_id = next((i for i, doc in live.items() if doc["feed_id"] == feed_id), None)
    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    if offer_id:
        if state.offer_status(offer_id) is not None:
            return 409, {"error": f"this item already has a decision ({offer_id})", "offer_id": offer_id}, None
        doc = live[offer_id]
        steps = state.load_work(offer_id).get("steps", [])
        failed = bool(steps) and steps[-1]["status"] == "failed"
        age = (dt.datetime.fromisoformat(started_at) - dt.datetime.fromisoformat(doc["started_at"])).total_seconds()
        if not failed and age < LIVE_STALLED_SECONDS:
            return 409, {"error": f"the agent is already reading this item ({offer_id})", "offer_id": offer_id}, None
        state.save_work(offer_id, steps=[])                 # a fresh trail for the new run
        state.save_live(doc["offer"], doc["signals"], feed_id, started_at)
        return 202, {"status": "agent started again", "offer_id": offer_id}, offer_id
    row = next((r for r in live_feed.feed()["rows"] if r["id"] == feed_id), None)
    if row is None:
        return 404, {"error": "that item is no longer in the feed; fetch the feed again"}, None
    offer, signals = live_feed.make_offer(row, list(live))
    state.save_live(offer, signals, feed_id, started_at)
    return 202, {"status": "agent started", "offer_id": offer["offer_id"]}, offer["offer_id"]


# ---------- Lambda handler (API Gateway HTTP API, payload format 2.0) ----------
def _sync_data():
    import boto3
    s3, bucket = boto3.client("s3"), os.environ["MS_BUCKET"]
    prefix = os.environ.get("MS_BUCKET_PREFIX", "data/")
    dest_root = os.environ.get("MS_DATA_DIR", "/tmp/data")
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            # poster images stay in S3: the page gets a signed link to them, and nothing here opens the file
            if key.endswith("/") or "/eval/" in key or "/state/" in key or "/posters/images/" in key:
                continue
            rel = key[len(prefix):] if key.startswith(prefix) else key
            dest = os.path.join(dest_root, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            s3.download_file(bucket, key, dest)


_SYNCED = False


def _claims(event):
    return ((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt", {}).get("claims", {}) or {}


def _response(status, body, extra_headers=None):
    return {"statusCode": status, "headers": {"Content-Type": "application/json", **CORS_HEADERS, **(extra_headers or {})},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


def handler(event, context):
    global _SYNCED
    if os.environ.get("MS_BUCKET") and not _SYNCED:
        _sync_data()                         # must happen before anything below reads data/, replay included
        _SYNCED = True

    if REPLAY_MARKER in event:               # one offer, self-invoked asynchronously by the /replay route below
        run_replay_one(State(), event[REPLAY_MARKER])
        return {"ok": True}

    method = (event.get("requestContext", {}).get("http") or {}).get("method", "GET")
    route = event.get("rawPath", "/")
    if method == "OPTIONS":
        return _response(200, {})

    state = State()
    try:
        if route == "/decisions" and method == "GET":
            q = event.get("queryStringParameters") or {}
            return _response(200, list_decisions(state, q.get("status")))
        if route.startswith("/decisions/") and route.count("/") == 2 and method == "GET":
            offer_id = route.rsplit("/", 1)[-1]
            d = get_decision(state, offer_id)
            return _response(404, {"error": "not found"}) if d is None else _response(200, d)
        if method == "POST" and (route.endswith("/approval") or signoff_path(route)):
            try:
                body = json.loads(event.get("body") or "{}")
            except json.JSONDecodeError:
                return _response(400, {"error": "request body is not valid JSON"})
            if not isinstance(body, dict):
                return _response(400, {"error": "request body must be a JSON object"})
            claims = _claims(event)
            who = claims.get("cognito:username") or claims.get("email") or claims.get("username")
            role = claims.get("custom:role")
            if signoff_path(route):                      # a party's sign-off: never a cost approver's role
                offer_id, signoff_id = signoff_path(route)
                if not who or role not in signoffs.signer_roles():
                    return _response(403, {"error": "sign-in token has no role that may record a sign-off"})
                status, d = do_signoff(state, offer_id, signoff_id, body.get("outcome"), who, role, body.get("note"), body.get("details"))
                return _response(status, d)
            offer_id = route.split("/")[2]
            if not who or role not in ROLES:
                return _response(403, {"error": "sign-in token has no usable approver name or role"})
            status, d = do_approval(state, offer_id, body.get("outcome"), who, role, body.get("reason"), body.get("action_id"),
                                    body.get("acknowledged"))
            return _response(status, d)
        if route == "/log" and method == "GET":
            return _response(200, decision_log(state))
        if route == "/summary" and method == "GET":
            return _response(200, decision_summary(state))
        if route == "/reference" and method == "GET":
            return _response(200, reference())
        if route == "/feed" and method == "GET":             # live Instagram posts and news headlines; read-only
            return _response(200, feed_view(state, fresh=(event.get("queryStringParameters") or {}).get("fresh") == "1"))
        if route == "/feed/run" and method == "POST":       # a cost approver asks the agent to read one feed item
            if _claims(event).get("custom:role") not in ROLES:
                return _response(403, {"error": "running the agent needs an approver role"})
            try:
                feed_id = json.loads(event.get("body") or "{}").get("id")
            except json.JSONDecodeError:
                return _response(400, {"error": "request body is not valid JSON"})
            status, body, offer_id = start_live(state, feed_id)
            if offer_id:                                    # its own async invocation, as for replay: it can take minutes
                import boto3
                boto3.client("lambda").invoke(FunctionName=context.function_name, InvocationType="Event",
                                              Payload=json.dumps({REPLAY_MARKER: offer_id}).encode())
            return _response(status, body)
        if route == "/replay" and method == "POST":
            role = _claims(event).get("custom:role")
            if role not in ROLES or ROLES.index(role) < ROLES.index(replay_min_role()):
                return _response(403, {"error": f"replay needs {replay_min_role()} or above"})
            if not state.try_start_replay():
                return _response(409, {"error": "a replay is already running; try again shortly"})
            import boto3
            lam = boto3.client("lambda")
            started = []
            for offer_id in new_offer_ids(state):           # one async invocation per offer: see run_replay_one
                lam.invoke(FunctionName=context.function_name, InvocationType="Event",
                          Payload=json.dumps({REPLAY_MARKER: offer_id}).encode())
                started.append(offer_id)
            return _response(202, {"status": "replay started", "offers": started})
        return _response(404, {"error": f"no route for {method} {route}"})
    except Exception as e:  # noqa: BLE001 - surfaced to the inbox as a 500, never crashes the Lambda silently
        return _response(500, {"error": str(e)})


# ---------- local dev server: no AWS, no Cognito, approver/role from headers ----------
class DevAuth:
    """Only for `--serve`: the deployed route reads the approver and role from a Cognito JWT and nothing else.
    A built page (frontend/) only ever sends that token. The one page that sends X-Dev-Approver/X-Dev-Role is
    the Vite dev server (`npm run dev` with no Cognito client id set), which reaches this server through its
    own same-origin proxy; that code is compiled out of `npm run build`, and this server's CORS does not allow
    those headers from a page served anywhere else. curl and scripts can send them directly."""
    HEADER_APPROVER, HEADER_ROLE = "X-Dev-Approver", "X-Dev-Role"


def _serve(port):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlparse, parse_qs

    global LOCAL_POSTERS
    LOCAL_POSTERS = True
    state_lock = threading.Lock()
    live_run = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def _send(self, status, body):
            data = json.dumps(body, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            for k, v in CORS_HEADERS.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self._send(200, {})

        def do_GET(self):
            u = urlparse(self.path)
            if u.path.startswith("/posters/"):
                f = poster_file(u.path.rsplit("/", 1)[-1])
                if f is None:
                    return self._send(404, {"error": "no such poster"})
                data = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png" if f.suffix.lower() == ".png" else "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            with state_lock:
                state = State()
                if u.path == "/decisions":
                    q = parse_qs(u.query)
                    return self._send(200, list_decisions(state, (q.get("status") or [None])[0]))
                if u.path.startswith("/decisions/"):
                    d = get_decision(state, u.path.rsplit("/", 1)[-1])
                    return self._send(404, {"error": "not found"}) if d is None else self._send(200, d)
                if u.path == "/log":
                    return self._send(200, decision_log(state))
                if u.path == "/summary":
                    return self._send(200, decision_summary(state))
                if u.path == "/reference":
                    return self._send(200, reference())
            if u.path == "/feed":                               # the network calls happen outside the state lock
                live_feed.feed(fresh=parse_qs(u.query).get("fresh") == ["1"])
                with state_lock:                                # agent_busy: this server reads one item at a time
                    return self._send(200, {**feed_view(State()), "agent_busy": live_run.locked()})
            self._send(404, {"error": "no route"})

        def do_POST(self):
            u = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "request body is not valid JSON"})
            with state_lock:
                state = State()
                approver, role = self.headers.get(DevAuth.HEADER_APPROVER), self.headers.get(DevAuth.HEADER_ROLE)
                if signoff_path(u.path):
                    if not approver or role not in signoffs.signer_roles():
                        return self._send(403, {"error": f"set {DevAuth.HEADER_APPROVER} and a signing role in {DevAuth.HEADER_ROLE}"})
                    status, d = do_signoff(state, *signoff_path(u.path), body.get("outcome"), approver, role, body.get("note"), body.get("details"))
                    return self._send(status, d)
                if u.path.endswith("/approval") and u.path.startswith("/decisions/"):
                    offer_id = u.path.split("/")[2]
                    if not approver or role not in ROLES:
                        return self._send(403, {"error": f"set {DevAuth.HEADER_APPROVER} and {DevAuth.HEADER_ROLE} headers"})
                    status, d = do_approval(state, offer_id, body.get("outcome"), approver, role, body.get("reason"), body.get("action_id"),
                                            body.get("acknowledged"))
                    return self._send(status, d)
                if u.path == "/feed/run":
                    if role not in ROLES:
                        return self._send(403, {"error": f"set an approver role in {DevAuth.HEADER_ROLE}"})
                    # One at a time here: the agent runs as a second process that rewrites the whole state.json when
                    # it saves, so an offer added while it runs would be lost. DynamoDB on AWS has no such limit.
                    if not live_run.acquire(blocking=False):
                        return self._send(409, {"error": "the agent is reading another item; wait for it to finish"})
                    status, d, offer_id = start_live(state, body.get("id"))
                    if not offer_id:
                        live_run.release()
                        return self._send(status, d)

                    def run_one():
                        try:
                            run_replay_one(State(), offer_id)
                        finally:
                            live_run.release()

                    threading.Thread(target=run_one, daemon=True).start()
                    return self._send(status, d)
                if u.path == "/replay":
                    if not state.try_start_replay():
                        return self._send(409, {"error": "a replay is already running; try again shortly"})
                    offers = new_offer_ids(state)

                    def run_sequentially():
                        # One thread, one offer at a time: the local JSON backend loads the whole
                        # state.json into memory and rewrites the whole file on every save (see
                        # State.save()), so two offers running at once each hold a stale copy and the
                        # later save silently overwrites the earlier one's decision. The Lambda's own
                        # per-offer fan-out (run_replay_one, invoked once per async self-invocation) does
                        # not have this problem: each invocation is backed by DynamoDB, where a save
                        # touches only that one offer's own item, not a whole-file snapshot of every offer.
                        for oid in offers:
                            run_replay_one(State(), oid)

                    threading.Thread(target=run_sequentially, daemon=True).start()
                    return self._send(202, {"status": "replay started", "offers": offers})
            self._send(404, {"error": "no route"})

        def log_message(self, fmt, *args):
            print("[inbox-api]", fmt % args)

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"inbox API dev server on http://127.0.0.1:{port} (no auth; use X-Dev-Approver / X-Dev-Role headers)")
    srv.serve_forever()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        i = sys.argv.index("--serve")
        _serve(int(sys.argv[i + 1]) if len(sys.argv) > i + 1 and sys.argv[i + 1].isdigit() else 8501)
    else:
        print(json.dumps(decision_summary(State()), indent=1, default=str))
