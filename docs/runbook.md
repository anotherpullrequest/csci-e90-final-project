# PokeManager runbook: layers 1–2

How to deploy, seed, use and tear down PokeManager from a clean checkout. All commands run from the repository root.

## Prerequisites

- An AWS account with Bedrock model access to **Claude Sonnet 4.6** (`us.anthropic.claude-sonnet-4-6`) in `us-east-1`.
  - To use a different model, pass `-c bedrock_model_id=<inference profile id>` to `cdk deploy`.
- AWS credentials in `.env` (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=us-east-1`). The file is gitignored.
- Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI (`npm i -g aws-cdk`), and Docker Desktop running. Docker builds ARM64 images.

```sh
uv venv .venv --python 3.12 && uv pip install -e ".[dev,infra]"
.venv/bin/python -m pytest -q          # 105 tests, no AWS needed
set -a; source .env; set +a             # load credentials into this shell
aws sts get-caller-identity             # check the identity
```

## Deploy

`budget_email` receives the AWS Budgets alert at 80% of $50/month. Pass it on the command line; it is never committed.

```sh
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
cdk bootstrap aws://$ACCOUNT/us-east-1 -c budget_email=<you@example.edu>   # once per account
cdk deploy --all -c budget_email=<you@example.edu> --require-approval never
```

This creates five stacks:

| Stack | What it holds |
|---|---|
| `PokeManagerIdentity` | Cognito user pool (groups `collector` and `admin`), pre-token Lambda that adds the `role` claim |
| `PokeManagerData` | Six DynamoDB tables, plus the photos bucket (private, EventBridge enabled) |
| `PokeManagerPipeline` | Identify / Grade / MarkFailed Lambdas, Step Functions state machine, EventBridge rule on `manifest.json` |
| `PokeManagerWeb` | VPC (no NAT), ALB reachable only from CloudFront, Fargate service, CloudFront distribution, Cognito domain and app client, session secret, bucket CORS |
| `PokeManagerBudget` | $50/month budget alert |

The site URL is the `PokeManagerWeb.SiteUrl` output:

```sh
aws cloudformation describe-stacks --stack-name PokeManagerWeb \
  --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text
```

## Seed

The seed script loads:
- the TCGdex catalog for each `--sets` value;
- placeholder prices from `data/seed/prices.json`;
- the demo users;
- Bob's starter collection from `data/seed/collections.json`.

It is safe to re-run.

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --sets sv03.5 --env-from-stack
```

`DEMO_PASSWORD` must have at least 12 characters with upper case, lower case, a digit and a symbol (the Cognito policy). One way to create it:

```sh
umask 077; python3 -c "import secrets;print(secrets.token_urlsafe(12)+'-A1a')" > .demo-password
```

| User | Role | Starts with |
|---|---|---|
| `frank@example.com` | collector | an empty collection (use him for the live upload) |
| `bob@example.com` | collector | 2 seeded cards |
| `admin@example.com` | admin | — (the Admin page arrives in Plan 2) |

## Use it

1. Open `SiteUrl` and sign in as `frank@example.com`.
2. **Add card:** choose a front and a back photo (JPEG or PNG, up to 10 MB each) and select **Upload**. The browser uploads straight to S3. The status panel moves through *Identifying → estimating the grade → Looks like …*.
3. **Confirm** the match, pick one of the alternatives, or search the catalog. You land on the card page.
4. The **card page** shows:
   - the sub-scores (centering ratios, corners, edges, surface);
   - "Likely PSA x–y";
   - the worth-it table (expected graded value − raw value − $25 fee − $10 shipping);
   - the recommendation.
5. **Collection** lists your cards with the total raw value.

What you'll see when things go wrong:
- **A photo that isn't a card**, or a card not in the catalog, ends on "We couldn't match this card…", with a catalog search.
- **An image that can't be decoded** ends in **failed**, with a readable message, a search box and **Try again**.
- **An upload stuck in processing for more than 6 minutes** is marked failed.
- **Another user's upload or card URL** returns 404.

## Operate

- Pipeline runs: Step Functions console → `PhotoPipeline…`. Each execution shows the Identify and Grade inputs and outputs, or the error that MarkFailed recorded.
- Lambda logs: `/aws/lambda/PokeManagerPipeline-Identify…`, `…-Grade…`, `…-MarkFailedFn…`.
- Web logs: ECS → cluster → service → task → Logs.

## Tear down

The web stack (ALB, Fargate, CloudFront) is what costs money while idle, about $0.75/day. To stop for the day, tear down only that stack:

```sh
cdk destroy PokeManagerWeb -c budget_email=<you@example.edu> --force
```

Bring it back later with `cdk deploy PokeManagerWeb -c budget_email=<you@example.edu> --require-approval never`. The CloudFront URL and Cognito client ID change each time, so sign in again.

To remove everything, including the tables, photos and users:

```sh
cdk destroy --all -c budget_email=<you@example.edu> --force
```
