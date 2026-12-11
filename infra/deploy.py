"""One command to deploy the whole of Momentum Sense:

  .venv/bin/python infra/deploy.py                 # build, deploy the stack, demo users, frontend
  .venv/bin/python infra/deploy.py --env prod      # infra/config/prod.json
  .venv/bin/python infra/deploy.py --synth         # build and synthesize only; no AWS changes
  .venv/bin/python infra/deploy.py --destroy       # delete the stack (retained data stays)

Steps:
  1. infra/build.py packages the Lambdas and the Runtime.
  2. Without `cdk bootstrap` (use_cdk_bootstrap false), make sure the asset bucket exists.
  3. If IG_ACCESS_TOKEN is set (environment or .env.agentcore), store it in Secrets Manager, or, when
     instagram_secret_name is null, hand it to the Lambdas directly as an environment variable.
  4. `cdk deploy` creates or updates the stack; its outputs go to infra/cdk-outputs-<env>.json.
  5. One Cognito demo user per approver role (password printed once, as scripts/deploy_inbox.py does).
  6. frontend/: write .env.production.local from the outputs, `npm run build`, upload, invalidate CloudFront.

Needs AWS credentials, Node.js (for npx aws-cdk) and `pip install -r infra/requirements.txt`.
"""
from pathlib import Path
import argparse, json, mimetypes, os, subprocess, sys, time

import boto3
from botocore.exceptions import ClientError

INFRA = Path(__file__).resolve().parent
ROOT = INFRA.parent
sys.path.insert(0, str(INFRA))
from app import asset_bucket_name, load_config  # noqa: E402
import build  # noqa: E402

CDK = ["npx", "--yes", "aws-cdk@2"]


def env_file_value(key):
    if os.environ.get(key):
        return os.environ[key]
    path = ROOT / ".env.agentcore"
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].split("#", 1)[0].strip() or None
    return None


def ensure_asset_bucket(s3, name, region):
    try:
        s3.head_bucket(Bucket=name)
        return
    except ClientError:
        pass
    print(f"creating asset bucket {name}")
    kwargs = {} if region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": region}}
    s3.create_bucket(Bucket=name, **kwargs)
    s3.put_public_access_block(Bucket=name, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})


def ensure_instagram_secret(sm, name, token):
    try:
        sm.put_secret_value(SecretId=name, SecretString=token)
    except sm.exceptions.ResourceNotFoundException:
        sm.create_secret(Name=name, SecretString=token, Description="Instagram Graph API token for the live feed")
    print(f"Instagram token stored in Secrets Manager as {name}")


def cdk(args, env_name, account):
    cmd = [*CDK, *args, "--app", f"{sys.executable} app.py", "-c", f"env={env_name}", "-c", f"account={account}"]
    subprocess.run(cmd, cwd=INFRA, check=True)


def create_demo_users(region, pool_id):
    sys.path.insert(0, str(ROOT / "scripts"))
    from deploy_inbox import ensure_groups_and_demo_users   # same users and roles as the hand-built stack
    return ensure_groups_and_demo_users(boto3.client("cognito-idp", region_name=region), pool_id)


def deploy_frontend(out, region):
    frontend = ROOT / "frontend"
    # .env.production.local wins over .env.local for `npm run build`, so a hand-deployed .env.local is left alone.
    (frontend / ".env.production.local").write_text(
        f"VITE_API_BASE_URL={out['ApiUrl'].rstrip('/')}\nVITE_COGNITO_REGION={region}\nVITE_COGNITO_CLIENT_ID={out['InboxClientId']}\n")
    subprocess.run(["npm", "ci"], cwd=frontend, check=True)
    subprocess.run(["npm", "run", "build"], cwd=frontend, check=True)
    s3 = boto3.client("s3", region_name=region)
    dist = frontend / "dist"
    for f in sorted(dist.rglob("*")):
        if f.is_file():
            key = str(f.relative_to(dist))
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            cache = "no-cache" if key == "index.html" else "public, max-age=31536000, immutable"
            s3.upload_file(str(f), out["WebBucket"], key, ExtraArgs={"ContentType": ctype, "CacheControl": cache})
    boto3.client("cloudfront").create_invalidation(DistributionId=out["DistributionId"], InvalidationBatch={
        "Paths": {"Quantity": 1, "Items": ["/*"]}, "CallerReference": str(time.time())})
    print(f"frontend uploaded: {out['WebUrl']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", default="dev")
    ap.add_argument("--synth", action="store_true", help="build and synthesize only")
    ap.add_argument("--destroy", action="store_true")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--skip-users", action="store_true")
    ap.add_argument("--skip-frontend", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.env)
    region = cfg.get("region") or "us-west-2"
    account = cfg.get("account") or boto3.client("sts", region_name=region).get_caller_identity()["Account"]

    if args.destroy:
        cdk(["destroy", cfg["stack_name"], "--force"], args.env, account)
        return

    if not args.skip_build:
        print("1/6 packaging")
        build.main()

    if args.synth:
        cdk(["synth", cfg["stack_name"], "--quiet"], args.env, account)
        print(f"synthesized to {INFRA / 'cdk.out'}")
        return

    if not cfg.get("use_cdk_bootstrap"):
        print("2/6 asset bucket")
        ensure_asset_bucket(boto3.client("s3", region_name=region), asset_bucket_name(cfg, account, region), region)

    token = env_file_value("IG_ACCESS_TOKEN")
    if token and cfg.get("instagram_secret_name"):
        print("3/6 Instagram secret")
        ensure_instagram_secret(boto3.client("secretsmanager", region_name=region), cfg["instagram_secret_name"], token)
    elif token:
        print("3/6 Instagram token passed to the Lambdas as an environment variable (no secret)")
        os.environ["IG_ACCESS_TOKEN"] = token

    print("4/6 cdk deploy")
    outputs_file = INFRA / f"cdk-outputs-{args.env}.json"
    cdk(["deploy", cfg["stack_name"], "--require-approval", "never", "--outputs-file", str(outputs_file)], args.env, account)
    out = json.loads(outputs_file.read_text())[cfg["stack_name"]]

    if not args.skip_users:
        print("5/6 Cognito demo users")
        create_demo_users(region, out["UserPoolId"])

    if not args.skip_frontend:
        print("6/6 frontend")
        deploy_frontend(out, region)

    print("\nDone.")
    for key in ("WebUrl", "ApiUrl", "RuntimeArn", "GatewayUrl"):
        print(f"  {key}: {out[key]}")


if __name__ == "__main__":
    main()
