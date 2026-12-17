INV = {"vendor_tax_id": "11.222.333/0001-81", "invoice_number": "INV-1", "total": "10.00", "line_items": []}


def test_store_put_get_roundtrip(store):
    store.put("a.pdf", INV, [], "approved", {"input_tokens": 1, "output_tokens": 2})
    doc = store.get("a.pdf")
    assert doc["invoice"]["total"] == "10.00"
    assert doc["status"] == "approved"
    assert doc["dedupe_key"] == "11.222.333/0001-81#INV-1"
    assert store.get("missing.pdf") is None


def test_put_again_keeps_created_at(store):
    store.put("a.pdf", INV, [], "pending_review")
    first = store.get("a.pdf")["created_at"]
    store.put("a.pdf", INV, [], "approved")
    assert store.get("a.pdf")["created_at"] == first


def test_list_pending_only_pending(store):
    store.put("a.pdf", INV, [{"code": "x"}], "pending_review")
    store.put("b.pdf", {**INV, "invoice_number": "INV-2"}, [], "delivered")
    assert [d["doc_id"] for d in store.list_pending()] == ["a.pdf"]


def test_find_duplicate_excludes_self(store):
    store.put("a.pdf", INV, [], "delivered")
    key = "11.222.333/0001-81#INV-1"
    assert store.find_duplicate(key, exclude_doc_id="b.pdf") == "a.pdf"
    assert store.find_duplicate(key, exclude_doc_id="a.pdf") is None


def test_no_dedupe_key_without_tax_id(store):
    store.put("a.pdf", {**INV, "vendor_tax_id": None}, [], "pending_review")
    assert "dedupe_key" not in store.get("a.pdf")


def test_set_status_with_error(store):
    store.put("a.pdf", INV, [], "approved")
    store.set_status("a.pdf", "delivery_failed", error="timeout")
    doc = store.get("a.pdf")
    assert doc["status"] == "delivery_failed" and doc["error"] == "timeout"


def test_claim_first_writer_wins_but_same_execution_can_retry(store):
    assert store.claim("a.pdf", owner="exec-1") is True
    assert store.claim("a.pdf", owner="exec-1") is True  # Step Functions retry of the same execution
    assert store.claim("a.pdf", owner="exec-2") is False
    assert store.claim("a.pdf") is False


def test_claim_after_processing_is_final(store):
    store.claim("a.pdf", owner="exec-1")
    store.put("a.pdf", INV, [], "delivered")
    assert store.claim("a.pdf", owner="exec-1") is False
