# Evals

`samples/` holds 40 synthetic invoices (PDF + ground truth JSON), generated with a fixed seed:

| Kind | Count | Expected route |
|---|---|---|
| clean (BRL, Brazilian number/date formats) | 25 | approved |
| sum_error (printed total is wrong) | 5 | review |
| no_total (total line missing) | 4 | review |
| foreign (USD/EUR, VAT id) | 3 | approved |
| not_invoice (meeting notes) | 3 | review |

The ground truth is what is **printed**, not what is correct: the extractor must copy a wrong total as-is
so the validator can catch it.

```bash
uv run python -m evals.make_samples --n 40 --out evals/samples   # regenerate
uv run python -m evals.run_eval --model-id <bedrock model id>     # calls Bedrock, writes results.md
```

The number that matters is **false approvals**: a bad invoice delivered without human review. Target: 0.
