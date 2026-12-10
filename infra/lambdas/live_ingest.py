"""Scheduled live ingest: poll the live feed (Instagram + Google News, src/live_feed.py) and archive the raw
result in S3 under live/raw/, so there is a durable record of what each poll saw.

Raises when every source failed (bad token, quota, network), so the Lambda error alarm fires. A partial
failure is logged and returned but does not fail the run.
"""
import datetime as dt
import json
import os

import boto3

import live_feed


def handler(event, context):
    limit = int(os.environ.get("LIVE_INGEST_LIMIT", "5"))
    result = live_feed.feed(limit=limit, fresh=True)
    now = dt.datetime.now(dt.timezone.utc)
    key = f"live/raw/{now:%Y/%m/%d}/{now:%H%M%S}.json"
    boto3.client("s3").put_object(Bucket=os.environ["MS_BUCKET"], Key=key, ContentType="application/json",
                                  Body=json.dumps(result, ensure_ascii=False).encode())
    summary = {"key": key, "counts": result["counts"], "errors": result["errors"]}
    print(json.dumps(summary))
    if result["errors"] and not result["rows"]:
        raise RuntimeError(f"every live source failed: {result['errors']}")
    return summary
