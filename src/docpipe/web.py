"""Tiny helpers for Lambda Function URL (payload v2) handlers."""

import base64
import json
from pathlib import Path

import boto3
from botocore.config import Config

STATIC = Path(__file__).parent / "static"


def s3_for_links():
    """S3 client for presigned URLs on the regional endpoint: outside us-east-1 a new bucket answers the
    global endpoint with 307, which a browser POST does not survive."""
    region = boto3.session.Session().region_name
    return boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                        config=Config(s3={"addressing_style": "virtual"}))


class BadRequest(Exception):
    pass


def request(event) -> tuple[str, str, dict]:
    return event["requestContext"]["http"]["method"], event.get("rawPath") or "/", event.get("headers") or {}


def json_body(event) -> dict:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise BadRequest("invalid JSON") from e
    if not isinstance(body, dict):
        raise BadRequest("expected a JSON object")
    return body


def reply(status: int, obj) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(obj, default=str)}


def page(name: str) -> dict:
    return {"statusCode": 200, "headers": {"Content-Type": "text/html; charset=utf-8"},
            "body": (STATIC / name).read_text()}
