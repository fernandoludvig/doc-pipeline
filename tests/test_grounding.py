from dataclasses import replace
from decimal import Decimal as D

from docpipe.grounding import pdf_text, ungrounded
from docpipe.schema import Invoice, LineItem

TEXT = """Café Ilha Comércio
Coffee beans 1kg 5 2.179,23 10.896,15
Subtotal 10.896,15
Impostos 0,00
Total 10.896,15"""

INV = Invoice(line_items=[LineItem("Coffee", D("5"), D("2179.23"), D("10896.15"))],
              subtotal=D("10896.15"), tax=D("0.00"), total=D("10896.15"))


def fields(issues):
    return {(i.code, i.field) for i in issues}


def test_printed_values_are_grounded():
    assert ungrounded(INV, TEXT) == []


def test_computed_total_not_printed_is_flagged():
    text = TEXT.replace("Total 10.896,15", "")
    inv = replace(INV, tax=D("1089.62"), total=D("11985.77"))  # model did the math itself
    assert ("not_printed", "total") in fields(ungrounded(inv, text))
    assert ("not_printed", "tax") in fields(ungrounded(inv, text))


def test_us_format_is_grounded():
    text = "Subtotal 1,234.50\nTax 0.00\nTotal 1,234.50\nWidget 1 1,234.50 1,234.50"
    inv = Invoice(line_items=[LineItem("W", D("1"), D("1234.50"), D("1234.50"))],
                  subtotal=D("1234.50"), tax=D("0"), total=D("1234.50"))
    assert ungrounded(inv, text) == []


def test_no_partial_number_match():
    assert ("not_printed", "total") in fields(ungrounded(replace(INV, total=D("896.15")), TEXT))


def test_missing_values_are_not_flagged():
    assert ungrounded(Invoice(), TEXT) == []


def test_empty_text_flags_everything_present():
    assert ("not_printed", "line_items[0].amount") in fields(ungrounded(INV, ""))


def test_pdf_text_of_broken_pdf_is_empty():
    assert pdf_text(b"%PDF-1.4 garbage") == ""


def test_total_must_sit_on_a_total_line():
    """Tax 0: a computed total equals the subtotal, so the number is printed, but not as a total."""
    text = TEXT.replace("Total 10.896,15", "")
    assert ("not_printed", "total") in fields(ungrounded(INV, text))


def test_total_labels():
    for label in ("TOTAL", "Valor total", "Total a pagar", "Amount due", "Balance due"):
        text = TEXT.replace("Total 10.896,15", f"{label}: R$ 10.896,15")
        assert ungrounded(INV, text) == [], label
