from evals.run_eval import score, summarize

EXP = {"vendor_name": "Acme  Ltda", "vendor_tax_id": "11.222.333/0001-81", "invoice_number": "INV-1",
       "issue_date": "2026-12-01", "due_date": None, "currency": "BRL", "subtotal": "20.00", "tax": "0",
       "total": "28.05", "line_items": [{"description": "W", "quantity": "2", "unit_price": "10.00", "amount": "20.00"}]}


def test_score_field_matches():
    got = {**EXP, "vendor_name": "acme ltda ", "total": "28.050", "tax": "0.00",
           "line_items": [{"description": "Widget", "quantity": "2.0", "unit_price": "10", "amount": "20"}]}
    s = score(EXP, got)
    assert all(s.values()), s


def test_score_field_mismatch():
    s = score(EXP, {**EXP, "total": "28.06", "due_date": "2026-12-31", "line_items": []})
    assert s["total"] is False and s["due_date"] is False and s["line_items"] is False
    assert s["vendor_name"] is True


def test_summarize_counts_false_approvals():
    rows = [
        {"expected_route": "approved", "route": "approved", "fields": {"a": True}, "cost": 0.002},
        {"expected_route": "review", "route": "approved", "fields": {"a": False}, "cost": 0.002},
        {"expected_route": "review", "route": "review", "fields": {"a": True}, "cost": 0.002},
        {"expected_route": "approved", "route": "review", "fields": {"a": True}, "cost": 0.002},
    ]
    s = summarize(rows)
    assert s["false_approvals"] == 1
    assert s["needless_reviews"] == 1
    assert s["route_accuracy"] == 0.5
    assert s["field_accuracy"]["a"] == 0.75
    assert abs(s["cost_per_doc"] - 0.002) < 1e-9
