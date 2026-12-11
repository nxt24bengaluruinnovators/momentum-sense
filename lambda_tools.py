"""Lambda handler for the six Momentum Sense tools, behind AgentCore Gateway.

One cold start syncs data/ from S3 into /tmp, then every invocation dispatches
to Toolbox.call() by tool name. The Gateway passes the tool name in
context.client_context.custom["bedrockAgentCoreToolName"] as "ms___<tool>";
a direct `aws lambda invoke` has no Gateway context, so the event's "_tool"
key is used instead for testing.
"""
import os
import boto3


def _sync_data():
    s3, bucket = boto3.client("s3"), os.environ["MS_BUCKET"]
    prefix = os.environ.get("MS_BUCKET_PREFIX", "data/")
    dest_root = os.environ.get("MS_DATA_DIR", "/tmp/data")   # must track the same var the code reads DATA from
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


_sync_data()
from run_offer import Context          # noqa: E402  imported after the data is in place
from state import State                # noqa: E402
from tools import Toolbox               # noqa: E402


def handler(event, context):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    full = custom.get("bedrockAgentCoreToolName")
    name = full.split("___", 1)[-1] if full else event.pop("_tool", None)
    if not name:
        return {"error": "no tool name: the Gateway did not set bedrockAgentCoreToolName, and the event has no _tool"}
    # A fresh Context and Toolbox per call: ctx.now and the Toolbox's local caches must not carry over
    # between requests on a warm container, even though the data sync above is still once per cold start.
    box = Toolbox(Context(use_model=True), State())
    return box.call(name, event)
