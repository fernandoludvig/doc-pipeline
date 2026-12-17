import json

import pytest

from docpipe import handlers, review_api

GOOD = {"vendor_name": "Acme", "vendor_tax_id": "11.222.333/0001-81", "invoice_number": "INV-1",
        "issue_date": "2026-12-01", "due_date": "2026-12-31", "currency": "BRL",
        "line_items": [{"description": "W", "quantity": "2", "unit_price": "10.00", "amount": "20.00"}],
        "subtotal": "20.00", "tax": "0", "total": "20.00"}
WRONG_TOTAL = {**GOOD, "total": "99.00"}


def call(method, path, body=None, token="secret"):
    headers = {"authorization": f"Bearer {token}"} if token else {}
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}, "headers": headers,
             "body": json.dumps(body) if body is not None else None, "isBase64Encoded": False}
    resp = review_api.handler(event, None)
    is_json = resp["headers"]["Content-Type"].startswith("application/json")
    return resp["statusCode"], json.loads(resp["body"]) if is_json else resp["body"]


@pytest.fixture
def hooks(aws, monkeypatch):
    sent = []
    monkeypatch.setattr(handlers, "send_webhook", lambda url, payload, timeout=5: sent.append(payload))
    return sent


def test_page_needs_no_token(aws):
    status, body = call("GET", "/", token=None)
    assert status == 200 and "<html" in body.lower()


def test_requires_token(aws):
    assert call("GET", "/pending", token=None)[0] == 401
    assert call("GET", "/pending", token="wrong")[0] == 401


def test_pending_lists_only_pending(store, hooks):
    store.put("uploads/a.pdf", WRONG_TOTAL, [{"code": "total_mismatch", "field": "total", "detail": ""}],
              "pending_review")
    store.put("uploads/b.pdf", {**GOOD, "invoice_number": "INV-2"}, [], "delivered")
    status, body = call("GET", "/pending")
    assert status == 200
    assert [d["doc_id"] for d in body] == ["uploads/a.pdf"]
    assert body[0]["issues"][0]["code"] == "total_mismatch"
    assert "uploads/a.pdf" in body[0]["pdf_url"]


def test_approve_valid_correction_delivers(store, hooks):
    store.put("uploads/a.pdf", WRONG_TOTAL, [{"code": "total_mismatch"}], "pending_review")
    status, body = call("POST", "/approve", {"doc_id": "uploads/a.pdf", "invoice": GOOD})
    assert (status, body["status"]) == (200, "delivered")
    assert store.get("uploads/a.pdf")["invoice"]["total"] == "20.00"
    assert hooks[0]["invoice"]["total"] == "20.00"


def test_approve_still_invalid_returns_422(store, hooks):
    store.put("uploads/a.pdf", WRONG_TOTAL, [{"code": "total_mismatch"}], "pending_review")
    status, body = call("POST", "/approve", {"doc_id": "uploads/a.pdf", "invoice": WRONG_TOTAL})
    assert status == 422 and body["issues"][0]["code"] == "total_mismatch"
    assert store.get("uploads/a.pdf")["status"] == "pending_review"
    assert hooks == []


def test_reviewer_can_approve_flagged_duplicate(store, hooks):
    store.put("uploads/a.pdf", GOOD, [], "delivered")
    store.put("uploads/b.pdf", GOOD, [{"code": "duplicate"}], "pending_review")
    status, _ = call("POST", "/approve", {"doc_id": "uploads/b.pdf", "invoice": GOOD})
    assert status == 200


def test_approve_unknown_doc_404(store, hooks):
    assert call("POST", "/approve", {"doc_id": "nope.pdf", "invoice": GOOD})[0] == 404


def test_approve_already_delivered_409(store, hooks):
    store.put("uploads/a.pdf", GOOD, [], "delivered")
    assert call("POST", "/approve", {"doc_id": "uploads/a.pdf", "invoice": GOOD})[0] == 409
    assert hooks == []


def test_bad_json_400(aws):
    event = {"rawPath": "/approve", "requestContext": {"http": {"method": "POST"}},
             "headers": {"authorization": "Bearer secret"}, "body": "{not json"}
    assert review_api.handler(event, None)["statusCode"] == 400


def test_pdf_url_uses_regional_endpoint(store, hooks):
    store.put("uploads/a.pdf", WRONG_TOTAL, [{"code": "total_mismatch"}], "pending_review")
    assert call("GET", "/pending")[1][0]["pdf_url"].startswith("https://docs.s3.us-east-1.amazonaws.com/")
