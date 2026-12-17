# doc-pipeline

A serverless invoice pipeline on AWS. A PDF lands in S3; Claude on Amazon Bedrock reads the fields;
deterministic rules check them; the invoice is either delivered to a destination webhook or sent to a
human review queue.

**The rule the whole design serves:** the model never writes a value to the destination that did not
pass validation. When in doubt, a person decides.

```mermaid
flowchart LR
  U[Upload page] -- presigned POST --> S3[(S3 uploads/)]
  S3 -- Object Created --> EB[EventBridge]
  EB --> SF{{Step Functions}}
  SF --> X[Extract<br/>Lambda + Bedrock]
  X --> V[Validate<br/>Lambda, rules]
  V -- no issues --> ST[Store + webhook]
  V -- any issue --> R[Review queue]
  X -. error after retries .-> R
  ST --> DB[(DynamoDB)]
  R --> DB
  ST -- POST --> W[CRM / ERP webhook]
  H[Review page] -- approve or correct --> V2[same rules] --> ST
```

## What it checks

| Rule | Example that goes to review |
|---|---|
| Required fields present | No total printed; not an invoice at all |
| Each line: quantity × unit price = amount | 2 × 10.00 printed as 21.00 |
| Lines sum to subtotal; subtotal + tax = total (±0.01) | Printed total off by R$12 |
| Due date not before issue date | |
| Currency in BRL / USD / EUR / GBP | |
| CNPJ check digits (14-digit Brazilian ids) | 11.222.333/0001-82 |
| Same vendor + invoice number seen before | Invoice uploaded twice |

The extractor is told to copy what is **printed**, never to fix it, so a wrong total reaches the rules
instead of being silently "corrected" by the model. Bedrock is called with forced tool use and money as
strings, then parsed into `Decimal`; anything ambiguous like `1.234,56` becomes missing and is caught.

A reviewer's correction goes through the same rules: it is approved only when it passes. A duplicate
flag is the one judgment a reviewer can override.

## Results

Measured on 40 synthetic invoices (25 clean Brazilian invoices with `1.234,56` formatting, 5 with a
wrong printed total, 4 without a total, 3 in USD/EUR, 3 that are not invoices). See [evals/](evals/).

> Pending first run against Bedrock: `uv run python -m evals.run_eval --model-id <id>` writes
> [evals/results.md](evals/results.md) — false approvals (target 0), routing accuracy, per-field accuracy
> and cost per document.

## Cost ceiling

A public demo on a personal account needs limits on what a stranger can spend:

- At most 50 presigned uploads per day (atomic DynamoDB counter), 5 MB max (enforced in the S3 POST policy,
  not just the page).
- **One Bedrock call per document, ever.** A presigned POST can be replayed until it expires and EventBridge
  delivers at least once, so the extractor first claims the document with a conditional write; a second
  event for the same key ends the execution without touching Bedrock. A Step Functions retry of the same
  execution is still allowed through.
- Files that are not really PDFs (checked by their first bytes) go straight to review without a model call.
- AWS Budget of US$10/month with email alerts at 50% and 100%. This alerts, it does not stop anything: the
  limits above are what bound the spend.
- Objects expire after 7 days; logs after 14.
- Everything else is pay-per-request (Lambda, DynamoDB on-demand, Step Functions standard).

## Layout

```
src/docpipe/   schema, validate, extract (Bedrock), store (DynamoDB), handlers (pipeline Lambdas),
               review_api + upload_api (Function URLs), static/ pages
evals/         synthetic sample generator, eval runner
infra/         Terraform: S3, EventBridge, Step Functions, 7 Lambdas with per-function IAM, DynamoDB, Budget
tests/         pytest + moto (no AWS account needed)
```

## Run the tests

```bash
uv sync
uv run pytest
```

## Deploy

One-time setup (by hand):

1. In the Bedrock console, enable access to Claude Haiku in `us-east-1` and note the inference profile id
   (`aws bedrock list-inference-profiles`).
2. Create an S3 bucket for Terraform state.
3. For CI: an IAM role trusted by GitHub OIDC for this repository; set secrets `GITHUB_DEPLOY_ROLE_ARN`,
   `TF_STATE_BUCKET`, `BUDGET_EMAIL` and variable `BEDROCK_MODEL_ID`.

Then locally:

```bash
cd infra
terraform init -backend-config="bucket=<state bucket>" -backend-config="region=us-east-1"
terraform apply -var="bedrock_model_id=<id>" -var="budget_email=<you>"
terraform output -raw review_token   # paste into the review page
```

Pushes to `main` deploy through GitHub Actions after the tests pass.

## Known limits

- One document type (invoices), and text PDFs only. The Converse API passes the PDF's text to the model, so
  a scanned, image-only invoice comes out empty and lands in review. Supporting scans needs an OCR step or
  sending page images.
- The review page is protected by a single shared token: fine for a demo, not for a team.
- The demo webhook receiver only logs; point `webhook_url` at a real endpoint to integrate.
