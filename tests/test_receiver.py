import json

from docpipe import receiver


def test_receiver_logs_and_acknowledges(capsys):
    resp = receiver.handler({"body": json.dumps({"doc_id": "uploads/a.pdf", "invoice": {"total": "1.00"}})}, None)
    assert resp["statusCode"] == 200
    assert "uploads/a.pdf" in capsys.readouterr().out


def test_receiver_rejects_garbage():
    assert receiver.handler({"body": "nope"}, None)["statusCode"] == 400
