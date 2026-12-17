"""Tiny helpers for Lambda Function URL (payload v2) handlers."""

import base64
import json
from pathlib import Path

STATIC = Path(__file__).parent / "static"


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
