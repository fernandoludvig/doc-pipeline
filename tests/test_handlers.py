import tempfile
from datetime import date
from pathlib import Path
from decimal import Decimal as D

import boto3
import pytest

from docpipe import handlers
from docpipe.extract import Usage
from docpipe.schema import Invoice, LineItem, invoice_to_dict
from evals.make_samples import render

VALID = Invoice(
    vendor_name="Acme", vendor_tax_id="11.222.333/0001-81", invoice_number="INV-1",
    issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="BRL",
    line_items=[LineItem("Widget", D("2"), D("10.00"), D("20.00"))],
    subtotal=D("20.00"), tax=D("0"), total=D("20.00"),
)


@pytest.fixture
def hooks(aws, monkeypatch):
    sent = []
    monkeypatch.setattr(handlers, "send_webhook", lambda url, payload, timeout=5: sent.append((url, payload)))
    return sent


def pdf_of(invoice: Invoice, printed: Invoice | None = None) -> bytes:
    """A real PDF printing `printed` (default: the invoice itself), so the grounding check has text."""
    shown = invoice_to_dict(printed or invoice)
    kind = "clean" if shown["vendor_name"] else "not_invoice"
    with tempfile.TemporaryDirectory() as d:
        render(Path(d) / "x.pdf", kind, shown)
        return (Path(d) / "x.pdf").read_bytes()


def run(monkeypatch, key, invoice, printed=None):
    """Same flow as infra/statemachine.asl.json."""
    boto3.client("s3").put_object(Bucket="docs", Key=key, Body=pdf_of(invoice, printed))
    monkeypatch.setattr(handlers, "extract", lambda pdf, client, model_id: (invoice, Usage(100, 50)))
    state = handlers.validate_handler(handlers.extract_handler({"bucket": "docs", "key": key}))
    out = handlers.review_enqueue_handler(state) if state["issues"] else handlers.store_handler(state)
    return out, handlers.store().get(key)


def test_pipeline_valid_invoice_delivered(monkeypatch, hooks):
    out, doc = run(monkeypatch, "uploads/a.pdf", VALID)
    assert out == {"doc_id": "uploads/a.pdf", "status": "delivered"}
    assert doc["status"] == "delivered" and doc["usage"]["input_tokens"] == 100
    assert len(hooks) == 1
    assert hooks[0][0] == "https://hook.test/in"
    assert hooks[0][1]["doc_id"] == "uploads/a.pdf" and hooks[0][1]["invoice"]["total"] == "20.00"


def test_pipeline_invalid_goes_to_review(monkeypatch, hooks):
    bad = Invoice(**{**VALID.__dict__, "total": D("99.00")})
    out, doc = run(monkeypatch, "uploads/b.pdf", bad)
    assert out["status"] == "pending_review" and doc["status"] == "pending_review"
    assert doc["issues"][0]["code"] == "total_mismatch"
    assert hooks == []


def test_duplicate_invoice_goes_to_review(monkeypatch, hooks):
    run(monkeypatch, "uploads/a.pdf", VALID)
    out, doc = run(monkeypatch, "uploads/a-again.pdf", VALID)
    assert out["status"] == "pending_review"
    assert "duplicate" in {i["code"] for i in doc["issues"]}
    assert len(hooks) == 1


def test_webhook_down_keeps_document(monkeypatch, aws):
    def boom(url, payload, timeout=5):
        raise OSError("connection refused")
    monkeypatch.setattr(handlers, "send_webhook", boom)
    out, doc = run(monkeypatch, "uploads/c.pdf", VALID)
    assert out["status"] == "delivery_failed"
    assert doc["status"] == "delivery_failed" and "connection refused" in doc["error"]
    assert doc["invoice"]["total"] == "20.00"


def test_non_invoice_pdf_goes_to_review(monkeypatch, hooks):
    out, doc = run(monkeypatch, "uploads/letter.pdf", Invoice())
    assert out["status"] == "pending_review"
    assert "missing_field" in {i["code"] for i in doc["issues"]}
    assert hooks == []


def test_pipeline_error_goes_to_review(aws):
    """Step Functions Catch passes the original input plus an error object."""
    out = handlers.review_enqueue_handler(
        {"bucket": "docs", "key": "uploads/x.pdf", "error": {"Error": "ThrottlingException", "Cause": "slow down"}})
    doc = handlers.store().get("uploads/x.pdf")
    assert out["status"] == "pending_review"
    assert doc["issues"][0]["code"] == "pipeline_error"


def test_replayed_upload_skips_bedrock(monkeypatch, hooks):
    """A presigned POST can be reused until it expires; each re-POST fires a new event."""
    run(monkeypatch, "uploads/a.pdf", VALID)
    calls = []
    monkeypatch.setattr(handlers, "extract", lambda *a: calls.append(1) or (VALID, Usage(1, 1)))
    out = handlers.extract_handler({"bucket": "docs", "key": "uploads/a.pdf"})
    assert out == {"doc_id": "uploads/a.pdf", "skip": True}
    assert calls == [] and len(hooks) == 1
    assert handlers.store().get("uploads/a.pdf")["status"] == "delivered"


def test_non_pdf_bytes_skip_bedrock(monkeypatch, hooks):
    boto3.client("s3").put_object(Bucket="docs", Key="uploads/fake.pdf", Body=b"MZ\x90 not a pdf")
    calls = []
    monkeypatch.setattr(handlers, "extract", lambda *a: calls.append(1) or (VALID, Usage(1, 1)))
    state = handlers.validate_handler(handlers.extract_handler({"bucket": "docs", "key": "uploads/fake.pdf"}))
    assert calls == []
    assert "missing_field" in {i["code"] for i in state["issues"]}


def test_computed_total_not_printed_goes_to_review(monkeypatch, hooks):
    """Seen on Bedrock: the invoice prints no total, the model adds it up anyway and the sums match."""
    printed = Invoice(**{**VALID.__dict__, "total": None})
    out, doc = run(monkeypatch, "uploads/nototal.pdf", VALID, printed=printed)
    assert out["status"] == "pending_review"
    assert ("not_printed", "total") in {(i["code"], i["field"]) for i in doc["issues"]}
    assert hooks == []
