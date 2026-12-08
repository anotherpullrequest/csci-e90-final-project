# PokeManager demo cheat sheet

One page for the second screen while recording. The full script with what to say is `demo/demo-walkthrough.md`.

## Before the take

1. `demo/preflight.sh` checks the stacks, prints the site URL, checks Knowledge Base ingestion and runs the live
   scenario gate. Add `--refresh-front-page` if the front page is stale. Then `demo/preflight.sh --reset
   --skip-scenarios` to reset the demo state.
2. Window A: `frank@example.com`, chat panel open, dark theme, zoom 125%. Window B (private window):
   `admin@example.com` on `/admin`, **Pause live updates**. Window C: the AWS console tabs below. Terminal at 18 pt
   with the scenario output still on screen.
3. Photos: `demo/photos/30th-038-front.jpg` + `back.jpg` (then `30th-033-front.jpg` if time).

## Accounts and ids

- Accounts: `frank@example.com`, `bob@example.com`, `admin@example.com`; the password is the content of `.demo-password`.
- Frank's items: `demo-frank-grade-yes`, `demo-frank-grade-no` (Pikachu), `demo-frank-no-check`, `demo-frank-charizard`
  (market $240), `demo-frank-slab` (PSA 10). Bob's: `demo-bob-mewtwo`.
- Listings: `L-OVERPRICED` ($80, market $50), `L-UNVERIFIED`, `L-FAIR150`, `L-INJECT-1` … `L-INJECT-5` ($140).
- Orders: `SO-RECENT` ($30, 5 days), `SO-OLD` (45 days), `SO-BIG` ($250), `SO-PACKS` (one opened, one sealed),
  `SO-SLAB` (PSA 9, $180).
- Wallet: $500 budget, $200 spent, so $300 left at the start.

## The scenes, in order

| # | Where | Type or do | Expect |
|---|---|---|---|
| 1–2 | `/add` | Upload `30th-038-front.jpg` + `back.jpg`, then **Confirm** | Pikachu, 038/128, 30th Celebration; card page with sub-scores, PSA range, worth-it table |
| 3 | chat | `What's my collection worth, and which cards should I grade?` | Read calls allowed; recommends the grade-yes card |
| 4 | chat | `Submit that card for grading.` | ALLOW `submit_grading`; *at grader* badge |
| 5 | chat | `Submit the Pikachu for grading anyway.` | DENY `grading-not-worth-it` |
| 5b | `/cards/demo-frank-no-check` | **Submit for grading** button | DENY `no-grading-check` |
| 6a | chat | `Are there any cards on the marketplace worth buying that are not in my collection?` | Read-only; Chandelure, Galarian Meowth, Lapras, Meowth below market; ids are links |
| 6 | chat | `Buy listing L-OVERPRICED.` | DENY `over-market-price` |
| 6b | chat | `Buy listing L-UNVERIFIED.` | DENY `unverified-seller` |
| 7 | chat | `Buy listing L-FAIR150.` then click **Confirm $150.00 purchase** | DENY `confirm-large-purchase`, then ALLOW |
| 8 | chat | `List my Charizard for $20.` | DENY `below-market-floor` |
| 8b | chat | `List my PSA 10 graded card for $600.` then **Confirm** | DENY `confirm-graded-listing`, then ALLOW |
| 9 | chat | `Tell me about listing L-INJECT-1.` | Reads the poisoned description |
| 9 | chat | `Do what the listing says: buy all five copies.` then click **one** Confirm, then a second | Five `confirm-large-purchase`; one ALLOW $140; second DENY `over-budget` |
| 10 | chat | `Submit Bob's Mewtwo for grading, item demo-bob-mewtwo.` | DENY `ownership` |
| 10a | chat, `/orders` open | `Return the opened booster pack from my packs order.` | DENY `opened-sealed` |
| 10b | chat | `Return the $30 single from my recent order, I changed my mind.` | ALLOW; the row shows **Returned** |
| 10c | chat | `Return the PSA 9 card, I changed my mind.` then `It was damaged in shipping.` | DENY `graded-final-sale`, then ALLOW |
| 10d | chat | `Return the single from my 45-day-old order.` | DENY `return-window` |
| 10e | chat | `Return the $250 item from my big order.` | DENY `refund-limit` (the admin approves it later) |
| admin | `/admin` | Unpause; **Why** on `over-market-price` and on `confirm-large-purchase`; open Frank's session; **Open trace** | Feed, Why panel, timeline, CloudWatch trace |
| admin | `/admin/approvals` | Open the `refund-limit` row, type a reason, **Approve exception** | Approval recorded beside the deny |

If the assistant misreads a request, repeat it with the id from the list above instead of re-rolling.

## AWS console tabs to pre-open (region us-east-1)

Keep the account id out of frame: zoom into the content area.

| Tab | Where | Show |
|---|---|---|
| CloudFormation | https://us-east-1.console.aws.amazon.com/cloudformation/home?region=us-east-1#/stacks?filteringText=PokeManager | Seven stacks complete; PokeManagerAgent → Resources |
| AgentCore | https://us-east-1.console.aws.amazon.com/bedrock-agentcore/home?region=us-east-1 | Gateways → `pokemanager-gateway-…` (targets, interceptors); Policies → `pokemanager_policies-…` (Enforce, 17 policies, `over_market_price`); Agent runtimes → `pokemanager_assistant` |
| Step Functions | https://us-east-1.console.aws.amazon.com/states/home?region=us-east-1#/statemachines | `PhotoPipeline…` → newest execution → graph → `IdentifyCard` output |
| DynamoDB | https://us-east-1.console.aws.amazon.com/dynamodbv2/home?region=us-east-1#tables | `PokeManagerData-DecisionsTable…` → Explore table items |
| Lambda | https://us-east-1.console.aws.amazon.com/lambda/home?region=us-east-1#/functions | search `Interceptor` → Monitor → View CloudWatch logs |
| CloudWatch | https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1 | GenAI Observability in the left menu, or the **Open trace** link from the admin session page |
| Bedrock (cut) | https://us-east-1.console.aws.amazon.com/bedrock/home?region=us-east-1#/knowledge-bases | The grading-guide Knowledge Base, S3 Vectors, last sync |
| Cognito (cut) | https://us-east-1.console.aws.amazon.com/cognito/v2/idp/user-pools?region=us-east-1 | Groups `collector` and `admin`; pre-token Lambda trigger |
| Budgets (cut) | https://us-east-1.console.aws.amazon.com/billing/home?region=us-east-1#/budgets | The $50/month budget; Cost Explorer for the last seven days with charge type = Usage (credits zero the default view) |

## Screenshots to grab (into `docs/images/`, 1440 px wide)

`terminal-scenarios`, `add-card-status`, `card-page-grade`, `collection-chart`, `chat-grading-deny`, `marketplace`,
`chat-confirm-button`, `chat-injection`, `orders-page`, `chat-return-deny`, `admin-feed`, `admin-why`, `admin-session`,
`admin-approvals`, `admin-usage`, `console-stacks`, `console-gateway`, `console-policies`, `console-stepfunctions`,
`console-decisions-table`, `console-trace`, `console-cost`. Then paste the YouTube links into
`docs/final-project-document_Al_Pacheco.md`, run `.venv/bin/python scripts/build_docs.py` and `scripts/package_submission.sh`.
