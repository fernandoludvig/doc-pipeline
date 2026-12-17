from decimal import Decimal as D

from docpipe.extract import Usage, extract

GOOD = {
    "vendor_name": "Acme Ltda", "vendor_tax_id": "11.222.333/0001-81", "invoice_number": "INV-001",
    "issue_date": "2026-12-01", "due_date": "2026-12-31", "currency": "BRL",
    "line_items": [{"description": "Widget", "quantity": "2", "unit_price": "10.00", "amount": "20.00"}],
    "subtotal": "20.00", "tax": "0", "total": "28.05",
}


class FakeBedrock:
    def __init__(self, content):
        self.content, self.calls = content, []

    def converse(self, **kw):
        self.calls.append(kw)
        return {"output": {"message": {"role": "assistant", "content": self.content}},
                "usage": {"inputTokens": 1200, "outputTokens": 300}}


def tool(inp):
    return [{"toolUse": {"toolUseId": "t1", "name": "record_invoice", "input": inp}}]


def test_extract_parses_tool_output():
    inv, usage = extract(b"%PDF-1.4", FakeBedrock(tool(GOOD)), "model-x")
    assert inv.total == D("28.05")
    assert inv.line_items[0].amount == D("20.00")
    assert usage == Usage(1200, 300)


def test_extract_sends_pdf_and_forces_tool():
    fake = FakeBedrock(tool(GOOD))
    extract(b"%PDF-1.4", fake, "model-x")
    kw = fake.calls[0]
    assert kw["modelId"] == "model-x"
    doc = kw["messages"][0]["content"][0]["document"]
    assert doc["format"] == "pdf" and doc["source"]["bytes"] == b"%PDF-1.4"
    assert kw["toolConfig"]["toolChoice"] == {"tool": {"name": "record_invoice"}}


def test_extract_nulls_become_none():
    inv, _ = extract(b"%PDF", FakeBedrock(tool({**GOOD, "total": None})), "m")
    assert inv.total is None


def test_extract_no_tool_use_returns_empty_invoice():
    inv, _ = extract(b"%PDF", FakeBedrock([{"text": "This is not an invoice."}]), "m")
    assert inv.vendor_name is None and inv.total is None and inv.line_items == []


def test_extract_brazilian_format_is_parsed():
    """Seen on Bedrock: the model copies '21.839,00' as printed instead of the schema's plain decimal."""
    inv, _ = extract(b"%PDF", FakeBedrock(tool({**GOOD, "total": "1.234,56"})), "m")
    assert inv.total == D("1234.56")


def test_extract_garbage_number_becomes_none():
    inv, _ = extract(b"%PDF", FakeBedrock(tool({**GOOD, "total": "about 30"})), "m")
    assert inv.total is None
