# PokeManager

A Pokémon card collection manager with an AI assistant that can act for you, and that is governed by policy rather than by prompt.

Built for Harvard Extension **CSCI E-90 (Cloud Services and Infrastructure)** as the final project. The app exists to show AWS AI services working together in a real system: **Amazon Bedrock** (Claude vision for card identification and grading) and **Amazon Bedrock AgentCore** (Runtime, Gateway, Policy with Cedar, Observability), on top of ordinary AWS building blocks (Cognito, DynamoDB, S3, Step Functions, Lambda, ECS Fargate, CloudFront).

Nothing in it moves real money. The marketplace, wallets, shop orders and grading submissions are all simulated.

## What it does

1. **Photograph a card** (front and back). Claude vision identifies it and matches it to the TCGdex catalog. You confirm, and it lands in your collection with its current TCGplayer market price.
2. **See what your collection is worth.** A portfolio-style chart (1W, 1M, 3M, 1Y, All) over daily price history, grouped by series and set, sortable by card number, value or rarity, with a "show missing" view for cards you do not own.
3. **Find out whether a card is worth grading.** Claude scores centering, corners, edges and surface against PSA and CGC standards retrieved from a Bedrock Knowledge Base, estimates a PSA grade range, and the app does the worth-it math in code: expected graded value minus raw value, grading fee and shipping.
4. **Chat with an assistant that can act.** It can list cards for sale, buy from the marketplace, submit cards for grading and return shop orders. Every action goes through an AgentCore Gateway where a request interceptor looks up the real facts and Cedar policies decide. The agent cannot talk its way past a rule because the rule never reads what the agent typed. Every turn is traced from the user's session through the Runtime agent to the Gateway's MCP tool calls in CloudWatch GenAI Observability.
5. **Watch it all as an admin.** A live, risk-scored feed of every tool call, a per-session timeline, the Cedar rule that fired, the facts the agent sent versus the facts the interceptor trusted, a link to the AgentCore trace, and a human-in-the-loop approval queue for denied returns.

There is also a public front page with daily Pokémon TCG news, upcoming drops and Boston-area card shops, and public `/architecture` and `/about` pages. On the architecture page every box, zone and sequence step is clickable and opens a panel with what it does, the AWS resources behind it (with CDK construct ids), key settings and the files involved.

## Architecture

```
Browser ──► CloudFront ──► ALB ──► FastAPI web app (ECS Fargate, Jinja + htmx)
                                     │  Cognito hosted-UI sign-in (OIDC), server-side session
                                     │  Collection · Add card · Card · Marketplace · Shop · Admin · About
                                     │  chat panel ──(SSE)──► AgentCore Runtime (user's JWT forwarded)
                                     ▼
   S3 photos ──► EventBridge ──► Step Functions "process card"
                                   ├─ Identify λ  (Claude vision → TCGdex catalog match)
                                   └─ Grade λ     (Claude vision + grading-guide KB → sub-scores, PSA range)
                                 DynamoDB: catalog · prices · price_history · inventory · grading
                                           listings · wallets · orders · returns · confirmations
                                           decisions · sessions · frontpage · admin_override

AgentCore Runtime (Strands "collection assistant")
   ▼ user's JWT
AgentCore Gateway (MCP, Cognito JWT auth)
   ├─ request interceptor λ   → overwrite tool args with trusted facts from DynamoDB
   ├─ Policy engine           → 17 Cedar policies: 1 permit, 16 forbid
   ├─ 4 tool λ targets        → Collection · Market · Grading · Shop
   └─ response interceptor λ  → write the decision row (rule, risk, facts, trace id)

EventBridge Scheduler ─► RefreshPrices λ (06:00 UTC) · RefreshFrontPage λ (06:15 UTC)
Bedrock Knowledge Base ─► grading standards on S3 Vectors (Titan Embeddings V2); read by Grade λ and the Grading tools
```

The design choice that matters most: **the agent sends only IDs and intent** (`listing_id`, `item_id`, an asking price). The interceptor fills in owner, market price, budget, seller verification, order age and whether the user clicked Confirm. Cedar evaluates those. A steered or malicious model that supplies `price_cents: 1` or `user_confirmed: true` is overwritten before policy ever sees it. Confirmation for large purchases comes from a real button in the UI, never from the model.

### Governed tools and policies

| Target | Tools | Example rules |
|---|---|---|
| Collection | `get_inventory`, `get_prices`, `list_for_sale` | ownership, below-market-floor, confirm-graded-listing |
| Market | `search_marketplace`, `buy_listing` | over-budget, over-market-price, unverified-seller, confirm-large-purchase |
| Grading | `get_grading`, `search_grading_guide`, `submit_grading` | ownership, no-grading-check, grading-not-worth-it, grading-monthly-cap |
| Shop | `get_orders`, `return_order` | return-ownership, return-window, opened-sealed, graded-final-sale, refund-limit |

Policies fail closed: if a fact cannot be loaded, the interceptor sets the value that guarantees a deny. The full table, with thresholds, is in the [governed assistant design](docs/superpowers/specs/2026-11-30-governed-assistant-design.md#53-cedar).

## Repository layout

| Path | What it holds |
|---|---|
| `src/pokemanager/` | Domain logic, DynamoDB repos, the photo pipeline, Gateway interceptor and rules, and the FastAPI web app |
| `agent/` | The Strands agent that runs on AgentCore Runtime (its own Dockerfile and requirements) |
| `infra/` | AWS CDK (Python): seven stacks, listed in the [runbook](docs/runbook.md#deploy) |
| `docker/` | Dockerfiles for the web service and the Lambda image |
| `scripts/` | `seed.py` (catalog, prices, history, demo users and collections) and `seed_demo.py` |
| `data/seed/` | Placeholder graded prices and Bob's starter collection |
| `tests/` | pytest suite (about 530 tests, no AWS needed) plus `tests/scenarios` for live Gateway runs |
| `docs/` | Runbook, design specs, implementation plans and spike findings |
| `spikes/` | Throwaway experiments, never imported by `src/` |

## Getting started

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI, Docker Desktop (ARM64 images), and an AWS account with Bedrock access to Claude Sonnet 4.6 and Titan Text Embeddings V2 in `us-east-1`.

```sh
uv venv .venv --python 3.12 && uv pip install -e ".[dev,infra]"
.venv/bin/python -m pytest -q                 # unit tests, no AWS needed
.venv/bin/ruff check src tests infra          # lint
```

Deploy, seed and tear down are covered step by step in **[docs/runbook.md](docs/runbook.md)**. The short version:

```sh
set -a; source .env; set +a                   # AWS credentials, gitignored
cdk bootstrap aws://<account>/us-east-1 -c budget_email=<you@example.edu>
cdk deploy --all -c budget_email=<you@example.edu> --require-approval never
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --series sv --sets me06 --sets 30th --env-from-stack
```

The site URL is the `PokeManagerWeb.SiteUrl` stack output. Three demo users are created by the seed: `frank@example.com` (collector, 500 cards), `bob@example.com` (collector, 2 cards) and `admin@example.com` (admin). The password is whatever you put in `.demo-password`.

The web stack costs about $1.30 a day while deployed. `cdk destroy PokeManagerAgent PokeManagerWeb` stops that; everything else is pay-per-use. A $50/month AWS Budget alert is deployed alongside.

## Testing

| Command | What it covers |
|---|---|
| `.venv/bin/python -m pytest -q` | Everything that runs locally: rules, interceptor, pipeline, repos (moto), web routes, infra synth |
| `PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q` | Every demo scene against the deployed Gateway with real Cognito tokens, including a forged-argument case |

The live run is the regression gate before any recording. It resets demo state, signs in Frank and Bob, calls the Gateway MCP directly, and asserts both the decision and the rule name for each scene.

## Documentation

- [Runbook](docs/runbook.md): deploy, seed, use, operate, tear down.
- [Project design](docs/superpowers/specs/2026-11-27-pokemanager-design.md): intent, goals, approaches, architecture.
- [Governed assistant design](docs/superpowers/specs/2026-11-30-governed-assistant-design.md): tools, Cedar policies, interceptor, confirmation flow, demo scenes.
- [Admin console design](docs/superpowers/specs/2026-12-02-admin-console-design.md), [front page design](docs/superpowers/specs/2026-12-02-front-page-design.md), [collection value chart](docs/superpowers/specs/2026-11-28-collection-value-chart-design.md), [marketplace page](docs/superpowers/specs/2026-12-02-marketplace-page-design.md).
- [Spike findings](docs/superpowers/spikes/2026-11-findings.md): what was verified about AgentCore before building.
- [Implementation plans](docs/superpowers/plans/): the step-by-step plans each feature was built from.

## Security notes

- `.env` (IAM keys) and `.demo-password` are gitignored and must stay that way. Nothing in the repo or its history contains a credential.
- Users only ever see their own uploads, cards and orders; another user's URL returns 404.
- Decision rows and logs hold IDs, cents and rule names, never photos, emails or other personal data.
- Bedrock Guardrails and prompt-injection screening are deliberately out of scope. One demo listing carries an injected instruction to show that Cedar holds even when the model is steered.

## Author

Al Pacheco, Harvard Extension School, CSCI E-90, Fall 2026. The code, infrastructure and documentation were co-built with Claude Code, mostly on Claude Opus 5.5, with me as architect and product owner; the `/about` page in the app describes how.
