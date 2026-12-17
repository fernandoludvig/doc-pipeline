import base64
import json

from docpipe import upload_api

MB = 1024 * 1024


def call(method, path, body=None, query=None):
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}, "headers": {},
             "queryStringParameters": query, "body": json.dumps(body) if body is not None else None}
    resp = upload_api.handler(event, None)
    is_json = resp["headers"]["Content-Type"].startswith("application/json")
    return resp["statusCode"], json.loads(resp["body"]) if is_json else resp["body"]


def test_page(aws):
    status, body = call("GET", "/")
    assert status == 200 and "<html" in body.lower()


def test_rejects_non_pdf(aws):
    assert call("POST", "/uploads", {"filename": "x.exe", "size": 100})[0] == 400


def test_rejects_oversized(aws):
    assert call("POST", "/uploads", {"filename": "x.pdf", "size": 5 * MB + 1})[0] == 400


def test_rejects_bad_size(aws):
    assert call("POST", "/uploads", {"filename": "x.pdf", "size": "big"})[0] == 400
    assert call("POST", "/uploads", {"filename": "x.pdf", "size": 0})[0] == 400


def test_presigned_post_has_size_and_type_conditions(aws):
    status, body = call("POST", "/uploads", {"filename": "Invoice.PDF", "size": 1000})
    assert status == 200
    assert body["doc_id"].startswith("uploads/") and body["doc_id"].endswith(".pdf")
    assert body["fields"]["key"] == body["doc_id"]
    policy = json.loads(base64.b64decode(body["fields"]["policy"]))
    conds = policy["conditions"]
    assert ["content-length-range", 1, 5 * MB] in conds
    assert {"Content-Type": "application/pdf"} in conds


def test_quota_exhausted_returns_429(aws, monkeypatch):
    monkeypatch.setenv("DAILY_LIMIT", "3")
    codes = [call("POST", "/uploads", {"filename": "x.pdf", "size": 10})[0] for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_status_endpoint_returns_result(store):
    store.put("uploads/abc.pdf", {"total": "1.00"}, [], "delivered")
    status, body = call("GET", "/status", query={"doc_id": "uploads/abc.pdf"})
    assert status == 200 and body["status"] == "delivered" and body["invoice"]["total"] == "1.00"


def test_status_not_processed_yet(store):
    assert call("GET", "/status", query={"doc_id": "uploads/new.pdf"})[1] == {"status": "processing"}


def test_status_only_for_uploads(store):
    assert call("GET", "/status", query={"doc_id": "other/secret.pdf"})[0] == 400


def test_status_while_processing(store):
    store.claim("uploads/p.pdf")
    assert call("GET", "/status", query={"doc_id": "uploads/p.pdf"})[1] == {"status": "processing"}


def test_presigned_post_uses_regional_endpoint(aws):
    """Seen on AWS: a new bucket outside us-east-1 answers the global endpoint with 307."""
    url = call("POST", "/uploads", {"filename": "x.pdf", "size": 10})[1]["url"]
    assert url.startswith("https://docs.s3.us-east-1.amazonaws.com")
