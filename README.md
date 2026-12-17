# doc-pipeline

A serverless invoice pipeline on AWS. A PDF lands in S3; Claude on Amazon Bedrock reads the fields;
deterministic rules check them; the invoice is either delivered to a destination webhook or sent to a
human review queue.

**Live demo:** [upload a sample invoice](https://c4tbx5obzflr66iis4mdjune640sckjc.lambda-url.us-east-2.on.aws/) (use one from [evals/samples](evals/samples), 50 uploads/day).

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
| **Every money value is printed in the PDF's own text; the total on a line labelled as a total** | The invoice prints no total and the model adds one up |

The extractor is told to copy what is **printed**, never to fix it, so a wrong total reaches the rules
instead of being silently "corrected" by the model. Bedrock is called with forced tool use and money as
strings; the code, not the model, parses `21.839,00` and `1,234.56` into `Decimal`, and refuses anything
it cannot read unambiguously.

The last rule exists because the first run against Bedrock showed the arithmetic rules are not enough. On
the 4 invoices that print no total, Claude computed one anyway, against its instructions. The computed
total was right, so every sum matched and all 4 would have been delivered. The grounding check reads the
PDF's text layer (`pypdf`) and sends any value that is not printed to review. One case needed more than
"the number appears somewhere": with zero tax, a computed total equals the printed subtotal, so the total
must sit on a line labelled as a total.

A reviewer's correction goes through the same rules: it is approved only when it passes. A duplicate
flag is the one judgment a reviewer can override.

## Results

Measured on 40 synthetic invoices (25 clean Brazilian invoices with `1.234,56` formatting, 5 with a
wrong printed total, 4 without a total, 3 in USD/EUR, 3 that are not invoices). See [evals/](evals/).

Claude Haiku 4.5 on Bedrock (`us-east-2`), full results in [evals/results.md](evals/results.md):

| | Rules only | Rules + grounding check |
|---|---|---|
| **False approvals** (bad invoice delivered) | **4** | **0** |
| Needless reviews (good invoice sent to a human) | 1 | 1 |
| Routing accuracy | 88% | 98% |
| Cost per document | US$0.0047 | US$0.0047 |

The one needless review is the model writing `3.528,98` as `3.528.98`; the parser refuses to guess and a
person gets it. That is the trade this design makes on purpose.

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
src/docpipe/   schema, validate, grounding (is it printed?), extract (Bedrock), store (DynamoDB), handlers,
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

1. In the Bedrock console, enable access to Claude Haiku in `us-east-2` and note the inference profile id
   (`aws bedrock list-inference-profiles`; this project uses `us.anthropic.claude-haiku-4-5-20251001-v1:0`).
2. Create an S3 bucket for Terraform state.
3. For CI: an IAM role trusted by GitHub OIDC for this repository's `main` branch only (no long-lived keys
   in GitHub); set secrets `AWS_DEPLOY_ROLE_ARN`,
   `TF_STATE_BUCKET`, `BUDGET_EMAIL` and variable `BEDROCK_MODEL_ID`.

Then locally:

```bash
./scripts/build.sh                   # Lambda package: src/docpipe + pypdf
cd infra
terraform init -backend-config="bucket=<state bucket>" -backend-config="region=us-east-2"
terraform apply -var="bedrock_model_id=<id>" -var="budget_email=<you>"
terraform output -raw review_token   # paste into the review page
```

Pushes to `main` deploy through GitHub Actions after the tests pass.

## Known limits

- One document type (invoices), and text PDFs only. The Converse API passes the PDF's text to the model, and
  the grounding check needs a text layer too, so a scanned, image-only invoice lands in review. Supporting scans needs an OCR step or
  sending page images.
- The review page is protected by a single shared token: fine for a demo, not for a team.
- The demo webhook receiver only logs; point `webhook_url` at a real endpoint to integrate.
