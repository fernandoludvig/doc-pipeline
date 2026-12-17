"""Grounding check: every money value the model returns must be printed in the PDF's own text.

The arithmetic rules cannot catch a value the model computed itself (a total it added up when the
invoice prints none): the sums still match. This check can, because it reads the document directly.
"""

import io
import re
from decimal import Decimal

from docpipe.schema import Invoice, Issue

CENT = Decimal("0.01")


def pdf_text(pdf: bytes) -> str:
    """Text layer of the PDF; '' when it cannot be read (scanned, encrypted, broken)."""
    from pypdf import PdfReader  # imported here: only the extract Lambda needs it

    try:
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
    except Exception:  # any parser failure means "no text": every value then goes to review
        return ""


def printed_forms(d: Decimal) -> set[str]:
    q = d.quantize(CENT)
    us = f"{q:,.2f}"
    br = us.replace(",", "X").replace(".", ",").replace("X", ".")
    return {us, br, us.replace(",", ""), br.replace(".", "")}


def is_printed(d: Decimal, text: str) -> bool:
    return any(re.search(rf"(?<![\d.,]){re.escape(f)}(?![\d])", text) for f in printed_forms(d))


# shortcut: label list covers pt-BR and English invoices; add labels when a new layout shows up in review.
TOTAL_LINE = re.compile(r"(?<!sub)(?<!sub-)\b(total|amount due|balance due|a pagar)\b", re.IGNORECASE)


def total_lines(text: str) -> str:
    """Only the lines labelled as a total: with tax 0, a computed total equals the printed subtotal."""
    return "\n".join(line for line in text.splitlines() if TOTAL_LINE.search(line))


def ungrounded(inv: Invoice, text: str) -> list[Issue]:
    values = [(f, getattr(inv, f), text) for f in ("subtotal", "tax")]
    values.append(("total", inv.total, total_lines(text)))
    values += [(f"line_items[{n}].amount", it.amount, text) for n, it in enumerate(inv.line_items)]
    return [Issue("not_printed", field, f"{value} does not appear in the document")
            for field, value, where in values if value is not None and not is_printed(value, where)]
