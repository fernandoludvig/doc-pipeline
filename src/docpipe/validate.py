"""Deterministic checks. An invoice with any issue never reaches the destination on its own."""

import re
from decimal import Decimal

from docpipe.schema import Invoice, Issue

TOLERANCE = Decimal("0.01")
CURRENCIES = {"BRL", "USD", "EUR", "GBP"}
REQUIRED = ("vendor_name", "invoice_number", "issue_date", "currency", "total")


def cnpj_ok(digits: str) -> bool:
    if len(digits) != 14 or len(set(digits)) == 1:
        return False
    nums = [int(c) for c in digits]
    for n in (12, 13):
        weights = list(range(n - 7, 1, -1)) + list(range(9, 1, -1))
        r = sum(a * b for a, b in zip(nums[:n], weights)) % 11
        if nums[n] != (0 if r < 2 else 11 - r):
            return False
    return True


def off(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) > TOLERANCE


def validate(inv: Invoice, duplicate_of: str | None = None) -> list[Issue]:
    issues = [Issue("missing_field", f, f"{f} is missing") for f in REQUIRED if getattr(inv, f) is None]
    if not inv.line_items:
        issues.append(Issue("missing_field", "line_items", "no line items"))

    for n, it in enumerate(inv.line_items):
        if off(it.quantity * it.unit_price, it.amount):
            issues.append(Issue("line_mismatch", f"line_items[{n}]",
                                f"{it.quantity} x {it.unit_price} != {it.amount}"))

    if inv.line_items and inv.subtotal is not None:
        s = sum((i.amount for i in inv.line_items), Decimal(0))
        if off(s, inv.subtotal):
            issues.append(Issue("subtotal_mismatch", "subtotal", f"lines sum to {s}, subtotal is {inv.subtotal}"))

    if inv.total is not None:
        base = inv.subtotal if inv.subtotal is not None else sum((i.amount for i in inv.line_items), Decimal(0))
        expected = base + (inv.tax or Decimal(0))
        if off(expected, inv.total):
            issues.append(Issue("total_mismatch", "total", f"expected {expected}, total is {inv.total}"))

    if inv.issue_date and inv.due_date and inv.due_date < inv.issue_date:
        issues.append(Issue("bad_dates", "due_date", "due date before issue date"))

    if inv.currency is not None and inv.currency.upper() not in CURRENCIES:
        issues.append(Issue("bad_currency", "currency", f"unsupported currency {inv.currency}"))

    if inv.vendor_tax_id is None:
        issues.append(Issue("missing_field", "vendor_tax_id", "vendor_tax_id is missing"))
    else:
        digits = re.sub(r"\D", "", inv.vendor_tax_id)
        if len(digits) == 14 and not re.search(r"[A-Za-z]", inv.vendor_tax_id) and not cnpj_ok(digits):
            issues.append(Issue("bad_tax_id", "vendor_tax_id", "invalid CNPJ check digits"))

    if duplicate_of:
        issues.append(Issue("duplicate", "invoice_number", f"same vendor and number as {duplicate_of}"))
    return issues
