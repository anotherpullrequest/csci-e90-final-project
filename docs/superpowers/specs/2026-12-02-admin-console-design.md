# Admin console (human in the loop) and Architecture tab: design

Status: draft for approval, 2026-12-02.

## Intent

Today the admin signs in to the same pages as a collector, plus one "Agent activity" tab. For the class demo the admin
should get a **human-in-the-loop console**: the Cedar policy decides every agent action automatically, and a person
watches those decisions live, sees why each was made, and can step in. A second ask is an **Architecture** tab that
shows the AWS design.

The story the demo tells: *the AI agent acts, policy decides, a human oversees and can override, and every override is
on the record.*

## Goals, non-goals, anti-goals

- Goals:
  - Agent activity shows colour-coded verdicts, a live stream, risk scores and a timeline per session.
  - Clicking drills down: decision → session timeline → call detail (why).
  - An admin can approve an exception to a denied return.
  - Views of all users' orders and site usage.
  - An Architecture tab.
- Non-goals:
  - Admin editing of Cedar policies.
  - Overriding denies other than returns.
  - Admin chat with the assistant.
  - User management.
  - Email or notification alerts.
  - LLM-generated risk scoring.
- Anti-goals:
  - An override that leaves no trace, or that erases the original deny.
  - A collector reaching any admin page or action.
  - A risk score nobody can explain.
  - A live view that breaks or flickers on camera.

## Approaches (user picked A for all three)

1. **Live stream.**
   - A (chosen): htmx polling every 3 s, newest rows on top, new rows briefly highlighted.
   - B: server push (SSE) per decision. Instant, but a long-lived connection adds a demo failure point.
2. **Risk score.**
   - A (chosen): derived from policy facts by readable rules (below).
   - B: Claude rates each session. Richer, but it costs money and time, varies between runs and is harder to explain.
3. **Return approval.**
   - A (chosen): approve or decline on the session timeline, with an Approvals count linking to pending ones.
   - B: a separate inbox page. Cleaner, but it pulls the decision away from its context.

## Design

### Admin navigation and landing

- An admin signing in lands on `/admin` (the console), not the collection.
- The admin nav: **Activity · Approvals (n) · Orders · Usage · Architecture · News**.
  - The collector pages (Collection, Add card, Orders, chat panel) are not in the admin's nav.
  - The routes stay reachable; just no links.
- Every `/admin/*` route uses the existing `require_admin` dependency. A collector gets 403 on every one, including
  the POST actions.

### Agent activity (`/admin` and `/admin/activity`)

- **Live feed:** the newest 50 decision rows across all users, polled every 3 s (htmx `every 3s`, `hx-select`).
  - Rows not seen before get a short highlight.
  - A Pause toggle stops polling, so a presenter can talk over a row.
- **Each row:**
  - time;
  - user email (joined from Cognito as today, never stored);
  - tool;
  - verdict pill, colour-coded: **Allow** green, **Deny** red, **Needs confirm** amber, **Error** grey;
  - risk badge: **Low / Medium / High**;
  - the deciding rule in kebab case;
  - a **Why** toggle that expands inline to show the rule's plain-English sentence, the agent-sent vs trusted table
    (mismatches highlighted) and the trace link.
- **Filters:** decision, rule, risk, time range (1h / 24h / all) and user. They replace today's per-user summary
  table, which moves to the Usage page.
- Clicking a row's session id opens the **session timeline**.
- **Header tiles:**
  - calls in the last 24 h;
  - deny rate;
  - High-risk count;
  - pending approvals (links to Approvals).

### Risk score (pure function, `gateway/risk.py`)

`risk(row) -> ("low"|"medium"|"high", [reasons])`.

- **High** if any of:
  - decision is deny with a non-confirm rule;
  - any key where the agent-sent value differs from the trusted value (the prompt-injection signal);
  - severity is high (a backstop fired);
  - decision is error.
- **Medium** if any of:
  - decision is deny with only confirm rules ("needs confirm");
  - more than one rule matched;
  - an allowed action whose amount is over $100.
- **Low** otherwise.
- Reasons are short strings shown in the Why panel, for example "agent price differs from trusted price".
- The score is computed at render time, not stored, so changing the rules re-scores history.

### Session timeline (`/admin/activity/{sub}/{session_id}`)

- *(amended 2026-12-06)* A filter bar above the timeline: a verdict dropdown (the feed's verdicts plus **Needs approval**, which keeps approvable denies an admin hasn't answered) and a rule dropdown; the filter lives in the query string, the 5 s refresh keeps it, and the Approvals page's Review links open the session with `?decision=needs-approval`. Open Why panels are reopened after each refresh.
- A vertical timeline of the session's tool calls in order. Each node has:
  - time and tool;
  - verdict colour and risk badge;
  - a one-line summary (for example "buy_listing L-123, $180.00 → denied: over-market-price");
  - an expandable Why panel (same as the feed).
- Admin override events appear as their own nodes, right after the call they override.
- **The timeline shows tool calls only.** The user's chat messages are not stored today, and this design does not
  start storing them (privacy: chat text can hold anything). *(My call.)*
- On a **denied `return_order`** node with no override yet:
  - an **Approve exception** button and a **Decline** button;
  - a required short reason field.

### Return exceptions (human in the loop)

- **Pending approvals** = denied `return_order` rows with no admin override row.
  - Found by scanning decision rows (demo scale); no new table.
- **Approve** — `POST /admin/returns/approve`, form fields: user_sub, decision row sk, reason. Same-origin check plus
  `require_admin`.
  1. Reads `order_id`, `item_id` and `reason` from the denied row's `agent_inputs`.
  2. Calls a shared refund function factored out of `gateway/tools.return_order`. That function does the refund,
     credit, `mark_returned` and inventory delete, and the conditional write that stops a double refund.
  3. **The override skips the Cedar rules but keeps the hard checks:** the order belongs to that user, the item is
     in the order, and the item is not already returned. A failed hard check shows "Can't approve: <why>" and writes
     nothing.
- **Which denies can be approved (user picked A):** a denied return whose matched rules are only `return_window`,
  `opened_sealed`, `graded_final_sale` and/or `refund_limit` is approvable. A deny that includes `return_ownership`
  (or `missing_facts`) is never approvable. It shows "Not approvable" instead of the buttons, never counts as pending,
  and the POST rejects it server-side. The tool's own 30-day backstop does not apply to an admin override; the hard
  checks (owner, item in order, not already returned) always do.
- **Decline** records the admin's decision; no money moves.
- **Both write a decision row** with:
  - `tool = "admin_override"` and `decision = "approved" | "declined"`;
  - `overrides = <original sk>`, `admin_sub` and `reason`;
  - `source = "admin"`, in the same user and session partition.

  The original deny row is never changed.
- The feed shows overrides with a purple **Overridden by admin** pill, and an override is High risk by definition
  (a human broke a rule) so it stands out.
- **Approvals page (`/admin/approvals`):** the list of pending denied returns. Each links to its node on the session
  timeline, where the buttons live.

### Orders (`/admin/orders`)

- A read-only table of all users' Shop orders and marketplace orders, newest first:
  - user;
  - type;
  - order id;
  - items or card;
  - amount;
  - date;
  - return status.
- Filter by user.
- Repos need an all-users scan for `shop_orders`, `market_orders` and `returns` (demo scale; `_scan_all` exists).

### Usage (`/admin/usage`)

From stored data only; no new tracking:

- Users with any activity, and chat sessions (24 h / 7 d / all).
- Tool calls per day for the last 14 days, as a bar chart (Chart.js is already on the site), split allow / deny.
- Deny rate.
- The top 5 rules that fired.
- Calls per tool.
- Orders, returns and refunds total ($).
- The per-user summary table (moved here from Activity).

### Architecture tab (`/architecture`)

- Visible to everyone, signed in or not, since it's useful for the class audience.
- Shows the existing `proposal/diagrams/compact-architecture.svg`, copied into the web app's static files, scaled to the page,
  with a short legend listing each AWS service and its role in PokeManager:
  - CloudFront, ALB and ECS Fargate (web);
  - Cognito;
  - DynamoDB;
  - Lambda and EventBridge Scheduler;
  - Bedrock (Claude);
  - AgentCore Runtime, Gateway and Policy (Cedar);
  - S3.
- The header nav gets an **Architecture** link for everyone.

## Settled after the builder check (my calls)

- **Mismatch signal needs a gateway fix.** Today the interceptor drops trusted keys that the agent also sent and never
  stores the agent's original values, so the agent-sent vs trusted mismatch can never show (an existing silent bug).
  - The response interceptor will also store `raw_inputs` (what the agent sent, before rewriting) on the decision row.
  - It keeps the trusted value for overlapping keys.
  - The risk rule compares `raw_inputs` with `trusted_facts`.
  - This means a gateway Lambda redeploy.
  - Old rows have no mismatch data and score without that signal.
- **Backstops:** rows never carry `severity: high` today, so the High-risk rule uses `decision == error` and drops the
  severity check. Wiring backstops into decision rows is out of scope.
- **Pending approvals** exclude any denied return whose order item is already returned (present in `returns` or
  marked `returned`). Repeat denies for the same order and item collapse into one pending entry, the newest. The
  buttons act on that one.
- **Overridden denies:** the feed and timeline join at render time. A deny row with a matching `admin_override` row
  (`overrides == sk`) shows the purple **Overridden by admin** pill next to its red Deny. The rows themselves are never
  changed.

## Constraints

- Python 3.12, FastAPI, Jinja, htmx 1.9.12, Chart.js (already used). No new front-end libraries.
- Moto-backed tests and no network calls, as today.
- Safety never depends on the UI: `require_admin` server-side on every admin route, and same-origin checks on POSTs.
- No new secrets. User emails are joined at render time from Cognito, never written to decision rows.
- No new AWS resources; reuse the decisions table and existing repos.

## Left to the builder

The exact CSS and colours (the purple must read in both themes), the timeline styling, chart details, the
plain-English sentence for each rule, and how the "new row" highlight is tracked (for example a `since` timestamp in
the poll URL).
