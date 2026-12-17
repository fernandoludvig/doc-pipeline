import json
from collections import Counter

from docpipe.schema import invoice_from_dict
from docpipe.validate import validate
from evals.make_samples import make_samples


def test_samples_mix_and_truth_routes(tmp_path):
    make_samples(40, tmp_path, seed=7)
    truths = [json.loads(p.read_text()) for p in sorted(tmp_path.glob("*.json"))]
    assert len(truths) == 40 and len(list(tmp_path.glob("*.pdf"))) == 40
    assert Counter(t["kind"] for t in truths) == {
        "clean": 25, "sum_error": 5, "no_total": 4, "foreign": 3, "not_invoice": 3}
    for t in truths:
        route = "review" if validate(invoice_from_dict(t["invoice"])) else "approved"
        assert route == t["expected_route"], t["kind"]


def test_samples_are_deterministic(tmp_path):
    make_samples(5, tmp_path / "a", seed=1)
    make_samples(5, tmp_path / "b", seed=1)
    assert (tmp_path / "a" / "01.json").read_text() == (tmp_path / "b" / "01.json").read_text()
