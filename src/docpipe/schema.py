"""Invoice data model. Money is always Decimal; dicts carry Decimal as str and dates as ISO."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation


@dataclass
class LineItem:
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


@dataclass
class Invoice:
    vendor_name: str | None = None
    vendor_tax_id: str | None = None
    invoice_number: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    line_items: list[LineItem] = field(default_factory=list)
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None


@dataclass
class Issue:
    code: str
    field: str
    detail: str


MONEY_FIELDS = ("subtotal", "tax", "total")
DATE_FIELDS = ("issue_date", "due_date")
TEXT_FIELDS = ("vendor_name", "vendor_tax_id", "invoice_number", "currency")


def to_decimal(v) -> Decimal | None:
    """Plain numbers only ("1234.56"); anything ambiguous like "1.234,56" becomes None."""
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def to_date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v).strip())
    except ValueError:
        return None


def to_text(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def invoice_from_dict(d: dict) -> Invoice:
    items = []
    for it in d.get("line_items") or []:
        q, p, a = (to_decimal(it.get(k)) for k in ("quantity", "unit_price", "amount"))
        if q is None or p is None or a is None:
            continue  # an unreadable line is dropped; the sum checks then flag the gap
        items.append(LineItem(to_text(it.get("description")) or "", q, p, a))
    return Invoice(
        **{k: to_text(d.get(k)) for k in TEXT_FIELDS},
        **{k: to_date(d.get(k)) for k in DATE_FIELDS},
        **{k: to_decimal(d.get(k)) for k in MONEY_FIELDS},
        line_items=items,
    )


def invoice_to_dict(inv: Invoice) -> dict:
    get = lambda k: getattr(inv, k)  # noqa: E731
    return {
        **{k: get(k) for k in TEXT_FIELDS},
        **{k: get(k).isoformat() if get(k) else None for k in DATE_FIELDS},
        **{k: None if get(k) is None else str(get(k)) for k in MONEY_FIELDS},
        "line_items": [
            {"description": i.description, "quantity": str(i.quantity),
             "unit_price": str(i.unit_price), "amount": str(i.amount)}
            for i in inv.line_items
        ],
    }
