"""Lambda handlers for the Step Functions pipeline: Extract -> Validate -> Store | EnqueueReview."""

import os
from dataclasses import asdict

import boto3

from docpipe.extract import Usage, extract
from docpipe.grounding import pdf_text, ungrounded
from docpipe.notify import send_webhook
from docpipe.schema import Invoice, invoice_from_dict, invoice_to_dict
from docpipe.store import DocumentStore, dedupe_key
from docpipe.validate import validate


def store() -> DocumentStore:
    return DocumentStore(boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"]))


def deliver(st: DocumentStore, doc_id: str, invoice: dict, webhook_url: str, usage: dict | None = None) -> str:
    """Persist first, then notify: a failed webhook never loses the document."""
    st.put(doc_id, invoice, [], "approved", usage)
    try:
        send_webhook(webhook_url, {"doc_id": doc_id, "invoice": invoice})
    except Exception as e:  # any delivery failure is recorded, not raised
        st.set_status(doc_id, "delivery_failed", error=f"{type(e).__name__}: {e}")
        return "delivery_failed"
    st.set_status(doc_id, "delivered")
    return "delivered"


def extract_handler(event, context=None) -> dict:
    doc_id = event["key"]
    # A presigned POST can be replayed and EventBridge delivers at least once: one Bedrock call per document.
    if not store().claim(doc_id, owner=event.get("execution")):
        return {"doc_id": doc_id, "skip": True}
    pdf = boto3.client("s3").get_object(Bucket=event["bucket"], Key=doc_id)["Body"].read()
    if not pdf.startswith(b"%PDF-"):  # the POST policy checks the declared type, not the bytes
        return {"doc_id": doc_id, "invoice": invoice_to_dict(Invoice()), "usage": asdict(Usage(0, 0))}
    inv, usage = extract(pdf, boto3.client("bedrock-runtime"), os.environ["MODEL_ID"])
    return {"doc_id": doc_id, "invoice": invoice_to_dict(inv), "usage": asdict(usage),
            "grounding": [asdict(i) for i in ungrounded(inv, pdf_text(pdf))]}


def validate_handler(state, context=None) -> dict:
    key = dedupe_key(state["invoice"])
    dup = store().find_duplicate(key, exclude_doc_id=state["doc_id"]) if key else None
    issues = validate(invoice_from_dict(state["invoice"]), duplicate_of=dup)
    return {**state, "issues": [asdict(i) for i in issues] + state.get("grounding", [])}


def store_handler(state, context=None) -> dict:
    status = deliver(store(), state["doc_id"], state["invoice"], os.environ["WEBHOOK_URL"], state.get("usage"))
    return {"doc_id": state["doc_id"], "status": status}


def review_enqueue_handler(state, context=None) -> dict:
    doc_id = state.get("doc_id") or state["key"]
    issues = state.get("issues")
    if "error" in state:  # arrived through the state machine's Catch
        err = state["error"]
        issues = [{"code": "pipeline_error", "field": "",
                   "detail": f"{err.get('Error', '')}: {err.get('Cause', '')}"[:500]}]
    store().put(doc_id, state.get("invoice") or invoice_to_dict(Invoice()), issues or [], "pending_review",
                state.get("usage"))
    return {"doc_id": doc_id, "status": "pending_review"}
