# Flipr

[![CI](https://github.com/avnippan/flipr/actions/workflows/ci.yml/badge.svg)](https://github.com/avnippan/flipr/actions/workflows/ci.yml)

Flipr turns a photo of a clothing item into ready-to-edit listing drafts for eBay and Poshmark, with a suggested price based on comparable eBay listings. It is a serverless AWS project I built to learn how to design, secure and operate a small cloud system end to end.

**[Live demo](https://d377x649uzc3in.cloudfront.net)** (the demo is invite-only and capped per day to control cost, so it may be unavailable or ask for a code)

<!-- Screenshots go in docs/screenshots/. Replace these placeholders once the files exist. -->
| Upload | Results | Edit listing |
| :---: | :---: | :---: |
| ![Upload screen](docs/screenshots/upload.png) | ![Results screen](docs/screenshots/results.png) | ![Edit listing screen](docs/screenshots/edit-listing.png) |

---

## Who it is for

Resellers who list clothing on more than one marketplace. Two chores take most of their time: working out what an item is worth, and writing a listing for each site in that site's style. Flipr drafts both from one photo. The reseller reviews and edits everything before using it.

## What it does

1. **Upload a photo.** The browser uploads straight to S3 using a presigned URL, so the image never passes through the API.
2. **Identify the item.** AWS Bedrock (Claude Sonnet 4.5, Converse API) reads brand, type, condition, color, material and notable details.
3. **Price it.** The eBay Browse API returns comparable *active* listings. The suggested price is 95% of their median.
4. **Draft two listings.** Bedrock writes separate eBay and Poshmark copy, each in that platform's voice, with structured item specifics kept apart from the prose description.
5. **Validate.** A deterministic pass strips marketing filler, enforces hashtag format and maps categories, so malformed output is caught in code and not left to the model.
6. **Review.** Every field is editable before anything is copied.

Posting to eBay through the Sell API is implemented (idempotent, rate-limited) but the button is disabled in the public demo. See [Why the demo's posting button is disabled](#why-the-demos-posting-button-is-disabled).

## Limits you should know about

- **Prices are asking prices, not sold prices.** eBay's Browse API has no sold filter, and Flipr uses no sold-price data. The suggested price is 95% of the median of active listings, with the sample size, range and individual comps shown beside it. The UI says "asking price" next to every number. The comps source sits behind a small provider interface that labels data as sold or active, so a sold-price source could be added without changing the pipeline.
- **Poshmark price is a heuristic.** It is the eBay figure plus 10%, disclosed on screen. It is not Poshmark data.
- **The invite code is not real authentication.** It limits casual abuse of a public demo. There are no per-user accounts.
- **Client identity for the per-client cap is the IP address.** People behind one network share a quota, and an attacker can rotate IPs.
- **Bedrock Guardrails are on by default.** The template creates a guardrail with hate and violence filters (text and images) and attaches it to every model call. Set `EnableGuardrail=false` to turn it off, or pass `BedrockGuardrailId` to use your own. A refused photo fails with a clear message and no retry.
- **No live eBay posting in the demo.** eBay restricts the values allowed for apparel Size, and the poster currently sends free text, so posting needs more work before real use.
- Single region, no tracing, no dashboard, and no alarm on the dead-letter queue.

---

## Architecture

```mermaid
flowchart LR
    Browser["Browser<br/>(single-file React app)"]
    CF["CloudFront"]
    DemoS3[("S3<br/>demo site (private)")]
    APIGW["API Gateway"]
    Session["create_session<br/>Lambda"]
    Create["create_job<br/>Lambda"]
    Get["get_job<br/>Lambda"]
    SQS["SQS<br/>AnalysisQueue"]
    DLQ["SQS<br/>dead-letter queue"]
    Worker["process_job<br/>Lambda"]
    DDB[("DynamoDB<br/>jobs, caps, tokens")]
    Photos[("S3<br/>photos")]
    Bedrock["AWS Bedrock<br/>Claude vision + listing"]
    Ebay["eBay Browse API"]
    CW["CloudWatch<br/>logs, metrics, alarm"]

    Browser -->|HTTPS| CF --> DemoS3
    Browser -->|POST /session| APIGW
    Browser -->|POST /jobs| APIGW
    Browser -->|GET /jobs/id, polling| APIGW
    APIGW --> Session
    APIGW --> Create
    APIGW --> Get
    Create -->|"job record + daily caps<br/>(one transaction)"| DDB
    Create -->|presigned POST| Browser
    Create -->|enqueue| SQS
    Browser -->|"photo upload (presigned POST)"| Photos
    SQS --> Worker
    SQS -.->|after 3 failed deliveries| DLQ
    Worker --> Photos
    Worker --> Bedrock
    Worker --> Ebay
    Worker -->|results| DDB
    Get --> DDB
    Worker -.-> CW
```

Three more Lambdas sit outside the main flow: `post_to_ebay` (admin-only eBay posting), `refresh_ebay_token` (weekly check on the eBay refresh token) and `rotate_invite_code` (scheduled replacement of the invite code).

A job that hits an error is caught by the worker, marked `failed` with a readable message, and not retried. A message only reaches the dead-letter queue after 3 delivery attempts, which happens when the worker itself crashes or times out.

## Key engineering decisions

The full list with context is in [`docs/DECISIONS.md`](docs/DECISIONS.md).

### Async jobs instead of one synchronous call
The pipeline (vision, comps, two listing generations) takes 8 to 15 seconds or more, and API Gateway gives up at 29. `POST /jobs` returns immediately, the client uploads to S3, a queue-triggered worker does the work, and the client polls `GET /jobs/{id}`. The cost is more moving parts and a polling client. Alternatives I considered were WebSockets or server-sent events (push instead of poll) and Step Functions.

### Presigned POST uploads with a size cap
A presigned URL lets the browser upload one object to S3 without AWS credentials. I used presigned *POST* instead of PUT because a POST policy can include `content-length-range`, so S3 itself rejects anything over 3,670,016 bytes (3.5 MiB). That is under Bedrock's image limit, which measures the base64 size against 5 MiB. The frontend has to send the returned fields as form fields, which was an easy bug to hit.

### Invite code, session tokens and a daily cap
Every job costs Bedrock tokens, so a public endpoint is a way for strangers to run up my bill.
- **Invite code to session token.** The code is typed once at `POST /session`. The server returns a 12-hour token of the form `expiry.signature`, where the signature is an HMAC-SHA256 of the expiry. The server can verify it without a database lookup, and the browser keeps only the token in `sessionStorage`, never the code. The code is rotated on a schedule, and because the signing key is derived from it, rotation invalidates every token at once. Comparisons use `hmac.compare_digest`.
- **Two daily caps.** One counter per client per UTC day (default 10) and one global counter (default 50). Both are updated in a single DynamoDB transaction, using a conditional `ADD`, so concurrent requests cannot both take the last slot and a request rejected by one counter does not use up the other. Rows expire through a TTL attribute. Going over returns 429.
- **Other layers.** API Gateway throttling and the S3 size cap.

Tradeoff: stateless tokens cannot be revoked one by one, and the whole scheme is a shared secret. Real per-user accounts (Cognito, or per-user hashed codes) were considered and deferred.

### Retrying DynamoDB `TransactionConflict`
When the frontend uploads several photos at once, parallel `POST /jobs` calls touch the same cap counters, and DynamoDB cancels overlapping transactions with `TransactionConflict`. These used to surface as 500s. `create_job` now retries only that specific cancellation reason a few times. A real cap breach (429) or any other error is not retried.

### CloudFront with Origin Access Control
S3 website endpoints speak only HTTP, so the demo is served through CloudFront. The distribution reads the demo bucket through its REST endpoint with Origin Access Control, so CloudFront signs its requests and the bucket policy can allow only that one distribution. The bucket stays private and the CloudFront-to-S3 hop is HTTPS. The bucket was created outside the stack, so its bucket policy is a manual step documented in [`DEPLOYMENT.md`](DEPLOYMENT.md).

### Observability
- **Structured logs.** Every Lambda writes one JSON object per line with `request_id` and, once known, `job_id`, so one job can be followed across functions. In CloudWatch Logs Insights:
  ```
  fields @timestamp, event, level, error
  | filter job_id = "<job id>"
  | sort @timestamp asc
  ```
- **Metrics.** CloudWatch Embedded Metric Format lines, which need no extra client or IAM permission. Namespace `Flipr`: `JobsStarted`, `JobsCompleted`, `JobsFailed` and `BedrockLatencyMs`.
- **Alarm.** `flipr-failed-jobs-<env>` fires when 3 or more jobs fail within 5 minutes and posts to an SNS topic. Pass `AlarmEmail=you@example.com` at deploy time to get an email. The alarm watches a metric, not the dead-letter queue, because the worker catches its own errors and failed jobs never reach the queue.

### Idempotent eBay posting
A retried `POST /admin/post-to-ebay` could create a duplicate live listing, which eBay penalizes. A conditional DynamoDB write claims the request key before calling eBay, and a repeat with the same key returns the cached result. Token refresh is lazy, with a distributed lock via a conditional write, because eBay access tokens last about two hours and a daily cron raced.

### Why the demo's posting button is disabled
Live posting needs an admin API key. Shipping that key in client-side JavaScript would let anyone with dev tools post listings under a real seller account. The demo shows the full review flow and stops before the live call.

---

## Tech stack

| Layer              | Technology                                              |
| ------------------ | ------------------------------------------------------- |
| Compute            | AWS Lambda (Python 3.14)                                |
| API                | API Gateway (REST) with stage throttling                |
| Async processing   | SQS + dead-letter queue                                 |
| AI / vision        | AWS Bedrock, Claude Sonnet 4.5 (Converse API)           |
| Content safety     | Bedrock Guardrails (hate and violence filters, on)       |
| Image storage      | S3 (presigned POST uploads)                             |
| Job and token state | DynamoDB (jobs, eBay tokens, rate limits)              |
| Pricing data       | eBay Browse API (active listings, asking prices)        |
| eBay posting       | eBay Sell API (inventory item, offer, publish)          |
| Frontend hosting   | CloudFront + private S3 bucket (Origin Access Control)  |
| Frontend           | Single `index.html`, React via UMD, no build step       |
| Config and secrets | SSM Parameter Store, environment variables              |
| Observability      | JSON logs, CloudWatch EMF metrics, CloudWatch alarm + SNS |
| IaC                | AWS SAM / CloudFormation                                |
| CI                 | GitHub Actions: ruff, cfn-lint, pytest                  |
| Local dev API      | FastAPI, for local development only                     |

---

## Project structure

```
template.yaml              # SAM/CloudFormation -- all AWS resources
samconfig.dev.toml         # dev stack config
samconfig.prod.toml        # prod stack config
index.html                 # Interactive demo (single-file React, no build step)

backend/
|-- main.py                    # FastAPI app -- local dev only, not what's deployed
|-- requirements.txt
`-- app/
    |-- config.py               # Pydantic Settings
    |-- lambda_handlers/        # Production entry points
    |   |-- create_job.py       # POST /jobs
    |   |-- process_job.py      # SQS-triggered: vision -> pricing -> listings
    |   |-- get_job.py          # GET /jobs/{id}
    |   |-- post_to_ebay.py     # POST /admin/post-to-ebay (idempotent, rate-limited)
    |   `-- refresh_ebay_token.py  # Weekly cron -- logs a critical warning when the refresh token nears expiry (no alert is sent yet)
    |-- services/
    |   |-- bedrock_vision.py   # Item identification
    |   |-- bedrock_listing.py  # Listing generation (eBay/Poshmark), routes to listing.py
    |   |-- listing.py          # Prompts, few-shot examples, deterministic validation
    |   |-- pricing.py          # comps provider -> price stats + suggested price
    |   |-- ebay_poster.py      # Sell API -- inventory item -> offer -> publish
    |   |-- ebay_token.py       # Lazy refresh, distributed-lock via conditional write
    |   `-- scrapers/           # Research prototype -- see note below, not used in production
    |-- models/
    |   `-- item.py             # ItemMetadata, CompResult, ListingDraft
    `-- core/
        `-- dynamo_job_store.py # DynamoDB job store implementation
```

### A note on `services/scrapers/`

Early versions of Flipr explored cross-marketplace pricing by scraping Mercari, Depop, and Poshmark directly. That code is kept for reference but is **not used in production and never will be as-is** — none of those platforms offer a public API for sold-price data, and scraping them carries real ToS/account-ban risk at any scale beyond a one-off personal check. Pricing is sourced exclusively from eBay's sanctioned Browse API. Poshmark's listing price is a disclosed heuristic (+10% over the eBay comp, reflecting that platform's negotiation culture), not scraped Poshmark data.

---

---

## Run locally

The deployed product is Lambda. The FastAPI server below is for trying the pipeline without a full AWS deploy.

**Prerequisites:** Python 3.11+, an AWS account with S3, DynamoDB and Bedrock access (credentials come from the standard AWS credential chain), and an eBay developer account.

```bash
git clone https://github.com/avnippan/flipr.git
cd flipr/backend

python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

pip install -r requirements.txt
cp .env.example .env       # fill in your values

uvicorn main:app --reload
```

API at `http://localhost:8000`, interactive docs at `/docs`. The frontend is `index.html` at the repo root; it needs no build step.

### Tests and CI

```bash
pip install -r backend/requirements.txt ruff cfn-lint pytest
ruff check .                          # lint: real bugs only
cfn-lint template.yaml                # lint the CloudFormation template
PYTHONPATH=backend pytest tests/unit  # unit tests, no AWS calls
```

GitHub Actions runs these three checks on every push and pull request. Tests in `tests/integration` can call real AWS, so CI does not run them.

## Deploy to AWS

[`DEPLOYMENT.md`](DEPLOYMENT.md) has the full process, including the SSM parameters to create first and the manual bucket-policy step for CloudFront. In short:

```bash
sam build
sam deploy --config-file samconfig.dev.toml
```

Then upload the frontend and invalidate the CloudFront cache (commands in `DEPLOYMENT.md`). Always run `sam build` before `sam deploy`, because deploy ships whatever is in `.aws-sam/build`.

---

## What I learned

- **Design around the limits.** API Gateway's 29-second timeout and Bedrock's image size limit shaped the async design and the 3.5 MiB cap more than any preference did.
- **Cost is a security problem.** For a public demo backed by a paid model, the realistic threat is a large bill, not data theft. That led to the invite code, session tokens, two caps and throttling, and to doing the cap update atomically in DynamoDB instead of read-then-write.
- **Say what the data is.** eBay will not give me sold prices. I relabeled the README, UI and prompts as "asking prices" rather than overclaim. I also found my own docs claimed failed jobs reached the dead-letter queue when the worker catches its errors first, so the alarm now watches a metric.
- **Remove a shortcut and test for it.** I had disabled TLS certificate verification to work around antivirus software on my machine. I removed it, added a unit test that fails if the bypass returns, and documented using a CA bundle for local setups instead.
- **Status codes are part of the contract.** Malformed JSON to `POST /session` returned 500, which looks like an outage. It now returns 400.
- **Concurrency bugs only show up under concurrency.** Uploading several photos at once exposed DynamoDB transaction conflicts that single requests never hit.
- **Public git history is permanent.** An old bucket name containing my AWS account ID is in commit history. Rewriting history does not truly remove it once public, so the lesson is to keep identifiers out of commits from the start.
- **Next steps if this were a product.** Real per-user authentication, WAF or per-user caps, Secrets Manager, a sold-price data source, and an eval set for the extraction step.

## Project history

Early versions explored cross-marketplace price scraping, which I archived (see the note above). The project then moved from OpenAI to AWS Bedrock, and from a synchronous endpoint to the async, queue-based design, followed by abuse protection, HTTPS through CloudFront, CI and observability. [`docs/DECISIONS.md`](docs/DECISIONS.md) records the reasoning behind each.

## License

MIT, see [`LICENSE`](LICENSE).
