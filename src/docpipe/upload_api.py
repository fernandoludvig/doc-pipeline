"""Public demo: hand out a presigned S3 POST for one PDF, capped per day, and report results."""

import os
import time
import uuid
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from docpipe.handlers import store
from docpipe.web import BadRequest, json_body, page, reply, request, s3_for_links

MAX_BYTES = 5 * 1024 * 1024
PREFIX = "uploads/"


def take_quota() -> bool:
    """Atomic daily counter; False once DAILY_LIMIT uploads were handed out today (UTC)."""
    table = boto3.resource("dynamodb").Table(os.environ["QUOTA_TABLE"])
    try:
        table.update_item(
            Key={"day": datetime.now(timezone.utc).date().isoformat()},
            UpdateExpression="ADD #c :one SET expires_at = :exp",
            ConditionExpression="attribute_not_exists(#c) OR #c < :limit",
            ExpressionAttributeNames={"#c": "count"},
            ExpressionAttributeValues={":one": 1, ":limit": int(os.environ["DAILY_LIMIT"]),
                                       ":exp": int(time.time()) + 2 * 86400},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def new_upload(body: dict) -> dict:
    name, size = body.get("filename"), body.get("size")
    if not isinstance(name, str) or not name.lower().endswith(".pdf"):
        raise BadRequest("only .pdf files are accepted")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_BYTES:
        raise BadRequest("file must be between 1 byte and 5 MB")
    if not take_quota():
        return reply(429, {"error": "daily demo limit reached, try again tomorrow"})
    key = f"{PREFIX}{uuid.uuid4()}.pdf"
    post = s3_for_links().generate_presigned_post(
        Bucket=os.environ["BUCKET"], Key=key, ExpiresIn=300,
        Fields={"Content-Type": "application/pdf"},
        Conditions=[{"Content-Type": "application/pdf"}, ["content-length-range", 1, MAX_BYTES]],
    )
    return reply(200, {"doc_id": key, "url": post["url"], "fields": post["fields"]})


def status(query: dict) -> dict:
    doc_id = query.get("doc_id") or ""
    if not doc_id.startswith(PREFIX) or ".." in doc_id:
        raise BadRequest("unknown document")
    doc = store().get(doc_id)
    if doc is None or doc["status"] == "processing":
        return reply(200, {"status": "processing"})
    return reply(200, {"status": doc["status"], "invoice": doc["invoice"], "issues": doc.get("issues", [])})


def handler(event, context):
    method, path, _ = request(event)
    try:
        if method == "GET" and path == "/":
            return page("upload.html")
        if method == "POST" and path == "/uploads":
            return new_upload(json_body(event))
        if method == "GET" and path == "/status":
            return status(event.get("queryStringParameters") or {})
    except BadRequest as e:
        return reply(400, {"error": str(e)})
    return reply(404, {"error": "not found"})
