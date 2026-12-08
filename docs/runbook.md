# PokeManager runbook: collection site, value chart and governed assistant

How to deploy, seed, use and tear down PokeManager from a clean checkout. All commands run from the repository root.
The code, infrastructure and this documentation were co-built with Claude Code, mostly on Claude Opus 5.5, with
Al Pacheco as architect and product owner.

## Prerequisites

- An AWS account with Bedrock model access to **Claude Sonnet 4.6** (`us.anthropic.claude-sonnet-4-6`) and **Titan Text Embeddings V2** (`amazon.titan-embed-text-v2:0`, for the grading-guide Knowledge Base) in `us-east-1`.
  - To use a different model, pass `-c bedrock_model_id=<inference profile id>` to `cdk deploy`.
- AWS credentials in `.env` (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=us-east-1`). The file is gitignored.
- Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI (`npm i -g aws-cdk`), and Docker Desktop running. Docker builds ARM64 images.

```sh
uv venv .venv --python 3.12 && uv pip install -e ".[dev,infra]"
.venv/bin/python -m pytest -q          # 197 tests, no AWS needed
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

This creates seven stacks:

| Stack | What it holds |
|---|---|
| `PokeManagerIdentity` | Cognito user pool (groups `collector` and `admin`), pre-token Lambda that adds the `role` claim |
| `PokeManagerData` | Fifteen DynamoDB tables (catalog, prices, history, inventory, grading, sessions, listings, wallets, orders, returns, confirmations, decisions…), plus the photos bucket (private, EventBridge enabled) |
| `PokeManagerKnowledge` | Grading-guide Knowledge Base: private docs bucket holding `grading_guide.md`, S3 Vectors bucket and index (1024-dim cosine), Titan Embeddings V2, fixed-size chunks (300 tokens, 20% overlap), and an ingestion job that re-runs whenever the guide text changes. Output `KnowledgeBaseId` |
| `PokeManagerPipeline` | Identify / Grade / MarkFailed Lambdas, Step Functions state machine, EventBridge rule on `manifest.json`; the `RefreshPrices` Lambda and its `DailyPriceRefresh` schedule (06:00 UTC) |
| `PokeManagerWeb` | VPC (no NAT), ALB reachable only from CloudFront, Fargate service, CloudFront distribution, Cognito domain and app client, session secret, bucket CORS |
| `PokeManagerAgent` | AgentCore Gateway (Cognito JWT), 4 tool Lambdas (Collection, Market, Grading, Shop), the interceptor Lambda (request + response), Policy engine with 17 Cedar policies (one permit, 16 forbid rules), the Runtime agent (Strands), SSM parameters `/pokemanager/gateway_url` and `/pokemanager/runtime_arn` |
| `PokeManagerBudget` | $50/month budget alert |

The site URL is the `PokeManagerWeb.SiteUrl` output:

```sh
aws cloudformation describe-stacks --stack-name PokeManagerWeb \
  --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text
```

Agent is deployed after Web (it needs Web's Cognito app client). The web app reads the Gateway URL and Runtime ARN
from SSM when it starts, so after the **first** Agent deploy (or after re-creating the Agent stack) restart the web
service once:

```sh
CLUSTER=$(aws ecs list-clusters --query "clusterArns[?contains(@,'PokeManagerWeb')]|[0]" --output text)
SERVICE=$(aws ecs list-services --cluster $CLUSTER --query "serviceArns[0]" --output text)
aws ecs update-service --cluster $CLUSTER --service $SERVICE --force-new-deployment >/dev/null
```

## Seed

The seed script loads:
- the TCGdex catalog: every set in each `--series` (e.g. `sv` = all 19 Scarlet & Violet sets) plus each `--sets` value (the demo adds Delta Reign `me06` and 30th Celebration `30th`, about 4,000 cards in all);
- placeholder graded (PSA) prices from `data/seed/prices.json`;
- the demo users;
- Bob's starter collection from `data/seed/collections.json`;
- today's real TCGplayer market prices (the same job as the daily refresh), which also become each card's raw price;
- **sample** price history before today for every priced card: up to `--history-days` (default 730), but never before the card's set was released. It's labeled as sample data on the charts;
- Frank's 500 cards: the 25 most valuable priced cards; featured sets (Prismatic Evolutions 40, Surging Sparks 25, Paldean Fates 25, Destined Rivals 25, 30th Celebration 50, Delta Reign 30, each led by its most valuable cards); and the rest at random across every set. Purchase dates are spread over the last 700 days, never before the card's set came out.

It is safe to re-run. Real prices are never overwritten, the sample history stays the same, and Frank's cards are picked only on the first run.

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --series sv --sets me06 --sets 30th --env-from-stack
```

`DEMO_PASSWORD` must have at least 12 characters with upper case, lower case, a digit and a symbol (the Cognito policy). One way to create it:

```sh
umask 077; python3 -c "import secrets;print(secrets.token_urlsafe(12)+'-A1a')" > .demo-password
```

| User | Role | Starts with |
|---|---|---|
| `frank@example.com` | collector | 500 seeded cards across all sets (featured: Prismatic Evolutions 40, Surging Sparks, Paldean Fates and Destined Rivals 25 each, 30th Celebration 50, Delta Reign 30) plus your live uploads |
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
5. **Collection** shows the collection's value like a stock portfolio: the current value, the change over the chosen range and today, and a chart with **1W · 1M · 3M · 1Y · All**. Dashed parts of the line are sample data (the caption gives the cut-over date). Below it, a filter (All sets, one series, or one set) and a **Show missing** switch: for a single set it fills in the cards you don't own, greyed out with a dashed border. Cards are grouped by series, then set, each with "N / total collected". The header has a **Theme** button (Auto / Light / Dark). The card page has the same chart for that card, plus the TCGplayer variant the price comes from.

What you'll see when things go wrong:
- **A photo that isn't a card**, or a card not in the catalog, ends on "We couldn't match this card…", with a catalog search.
- **An image that can't be decoded** ends in **failed**, with a readable message, a search box and **Try again**.
- **An upload stuck in processing for more than 6 minutes** is marked failed.
- **Another user's upload or card URL** returns 404.

## Operate

- Pipeline runs: Step Functions console → `PhotoPipeline…`. Each execution shows the Identify and Grade inputs and outputs, or the error that MarkFailed recorded.
- Lambda logs: `/aws/lambda/PokeManagerPipeline-Identify…`, `…-Grade…`, `…-MarkFailedFn…`.
- Web logs: ECS → cluster → service → task → Logs.
- Traces: CloudWatch → GenAI Observability → Bedrock AgentCore → agent `pokemanager_assistant`. The agent image runs under `opentelemetry-instrument` (ADOT, `agent/requirements.txt`), so each chat turn is one trace: Runtime invoke, Claude calls, Gateway tool calls with latency, and the Strands loop. The admin session timeline's **Open trace** link opens the same trace.

### Front-page refresh

The `RefreshFrontPage` Lambda runs daily at 06:15 UTC (`DailyFrontPageRefresh`). It saves the latest Pokémon TCG news (Google News and PokemonBlog RSS), the "Coming soon" drops picked from those headlines, and the card shops near Boston (OpenStreetMap Overpass) to the `frontpage` table. A source that fails leaves yesterday's row in place. **Run it once after the first deploy** (`seed.py --demo` also runs it):

```sh
FN=$(aws cloudformation describe-stacks --stack-name PokeManagerPipeline --query "Stacks[0].Outputs[?OutputKey=='RefreshFrontPageName'].OutputValue" --output text)
aws lambda invoke --function-name "$FN" /dev/stdout
```

If `shops#boston` reports `failed`, Overpass was busy; run it again later.

### Grading-guide Knowledge Base

The Grade Lambda and the assistant's `search_grading_guide` tool retrieve PSA/CGC standards from the Knowledge Base (`KB_ID` in their environment). Ingestion starts automatically at the end of a `PokeManagerKnowledge` deploy and takes about a minute; until it completes, retrieval returns nothing and the code falls back to the bundled copy of the guide. To check or re-run it:

```sh
KB=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge --query "Stacks[0].Outputs[?OutputKey=='KnowledgeBaseId'].OutputValue" --output text)
DS=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge --query "Stacks[0].Outputs[?OutputKey=='DataSourceId'].OutputValue" --output text)
aws bedrock-agent list-ingestion-jobs --knowledge-base-id $KB --data-source-id $DS --query "ingestionJobSummaries[0].[status,statistics.numberOfDocumentsScanned]" --output text
aws bedrock-agent-runtime retrieve --knowledge-base-id $KB --retrieval-query '{"text":"what does PSA 9 mean"}' --query "retrievalResults[0].content.text" --output text
```

Edit `src/pokemanager/grading/grading_guide.md` and redeploy `PokeManagerKnowledge` to change what is retrieved.

### Price refresh

The `RefreshPrices` Lambda runs daily at 06:00 UTC (EventBridge Scheduler `DailyPriceRefresh`). It records each catalog card's TCGplayer market price from TCGdex, updates its raw price and stores the card's rarity (used by the collection's rarity sort); graded prices are never changed. It logs counts only. To run it now:

```sh
FN=$(aws lambda list-functions --query "Functions[?contains(FunctionName,'RefreshPrices')].FunctionName" --output text)
aws lambda invoke --function-name "$FN" /dev/stdout
```

The web app keeps each card's price history in memory for 30 minutes (`src/pokemanager/web/history_cache.py`), so the value charts pick up a manual refresh within half an hour; restarting the ECS task clears it at once.

### Re-pick Frank's cards

The seed picks Frank's cards only once. To get a fresh pick, re-run the seed with `--repick-frank`. It deletes only his `seed-frank-*` items; cards he uploaded himself stay.

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --series sv --sets me06 --sets 30th --env-from-stack --repick-frank
```

A full seed takes several minutes (about 4,000 cards). TCGdex sometimes returns 503s or briefly blocks bursts. If `real prices today` is far below the card count, wait a minute and run the seed again; it's safe to repeat. Frank's cards are only picked once at least half the catalog has today's price, so a partial run never locks him into a thin pick. If his pick was made and you still want a fresh one, add `--repick-frank`.

### Assistant demo state and the scenario runner

Reset the marketplace listings, wallets, Shop orders, confirmations and the named demo cards (run after any catalog
seed, since a catalog seed can overwrite the demo cards' pinned prices):

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --demo --env-from-stack
```

Before every recording, run every policy scene against the deployed Gateway with real tokens (it resets demo state
before each scene, and reads the password from `.demo-password` without printing it):

```sh
set -a; source .env; set +a
PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q
.venv/bin/python scripts/seed.py --demo --env-from-stack   # (with DEMO_PASSWORD) leave a clean state for the take
```

Admins see every tool call at **Agent activity** (`/admin/activity`): users → sessions → each call's decision,
Cedar rule, trusted facts vs what the agent sent, and a trace link.

### Admin console (human in the loop)

- Sign in as the admin user. `/` sends the admin to `/admin`, the live Agent activity feed, which updates every 3 s.
  - Each decision shows a colour-coded verdict and a Low/Medium/High risk badge.
  - **Why** expands to show the rule, the risk reasons, and the agent-sent vs trusted values.
  - Use **Pause live updates** while presenting.
- **Approvals** lists denied returns waiting for review. Open one to reach its node on the session timeline, enter a
  reason, then choose **Approve exception** (refunds the item and records an `admin_override` row next to the deny)
  or **Decline**.
- A deny that includes `return-ownership` is never approvable.
- **Orders** shows every user's orders; **Usage** shows sessions, deny rate, top rules and a 14-day chart.
- **Architecture** (public) shows the AWS diagram.

## Tear down

The web stack (ALB, Fargate, CloudFront) is what costs money while idle, about $1.30/day. To stop for the day, tear down only that stack:

```sh
cdk destroy PokeManagerWeb -c budget_email=<you@example.edu> --force
```

Bring it back later with `cdk deploy PokeManagerWeb -c budget_email=<you@example.edu> --require-approval never`. The CloudFront URL and Cognito client ID change each time, so sign in again.

`PokeManagerAgent` costs almost nothing idle (Lambda, Gateway and Runtime are pay per use). Destroying Web while Agent
is deployed is blocked by the cross-stack reference to the Cognito client; destroy Agent first
(`cdk destroy PokeManagerAgent PokeManagerWeb …`).

To remove everything, including the tables, photos and users:

```sh
cdk destroy --all -c budget_email=<you@example.edu> --force
```
