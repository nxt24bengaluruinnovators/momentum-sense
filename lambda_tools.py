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
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith("/") or "/eval/" in key or "/state/" in key:
                continue
            rel = key[len(prefix):] if key.startswith(prefix) else key
            dest = "/tmp/data/" + rel
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            s3.download_file(bucket, key, dest)


_sync_data()
from run_offer import Context          # noqa: E402  imported after the data is in place
from state import State                # noqa: E402
from tools import Toolbox               # noqa: E402

BOX = Toolbox(Context(use_model=True), State())


def handler(event, context):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    full = custom.get("bedrockAgentCoreToolName")
    name = full.split("___", 1)[1] if full else event.pop("_tool")
    return BOX.call(name, event)
