"""Run extract + validate over the labeled sample set and write evals/results.md.

Usage: uv run python -m evals.run_eval --model-id <bedrock model id> [--samples evals/samples]
Calls Bedrock for real: ~40 documents, a few cents.
"""

import argparse
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from docpipe.grounding import pdf_text, ungrounded
from docpipe.schema import MONEY_FIELDS, invoice_to_dict
from docpipe.validate import validate

# shortcut: list prices typed by hand; confirm on the Bedrock pricing page for the model you pass.
PRICE_IN_PER_MTOK = 1.00
PRICE_OUT_PER_MTOK = 5.00

TEXT = ("vendor_name", "vendor_tax_id", "invoice_number", "currency", "issue_date", "due_date")


def _num(v):
    try:
        return None if v is None else Decimal(str(v))
    except InvalidOperation:
        return None


def _text(v):
    return None if v is None else " ".join(str(v).split()).lower()


def score(expected: dict, got: dict) -> dict[str, bool]:
    s = {k: _text(expected.get(k)) == _text(got.get(k)) for k in TEXT}
    s |= {k: _num(expected.get(k)) == _num(got.get(k)) for k in MONEY_FIELDS}
    e_lines, g_lines = expected.get("line_items") or [], got.get("line_items") or []
    s["line_items"] = len(e_lines) == len(g_lines) and all(
        _num(a.get(k)) == _num(b.get(k)) for a, b in zip(e_lines, g_lines)
        for k in ("quantity", "unit_price", "amount"))
    return s


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    fields = defaultdict(list)
    for r in rows:
        for k, ok in r["fields"].items():
            fields[k].append(ok)
    return {
        "n": n,
        "false_approvals": sum(r["route"] == "approved" and r["expected_route"] == "review" for r in rows),
        "needless_reviews": sum(r["route"] == "review" and r["expected_route"] == "approved" for r in rows),
        "route_accuracy": sum(r["route"] == r["expected_route"] for r in rows) / n,
        "field_accuracy": {k: sum(v) / len(v) for k, v in fields.items()},
        "cost_per_doc": sum(r["cost"] for r in rows) / n,
    }


def report(s: dict, model_id: str) -> str:
    lines = [
        f"# Eval results — `{model_id}`", "",
        f"- Documents: {s['n']}",
        f"- **False approvals (bad invoice delivered without review): {s['false_approvals']}** — target 0",
        f"- Needless reviews (good invoice sent to a human): {s['needless_reviews']}",
        f"- Routing accuracy: {s['route_accuracy']:.0%}",
        f"- Cost per document: US${s['cost_per_doc']:.4f}", "",
        "| Field | Accuracy |", "|---|---|",
        *[f"| {k} | {v:.0%} |" for k, v in sorted(s["field_accuracy"].items())],
    ]
    return "\n".join(lines) + "\n"


def main():
    import boto3

    from docpipe.extract import extract

    ap = argparse.ArgumentParser()
    ap.add_argument("--model-id", required=True)
    ap.add_argument("--samples", default="evals/samples")
    ap.add_argument("--out", default="evals/results.md")
    args = ap.parse_args()

    client = boto3.client("bedrock-runtime")
    rows = []
    for truth_path in sorted(Path(args.samples).glob("*.json")):
        truth = json.loads(truth_path.read_text())
        pdf = truth_path.with_suffix(".pdf").read_bytes()
        inv, usage = extract(pdf, client, args.model_id)
        route = "review" if validate(inv) or ungrounded(inv, pdf_text(pdf)) else "approved"
        cost = (usage.input_tokens * PRICE_IN_PER_MTOK + usage.output_tokens * PRICE_OUT_PER_MTOK) / 1e6
        rows.append({"expected_route": truth["expected_route"], "route": route, "cost": cost,
                     "fields": score(truth["invoice"], invoice_to_dict(inv))})
        print(f"{truth_path.stem}: {route} (expected {truth['expected_route']})")
    Path(args.out).write_text(report(summarize(rows), args.model_id))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
