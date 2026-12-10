"""Order 7 (optional): create the AgentCore Memory resource for lessons (section 8 of the deployment
guide). Writes MS_MEMORY_ID into .env.agentcore; set it on the ms-tools and ms-inbox-api Lambdas to turn
on the side-channel writes in src/memory_store.py. The product does not depend on this - DynamoDB's
`lessons` stays authoritative - so skipping this script is fine if time runs out.

  .venv/bin/python scripts/deploy_memory.py
"""
from pathlib import Path
import sys, time

import boto3

ROOT = Path(__file__).resolve().parent.parent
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


def main():
    env = load_env()
    cp = boto3.client("bedrock-agentcore-control", region_name=env["AWS_REGION"])
    existing = next((m for m in cp.list_memories().get("memories", []) if m["name"] == "momentum_sense_lessons"), None)
    if existing:
        memory_id = existing["id"]
        print(f"memory already exists: {memory_id}")
    else:
        resp = cp.create_memory(
            name="momentum_sense_lessons",
            description="One lesson line per approval outcome, keyed by trigger id (order 11's learning loop).",
            memoryExecutionRoleArn=f"arn:aws:iam::{env['AWS_ACCOUNT_ID']}:role/nxt-hack-app-role",
            eventExpiryDuration=365,
            memoryStrategies=[{"semanticMemoryStrategy": {
                "name": "lessons", "namespaces": ["/lessons/{actorId}"]}}],
        )
        memory_id = resp["memory"]["id"]
        print(f"created memory: {memory_id}; waiting for it to become ACTIVE")
        for _ in range(60):
            status = cp.get_memory(memoryId=memory_id)["memory"]["status"]
            if status == "ACTIVE":
                break
            time.sleep(5)
        else:
            sys.exit(f"memory did not reach ACTIVE in time (last status: {status})")

    lines = ENV_FILE.read_text().splitlines()
    lines = [l for l in lines if not l.startswith("MS_MEMORY_ID=")]
    lines += ["", "# order 7: memory (written by scripts/deploy_memory.py)", f"MS_MEMORY_ID={memory_id}"]
    ENV_FILE.write_text("\n".join(lines) + "\n")
    print("MS_MEMORY_ID written to .env.agentcore")
    print("Set it as an env var on ms-tools and ms-inbox-api to turn on the side-channel writes.")


if __name__ == "__main__":
    main()
