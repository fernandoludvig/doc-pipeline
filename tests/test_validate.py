from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from docpipe.schema import Invoice, Issue, LineItem, invoice_from_dict, invoice_to_dict
from docpipe.validate import validate


def make_invoice(**over) -> Invoice:
    base = Invoice(
        vendor_name="Acme Ltda",
        vendor_tax_id="11.222.333/0001-81",
        invoice_number="INV-001",
        issue_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        currency="BRL",
        line_items=[
            LineItem("Widget", D("2"), D("10.00"), D("20.00")),
            LineItem("Gadget", D("1"), D("5.50"), D("5.50")),
        ],
        subtotal=D("25.50"),
        tax=D("2.55"),
        total=D("28.05"),
    )
    return replace(base, **over)


def codes(issues):
    return {(i.code, i.field) for i in issues}


def test_valid_invoice_has_no_issues():
    assert validate(make_invoice()) == []


def test_missing_required_field():
    assert ("missing_field", "total") in codes(validate(make_invoice(total=None)))


def test_empty_line_items_is_missing():
    assert ("missing_field", "line_items") in codes(validate(make_invoice(line_items=[])))


def test_line_amount_mismatch():
    inv = make_invoice()
    inv.line_items[0] = LineItem("Widget", D("2"), D("10.00"), D("21.00"))
    assert ("line_mismatch", "line_items[0]") in codes(validate(inv))


def test_subtotal_mismatch():
    assert ("subtotal_mismatch", "subtotal") in codes(validate(make_invoice(subtotal=D("30.00"))))


def test_total_mismatch():
    assert ("total_mismatch", "total") in codes(validate(make_invoice(total=D("40.00"))))


def test_rounding_within_tolerance():
    assert "total_mismatch" not in {i.code for i in validate(make_invoice(total=D("28.06")))}


def test_due_before_issue():
    assert ("bad_dates", "due_date") in codes(validate(make_invoice(due_date=date(2026, 11, 1))))


def test_unknown_currency():
    assert ("bad_currency", "currency") in codes(validate(make_invoice(currency="XYZ")))


def test_invalid_cnpj_checksum():
    issues = validate(make_invoice(vendor_tax_id="11.222.333/0001-82"))
    assert ("bad_tax_id", "vendor_tax_id") in codes(issues)


def test_foreign_tax_id_only_needs_to_be_present():
    assert validate(make_invoice(vendor_tax_id="DE123456789", currency="EUR")) == []


def test_duplicate_flag():
    assert ("duplicate", "invoice_number") in codes(validate(make_invoice(), duplicate_of="doc-1"))


def test_collects_all_issues():
    issues = validate(make_invoice(currency="XYZ", total=None))
    assert {"bad_currency", "missing_field"} <= {i.code for i in issues}


def test_roundtrip_dict():
    inv = make_invoice()
    assert invoice_from_dict(invoice_to_dict(inv)) == inv


def test_issue_is_plain_data():
    assert Issue("x", "y", "z").code == "x"
