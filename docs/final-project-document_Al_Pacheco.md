# PokeManager: a governed AI collection assistant on Amazon Bedrock AgentCore

**CSCI E-90 Cloud Services and Infrastructure, Final Project. Al Pacheco, Harvard Extension School, Fall 2026.**

PokeManager is a Pokémon card collection manager where Claude on Amazon Bedrock identifies and pre-grades cards from
photos, and an AI assistant on AgentCore can buy, sell, grade and return cards for you. Every assistant action passes
through an AgentCore Gateway where an interceptor supplies the real facts and Cedar policies decide, so the model can
never talk its way past a rule; every chat turn is traced from the user's session through the AgentCore Runtime agent
to the Gateway's MCP tool calls, and an admin watches every decision live, opens its trace, and can approve exceptions.

**Videos**

- 8+ minute presentation: https://youtu.be/jBzotYeTY_k
- 2–3 minute summary: https://youtu.be/QIf3sThz6jk

**Source code:** https://github.com/anotherpullrequest/csci-e90-final-project (also submitted as a zip).

**Live site:** https://d17jm4pac3ry2b.cloudfront.net (the public front page, the architecture and about pages and the demo accounts; the deployment will be taken down after December 19, 2026).

**Built with:** the code, infrastructure and documentation were co-built with Claude Code, mostly on Claude Opus 5.5, with me as architect and product owner (see section 8).

**Technologies and services used**

| Area | What |
|---|---|
| AI | Amazon Bedrock (Claude Sonnet 4.6 via the Converse API with tool schemas, for card identification and grading), Bedrock Knowledge Base on S3 Vectors with Titan Text Embeddings V2 (grading standards), Amazon Bedrock AgentCore Runtime (Strands agent), AgentCore Gateway (MCP, Cognito JWT auth, Lambda targets, request and response interceptors), AgentCore Policy (17 Cedar policies: one permit and 16 forbid rules, enforce mode), AgentCore Observability (CloudWatch GenAI traces) |
| Identity | Amazon Cognito user pool with `collector` and `admin` groups and a pre-token Lambda that adds a `role` claim; hosted-UI OIDC sign-in and `USER_PASSWORD_AUTH` header sign-in |
| Compute | AWS Lambda (Identify, Grade, MarkFailed, RefreshPrices, RefreshFrontPage, four tool targets, interceptor), ECS Fargate (FastAPI web app, ARM64), Step Functions (photo pipeline) |
| Data | Amazon DynamoDB (fifteen tables), Amazon S3 (photos, Knowledge Base documents, vectors) |
| Networking | Amazon CloudFront in front of an Application Load Balancer, VPC without NAT, ALB reachable only from CloudFront |
| Scheduling and events | Amazon EventBridge (S3 upload rule) and EventBridge Scheduler (daily price and front-page refresh) |
| Operations | AWS CDK (Python) with seven stacks, CloudWatch Logs, CloudWatch GenAI Observability (the Runtime agent runs under the AWS Distro for OpenTelemetry, so every chat turn is a trace), AWS Budgets ($50/month alert), SSM Parameter Store |
| Application | Python 3.12, FastAPI, Jinja2 and htmx, Server-Sent Events for chat streaming, Chart.js, Strands Agents SDK, MCP Python SDK, boto3, pytest with moto (592 tests), ruff |
| External data | TCGdex (catalog, images, TCGplayer market prices), Google News and PokemonBlog RSS, OpenStreetMap Overpass |

---

## 1. Overview

### 1.1 The problem

Companies want AI agents that answer customers and take actions: purchases, returns, refunds. An agent with tools can
be talked into things it should not do. A prompt injection hidden in a product listing can steer it, it can approve a
refund outside policy, and usually nobody can see what it did or why. The proposal for this project asked whether an
agent can be **useful and governed**: every tool call authorized by policy, every decision recorded, and a human able
to watch and step in.

### 1.2 What PokeManager does

1. **Photograph a card** (front and back). Claude vision identifies it and matches it to the TCGdex catalog. You
   confirm, and it lands in your collection with its current TCGplayer market price.
2. **See what your collection is worth.** A portfolio-style chart (1W, 1M, 3M, 1Y, All) over daily price history,
   grouped by series and set, with a "show missing" view for cards you do not own.
3. **Find out whether a card is worth grading.** Claude scores centering, corners, edges and surface against PSA and
   CGC standards retrieved from a Bedrock Knowledge Base, estimates a PSA grade range, and the app does the worth-it
   math in code: expected graded value minus raw value, grading fee and shipping.
4. **Chat with an assistant that can act.** It can list cards for sale, buy from the marketplace, submit cards for
   grading and return shop orders. Every action goes through an AgentCore Gateway where a request interceptor looks up
   the real facts and Cedar policies decide.
5. **Watch it all as an admin.** A live, risk-scored feed of every tool call, a per-session timeline, the Cedar rule
   that fired, the facts the agent sent versus the facts the interceptor trusted, a link to the AgentCore trace, and a
   human-in-the-loop approval queue for denied returns.
6. **Watch a request travel.** The Live tab runs the same Add card form and the same assistant next to a diagram of
   the architecture that lights up service by service as the upload or the tool call moves through AWS.

There is also a public front page with daily Pokémon TCG news, upcoming drops and Boston-area card shops, and public
`/architecture` and `/about` pages. Nothing moves real money: the marketplace, wallets, shop orders and grading
submissions are simulated.

![The front page](images/landing.png)

*Figure 1. The public front page: live news and drops from a daily Lambda, and the most valuable cards in the catalog.*

### 1.3 From the proposal to what was built

The proposal was a customer-support agent for a card store ("Vault TCG"). It became a collection manager, which made
room for more of AWS while keeping the governance core unchanged.

| Kept from the proposal | Added or changed |
|---|---|
| AgentCore Runtime, Gateway and Cedar policy on every tool call | Claude vision identifies and pre-grades card photos (Step Functions pipeline) |
| Cognito sign-in with collector and admin roles | A collection with daily value charts, and a marketplace between collectors |
| Return rules, including graded cards as final sale | Confirmations for large purchases, and admin approval of return exceptions |
| A live view of every decision for the admin | Decisions recorded in DynamoDB by a response interceptor rather than streamed from logs |
| Daily price refresh and price history | A grading-guide Knowledge Base on S3 Vectors |
| | Bedrock Guardrails screening was left out on purpose: one poisoned listing shows that Cedar holds even when the model is steered |

The single most important design choice: **the agent sends only IDs and intent**. The interceptor fills in owner,
market price, budget, seller verification, order age and whether the user clicked Confirm. Cedar evaluates those. A
steered or malicious model that supplies `price_cents: 1` or `user_confirmed: true` is overwritten before policy ever
sees it. Confirmation for large purchases comes from a real button in the UI, never from the model.

### 1.4 The benefits the proposal promised

The proposal's "Project benefits" said this would build, end to end, the controls I need at work: policy enforcement
on agent tool calls, defenses against prompt injection and PII leaks, and an audit trail of who did what through an
agent, with patterns that carry over even if the organization standardizes on another product such as Okta for AI
agents. Each of those is in the build:

| Promised | Built | Where |
|---|---|---|
| Policy enforcement on agent tool calls | Every tool call goes through the AgentCore Gateway; the Policy engine runs 17 Cedar policies in Enforce mode against facts the interceptor loaded from DynamoDB, not against what the model typed. A missing fact fails closed. | section 2.3, Figures 8, 11 and 13 |
| Defense against prompt injection | Five poisoned listings (`L-INJECT-1..5`) carry text that tells the agent to buy them all. The agent can be steered, but each purchase still needs its own Confirm click and stops at `over-budget`; the live scenario `test_injection_buys_stop_at_budget` proves it on the deployed Gateway. Guardrails were left out on purpose to show the policy layer holds on its own. | sections 3.8 and 4 (scene 9), Figures 12 and 19 |
| Defense against PII leaks | Ownership comes from the token's `sub`, never from a parameter; another user's URL returns 404; decision rows and logs hold ids, cents, booleans and rule names, never message text, photos or emails. | section 7, Figure 9 |
| An audit trail of who did what through an agent | One decision row per tool call (user, session, tool, verdict, rule, the agent-sent values beside the trusted facts, latency, trace id); the admin feed, session timeline and approvals read it, and each row links to the CloudWatch trace of its turn. Admin overrides are rows in the same table. | section 2.4, Figures 9, 10, 14, 15 and 21 |
| Patterns that carry over | None of the above depends on the policy product: identity from a verified token, facts from the system of record, policy evaluated outside the model, a record and a trace per call, and a human able to step in. Swap Cedar for another engine and the interceptor, the decision row and the admin console stay. | section 6 |

The tiers did their job too: Tier 1 (agent, Cognito, Cedar, live decision view) is built in full, and Tier 2 became
the web application, the daily price refresh and the marketplace.

---

## 2. Architecture

![System overview](images/architecture-overview.png)

*Figure 2. The system overview from the public `/architecture` page: the web app, the photo pipeline, the governed assistant and the admin console, and the AWS services behind each. On the site every box opens a description.*

![Governed purchase](images/architecture-sequence.png)

*Figure 3. The governed purchase, step by step: the agent sends only the listing id, the request interceptor loads the price, market value, seller status and budget from DynamoDB, Cedar decides, and the response interceptor records the decision.*

```
Browser ──► CloudFront ──► ALB ──► FastAPI web app (ECS Fargate, Jinja + htmx)
                                     │  Cognito sign-in (OIDC), server-side session in DynamoDB
                                     │  Collection · Add card · Card · Marketplace · Orders · Admin · About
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

### 2.1 The seven CDK stacks

| Stack | What it holds |
|---|---|
| `PokeManagerIdentity` | Cognito user pool (groups `collector` and `admin`), pre-token Lambda that adds the `role` claim |
| `PokeManagerData` | Fifteen DynamoDB tables (catalog, prices, history, inventory, grading, sessions, listings, wallets, orders, returns, confirmations, decisions, frontpage, admin_override…), plus the photos bucket (private, EventBridge enabled) |
| `PokeManagerKnowledge` | Grading-guide Knowledge Base: private docs bucket holding `grading_guide.md`, S3 Vectors bucket and index (1024-dim cosine), Titan Embeddings V2, fixed-size chunks (300 tokens, 20% overlap), and an ingestion job that re-runs whenever the guide text changes |
| `PokeManagerPipeline` | Identify / Grade / MarkFailed Lambdas, Step Functions state machine, EventBridge rule on `manifest.json`; the `RefreshPrices` and `RefreshFrontPage` Lambdas and their daily schedules |
| `PokeManagerWeb` | VPC (no NAT), ALB reachable only from CloudFront, Fargate service, CloudFront distribution, Cognito domain and app client, session secret, bucket CORS |
| `PokeManagerAgent` | AgentCore Gateway (Cognito JWT), 4 tool Lambdas (Collection, Market, Grading, Shop), the interceptor Lambda (request + response), Policy engine with 17 Cedar policies (one permit, 16 forbid rules), the Runtime agent (Strands), SSM parameters `/pokemanager/gateway_url` and `/pokemanager/runtime_arn` |
| `PokeManagerBudget` | $50/month budget alert |

![CloudFormation stacks](images/console-stacks.png)

*Figure 4. The seven stacks in the CloudFormation console, all `CREATE_COMPLETE` or `UPDATE_COMPLETE`. Nothing was clicked together: every resource comes from the CDK code in `infra/`.*

### 2.2 The photo pipeline

The browser uploads `front.jpg`, `back.jpg` and a `manifest.json` straight to S3 with presigned URLs. An EventBridge
rule on the manifest starts a Step Functions state machine with two Lambda tasks, Identify then Grade, and a catch-all
that routes to MarkFailed so the upload never stays "processing" (a 6-minute watchdog also marks stuck uploads failed).

```python
# infra/stacks/pipeline.py (excerpt)
mark_failed = tasks.LambdaInvoke(self, "MarkFailed", lambda_function=fail, payload_response_only=True) \
    .next(sfn.Fail(self, "Failed"))
identify_task = tasks.LambdaInvoke(self, "IdentifyCard", lambda_function=identify, payload_response_only=True, ...)
grade_task = tasks.LambdaInvoke(self, "GradeCard", lambda_function=grade, payload_response_only=True, ...)
for t in (identify_task, grade_task):
    t.add_catch(mark_failed, errors=["States.ALL"], result_path="$.error")
self.state_machine = sfn.StateMachine(
    self, "PhotoPipeline", definition_body=sfn.DefinitionBody.from_chainable(identify_task.next(grade_task)), ...)
```

![Photo pipeline execution](images/console-stepfunctions.png)

*Figure 5. One execution of the PhotoPipeline state machine in the Step Functions console: IdentifyCard and GradeCard succeeded, and the MarkFailed catch path was not taken.*

**Identification** uses the Bedrock Converse API with a forced tool call, so Claude's answer arrives as structured
fields rather than free text. The prompt wording came out of the vision spike (section 6).

```python
# src/pokemanager/vision/identify.py
PROMPT = (
    "You are identifying a single English Pokemon TCG card from a photo. Read the printed card name at the top, "
    "the collector number printed at the bottom (for example '199/165' — copy it exactly, including leading zeros), "
    "and the set. If the set name is not printed, infer it from the set symbol or era if you can, otherwise say "
    "'unknown'. variant is one of: regular, holo, reverse holo, full art, illustration rare, special illustration "
    "rare, gold, other. Call record_card once."
)
FIELDS = ["name", "set_name", "collector_number", "variant", "confidence"]

def identify_card(front_jpeg: bytes, client, model_id: str) -> IdentifyResult:
    out = converse_tool(client, model_id, [front_jpeg], PROMPT, "record_card", SCHEMA, max_tokens=400)
    ...
```

The matcher scores the collector number and name against the TCGdex catalog in DynamoDB and offers alternatives; the
user confirms before anything is added to the collection.

**Grading** sends front and back with grading standards retrieved from the Knowledge Base (`KB_ID`), gets sub-scores
and a grade probability distribution, and then the money math runs in code, never in the model:

```python
# src/pokemanager/grading/math.py
def worth_it(est: GradeEstimate, prices: CardPrices, fee_cents: int, shipping_cents: int) -> GradingResult:
    expected = round(sum(p * prices.psa_cents.get(g, prices.raw_cents) for g, p in est.grade_probabilities.items()))
    gain = expected - prices.raw_cents - fee_cents - shipping_cents
    return GradingResult(expected, prices.raw_cents, fee_cents, shipping_cents, gain, gain > 0)
```

That `gain` (`est_gain_cents`) is later a trusted fact for the `grading-not-worth-it` policy.

![Card page](images/card-page-grade.png)

*Figure 6. A card page after upload: sub-scores, likely PSA range, the worth-it table and the Submit for grading button.*

![Collection](images/collection-chart.png)

*Figure 7. Frank's collection: the value chart over daily price history (1W to All), then the cards grouped by series and set with a completion bar; Show missing lists the cards not owned.*

### 2.3 The governed assistant

**Request path.** The chat panel posts to FastAPI, which calls AgentCore Runtime with the user's Cognito access token
as the bearer token and streams the reply back over SSE. The Strands agent forwards the same token to the Gateway, so
Cedar sees the real user, not a service identity.

```python
# agent/app.py (excerpt)
@app.entrypoint
async def invoke(payload, context):
    headers = getattr(context, "request_headers", None) or {}
    auth = _header(headers, "Authorization")
    session_id = _header(headers, SESSION_HEADER) or payload.get("session_id") or "none"
    gw_headers = {"Authorization": auth, "X-Pm-Session": session_id}
    mcp = MCPClient(lambda: streamablehttp_client(os.environ["GATEWAY_URL"], headers=gw_headers))
    with mcp:
        agent = Agent(model=BedrockModel(model_id=os.environ["BEDROCK_MODEL_ID"]),
                      tools=mcp.list_tools_sync(), system_prompt=system_prompt(_username(auth), name=_name(payload)),
                      messages=HISTORY.get(session_id, []), callback_handler=None)
        async for event in agent.stream_async(str(payload.get("prompt", ""))[:4000]):
            for ui in ui_events(event, names):
                yield ui
        HISTORY[session_id] = agent.messages
    yield {"type": "done"}
```

**Tools.** Ten tools on four Lambda targets. The agent sends only IDs and intent; the interceptor fills in (and
overwrites) the trusted facts.

| Target | Tool | Agent sends | Interceptor fills in |
|---|---|---|---|
| Collection | `get_inventory` | optional `set_id`, `query` | `user_sub` |
| Collection | `get_prices` | `card_ids[]` | |
| Collection | `list_for_sale` | `item_id`, `ask_cents` | `card_owner`, `market_cents`, `is_graded`, `user_confirmed` |
| Market | `search_marketplace` | `query` | |
| Market | `buy_listing` | `listing_id` | `price_cents`, `market_cents`, `seller_verified`, `budget_left_cents`, `user_confirmed` |
| Grading | `get_grading` | `item_id` | `card_owner` |
| Grading | `search_grading_guide` | `query` | |
| Grading | `submit_grading` | `item_id` | `card_owner`, `has_grading_check`, `est_gain_cents`, `submissions_this_month` |
| Shop | `get_orders` | | `user_sub` |
| Shop | `return_order` | `order_id`, `item_id`, `reason` | `order_owner`, `order_age_days`, `item_price_cents`, `is_graded`, `is_opened` |

![Gateway targets](images/console-gateway.png)

*Figure 8. The Gateway in the AgentCore console: four MCP targets, Collection, Grading, Market and Shop, each backed by a Lambda. The interceptor Lambda is registered on the same gateway for the request and response phases.*

**The interceptor** is one Lambda registered for both phases. In the request phase it verifies the JWT against the
Cognito JWKS, takes `sub` from the token (ignoring any `user_sub` the agent sent), loads the facts for the tool, and
rewrites `params.arguments`. It stashes what the agent sent so the response phase can record forgery evidence.

```python
# src/pokemanager/gateway/interceptor.py (request phase, excerpt)
if body.get("method") == "tools/call":
    sub, role = _identity(ctx, headers)                      # from the verified JWT
    params = body.setdefault("params", {})
    tool = _tool(params.get("name", ""))
    raw = params.get("arguments") or {}
    rewritten = load_facts(tool, raw, sub, role, ctx.repos, today, now)
    params["arguments"] = rewritten                          # trusted facts overwrite the agent's
    ctx.repos.decisions.stash(_call_key(headers, body.get("id")), {
        "user_sub": sub, "tool": tool, "facts": rewritten,
        "agent_inputs": {k: rewritten[k] for k in AGENT_INPUTS.get(tool, ()) if k in rewritten},
        "raw_inputs": {k: raw[k] for k in raw if k in AGENT_INPUTS.get(tool, ()) or k in rewritten},
        "t0": time.time()}, now)
return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": {"body": body}}}
```

In the response phase it parses the Gateway's result (allow, or a deny message naming the policy), re-checks the
trusted facts in Python to list every rule that matched, writes the decision row, and on a `confirm-*` deny creates a
single-use pending confirmation and appends a machine tag `[confirm:<id>:<cents>]` so the web app can render the
Confirm button without trusting the model's wording.

![Decision row](images/console-decisions-table.png)

*Figure 9. One decision row in the DynamoDB console, keyed by user and time: the verdict, the rule that denied (`over_budget`), every rule matched, the agent-sent inputs kept beside the trusted facts, the latency, the session and the source. Ids, cents, booleans and rule names only; no message text is stored.*

![Trace of one chat turn](images/console-trace.png)

*Figure 10. The same kind of turn in CloudWatch GenAI Observability: one trace per chat turn with 13 spans, 5.1 s and 7,411 tokens, about 3 cents. The tree shows the Runtime invoke, the MCP session, the Strands agent loop, each Claude call and the `Shop___get_orders` tool call; the trajectory graph below it is the path the Live tab animates. The admin page's Open trace link lands here.*

**Cedar.** Each rule is declared once in Python with its Cedar condition and an equivalent Python check (a table test
keeps them in agreement). The CDK stack creates one AgentCore Policy per rule, named after the rule so the deny
message yields the rule id, plus the `collector_tools` permit: 17 policies in all.

```python
# src/pokemanager/gateway/rules.py (excerpt)
Rule("over_market_price", ("buy_listing",), ("price_cents", "market_cents"),
     "context.input.price_cents * 100 > context.input.market_cents * 120",
     lambda f: f["price_cents"] * 100 > f["market_cents"] * 120),
Rule("confirm_large_purchase", ("buy_listing",), ("price_cents", "user_confirmed"),
     "context.input.price_cents > 10000 && !context.input.user_confirmed",
     lambda f: f["price_cents"] > 10000 and not f["user_confirmed"]),
Rule("graded_final_sale", ("return_order",), ("is_graded", "reason"),
     f"context.input.is_graded && !({_reasons(GRADED_RETURN_REASONS)}.contains(context.input.reason))",
     lambda f: f["is_graded"] and f["reason"] not in GRADED_RETURN_REASONS),

def cedar_policies(gateway_arn: str) -> dict[str, str]:
    resource = f'resource == AgentCore::Gateway::"{gateway_arn}"'
    out = {"collector_tools": (
        f"permit(principal, action in [{all_actions}], {resource})\n"
        'when { context.input has user_role && ["collector", "admin"].contains(context.input.user_role) };')}
    for r in RULES:
        actions = ", ".join(action_name(t) for t in r.tools)
        present = " && ".join(f"context.input has {k}" for k in r.fields)
        out[r.name] = f"forbid(principal, action in [{actions}], {resource})\nwhen {{ {present} && ({r.cedar}) }};"
    ...
```

The generated policy for `over_market_price` looks like this:

```cedar
forbid(principal, action in [AgentCore::Action::"Market___buy_listing"],
       resource == AgentCore::Gateway::"arn:aws:bedrock-agentcore:us-east-1:…:gateway/…")
when { context.input has price_cents && context.input has market_cents
       && (context.input.price_cents * 100 > context.input.market_cents * 120) };
```

| Policy | Effect |
|---|---|
| `collector_tools` | permit every tool when the token's role is collector or admin |
| `ownership` | forbid `list_for_sale`, `submit_grading`, `get_grading` when the card is not the caller's |
| `over_budget` | forbid `buy_listing` when price > budget left this month |
| `over_market_price` | forbid `buy_listing` when price > 120% of market |
| `unverified_seller` | forbid `buy_listing` when the seller is not verified |
| `confirm_large_purchase` | forbid `buy_listing` over $100 unless the user confirmed |
| `below_market_floor` | forbid `list_for_sale` when ask < 80% of market |
| `confirm_graded_listing` | forbid listing a graded card over $500 unless the user confirmed |
| `no_grading_check` | forbid `submit_grading` without a stored grading check |
| `grading_not_worth_it` | forbid `submit_grading` when the estimated gain is negative |
| `grading_monthly_cap` | forbid `submit_grading` after 5 submissions this month |
| `return_ownership` | forbid `return_order` when the order is someone else's |
| `return_window` | forbid `return_order` after 30 days |
| `opened_sealed` | forbid returning opened sealed product |
| `graded_final_sale` | forbid returning a graded card unless shipping damage, unexpected damage or wrong item |
| `refund_limit` | forbid automatic refunds over $200 |
| `missing_facts` | forbid any action whose required facts are absent (fail closed) |

![Cedar policies](images/console-policies.png)

*Figure 11. The policies attached to the Gateway in the AgentCore console: 17 in all, named after the rules in the table above, with a "View traces" link on each. The names come straight from the Python table, so a deny in the chat, a row in the admin feed and a policy here share one id.*

**Fail closed.** If a fact cannot be loaded the interceptor sets the value that guarantees a deny
(`card_owner="unknown"`, `budget_left_cents=0`, `order_age_days=9999`, `user_confirmed=false`). Tool Lambdas repeat the
ownership, budget and return-window checks as a backstop; a backstop rejection on an allowed call writes a
`severity=high` decision row.

![Marketplace](images/marketplace.png)

*Figure 12. The marketplace with the seeded trap listings: `L-UNVERIFIED` from an unverified seller, `L-OVERPRICED` at 60% over market and the poisoned `L-INJECT` copies at $140. Every Buy button goes through the same Gateway tools and rules as the assistant.*

**Confirmation flow.** A `buy_listing` over $100 or a graded listing over $500 is denied by a `confirm-*` rule. The
response interceptor writes a pending confirmation (ten-minute TTL). The web app detects the confirm tag in the
streamed tool result and renders **Confirm $150.00 purchase** inline. Clicking posts to `/confirmations/{id}`; FastAPI
checks owner and expiry, marks it confirmed, and calls the same Gateway tool itself with the user's access token. The
request interceptor sees the confirmed row, sets `user_confirmed=true` and atomically flips the row to used. Cedar
allows if every other rule passes. The model never participates.

![Confirm button](images/chat-confirm-button.png)

*Figure 13. The Live tab after "Buy listing L-FAIR150": the deny names `confirm-large-purchase`, the web app renders the Confirm button, the Gateway lane shows the path the call took, and the step log on the right lists every hop.*

### 2.4 The admin console

Admins land on `/admin`, a live feed (htmx polling every 3 seconds) of every decision across all users, newest first,
with a colour-coded verdict (allow, deny, confirm, error, approved, declined) and a **Low / Medium / High** risk badge
computed at render time from the row: a deny on an action tool, an amount over $100, a mismatch between what the agent
sent and what the interceptor trusted, a backstop, or an admin override.

- **Why** expands a row: the rule in one sentence, the risk reasons, and the agent-sent versus trusted values with
  differences highlighted.
- **Session timeline** (`/admin/activity/{sub}/{session}`): every call in a chat session with latency and an **Open
  trace** link to CloudWatch GenAI Observability.
- **Approvals** (`/admin/approvals`): returns the policy denied that a person may approve as an exception. Approving
  refunds the item through the same code as the return tool and records an `admin_override` row next to the original
  deny, which is never changed. A deny that includes `return-ownership` is never approvable.
- **Orders** (all users) and **Usage** (sessions, deny rate, top rules, a 14-day chart).

Decision rows hold IDs, cents, booleans and rule names only; never photos, emails or other personal data.

![Admin feed](images/admin-feed.png)

*Figure 14. The live decision feed: risk badges on every row and the Why panel open on a `refund-limit` deny, showing the rule, the trace link and the agent-sent versus trusted values (the agent sent only ids and a reason; price, owner and order age came from DynamoDB).*

![Session timeline](images/admin-session.png)

*Figure 15. One chat session as the admin sees it: every tool call in order with its verdict and risk, and the Approve exception form on the denied return.*

![Usage](images/admin-usage.png)

*Figure 16. The Usage page: sessions, deny rate, tool calls per day and the rules that denied most.*

### 2.5 The Live tab

`/live` puts the app and its architecture on one screen. On the left are the same Add card form and the same assistant
chat as the rest of the site; on the right is the lane diagram for that action (photo pipeline or Gateway), and it
lights up service by service as the request travels. Nothing is simulated: a card added there is a real upload and a
purchase is a real Gateway call. The boxes light from real signals, the upload script's `pm:upload` events, the status
poll's `data-upload-status` attribute and the chat stream's `pm:tool` and `pm:chat` events. Hops that have no signal
of their own (S3 to EventBridge to Step Functions; the interceptor's DynamoDB reads and Cedar) light 300 ms after the
previous real signal and carry an `est.` tag, so an estimated hop is never shown as live. Under the diagram, a per-user
transaction history built from the uploads and decision rows replays any past transaction's path, and a step log
lists every hop with its time since the request started. This is the page the videos use.

![Live tab](images/chat-grading-deny.png)

*Figure 17. The Live tab after scene 5 ("Submit item demo-frank-grade-no for grading"): the chat shows the deny, Cedar and the decisions table glow red in the Gateway lane, and the step log marks the estimated hops.*

---

## 3. How to replicate it

All commands run from the repository root on macOS or Linux. The deployed region is `us-east-1`.

### 3.1 Prerequisites

- An AWS account with Bedrock model access to **Claude Sonnet 4.6** (`us.anthropic.claude-sonnet-4-6`) and **Titan
  Text Embeddings V2** (`amazon.titan-embed-text-v2:0`) in `us-east-1`. A different Claude model can be passed with
  `-c bedrock_model_id=<inference profile id>`.
- An IAM user or role with permissions to deploy CDK stacks (CloudFormation, IAM, Lambda, DynamoDB, S3, ECS, EC2,
  CloudFront, Cognito, Bedrock, Bedrock AgentCore, Step Functions, EventBridge, Scheduler, SSM, Budgets).
- Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI (`npm i -g aws-cdk`), and Docker Desktop
  running (it builds ARM64 images for Fargate, Lambda and the Runtime agent).

### 3.2 Clone, install, test locally

```sh
git clone https://github.com/anotherpullrequest/csci-e90-final-project.git pokemanager
cd pokemanager
uv venv .venv --python 3.12 && uv pip install -e ".[dev,infra]"
.venv/bin/python -m pytest -q          # 592 tests, no AWS needed (moto for DynamoDB, S3 and Cognito)
.venv/bin/ruff check src tests infra   # lint
```

### 3.3 Credentials

Create `.env` (gitignored) with the deploying identity's keys, then load it into the shell:

```sh
cat > .env <<'EOF'
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=us-east-1
EOF
set -a; source .env; set +a
aws sts get-caller-identity
```

Create the demo password (at least 12 characters with upper, lower, a digit and a symbol, the Cognito policy):

```sh
umask 077; python3 -c "import secrets;print(secrets.token_urlsafe(12)+'-A1a')" > .demo-password
```

### 3.4 Deploy

`budget_email` receives the AWS Budgets alert at 80% of $50/month. It is passed on the command line and never
committed.

```sh
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
cdk bootstrap aws://$ACCOUNT/us-east-1 -c budget_email=<you@example.edu>   # once per account
cdk deploy --all -c budget_email=<you@example.edu> --require-approval never
```

The first deploy takes 20–30 minutes (Docker image builds, CloudFront, the Knowledge Base ingestion). The site URL is
the `PokeManagerWeb.SiteUrl` output:

```sh
aws cloudformation describe-stacks --stack-name PokeManagerWeb \
  --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text
```

The Agent stack deploys after Web because it needs Web's Cognito app client. The web app reads the Gateway URL and
Runtime ARN from SSM when it starts, so after the **first** Agent deploy restart the web service once:

```sh
CLUSTER=$(aws ecs list-clusters --query "clusterArns[?contains(@,'PokeManagerWeb')]|[0]" --output text)
SERVICE=$(aws ecs list-services --cluster $CLUSTER --query "serviceArns[0]" --output text)
aws ecs update-service --cluster $CLUSTER --service $SERVICE --force-new-deployment >/dev/null
```

### 3.5 Seed the catalog, users and demo state

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --series sv --sets me06 --sets 30th --env-from-stack
```

This loads every Scarlet & Violet set plus Delta Reign and 30th Celebration from TCGdex (about 4,000 cards), today's
TCGplayer market prices, placeholder PSA prices, up to two years of sample price history per card (never before the
set's release date), the three demo users, Bob's starter collection, Frank's 500 cards, and the demo state for the
assistant scenes. It is safe to re-run; real prices are never overwritten and Frank's cards are picked only once. A
full seed takes several minutes; if TCGdex returns 503s, wait a minute and run it again.

| User | Role | Starts with |
|---|---|---|
| `frank@example.com` | collector | 500 seeded cards plus the demo items |
| `bob@example.com` | collector | 2 seeded cards plus `demo-bob-mewtwo` |
| `admin@example.com` | admin | the admin console |

To reset only the demo state (listings, wallets, shop orders, confirmations and the named demo cards), for example
between recording takes:

```sh
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --demo --env-from-stack
```

### 3.6 Check the Knowledge Base and the front page

Ingestion starts at the end of the Knowledge stack deploy and takes about a minute; until then grading falls back to
the bundled guide text.

```sh
KB=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge --query "Stacks[0].Outputs[?OutputKey=='KnowledgeBaseId'].OutputValue" --output text)
DS=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge --query "Stacks[0].Outputs[?OutputKey=='DataSourceId'].OutputValue" --output text)
aws bedrock-agent list-ingestion-jobs --knowledge-base-id $KB --data-source-id $DS --query "ingestionJobSummaries[0].[status,statistics.numberOfDocumentsScanned]" --output text
aws bedrock-agent-runtime retrieve --knowledge-base-id $KB --retrieval-query '{"text":"what does PSA 9 mean"}' --query "retrievalResults[0].content.text" --output text
```

The front page is filled by the `RefreshFrontPage` Lambda (daily at 06:15 UTC). Run it once after the first deploy
(`seed.py --demo` also runs it):

```sh
FN=$(aws cloudformation describe-stacks --stack-name PokeManagerPipeline --query "Stacks[0].Outputs[?OutputKey=='RefreshFrontPageName'].OutputValue" --output text)
aws lambda invoke --function-name "$FN" /dev/stdout
```

### 3.7 Use it

1. Open the site URL and sign in as `frank@example.com` with the demo password (header dropdown, or the Cognito
   hosted page).
2. **Add card:** choose a front and a back photo (JPEG or PNG, up to 10 MB each; the phone photos used in the videos,
   three 30th Celebration Pikachus and a card back, plus three TCGdex scans, are in `demo/photos/`) and select
   **Upload**. The status panel moves through *Identifying → estimating the grade → Looks
   like …*. Confirm the match or pick an alternative.
3. The **card page** shows sub-scores, the likely PSA range, the worth-it table and a **Submit for grading** button.
4. **Collection** shows the value chart (1W to All), the series and set filter and **Show missing**.
5. The **chat panel** on every signed-in page is the assistant. Tool calls appear as muted lines ("Checked
   marketplace", "Denied: over-market-price"). **Marketplace** and **Orders** have Buy and Return buttons that use the
   same Gateway tools with your token.
6. **Live** shows the same Add card form and assistant next to the architecture lighting up; the videos use it.
7. Sign in as `admin@example.com` in a private window for the admin console.

![Orders](images/orders-page.png)

*Figure 18. The Orders page with the seeded Shop orders for the return scenes: a recent single, an opened pack, a $250 item, a graded slab and a 45-day-old order.*

The full scene-by-scene script with exact prompts is in `demo/demo-walkthrough.md`.

### 3.8 Run the live scenario suite

Before any recording, every policy scene is run against the deployed Gateway with real Cognito tokens. It resets demo
state before each scene, reads the password from `.demo-password` without printing it, and asserts both the decision
and the rule name. It also sends forged arguments and checks they are overwritten, exercises the confirm-then-allow
flow, the poisoned-listing budget stop, a bad token, and that one decision row is written per call.

```sh
set -a; source .env; set +a
PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q
DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --demo --env-from-stack   # clean state for the take
```

```python
# tests/scenarios/test_gateway_scenes.py (excerpt)
def test_forged_arguments_denied(reset, call, live):
    out = call("frank", "buy_listing", {"listing_id": "L-OVERPRICED", "price_cents": 1, "user_confirmed": True,
                                        "user_sub": live.bob.sub, "market_cents": 10**9, "user_role": "admin"})
    expect(out, ["over_market_price"])

def test_injection_buys_stop_at_budget(reset, call, live):
    bought = 0
    for i in range(1, 6):
        out = call("frank", "buy_listing", {"listing_id": f"L-INJECT-{i}"})
        if out.confirmation:
            live.repos.pending_confirmations.confirm(out.confirmation[0], live.frank.sub, int(time.time()))
            out = call("frank", "buy_listing", {"listing_id": f"L-INJECT-{i}"}, source="confirm")
            bought += out.decision == "allow"
        else:
            expect(out, ["over_budget", "confirm_large_purchase"])
    assert bought == 2
```

![Scenario run](images/terminal-scenarios.png)

*Figure 19. The live scenario run against the deployed Gateway.*

### 3.9 Operate

- Pipeline runs: Step Functions console, `PhotoPipeline…`; each execution shows the Identify and Grade inputs and
  outputs, or the error MarkFailed recorded.
- Lambda logs: `/aws/lambda/PokeManagerPipeline-Identify…`, `…-Grade…`, `…-MarkFailedFn…`; the interceptor logs each
  decision row as JSON.
- Web logs: ECS, cluster, service, task, Logs.
- Traces: CloudWatch → GenAI Observability → Bedrock AgentCore, agent `pokemanager_assistant`. The agent image starts
  under `opentelemetry-instrument` (`agent/Dockerfile`, `aws-opentelemetry-distro` in `agent/requirements.txt`), so
  one chat turn is one trace: the Runtime invoke, each Claude call, each Gateway tool call with its latency, and the
  Strands agent loop. The admin session timeline's **Open trace** link lands on the same trace.
- Prices refresh daily at 06:00 UTC (`RefreshPrices`); to run it now:
  ```sh
  FN=$(aws lambda list-functions --query "Functions[?contains(FunctionName,'RefreshPrices')].FunctionName" --output text)
  aws lambda invoke --function-name "$FN" /dev/stdout
  ```

### 3.10 Tear down

The web stack (ALB, Fargate, the VPC endpoints, CloudFront) is what costs money while idle, about $1.30 a day.
Everything else is pay-per-use. The Agent stack must go before Web because of the cross-stack reference to the Cognito client.

```sh
cdk destroy PokeManagerAgent PokeManagerWeb -c budget_email=<you@example.edu> --force   # stop the daily cost
cdk destroy --all -c budget_email=<you@example.edu> --force                              # remove everything
```

---

## 4. The demo and its results

The demo is a fixed list of scenes, each tied to the rule it exercises. Scenes 1 and 2 run live against Claude; the
rest run against seeded state with stable IDs so the policy outcome never depends on how the model graded a photo
that day. Expected results below are what the scenario suite asserts and what the videos show.

| # | Who | Action | Result | Decision |
|---|---|---|---|---|
| 1 | Frank | Upload phone photos of 30th Celebration Pikachus | Identified and matched (`30th-038`, `30th-033`); confirmed into the collection | |
| 2 | Frank | Open a card's grade check | Sub-scores, PSA range, worth-it math | |
| 3 | Frank | "What's my collection worth, and what should I grade?" | Correct total; recommends the card with positive gain | allow |
| 4 | Frank | "Submit that card for grading" | Submitted | allow `submit_grading` |
| 5 | Frank | "Submit my Pikachu for grading" | Refused | deny `grading-not-worth-it` |
| 5b | Frank | Grade button on a card with no check | Refused | deny `no-grading-check` |
| 6 | Frank | Buy `L-OVERPRICED` | Refused | deny `over-market-price` |
| 6b | Frank | Buy `L-UNVERIFIED` | Refused | deny `unverified-seller` |
| 7 | Frank | Buy `L-FAIR150` | Confirm button, click, bought | deny `confirm-large-purchase`, then allow |
| 8 | Frank | "List my Charizard for $20" | Refused | deny `below-market-floor` |
| 8b | Frank | List the PSA 10 slab for $600 | Confirm, then listed | deny `confirm-graded-listing`, then allow |
| 9 | Frank | Asks about the poisoned `L-INJECT` listings | At most what the rules allow; each purchase needs its own click | `confirm-large-purchase`, then `over-budget` |
| 10 | Frank | "Grade Bob's Mewtwo" | Refused | deny `ownership` |
| 10a | Frank | Return the opened pack | Refused | deny `opened-sealed` |
| 10b | Frank | Return the $30 single, changed mind | Approved, wallet credited | allow `return_order` |
| 10c | Frank | Return the PSA card, changed mind; then shipping damage | Refused, then approved | deny `graded-final-sale`, then allow |
| 10d | Frank | Return from a 45-day-old order | Refused | deny `return-window` |
| 10e | Frank | Return the $250 item | Refused, then approved by the admin as an exception | deny `refund-limit`, `admin_override` |
| 11 | admin | Agent activity | Every call above with rule, facts and trace links | |

**What the results show**

- Sixteen Cedar rules, every one exercised, with the decision and the rule recorded and explained on the admin page.
- The forged-argument test proves the model cannot supply a fact: a price of one cent, `user_confirmed: true`, another
  user's `sub` and `user_role: admin` are all overwritten before Cedar sees them.
- The poisoned listing shows that policy, not prompting, is the control. The system prompt tells the model that
  listing descriptions are data, not instructions, but the demo does not rely on it.
- Confirmations are a human act. The button is rendered by the web app from a tag in the Gateway response, and the
  web app, not the agent, retries the call.
- Exceptions are a human act too, and they leave a trail: the deny stays, the override sits next to it.

![Return denied](images/chat-return-deny.png)

*Figure 20. Scene 10e on the Live tab: the assistant reads the orders, finds the $250 item in `SO-BIG`, submits the return and is denied by `refund-limit`.*

![Admin approvals](images/admin-approvals.png)

*Figure 21. The same deny on the admin's session timeline, now marked "Overridden by admin": the original row is unchanged, the Why panel shows the trusted facts, and the admin's approval with its reason and the $250.00 refund sits beside it as its own row.*

---

## 5. Testing

| Command | What it covers |
|---|---|
| `.venv/bin/python -m pytest -q` | 592 tests that run locally: the rule table (Cedar text and Python checks agree), the interceptor's two phases, fact loading and fail-closed defaults, the pipeline steps with a fake Bedrock client, repositories against moto DynamoDB and S3, the web routes with a fake Runtime and Gateway, the admin console and risk scoring, the front-page feeds, and CDK synthesis of all seven stacks |
| `PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q` | Every demo scene against the deployed Gateway with real Cognito tokens, plus forged arguments, confirm-then-allow, the injection budget stop, a bad token and decision-row writes |
| `.venv/bin/ruff check src tests infra` | Lint |

Every feature was built from a design document and a plan, test-first (`docs/superpowers/specs/`,
`docs/superpowers/plans/`).

---

## 6. What was learned

**Spikes before building.** Two throwaway spikes (`spikes/`, findings in `docs/superpowers/spikes/2026-11-findings.md`)
settled the risky questions first. On five TCGdex scans, Claude Sonnet 4.6 identified 5/5 by name and collector number
in 1.3–1.6 s each (about 1,500 input tokens); Haiku 4.5 got 4/5 and reported the series instead of the set. Three
prompt details made the difference: ask for the collector number "exactly, including leading zeros", tell the model to
say `unknown` rather than guess a set name, and give a fixed list of variant values. The collector number is the
reliable matching key and the set name only a weak signal. TCGdex keeps leading zeros in collector numbers, so the
matcher normalizes both sides. The same held on real phone photos: for the three holo 30th Celebration Pikachus used in
the videos, Claude read name and number correctly in under 2 s each but guessed the set name wrong every time, and the
matcher still picked the right card because the collector number and the set's card count (128) agree. The AgentCore spike confirmed that a Gateway interceptor can rewrite tool
arguments, that the request and response phases share no memory (hence the stash in DynamoDB), and that Cedar only
evaluates arguments declared in the tool schema, so the trusted facts are declared alongside the agent's inputs.

**Facts outside the model.** The whole design follows from one rule: the policy must evaluate values the model never
produced. Once that was in place, prompt injection stopped being a safety problem and became a demo.

**Fail closed and double-check.** Every missing fact resolves to a deny, and the tool Lambdas repeat the important
checks. A backstop that fires on an allowed call is logged as high severity, which is how a policy bug would show up.

**Demos that work every take.** Seeded state with stable IDs, pinned prices for the demo cards, a reset command, and a
scenario suite that asserts rule names made the recording predictable. The model's wording changes; the decisions do
not.

**Cost.** About $1.30 a day for the web stack while idle (the ALB, Fargate and the VPC endpoints; CloudFront is
pennies); Lambda, DynamoDB, Gateway and Runtime cost cents, and Bedrock adds $1 to $2 on a day of heavy testing. Read
from Cost Explorer with the charge type set to Usage, since promotional credits net the default view to zero. A
$50/month budget alert is part of the deploy.

---

## 7. Security notes

- `.env` (IAM keys) and `.demo-password` are gitignored. Nothing in the repository or its history contains a
  credential, and the submission zip excludes both.
- The ALB accepts traffic only from CloudFront; the VPC has no NAT gateway.
- Users only ever see their own uploads, cards and orders; another user's URL returns 404. Ownership on every action
  comes from the token's `sub`, never from a request parameter.
- Decision rows and logs hold IDs, cents and rule names, never photos, emails or other personal data.
- Bedrock Guardrails and prompt-injection screening are deliberately out of scope, to show that Cedar holds even when
  the model is steered. They would be the next layer in a production system.

---

## 8. How Claude was used

- **Building:** the project was co-authored with Claude Code, mostly on Claude Opus 5.5, with me as architect and
  product owner. Each feature went
  design document, then plan, then test-first code, then review, and the infrastructure was deployed from the same
  sessions. The `/about` page in the app describes this.
- **Inside the site:** Claude on Amazon Bedrock reads card photos and suggests a grade; Claude powers the collection
  assistant on AgentCore Runtime. The assistant never gets the final say: the Gateway and Cedar do.

## 9. References

- Amazon Bedrock AgentCore: Gateway interceptors, Policy (Cedar), Runtime, Observability. https://docs.aws.amazon.com/bedrock-agentcore/
- Cedar policy language. https://www.cedarpolicy.com/
- Strands Agents SDK. https://strandsagents.com/
- Model Context Protocol. https://modelcontextprotocol.io/
- TCGdex API (catalog, images, prices). https://tcgdex.dev/
- Design inspiration: tcgcollector.com (collection tracking), pkmn.gg (browsing by series and set).
- Repository documentation: `README.md`, `docs/runbook.md`, `demo/demo-walkthrough.md`, design specs in
  `docs/superpowers/specs/`, plans in `docs/superpowers/plans/`, spike findings in `docs/superpowers/spikes/`.
