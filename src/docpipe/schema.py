"""Invoice data model. Money is always Decimal; dicts carry Decimal as str and dates as ISO."""

import re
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


def _grouped(int_part: str, sep: str) -> str | None:
    """'1.234.567' -> '1234567' when every group after the first has exactly 3 digits."""
    groups = int_part.split(sep)
    if not (1 <= len(groups[0]) <= 3 or len(groups) == 1) or any(len(g) != 3 for g in groups[1:]):
        return None
    return "".join(groups)


def to_decimal(v) -> Decimal | None:
    """Money as printed: '21.839,00' (pt-BR), '1,234.56' (en-US) or plain. Anything else is None.

    Models copy the printed format even when the schema asks for a plain decimal, so the parsing is
    done here, deterministically. A wrong guess on an ambiguous value ('1.234') fails the sum checks.
    """
    if v is None or isinstance(v, bool):
        return None
    s = re.sub(r"[\sR$€£ ]", "", str(v))
    if not re.fullmatch(r"-?\d[\d.,]*", s):
        return None
    sign, s = ("-", s[1:]) if s.startswith("-") else ("", s)
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        int_part, _, frac = s.rpartition(dec)
        if dec in int_part:
            return None
        int_part = _grouped(int_part, thou)
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) == 2 and (sep == "." or len(parts[1]) in (1, 2)):
            int_part, frac = parts  # single separator: decimal ('509,07', '12.50')
        else:
            int_part, frac = _grouped(s, sep), ""  # thousands only ('1,234,567')
    else:
        int_part, frac = s, ""
    if int_part is None or (frac and not frac.isdigit()):
        return None
    try:
        return Decimal(f"{sign}{int_part}.{frac}" if frac else f"{sign}{int_part}")
    except InvalidOperation:
        return None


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
