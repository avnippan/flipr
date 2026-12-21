# Flipr Deployment Guide

## Prerequisites

- AWS CLI configured (`aws configure`)
- SAM CLI installed (`pip install aws-sam-cli`)
- SSM parameters set (see below)

## SSM Parameters (one-time setup)

```bash
aws ssm put-parameter --name /flipr/ebay-app-id               --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/ebay-cert-id              --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/ebay-fulfillment-policy-id --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/ebay-payment-policy-id    --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/ebay-return-policy-id     --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/ebay-merchant-location-key --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/api-key                   --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/invite-code               --value "YOUR_VALUE" --type String
aws ssm put-parameter --name /flipr/demo-bucket-domain        --value "<demo-bucket>.s3.us-east-1.amazonaws.com" --type String
```

`/flipr/invite-code` is traded once at `POST /session` for a 12-hour token, which `POST /jobs` requires as `Authorization: Bearer <token>`. The browser never stores the code. It is still a speed bump against casual abuse, not real per-user authentication. The `RotateInviteCodeFunction` replaces it with a new random code on a schedule (`InviteRotationSchedule`, default every 7 days), so read the current code with `aws ssm get-parameter --name /flipr/invite-code --query Parameter.Value --output text`. To rotate by hand, run `put-parameter` again with `--overwrite`. Lambdas re-read the value every 5 minutes (`INVITE_CODE_CACHE_SECONDS`), and after that old tokens stop working and users enter the new code. The daily cap on jobs has two layers: `PerClientDailyLimit` (default 10 per client per UTC day, where a client is currently one IP address) and `DailyJobLimit` (default 50 per UTC day, a global ceiling for everyone combined).

`/flipr/demo-bucket-domain` is the regional S3 REST domain (no `https://`, and not the `s3-website` form) of the demo bucket. The bucket was created outside this stack and the stack never modifies it; CloudFront only reads from it.

## Alarm notifications

The stack creates a CloudWatch alarm on failed jobs and an SNS topic for it. To get an email when it fires, deploy with your address (don't commit it to `samconfig`):

```bash
sam deploy --config-file samconfig.dev.toml --parameter-overrides Stage=dev Environment=dev AlarmEmail=you@example.com
```

AWS then emails a confirmation link, and notifications start only after you click it. `--parameter-overrides` replaces the list in the samconfig file, so repeat `Stage` and `Environment` as shown.

## Serving the demo over HTTPS

The stack creates a CloudFront distribution in front of the demo bucket. CloudFront talks to the bucket over HTTPS through the S3 REST endpoint and signs each request with Origin Access Control (OAC), so the bucket can stay private. After `sam deploy`, the `DemoUrl` and `DemoDistributionId` outputs give the HTTPS URL and the distribution ID. The first deploy takes 5 to 15 minutes while CloudFront provisions.

### Making the demo bucket private (manual, one time)

The stack never modifies the bucket, so do this yourself, in this order, to avoid downtime:

1. Create the SSM parameter `/flipr/demo-bucket-domain` (see above).
2. Add this statement to the bucket policy, keeping the existing public-read statement for now. Replace the account ID, distribution ID and bucket name:

```json
{
  "Sid": "AllowCloudFrontOAC",
  "Effect": "Allow",
  "Principal": {"Service": "cloudfront.amazonaws.com"},
  "Action": "s3:GetObject",
  "Resource": "arn:aws:s3:::<demo-bucket>/*",
  "Condition": {"StringEquals": {"AWS:SourceArn": "arn:aws:cloudfront::<account-id>:distribution/<DemoDistributionId>"}}
}
```

   Use the current `DemoDistributionId` output. The distribution already exists.
3. `sam build` then `sam deploy`. This switches the origin in place; the distribution keeps its ID and URL.
4. Check `curl -I https://<DemoUrl domain>/` returns 200.
5. Lock the bucket: delete the public-read statement, turn on all four "Block public access" settings, and turn off static website hosting.
6. Check that `curl -I http://<demo-bucket>.s3-website-us-east-1.amazonaws.com/` no longer returns the page, and the HTTPS URL still returns 200.

Note: with a private bucket, S3 answers 403 (not 404) for a missing file.

The deploy user needs CloudFront permissions for distributions and cache policies (`CreateDistribution`, `UpdateDistribution`, `DeleteDistribution`, `GetDistribution*`, `TagResource`, `CreateInvalidation`, plus `CreateCachePolicy`, `UpdateCachePolicy`, `DeleteCachePolicy`, `GetCachePolicy*`). Add them as an inline or customer-managed policy, since the user is at its managed-policy limit.

```bash
curl -I https://<DemoUrl domain>/     # 200
curl -I http://<DemoUrl domain>/      # 301 to https
```

After each frontend change, upload `index.html` and invalidate the cache (the cache TTL is 60 seconds, so the invalidation only makes it instant):

```bash
aws s3 cp index.html s3://<demo-bucket>/index.html --content-type "text/html"
aws cloudfront create-invalidation --distribution-id <DemoDistributionId> --paths "/*"
```

The API and image bucket already allow any origin in CORS, so the new HTTPS origin needs no CORS change. No custom domain or WAF is configured.

## Build and Deploy

```bash
cd flipr/

sam build

sam deploy \
  --stack-name flipr-prod \
  --region us-east-1 \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides Stage=prod
```

Note the API URL from the deploy output — you'll need it below.

---

## Testing the async job flow

### Step 0 — Get a session token

```bash
curl -X POST https://YOUR_API_URL/prod/session \
  -H "Content-Type: application/json" \
  -d '{"invite_code": "YOUR_INVITE_CODE"}'
```

Response: `{"token": "...", "expires_in": 43200}`.

### Step 1 — Create a job

```bash
curl -X POST https://YOUR_API_URL/prod/jobs \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{"marketplace": "ebay"}'
```

Response (202 Accepted):
```json
{
  "job_id": "abc-123",
  "upload_url": "https://s3.amazonaws.com/...presigned-post...",
  "upload_fields": {"key": "...", "Content-Type": "image/jpeg", "policy": "..."},
  "status_url": "/jobs/abc-123",
  "expires_in": 300
}
```

### Step 2 — Upload image directly to S3

No Lambda involved — client uploads directly to S3 with a presigned POST. S3 rejects files over 3.5 MiB (3,670,016 bytes). Send every `upload_fields` entry as a form field, with `file` last.

```bash
curl -X POST "<upload_url>" \
  -F "key=<upload_fields.key>" \
  -F "Content-Type=image/jpeg" \
  -F "<other upload_fields entries>" \
  -F "file=@path/to/image.jpg"
```

Errors from step 1: `401` for a missing, expired or invalid session token (wrong invite code at step 0), `429` once the daily job cap is reached.

### Step 3 — Poll job status

```bash
curl https://YOUR_API_URL/prod/jobs/{job_id}
```

Response while processing:
```json
{ "job_id": "abc-123", "status": "processing", "created_at": 1749600000 }
```

### Step 4 — Retrieve results when complete

When `status` is `"complete"`, the full pipeline output is included:

```json
{
  "job_id": "abc-123",
  "status": "complete",
  "created_at": 1749600000,
  "marketplace": "ebay",
  "metadata": { "brand": "Levi's", "item_type": "denim jacket", ... },
  "comps": { "median_price": 42.00, "suggested_price": 39.90, ... },
  "listings": [
    { "platform": "ebay", "title": "...", "description": "...", ... },
    { "platform": "poshmark", "title": "...", "description": "...", ... }
  ]
}
```

If `status` is `"failed"`, the `error` field contains the reason.

---

## Admin endpoints (API key required)

Retrieve the generated API key value:

```bash
aws apigateway get-api-key \
  --api-key $(aws cloudformation describe-stacks \
    --stack-name flipr-prod \
    --query "Stacks[0].Outputs[?OutputKey=='AdminApiKeyId'].OutputValue" \
    --output text) \
  --include-value \
  --query "value" \
  --output text
```

### Post a listing to eBay

The endpoint is idempotent — generate a UUID client-side before the first attempt and pass it as `idempotency_key`. If you retry the exact same request with the same key, the cached eBay URL is returned without posting again.

```bash
curl -X POST https://YOUR_API_URL/prod/admin/post-to-ebay \
  -H "Content-Type: application/json" \
  -H "x-api-key: YOUR_ADMIN_API_KEY" \
  -d '{
    "idempotency_key": "client-generated-uuid-here",
    "listing": {
      "title": "Levi'\''s 501 Jeans Dark Wash 32x30",
      "description": "...",
      "suggested_price": 39.90
    },
    "metadata": {
      "brand": "Levi'\''s",
      "item_type": "jeans",
      "condition": "good",
      "size": "32x30",
      "color": "dark wash",
      "material": "denim"
    }
  }'
```

Response (first call — `cached: false`):
```json
{
  "ebay_url": "https://www.ebay.com/itm/...",
  "item_id": "v1|...",
  "idempotency_key": "client-generated-uuid-here",
  "cached": false
}
```

Retry with the same `idempotency_key` returns the same response immediately (`cached: true`) without calling eBay again. A `409` means the first request is still in flight — retry after a few seconds.

---

## Sign-in (Cognito) setup

People sign in to Flipr with email or Google through Amazon Cognito. The API is served from the
same address as the page (`https://<site>/api/...`) so the sign-in cookie reaches it.

1. **Google (optional).** In Google Cloud Console, create an OAuth client ("Web application").
   After the first deploy, add the stack output `GoogleRedirectUri` as an authorized redirect URI.
   Without a Google client, only email sign-in is offered.
2. **First deploy.** Deploy as usual. `AppBaseUrl` can stay empty on this pass.
3. **Second deploy.** Read the `DemoUrl` output and redeploy with
   `--parameter-overrides AppBaseUrl=<DemoUrl> GoogleClientId=<id> GoogleClientSecret=<secret>`.
   (The page address is only known after the first deploy, and Cognito needs it as the sign-in return address.)
   Choose a unique `CognitoDomainPrefix`, which cannot contain "aws" or "cognito".
4. Upload `index.html` and invalidate CloudFront as before.

The demo invite code still works (small "I have a demo invite code" link on the sign-in page) and
maps to a fixed demo user.

---

## Connecting marketplaces (eBay)

Each signed-in user connects their own eBay account; Flipr posts only through the account a user connects.
The eBay routes stay off (404) until you turn them on.

1. In the eBay developer portal, create a **Production** keyset and store its App ID and Cert ID in SSM as
   `/flipr/ebay-app-id` and `/flipr/ebay-cert-id` (type `String`). Never put the Cert ID in the repo.
2. Under "User Tokens", create a **RuName**. Set its "Auth accepted URL" to the stack output `EbayCallbackUrl`
   (this needs `AppBaseUrl` set, see above).
3. Redeploy with `--parameter-overrides EbayOAuthEnabled=true EbayRuName=<your RuName>`.
4. eBay also requires a Marketplace Account Deletion notification endpoint (or an exemption) before a
   production keyset works.

Poshmark has no official listing API, so Flipr shows copy-ready fields instead of connecting an account.
`GET /api/marketplaces` lists each marketplace and whether the signed-in user has connected it.

---

## Teardown

```bash
aws s3 rm s3://flipr-images-ACCOUNT_ID-prod --recursive
sam delete --stack-name flipr-prod
```
