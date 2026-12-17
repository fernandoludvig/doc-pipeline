"""Invoice field extraction with Claude on Amazon Bedrock (Converse API, forced tool use)."""

from dataclasses import dataclass

from docpipe.schema import Invoice, invoice_from_dict


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int


_str = {"type": ["string", "null"]}
_money = {"type": ["string", "null"], "description": "Plain decimal with a dot, e.g. 1234.56. null if not printed."}
_date = {"type": ["string", "null"], "description": "ISO date YYYY-MM-DD. null if not printed."}

EXTRACT_TOOL = {
    "toolSpec": {
        "name": "record_invoice",
        "description": "Record the fields printed on the invoice.",
        "inputSchema": {"json": {
            "type": "object",
            "properties": {
                "vendor_name": _str,
                "vendor_tax_id": {**_str, "description": "CNPJ, VAT or EIN exactly as printed."},
                "invoice_number": _str,
                "issue_date": _date,
                "due_date": _date,
                "currency": {**_str, "description": "ISO 4217 code, e.g. BRL, USD, EUR."},
                "line_items": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"description": _str, "quantity": _money, "unit_price": _money, "amount": _money},
                }},
                "subtotal": _money,
                "tax": _money,
                "total": _money,
            },
            "required": ["vendor_name", "invoice_number", "issue_date", "currency", "line_items", "total"],
        }},
    }
}

SYSTEM = (
    "You read invoices. Record only what is printed on the document. "
    "If a field is not printed, use null. Never compute, guess or fix a value: "
    "if the printed total does not match the lines, record the printed total. "
    "If the document is not an invoice, record every field as null and line_items as []."
)


def extract(pdf: bytes, client, model_id: str) -> tuple[Invoice, Usage]:
    resp = client.converse(
        modelId=model_id,
        system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [
            {"document": {"format": "pdf", "name": "invoice", "source": {"bytes": pdf}}},
            {"text": "Record this invoice."},
        ]}],
        toolConfig={"tools": [EXTRACT_TOOL], "toolChoice": {"tool": {"name": "record_invoice"}}},
        inferenceConfig={"maxTokens": 2000, "temperature": 0},
    )
    u = resp.get("usage", {})
    usage = Usage(u.get("inputTokens", 0), u.get("outputTokens", 0))
    for block in resp["output"]["message"]["content"]:
        if "toolUse" in block:
            return invoice_from_dict(block["toolUse"].get("input") or {}), usage
    return Invoice(), usage
