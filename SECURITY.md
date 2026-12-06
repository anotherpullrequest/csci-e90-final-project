# Security

PokeManager is a course project (CSCI E-90) that runs as a public demo site. It handles demo accounts, card photos and
play-money purchases, not real payments or personal data. This file says how to report a problem, what the project
protects, and what it deliberately leaves out.

## Reporting a vulnerability

- Open a GitHub issue in this repository with the `security` label, or use GitHub's private vulnerability reporting
  (Security tab → Report a vulnerability) if it is enabled for the repository.
- Do not post exploit details for a live-site issue in a public place before it is fixed.
- Expect an acknowledgement within a few days. This is a single-maintainer project, not a product with an on-call
  rotation.

The only supported version is the `main` branch and the deployment built from it.

## What the project protects

**Identity and sessions**
- One Cognito user pool for the website, the AgentCore Runtime and the Gateway. Self sign-up is off, the password
  policy requires 12 characters, and a pre-token Lambda stamps a `role` claim from the user's group
  (`src/pokemanager/identity/pre_token.py`).
- The web app keeps server-side sessions. The cookie is `HttpOnly`, `Secure`, `SameSite=Lax`, scoped to `/`, and
  expires after 8 hours (`src/pokemanager/web/auth.py`). The signing key lives in Secrets Manager and reaches the
  container as a secret, never as plain environment text (`infra/stacks/web.py`).
- Form posts that change state carry a same-origin check on the `Origin` header on top of the cookie's
  `SameSite` setting (`src/pokemanager/web/security.py`).
- The header sign-in form passes the password straight to Cognito's `USER_PASSWORD_AUTH` flow and never stores or
  logs it.

**Authorization**
- Every read and write is keyed on the signed-in user's Cognito subject. Another user's upload, card, order or
  session URL returns 404, not a different user's data.
- Admin pages require the `admin` role (`require_admin` in `src/pokemanager/web/auth.py`).
- Assistant tool calls go through the AgentCore Gateway. An interceptor Lambda verifies the user's JWT
  (signature, issuer, client id, expiry), then replaces the model's arguments with facts the app computed, such as
  the listing's real price and the user's remaining budget (`src/pokemanager/gateway/interceptor.py`).
- Sixteen Cedar policies in `ENFORCE` mode, validated with `FAIL_ON_ANY_FINDINGS`, decide each call on those
  trusted facts (`src/pokemanager/gateway/rules.py`). A `missing_facts` rule denies any action whose facts are
  absent, so a policy cannot be skipped by leaving a field out.
- Tool handlers keep a backstop: if a call reaches a handler without the facts the policy required, the handler
  refuses and logs a high-severity line rather than trusting the model (`src/pokemanager/gateway/tools.py`).
- Purchase confirmations are an ordinary form post from the web app with the user's session. The model cannot
  confirm its own purchase.

**Infrastructure**
- CloudFront redirects HTTP to HTTPS. S3 buckets block public access, enforce SSL and encrypt at rest with SSE-S3.
  DynamoDB tables use AWS-managed encryption.
- The Knowledge Base role trusts Bedrock only from this account and this knowledge base
  (`aws:SourceAccount` and `aws:SourceArn` conditions), reads only the guide prefix of its bucket, and the
  ingestion helper may only start ingestion jobs on that one knowledge base (`infra/stacks/knowledge.py`).
- IAM grants are per stack and per table; Lambdas and the ECS task get the tables they use, not `dynamodb:*`.
- A monthly AWS Budget with an email alert caps surprise spend (`infra/stacks/budget.py`).

**Data handling**
- Decision rows and logs hold user subjects, card and listing ids, amounts in cents, rule names and latency. They
  never hold photos, emails, passwords or tokens. Emails are joined in at render time from Cognito and cached for
  60 seconds, never written to a table.
- Card photos live in a private bucket under `photos/{user_sub}/{upload_id}/`. The app hands the owner short-lived
  presigned URLs for upload and viewing; the bucket itself is never public.
- The assistant's reply is rendered by a small markdown renderer that escapes all text first and only turns
  `https://` links and relative paths into anchors (`src/pokemanager/web/templates/_chat_md_js.html`). Jinja
  autoescaping is on for every template.

## Secrets and local setup

- `.env` holds the deployer's IAM keys and `.demo-password` holds the demo accounts' password. Both are gitignored
  and must stay out of commits. Nothing in the repository or its history contains a credential; the generated
  `build/` folder and `.DS_Store` files are ignored too.
- The budget alert email is passed to CDK on the command line, not stored in the repo.
- The demo accounts (`frank`, `bob`, `admin` at `example.com`) are reset by the seed script. Treat the shared demo
  password as public knowledge and never reuse it elsewhere.

## Out of scope, on purpose

These are known gaps accepted for a course demo. They are not bugs to report.

- No Bedrock Guardrails and no prompt-injection screening. One seeded listing carries an injected instruction to
  show that Cedar holds even when the model is steered.
- No WAF, no rate limiting, no Content-Security-Policy header. Chart.js and htmx load from public CDNs.
- A single ECS task and no multi-region failover.
- Denial-of-service and cost-exhaustion attacks are mitigated only by the budget alert.
- The TCGdex catalog and price feed are trusted as an upstream data source; its text is escaped when rendered but
  not otherwise validated.

## Checks that run

- `.venv/bin/python -m pytest -q` covers ownership checks, the same-origin guard, policy rules against their facts,
  the interceptor, the markdown renderer and the infrastructure stacks.
- Pull requests get a security-focused review of the diff before merge. The review for the first PR found no
  findings above low severity.
