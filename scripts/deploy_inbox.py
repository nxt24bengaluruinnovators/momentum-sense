"""Order 6: deploy the inbox API and write frontend/.env.local for the page. Idempotent: re-running updates
existing resources instead of failing. Reuses the Cognito pool, DynamoDB table and S3 bucket already
created for orders 1-5 (read from .env.agentcore).

Deviation from the deployment guide, noted in the progress doc: the guide suggests reading the approver's
role from `cognito:groups`. Cognito group names cannot contain spaces, and R01's role names do
("Loyalty Marketing Manager"), so this script instead sets a `custom:role` attribute on each user with
the exact role string approval.py expects. Simpler, and avoids a lossy name mapping both ways.

  .venv/bin/python scripts/deploy_inbox.py
"""
from pathlib import Path
import io, os, secrets, shutil, subprocess, sys, zipfile

import boto3

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from approval import ROLES  # noqa: E402

ENV_FILE = ROOT / ".env.agentcore"


def load_env():
    env = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v.split("#", 1)[0].strip()
    return env


HEADER = "# order 6: the inbox (written by scripts/deploy_inbox.py)"


def append_env(new_vars):
    """Replace only the keys in new_vars; never appends a second copy of HEADER on a re-run."""
    lines = [l for l in ENV_FILE.read_text().splitlines() if l != HEADER]
    keys = set(new_vars)
    lines = [l for l in lines if not any(l.startswith(f"{k}=") for k in keys)]
    if lines and lines[-1].strip():
        lines.append("")
    lines.append(HEADER)
    for k, v in new_vars.items():
        lines.append(f"{k}={v}")
    ENV_FILE.write_text("\n".join(lines) + "\n")


def ensure_user_pool_client(idp, pool_id):
    for c in idp.list_user_pool_clients(UserPoolId=pool_id, MaxResults=60)["UserPoolClients"]:
        if c["ClientName"] == "ms-inbox":
            return c["ClientId"]
    resp = idp.create_user_pool_client(
        UserPoolId=pool_id, ClientName="ms-inbox", GenerateSecret=False,
        ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        ReadAttributes=["custom:role", "email"],
    )
    return resp["UserPoolClient"]["ClientId"]


def ensure_custom_attribute(idp, pool_id):
    try:
        idp.add_custom_attributes(UserPoolId=pool_id,
                                  CustomAttributes=[{"Name": "role", "AttributeDataType": "String", "Mutable": True}])
    except idp.exceptions.InvalidParameterException as e:
        if "not unique" not in str(e) and "already exists" not in str(e):
            raise


def role_slug(role):
    return role.lower().replace(" ", "-")


def ensure_groups_and_demo_users(idp, pool_id):
    """One demo user per role so the inbox can be signed into right away. custom:role is what the API
    reads (see the module docstring for why, not a Cognito group). Usernames are role-first
    (<role-slug>.<person-id>) so the role is legible at the login screen, not buried after a person's name.

    Each user's password is generated once, at creation, and printed exactly once - never written to a
    file, never re-set on a later run. An operator who loses it resets it themselves
    (`aws cognito-idp admin-set-user-password`); this script does not hold a copy to fall back to, on
    purpose, so re-running it can never silently undo someone's password change or hand the account back
    to a value that may already be written down somewhere else (e.g. this file's own git history)."""
    demo_users = [(f"{role_slug(ROLES[0])}.santhosh", ROLES[0], "Santhosh"),
                  (f"{role_slug(ROLES[1])}.uma", ROLES[1], "Uma"),
                  (f"{role_slug(ROLES[2])}.priya", ROLES[2], "Priya")]
    created = []
    for username, role, display in demo_users:
        try:
            idp.admin_get_user(UserPoolId=pool_id, Username=username)
            idp.admin_update_user_attributes(UserPoolId=pool_id, Username=username,
                                             UserAttributes=[{"Name": "custom:role", "Value": role}])
            continue                       # existing user: role kept in sync, password left untouched
        except idp.exceptions.UserNotFoundException:
            pass
        idp.admin_create_user(UserPoolId=pool_id, Username=username, MessageAction="SUPPRESS",
                              UserAttributes=[{"Name": "custom:role", "Value": role},
                                              {"Name": "name", "Value": display},
                                              {"Name": "email", "Value": f"{username}@example.invalid"},
                                              {"Name": "email_verified", "Value": "true"}])
        password = secrets.token_urlsafe(12) + "!1Aa"  # the pool's password policy requires a symbol, a digit, upper and lower case
        idp.admin_set_user_password(UserPoolId=pool_id, Username=username, Password=password, Permanent=True)
        created.append((username, password))
    if created:
        print("New demo accounts (password shown once here only; this script keeps no copy of it):")
        for username, password in created:
            print(f"  {username}  {password}")
    else:
        print("Demo accounts already exist; passwords left as they are.")
    return [u for u, *_ in demo_users]


def _find_uv():
    """shutil.which("uv") misses it on this box, because uv lives in ~/.local/bin, which this script's
    own PATH does not include even though a login shell's does (CLAUDE.md names uv as the standard tool
    here). Check the common spots rather than hard-coding one user's home directory, and fail with a
    clear message instead of a bare FileNotFoundError from subprocess if none of them exist."""
    candidates = [shutil.which("uv"), str(Path.home() / ".local" / "bin" / "uv"), "/usr/local/bin/uv"]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise RuntimeError(f"uv not found (checked: {[c for c in candidates if c]}); install it or add it to PATH")


def build_zip():
    """A clean build dir every time - a file removed from src/ must not keep shipping in the zip just
    because an old build/inbox/ was left lying around from a previous run."""
    build_dir = ROOT / "build" / "inbox"
    shutil.rmtree(build_dir, ignore_errors=True)
    build_dir.mkdir(parents=True)
    for f in (ROOT / "src").glob("*.py"):
        (build_dir / f.name).write_bytes(f.read_bytes())
    # bedrock-agentcore, for memory_store.py's write_lesson_event: this is the Lambda approval.py's
    # add_lesson actually runs in (ms-tools never calls approve()), so this is the one that needs the
    # SDK bundled for MS_MEMORY_ID to do anything real instead of silently no-op'ing (see memory_store.py).
    subprocess.run([_find_uv(), "pip", "install", "--python-platform", "aarch64-manylinux2014", "--python-version", "3.13",
                    "--target", str(build_dir), "--only-binary=:all:", "bedrock-agentcore"], check=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in build_dir.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(build_dir))
    return buf.getvalue()


def ensure_lambda(lam, env):
    name = "ms-inbox-api"
    managed_vars = {"MS_BUCKET": env["MS_BUCKET"], "MS_BUCKET_PREFIX": env["MS_BUCKET_PREFIX"], "MS_DATA_DIR": "/tmp/data",
                    "MS_TABLE": env["MS_TABLE"], "AGENT_RUNTIME_ARN": env.get("AGENT_RUNTIME_ARN", "")}
    # AWS_REGION is reserved by Lambda; memory_store.py falls back to "us-west-2" when it's unset, which
    # is correct here since this stack only ever runs in that region (see .env.agentcore).
    if env.get("MS_MEMORY_ID"):               # set by scripts/deploy_memory.py; carried forward below if already set
        managed_vars["MS_MEMORY_ID"] = env["MS_MEMORY_ID"]
    if env.get("IG_ACCESS_TOKEN"):            # the live feed's Instagram token; without it the feed shows news only
        managed_vars["IG_ACCESS_TOKEN"] = env["IG_ACCESS_TOKEN"]
    zip_bytes = build_zip()
    try:
        existing = lam.get_function(FunctionName=name)
        current_vars = existing["Configuration"].get("Environment", {}).get("Variables", {})
        lam.update_function_code(FunctionName=name, ZipFile=zip_bytes)
        lam.get_waiter("function_updated").wait(FunctionName=name)
        # merge, don't replace: a variable set out of band (MS_MEMORY_ID before this script knew about
        # it, or anything set by hand) must survive a re-run, not get silently dropped.
        lam.update_function_configuration(FunctionName=name, Environment={"Variables": {**current_vars, **managed_vars}},
                                          Timeout=300, MemorySize=512)
        lam.get_waiter("function_updated").wait(FunctionName=name)
    except lam.exceptions.ResourceNotFoundException:
        lam.create_function(FunctionName=name, Runtime="python3.13", Architectures=["arm64"], Handler="inbox_api.handler",
                            Role=f"arn:aws:iam::{env['AWS_ACCOUNT_ID']}:role/nxt-hack-app-role",
                            Code={"ZipFile": zip_bytes}, Timeout=300, MemorySize=512,
                            Environment={"Variables": managed_vars})
        lam.get_waiter("function_active_v2").wait(FunctionName=name)
    lam.put_function_event_invoke_config(FunctionName=name, MaximumRetryAttempts=0)  # /replay's async self-invoke must not double-run an offer
    return lam.get_function(FunctionName=name)["Configuration"]["FunctionArn"]


def ensure_self_invoke_permission(lam, fn_arn, account_id):
    """/replay asynchronously re-invokes this same Lambda; it needs permission to invoke itself."""
    try:
        lam.add_permission(FunctionName="ms-inbox-api", StatementId="self-invoke-replay", Action="lambda:InvokeFunction",
                           Principal=account_id)
    except lam.exceptions.ResourceConflictException:
        pass


def ensure_http_api(apigw, lam, fn_arn, pool_id, region, client_id, account_id):
    name = "ms-inbox"
    existing = next((a for a in apigw.get_apis()["Items"] if a["Name"] == name), None)
    if existing:
        api_id = existing["ApiId"]
    else:
        api = apigw.create_api(Name=name, ProtocolType="HTTP",
                               CorsConfiguration={"AllowOrigins": ["*"], "AllowHeaders": ["authorization", "content-type"],
                                                  "AllowMethods": ["GET", "POST", "OPTIONS"]})
        api_id = api["ApiId"]

    issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
    authorizers = apigw.get_authorizers(ApiId=api_id)["Items"]
    auth = next((a for a in authorizers if a["Name"] == "ms-cognito"), None)
    if auth:
        auth_id = auth["AuthorizerId"]
    else:
        auth_id = apigw.create_authorizer(ApiId=api_id, AuthorizerType="JWT", IdentitySource=["$request.header.Authorization"],
                                          Name="ms-cognito", JwtConfiguration={"Audience": [client_id], "Issuer": issuer})["AuthorizerId"]

    integrations = apigw.get_integrations(ApiId=api_id)["Items"]
    integ = next((i for i in integrations if i.get("IntegrationUri") == fn_arn), None)
    if integ:
        integ_id = integ["IntegrationId"]
    else:
        integ_id = apigw.create_integration(ApiId=api_id, IntegrationType="AWS_PROXY", IntegrationUri=fn_arn,
                                            PayloadFormatVersion="2.0")["IntegrationId"]

    routes = [("GET /decisions", True), ("GET /decisions/{offer_id}", True), ("POST /decisions/{offer_id}/approval", True),
              ("POST /decisions/{offer_id}/signoffs/{signoff_id}", True),
              ("GET /log", True), ("GET /summary", True), ("GET /reference", True), ("POST /replay", True),
              ("GET /feed", True), ("POST /feed/run", True)]
    existing_routes = {r["RouteKey"]: r for r in apigw.get_routes(ApiId=api_id)["Items"]}
    for key, needs_auth in routes:
        if key in existing_routes:
            continue
        kwargs = {"ApiId": api_id, "RouteKey": key, "Target": f"integrations/{integ_id}"}
        if needs_auth:
            kwargs.update(AuthorizationType="JWT", AuthorizerId=auth_id)
        apigw.create_route(**kwargs)

    stages = apigw.get_stages(ApiId=api_id)["Items"]
    if not any(s["StageName"] == "$default" for s in stages):
        apigw.create_stage(ApiId=api_id, StageName="$default", AutoDeploy=True)

    try:
        lam.add_permission(FunctionName="ms-inbox-api", StatementId="apigw-invoke", Action="lambda:InvokeFunction",
                           Principal="apigateway.amazonaws.com", SourceArn=f"arn:aws:execute-api:{region}:{account_id}:{api_id}/*/*")
    except lam.exceptions.ResourceConflictException:
        pass

    return apigw.get_api(ApiId=api_id)["ApiEndpoint"]


def main():
    env = load_env()
    region, account_id, pool_id = env["AWS_REGION"], env["AWS_ACCOUNT_ID"], env["COGNITO_USER_POOL_ID"]
    idp = boto3.client("cognito-idp", region_name=region)
    lam = boto3.client("lambda", region_name=region)
    apigw = boto3.client("apigatewayv2", region_name=region)

    print("1/5 Cognito: custom:role attribute, app client, demo users")
    ensure_custom_attribute(idp, pool_id)
    client_id = ensure_user_pool_client(idp, pool_id)
    demo_usernames = ensure_groups_and_demo_users(idp, pool_id)

    print("2/5 packaging and deploying the ms-inbox-api Lambda")
    fn_arn = ensure_lambda(lam, env)
    ensure_self_invoke_permission(lam, fn_arn, account_id)

    print("3/5 API Gateway HTTP API with a Cognito JWT authorizer")
    api_endpoint = ensure_http_api(apigw, lam, fn_arn, pool_id, region, client_id, account_id)

    print("4/5 writing frontend/.env.local")       # non-secret ids; Vite reads it for `npm run dev` and `npm run build`
    (ROOT / "frontend" / ".env.local").write_text(
        f"VITE_API_BASE_URL={api_endpoint}\nVITE_COGNITO_REGION={region}\nVITE_COGNITO_CLIENT_ID={client_id}\n"
    )

    append_env({"INBOX_API_ENDPOINT": api_endpoint, "INBOX_CLIENT_ID": client_id})
    print("5/5 done.")
    print(f"API: {api_endpoint}")
    print(f"Run `npm install && npm run dev` in frontend/ and sign in with one of {demo_usernames} (password printed above if this run created them)")


if __name__ == "__main__":
    main()
