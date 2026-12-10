"""CDK app: `cdk deploy -c env=dev` (or simply `python infra/deploy.py`).

Context:
  env        config file to use, infra/config/<env>.json (default: dev)
  build_dir  where infra/build.py left the zips (default: build/cdk)
"""
import json
import os
from pathlib import Path

import aws_cdk as cdk

from momentum_stack import MomentumSenseStack

ROOT = Path(__file__).resolve().parent.parent


def load_config(env_name):
    path = Path(__file__).resolve().parent / "config" / f"{env_name}.json"
    return json.loads(path.read_text())


def asset_bucket_name(cfg, account, region):
    return f"{cfg['prefix']}-cdk-assets-{account}-{region}"


def build_app(context=None):
    app = cdk.App(context=context or {})
    cfg = load_config(app.node.try_get_context("env") or "dev")
    account = cfg.get("account") or app.node.try_get_context("account") or os.environ.get("CDK_DEFAULT_ACCOUNT")
    region = cfg.get("region") or os.environ.get("CDK_DEFAULT_REGION") or "us-west-2"
    build_dir = Path(app.node.try_get_context("build_dir") or ROOT / "build" / "cdk")

    if cfg.get("use_cdk_bootstrap"):
        synthesizer = cdk.DefaultStackSynthesizer()
    else:
        # No `cdk bootstrap` (it creates IAM roles the sandbox may refuse): assets go to a plain bucket that
        # infra/deploy.py creates, and CloudFormation runs with the caller's own credentials.
        if not account:
            raise SystemExit("account unknown: set it in the config, pass -c account=..., or configure AWS credentials")
        synthesizer = cdk.CliCredentialsStackSynthesizer(file_assets_bucket_name=asset_bucket_name(cfg, account, region),
                                                         bucket_prefix="assets/")

    MomentumSenseStack(app, cfg["stack_name"], cfg=cfg, build_dir=build_dir, synthesizer=synthesizer,
                       env=cdk.Environment(account=account, region=region),
                       description="Momentum Sense: competitor-offer response agent on AgentCore")
    return app


if __name__ == "__main__":
    build_app().synth()
