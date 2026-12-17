"""Human review: list pending documents, approve a (corrected) invoice. Bearer-token protected."""

import hmac
import os
from dataclasses import asdict

import boto3

from docpipe.handlers import deliver, store
from docpipe.schema import invoice_from_dict, invoice_to_dict
from docpipe.store import PENDING
from docpipe.validate import validate
from docpipe.web import BadRequest, json_body, page, reply, request


def authorized(headers: dict) -> bool:
    got = headers.get("authorization", "")
    return hmac.compare_digest(got.encode(), f"Bearer {os.environ['REVIEW_TOKEN']}".encode())


def pending() -> dict:
    s3 = boto3.client("s3")
    docs = store().list_pending()
    return reply(200, [{
        "doc_id": d["doc_id"], "invoice": d["invoice"], "issues": d.get("issues", []),
        "pdf_url": s3.generate_presigned_url("get_object", ExpiresIn=900,
                                             Params={"Bucket": os.environ["BUCKET"], "Key": d["doc_id"]}),
    } for d in docs])


def approve(body: dict) -> dict:
    doc_id, raw = body.get("doc_id"), body.get("invoice")
    if not isinstance(doc_id, str) or not isinstance(raw, dict):
        raise BadRequest("doc_id and invoice are required")
    st = store()
    doc = st.get(doc_id)
    if doc is None:
        return reply(404, {"error": "not found"})
    if doc["status"] != PENDING:
        return reply(409, {"error": f"document is {doc['status']}"})
    inv = invoice_from_dict(raw)
    # Same rules as the pipeline. A duplicate flag is the reviewer's call, so it is not re-raised here.
    issues = validate(inv)
    if issues:
        return reply(422, {"issues": [asdict(i) for i in issues]})
    return reply(200, {"status": deliver(st, doc_id, invoice_to_dict(inv), os.environ["WEBHOOK_URL"])})


def handler(event, context):
    method, path, headers = request(event)
    if method == "GET" and path == "/":
        return page("review.html")
    if not authorized(headers):
        return reply(401, {"error": "unauthorized"})
    try:
        if method == "GET" and path == "/pending":
            return pending()
        if method == "POST" and path == "/approve":
            return approve(json_body(event))
    except BadRequest as e:
        return reply(400, {"error": str(e)})
    return reply(404, {"error": "not found"})
