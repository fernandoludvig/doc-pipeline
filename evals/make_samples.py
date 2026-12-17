"""Generate synthetic invoice PDFs plus ground truth (what is *printed*, and the expected route).

Usage: uv run python -m evals.make_samples --n 40 --out evals/samples
Mix for 40: 25 clean, 5 with a wrong printed total, 4 without a total, 3 foreign (USD/EUR, VAT), 3 not invoices.
BRL invoices print Brazilian number and date formats (1.234,56 and 01/12/2026) on purpose.
"""

import argparse
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

MIX = ["clean"] * 25 + ["sum_error"] * 5 + ["no_total"] * 4 + ["foreign"] * 3 + ["not_invoice"] * 3
BR_VENDORS = ["Papelaria Central Ltda", "TechSul Serviços de TI", "Café Ilha Comércio", "Gráfica Floripa ME"]
INTL_VENDORS = [("Nordwind Software GmbH", "DE", "EUR"), ("Brightline Labs Inc.", "US", "USD")]
PRODUCTS = ["Consulting hours", "Software license", "Printer paper A4", "Cloud hosting", "Support plan",
            "Coffee beans 1kg", "Business cards", "Laptop stand"]
CENT = Decimal("0.01")


def cnpj(rng: random.Random) -> str:
    n = [rng.randint(0, 9) for _ in range(8)] + [0, 0, 0, 1]
    for size in (12, 13):
        w = list(range(size - 7, 1, -1)) + list(range(9, 1, -1))
        r = sum(a * b for a, b in zip(n, w)) % 11
        n.append(0 if r < 2 else 11 - r)
    s = "".join(map(str, n))
    return f"{s[:2]}.{s[2:5]}.{s[5:8]}/{s[8:12]}-{s[12:]}"


def br_money(d: Decimal) -> str:
    return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def build(kind: str, rng: random.Random) -> dict:
    if kind == "not_invoice":
        return {"vendor_name": None, "vendor_tax_id": None, "invoice_number": None, "issue_date": None,
                "due_date": None, "currency": None, "line_items": [], "subtotal": None, "tax": None, "total": None}
    foreign = kind == "foreign"
    if foreign:
        vendor, country, currency = rng.choice(INTL_VENDORS)
        tax_id = f"{country}{rng.randint(10**8, 10**9 - 1)}"
    else:
        vendor, currency, tax_id = rng.choice(BR_VENDORS), "BRL", cnpj(rng)
    issue = date(2026, 1, 1) + timedelta(days=rng.randint(0, 340))
    items = []
    for _ in range(rng.randint(1, 5)):
        q = Decimal(rng.randint(1, 12))
        p = (Decimal(rng.randint(500, 250000)) / 100).quantize(CENT)
        items.append({"description": rng.choice(PRODUCTS), "quantity": str(q), "unit_price": str(p),
                      "amount": str((q * p).quantize(CENT))})
    subtotal = sum(Decimal(i["amount"]) for i in items)
    tax = (subtotal * Decimal(rng.choice(["0", "0.05", "0.10"]))).quantize(CENT, ROUND_HALF_UP)
    total = subtotal + tax
    if kind == "sum_error":
        total += Decimal(rng.randint(1, 50))
    return {"vendor_name": vendor, "vendor_tax_id": tax_id, "invoice_number": f"{rng.randint(1000, 99999)}",
            "issue_date": issue.isoformat(), "due_date": (issue + timedelta(days=30)).isoformat(),
            "currency": currency, "line_items": items, "subtotal": str(subtotal), "tax": str(tax),
            "total": None if kind == "no_total" else str(total)}


def render(path: Path, kind: str, inv: dict) -> None:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    y = 800

    def line(text, x=50, size=10, bold=False):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x, y, text)
        y -= size + 8

    if kind == "not_invoice":
        line("Meeting notes — quarterly planning", size=16, bold=True)
        for t in ["Attendees: operations and finance.", "We reviewed supplier contracts and agreed to",
                  "consolidate printing vendors next quarter. No payment is due."]:
            line(t)
        c.save()
        return

    br = inv["currency"] == "BRL"
    money = br_money if br else (lambda d: f"{d:,.2f}")
    when = (lambda s: date.fromisoformat(s).strftime("%d/%m/%Y")) if br else \
        (lambda s: date.fromisoformat(s).strftime("%b %d, %Y"))
    line(inv["vendor_name"], size=16, bold=True)
    line(("CNPJ: " if br else "VAT ID: ") + inv["vendor_tax_id"])
    line(("Fatura nº " if br else "Invoice # ") + inv["invoice_number"], size=12, bold=True)
    line(("Emissão: " if br else "Issue date: ") + when(inv["issue_date"]))
    line(("Vencimento: " if br else "Due date: ") + when(inv["due_date"]))
    line(("Moeda: " if br else "Currency: ") + inv["currency"])
    y -= 10
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    for x, h in ((330, "Qty"), (430, "Unit price"), (530, "Amount")):
        c.drawRightString(x, y, h)
    y -= 18
    for it in inv["line_items"]:
        c.setFont("Helvetica", 10)
        c.drawString(50, y, it["description"])
        c.drawRightString(330, y, it["quantity"])
        c.drawRightString(430, y, money(Decimal(it["unit_price"])))
        c.drawRightString(530, y, money(Decimal(it["amount"])))
        y -= 18
    y -= 10
    for label, key in (("Subtotal", "subtotal"), ("Impostos" if br else "Tax", "tax"), ("Total", "total")):
        if inv[key] is None:
            continue
        c.setFont("Helvetica-Bold" if key == "total" else "Helvetica", 11)
        c.drawString(360, y, label)
        c.drawRightString(530, y, money(Decimal(inv[key])))
        y -= 18
    c.save()


def make_samples(n: int, out: Path, seed: int = 42) -> None:
    rng = random.Random(seed)
    kinds = MIX[:]
    rng.shuffle(kinds)
    out.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        kind = kinds[i % len(kinds)]
        inv = build(kind, rng)
        stem = f"{i + 1:02d}"
        render(out / f"{stem}.pdf", kind, inv)
        route = "approved" if kind in ("clean", "foreign") else "review"
        (out / f"{stem}.json").write_text(json.dumps(
            {"kind": kind, "expected_route": route, "invoice": inv}, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--out", default="evals/samples")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    make_samples(a.n, Path(a.out), a.seed)
