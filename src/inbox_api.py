"""Step 12: the decision inbox API. Reads decisions and calls approval; never talks to the agent's tools
(see section 7 of the deployment guide). Pure functions below are what the AWS routes and a local dev
server both call, so the same logic runs locally (against data/state/state.json) and on Lambda (against
DynamoDB, set by MS_TABLE).

Routes (API Gateway HTTP API, Lambda proxy v2):
  GET  /decisions                     all decisions, newest first; ?status=pending_approval to filter
  GET  /decisions/{offer_id}          one decision, with a signed poster link if MS_BUCKET is set
  POST /decisions/{offer_id}/approval {"outcome": "approve|edit|reject", "reason": "...", "action_id": "..."}
  GET  /log                           the decision log
  GET  /summary                       as_of, budget left by month, the next calendar rule, counts by status
  POST /replay                        run the agent (Runtime) on every offer with no decision yet; returns at once

The approver's name and role come from the Cognito sign-in token (the `custom:role` and `cognito:username`
claims), never from the request body - see deploy_inbox.py for why a custom attribute is used instead of
groups. Refusals from approval.ApprovalError come back as HTTP 409 so the inbox card can show the rule name.

  .venv/bin/python src/inbox_api.py --serve 8501      # local dev server, no AWS, no auth (see DevAuth below)
"""
from pathlib import Path
import datetime as dt, json, os, sys, threading, uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from approval import ROLES, ApprovalError, approve  # noqa: E402
from decision_core import DATA, load, num  # noqa: E402
from evaluate import report as eval_report  # noqa: E402
from state import State  # noqa: E402
from understand_offer import now as runtime_now  # noqa: E402

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "authorization,content-type",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
}


# ---------- pure functions: no AWS, no HTTP, easy to test ----------
def list_decisions(state, status=None):
    offers = {o["offer_id"]: o for o in load("signals/offers.json")}
    rows = state.all_decisions()
    if status:
        rows = [d for d in rows if d["status"] == status]
    rows.sort(key=lambda d: offers.get(d["offer_id"], {}).get("first_seen", ""))
    keep = ("offer_id", "brand", "summary", "status", "trigger_name", "recommended_action_id",
            "recommended_action_name", "cost_inr", "approval_tier", "confidence", "flags")
    return [{**{k: d.get(k) for k in keep}, "first_seen": offers.get(d["offer_id"], {}).get("first_seen")} for d in rows]


def poster_url(poster_id, expires=3600):
    bucket, prefix = os.environ.get("MS_BUCKET"), os.environ.get("MS_BUCKET_PREFIX", "data/")
    if not bucket:
        return None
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
    d = dict(d)
    d["poster_urls"] = {pid: poster_url(pid) for pid in d.get("evidence", {}).get("poster_ids", [])}
    return d


def decision_summary(state):
    now = runtime_now()
    budget = load("reference/rules/budget.json")
    key_dates = load("reference/rules/key_dates.json")
    rows = state.all_decisions()
    by_status = {}
    for d in rows:
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
    upcoming = sorted((k for k in key_dates if dt.date.fromisoformat(k["start"]) >= now.date()), key=lambda k: k["start"])
    return {
        "as_of": now.isoformat(),
        "budget_remaining_inr": {b["month"]: state.budget_remaining(b["month"], budget, b["pool"]) for b in budget},
        "next_calendar_rule": upcoming[0] if upcoming else None,
        "by_status": by_status,
        "roles": list(ROLES),
    }


def do_approval(state, offer_id, outcome, approver, role, reason, action_id=None):
    try:
        d = approve(state, offer_id, outcome, approver, role, reason, {"action_id": action_id} if action_id else None)
        return 200, d
    except ApprovalError as e:
        return 409, {"error": str(e)}


def decision_log(state):
    return state.read_log()


# ---------- replay: run the agent on every offer with no decision yet ----------
def new_offer_ids(state):
    offers = {o["offer_id"]: o for o in load("signals/offers.json")}
    return [oid for oid in offers if state.offer_status(oid) is None]


def run_replay(state):
    """Invoke the deployed Strands agent once per new offer. Meant to run inside an async Lambda
    invocation (see handler's REPLAY_MARKER), because a full run takes minutes."""
    import boto3
    arn = os.environ.get("AGENT_RUNTIME_ARN")
    if not arn:
        for offer_id in new_offer_ids(state):
            os.system(f"{sys.executable} {Path(__file__).parent / 'agent.py'} {offer_id}")  # local fallback, no Runtime deployed
        return
    dp = boto3.client("bedrock-agentcore")
    for offer_id in new_offer_ids(state):
        dp.invoke_agent_runtime(agentRuntimeArn=arn, qualifier="DEFAULT",
                                runtimeSessionId=str(uuid.uuid4()) + "-ms-replay",
                                payload=json.dumps({"offer_id": offer_id}).encode())


REPLAY_MARKER = "_async_replay"


# ---------- Lambda handler (API Gateway HTTP API, payload format 2.0) ----------
def _sync_data():
    import boto3
    s3, bucket = boto3.client("s3"), os.environ["MS_BUCKET"]
    prefix = os.environ.get("MS_BUCKET_PREFIX", "data/")
    dest_root = os.environ.get("MS_DATA_DIR", "/tmp/data")
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith("/") or "/eval/" in key or "/state/" in key:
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
    if event.get(REPLAY_MARKER):             # self-invoked asynchronously by the /replay route below
        run_replay(State())
        return {"ok": True}
    if os.environ.get("MS_BUCKET") and not _SYNCED:
        _sync_data()
        _SYNCED = True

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
        if route.endswith("/approval") and method == "POST":
            offer_id = route.split("/")[2]
            body = json.loads(event.get("body") or "{}")
            claims = _claims(event)
            approver = claims.get("cognito:username") or claims.get("email") or claims.get("username")
            role = claims.get("custom:role")
            if not approver or role not in ROLES:
                return _response(403, {"error": "sign-in token has no usable approver name or role"})
            status, d = do_approval(state, offer_id, body.get("outcome"), approver, role, body.get("reason"), body.get("action_id"))
            return _response(status, d)
        if route == "/log" and method == "GET":
            return _response(200, decision_log(state))
        if route == "/summary" and method == "GET":
            return _response(200, decision_summary(state))
        if route == "/replay" and method == "POST":
            import boto3
            boto3.client("lambda").invoke(FunctionName=context.function_name, InvocationType="Event",
                                          Payload=json.dumps({REPLAY_MARKER: True}).encode())
            return _response(202, {"status": "replay started"})
        return _response(404, {"error": f"no route for {method} {route}"})
    except Exception as e:  # noqa: BLE001 - surfaced to the inbox as a 500, never crashes the Lambda silently
        return _response(500, {"error": str(e)})


# ---------- local dev server: no AWS, no Cognito, approver/role from headers ----------
class DevAuth:
    """Only for `--serve`. The deployed route reads the approver and role from the JWT; this stand-in
    reads them from request headers so the inbox can be exercised before Cognito is wired to the page."""
    HEADER_APPROVER, HEADER_ROLE = "X-Dev-Approver", "X-Dev-Role"


def _serve(port):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlparse, parse_qs

    state_lock = threading.Lock()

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
            self._send(404, {"error": "no route"})

        def do_POST(self):
            u = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            with state_lock:
                state = State()
                if u.path.endswith("/approval") and u.path.startswith("/decisions/"):
                    offer_id = u.path.split("/")[2]
                    approver, role = self.headers.get(DevAuth.HEADER_APPROVER), self.headers.get(DevAuth.HEADER_ROLE)
                    if not approver or role not in ROLES:
                        return self._send(403, {"error": f"set {DevAuth.HEADER_APPROVER} and {DevAuth.HEADER_ROLE} headers"})
                    status, d = do_approval(state, offer_id, body.get("outcome"), approver, role, body.get("reason"), body.get("action_id"))
                    return self._send(status, d)
                if u.path == "/replay":
                    threading.Thread(target=run_replay, args=(state,), daemon=True).start()
                    return self._send(202, {"status": "replay started"})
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
