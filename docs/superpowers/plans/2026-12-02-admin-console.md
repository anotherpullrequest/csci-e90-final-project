# Admin Console (HIL) and Architecture Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the admin a human-in-the-loop console with these pieces:
- a live, colour-coded, risk-scored decision feed;
- session timelines;
- approval of return exceptions;
- an all-users Orders view;
- Usage stats.

Also add a public Architecture tab.

**Architecture:**
- **Data:** everything reads the existing decisions, orders and returns tables. The only new data is `admin_override`
  decision rows and a `raw_inputs` field the gateway interceptor starts writing.
- **Risk:** a pure function computes risk at render time.
- **Refunds:** the return refund logic is factored out of the gateway tool so the admin approval and the tool share
  one code path.

**Tech Stack:** Python 3.12, FastAPI, Jinja, htmx 1.9.12, Chart.js 4.4.1 (already used), moto for tests, AWS CDK.

**Spec:** `docs/superpowers/specs/2026-12-02-admin-console-design.md`

## Global Constraints

- No new front-end libraries. No new AWS resources and no new secrets.
- Every `/admin/*` route depends on `require_admin` (403 for collectors), and every admin POST also passes
  `same_origin` (`pokemanager.web.security`).
- Emails are joined at render time from `routes_admin.user_emails`, never written to rows.
- The original deny row is never changed. Overrides are new rows: `tool="admin_override"`,
  `decision in {"approved","declined"}`, `overrides=<deny sk>`, `admin_sub`, `reason`, `source="admin"`.
- Approvable return rules: `{"return_window","opened_sealed","graded_final_sale","refund_limit"}`. Any deny whose
  matched rules include `return_ownership` or `missing_facts` is never approvable.
- Polling interval for the feed: 3 s. Feed size: newest 50 rows.
- Verdict colours: Allow green, Deny red, Needs confirm amber, Error grey, Overridden purple. All must read in light
  and dark themes.
- Tests make no network calls. Lint only the files you change (`.venv/bin/ruff check <files>`). The repo has
  pre-existing findings.

## Review Focus

1. **Double approval.** Two clicks or tabs on Approve must refund once. The second click shows "already returned" and
   writes no second credit. Test in Task 4.
2. **Collector POST to the approve URL.** It must get 403, and no refund. Test in Task 4.
3. **A deny row whose `agent_inputs` lack `order_id` or `item_id`** (old or odd rows). The approve route shows
   "Can't approve" and does not error. Test in Task 4.
4. **Feed with zero rows.** Activity, Usage and Approvals render calm empty states. Tests in Tasks 3, 5 and 6.
5. **Rows written before `raw_inputs` existed** score without the mismatch signal and don't crash risk or the Why
   panel. Test in Task 2.

---

### Task 1: Interceptor stores raw agent inputs; trusted keeps overlapping keys

**Files:**
- Modify: `src/pokemanager/gateway/interceptor.py:155-160`
- Test: `tests/gateway/test_interceptor.py`

**Interfaces:**
- Produces: decision rows gain `raw_inputs: dict` (what the agent sent, before rewriting).
  - `trusted_facts` now includes keys that are also in `agent_inputs` (only `TRUSTED_KEYS_DROP` is removed).

- [ ] **Step 1: Write the failing test** `test_decision_row_records_raw_inputs_and_overlapping_trusted`.
  - Drive a `buy_listing` request and response through the existing test harness in that file, with the agent
    sending `price_cents: 1`.
  - Assert the recorded row has `row["raw_inputs"]["price_cents"] == 1`.
  - Assert `row["trusted_facts"]["price_cents"]` equals the real listing price.
- [ ] **Step 2: Run it.** `.venv/bin/python -m pytest tests/gateway/test_interceptor.py -q`. Expected: the new test
  FAILS (KeyError `raw_inputs`).
- [ ] **Step 3: Implement.**
  - Add `"raw_inputs": stash.get("raw_inputs") or {}` to the row.
  - Change `trusted` to `{k: v for k, v in facts.items() if k not in TRUSTED_KEYS_DROP}`.
- [ ] **Step 4: Run** the whole `tests/gateway` folder. Expected: all pass. Fix any test that asserted the old
  overlap-dropping only if it encoded the bug; record that as a ruling.
- [ ] **Step 5: Commit** `fix: decision rows record the agent's raw inputs so mismatches show`.

### Task 2: Risk score

**Files:**
- Create: `src/pokemanager/gateway/risk.py`
- Test: `tests/gateway/test_risk.py`

**Interfaces:**
- Produces: `risk(row: dict) -> tuple[str, list[str]]`, which returns `("low"|"medium"|"high", reasons)`.
- Produces: `verdict(row: dict) -> str`, one of `"allow"|"deny"|"confirm"|"error"|"approved"|"declined"`, where
  `confirm` means a deny whose matched rules are all in `CONFIRM_RULES`.
- Produces: `mismatches(row: dict) -> list[str]`, the keys where `raw_inputs[k] != trusted_facts[k]`, both present.

- [ ] **Step 1: Write failing tests:**
  - `test_clean_allow_is_low`: an allow with no rules gives `("low", [])`.
  - `test_policy_deny_is_high`: a deny with `rules_matched=["over_market_price"]` gives `"high"`, and the reasons
    mention "over-market-price".
  - `test_confirm_deny_is_medium`: a deny with `rules_matched=["confirm_large_purchase"]` gives `"medium"`, and
    `verdict` is `"confirm"`.
  - `test_mismatch_is_high`: an allow with `raw_inputs={"price_cents":1}` and `trusted_facts={"price_cents":15000}`
    gives `"high"`, and the reasons include "agent price_cents differs from trusted".
  - `test_error_is_high`.
  - `test_multi_rule_is_medium`: an allow with 2 `rules_matched`.
  - `test_big_allowed_amount_is_medium`: an allow with `trusted_facts={"price_cents": 10001}` gives `"medium"`.
    The threshold is `> 10000` cents, checked on `price_cents`, `ask_cents` and `item_price_cents`.
  - `test_override_row_is_high`: `tool="admin_override"` gives `"high"`.
  - `test_old_row_without_raw_inputs`: a row lacking `raw_inputs` and `rules_matched` gives `"low"` with no
    exception.
- [ ] **Step 2: Run** `pytest tests/gateway/test_risk.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** in `risk.py`, importing `CONFIRM_RULES` and `kebab` from `gateway.rules`. High beats
  Medium beats Low, and reasons are collected from every rule that fired.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: readable risk score for agent decisions`.

### Task 3: Live feed, admin landing and nav

**Files:**
- Modify: `src/pokemanager/web/routes_admin.py`
  - Add a router `admin = APIRouter(prefix="/admin")` with `GET /admin` (feed).
  - Keep `/admin/activity/{sub}` and the session routes.
  - `GET /admin/activity` redirects to `/admin`, keeping the query.
- Modify: `src/pokemanager/repos/market.py`. Add `DecisionsRepo.recent(limit: int = 50, rows=None) -> list[dict]`,
  newest first.
- Create: `src/pokemanager/web/templates/admin_feed.html` and `_admin_why.html` (the Why panel, reused by the
  timeline).
- Modify: `src/pokemanager/web/templates/base.html`:
  - admin nav: `Activity · Approvals (n) · Orders · Usage · Architecture · News`;
  - collector nav: unchanged plus `Architecture`;
  - signed-out nav: gains `Architecture`;
  - the chat panel is included only for non-admins;
  - CSS for the pills and risk badges.
- Modify: `src/pokemanager/web/routes_collection.py`. A signed-in admin hitting `/` gets a 303 to `/admin`.
- Test: `tests/web/test_admin.py`

**Interfaces:**
- Consumes: `risk`, `verdict`, `mismatches` (Task 2).
- Produces:
  - `overrides_by_target(rows) -> dict[str, dict]` in `routes_admin.py`, mapping a deny `sk` to its override row;
  - `pending_returns(repos, rows) -> list[dict]`, added in Task 4 but called by the nav count. Until Task 4, the nav
    count comes from a stub returning `[]`.

- [ ] **Step 1: Write failing tests**, using the existing `admin` fixture:
  - `test_admin_lands_on_console`: GET `/` as admin returns 303 with `location == "/admin"`.
  - `test_feed_shows_verdict_and_risk`: `/admin` contains `class="pill deny"`, `class="risk high"` and `frank@example.com`.
  - `test_feed_polls_every_3s`: `'hx-trigger="every 3s"'` is in the html, and so is a `Pause` control.
  - `test_feed_filters_by_risk`: `/admin?risk=low` excludes the deny row's call id.
  - `test_feed_empty_state`: with no rows recorded, the page says "No agent activity yet".
  - `test_why_panel_shows_mismatch`: a row with a raw/trusted mismatch renders `class="diff"`.
  - `test_admin_nav_has_no_collection_or_chat`: `'id="chat-panel"' not in html` and `'href="/add"' not in html`.
  - `test_collector_gets_403_on_admin`: the existing `client` GET `/admin` gives 403.
  - `test_old_activity_url_redirects`: `/admin/activity?decision=deny` gives 30x to `/admin?decision=deny`.
- [ ] **Step 2: Run** `pytest tests/web/test_admin.py -q`. Expected: the new tests FAIL. Then update the existing
  tests that hit `/admin/activity` (the user totals and filters) to target `/admin/usage` and `/admin` as the
  spec moves them. Record that as a ruling if the existing assertions change.
- [ ] **Step 3: Implement.**
  - Feed: filters for decision (now including `confirm`), rule, risk, since (`1h|24h|all`) and user.
  - Header tiles: calls in 24 h, deny rate %, High count, pending approvals.
  - Each row:
    - verdict pill;
    - purple `Overridden by admin` pill when `overrides_by_target` has its sk;
    - risk badge;
    - rule in kebab case;
    - a `<details>` "Why" holding `_admin_why.html`: the rule sentence, risk reasons, the sent vs trusted table with
      a `diff` class on mismatches, and the trace link;
    - a session link to `/admin/activity/{sub}/{session_id}#call-{sk}`.
  - New-row highlight: a row with `ts` newer than the `seen` query param gets class `new`. The poll URL carries
    `seen=<newest ts>`.
  - Pause: a checkbox that toggles `hx-trigger` off via a small inline script.
  - Rule sentences: a `RULE_TEXT: dict[str,str]` in `gateway/rules.py`, one plain sentence per rule name in
    `RULE_NAMES`.
- [ ] **Step 4: Run** `pytest tests/web -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: live risk-scored admin activity feed and admin landing`.

### Task 4: Session timeline and return exceptions

**Files:**
- Modify: `src/pokemanager/gateway/tools.py`. Extract
  `apply_refund(repos, user_sub: str, order_id: str, item_id: str, reason: str, now: int, enforce_window: bool = True) -> dict`
  from `return_order`. `return_order` calls it with `enforce_window=True`.
- Create: `src/pokemanager/web/routes_admin_actions.py`, containing:
  - `POST /admin/returns/approve`;
  - `POST /admin/returns/decline`;
  - `GET /admin/approvals`;
  - `pending_returns(repos, rows) -> list[dict]`.
- Modify: `src/pokemanager/web/templates/admin_session.html` (it becomes the timeline).
- Create: `src/pokemanager/web/templates/admin_approvals.html`.
- Modify: `src/pokemanager/web/app.py` (include the new router).
- Test: `tests/gateway/test_tools.py`, `tests/web/test_admin_actions.py`

**Interfaces:**
- `apply_refund` returns the same dict shape as `return_order` today:
  - `{"ok": True, "refund_cents", "order_id", "item_id"}` on success;
  - otherwise `{"ok": False, "error": "<why>"}`, where why is one of `"not owner"`, `"window"`,
    `"already returned"`, `"invalid reason"`.
- Approve form fields: `user_sub`, `sk` (the deny row's sort key), `reason` (required, 1–200 chars).
- `APPROVABLE = {"return_window","opened_sealed","graded_final_sale","refund_limit"}`. A row is approvable iff
  `tool == "return_order"`, `decision == "deny"`, `set(rules_matched) <= APPROVABLE`, and `rules_matched` is
  non-empty.

- [ ] **Step 1: Write failing tests.**
  - `tests/gateway/test_tools.py`:
    - `test_apply_refund_skips_window_when_told`: an order 60 days old with `enforce_window=False` gives `ok`.
    - `test_return_order_still_enforces_window`: the existing behaviour.
  - `tests/web/test_admin_actions.py`, seeding a Shop order for `frank` plus a denied `return_order` row with
    `rules_matched=["return_window"]` and `agent_inputs` holding `order_id`, `item_id` and
    `reason="changed_mind"`:
    - `test_timeline_shows_approve_buttons`: the session page contains `Approve exception` and `Decline`.
    - `test_approve_refunds_once_and_records_override`: POST approve gives 200. The wallet credit equals the item
      price, an `admin_override` row with `decision="approved"` and `overrides == sk` exists, and the deny row is
      unchanged. A second POST says "already returned", and the credit is unchanged.
    - `test_ownership_deny_not_approvable`: a row with `rules_matched=["return_ownership"]` shows
      `Not approvable`. The POST gives 400 and no credit.
    - `test_decline_records_without_money`.
    - `test_collector_cannot_approve`: as a collector, the POST gives 403 and no credit.
    - `test_cross_origin_approve_rejected`: `Origin: https://evil.example` gives 403.
    - `test_approve_missing_inputs_is_graceful`: a deny row without `order_id` gives "Can't approve" (status 200
      fragment) and writes nothing.
    - `test_pending_excludes_returned_and_collapses_repeats`: two denies for the same order and item give one
      pending entry. After a `returns` row exists for the item, zero pending entries.
    - `test_approvals_empty_state`: "Nothing waiting for review".
- [ ] **Step 2: Run** both test files. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Approve:
    1. Looks up the deny row by `user_sub` and `sk` (add `DecisionsRepo.get(user_sub, sk)`).
    2. Checks that the row is approvable.
    3. Reads its `agent_inputs`.
    4. Calls `apply_refund(..., enforce_window=False)`.
    5. On `ok`, records the override row in the same session.
    6. Returns an htmx fragment that replaces the node's action area: `Approved by admin · $X refunded`, or
       `Can't approve: <why>`.
  - Decline records the row and returns `Declined by admin`.
  - Errors return 200 fragments (htmx doesn't swap 4xx), except the 403 and 400 guards in the tests.
  - Timeline: a vertical list of nodes with `id="call-{sk}"`. Each node has the verdict colour, risk badge, the
    one-line summary (tool, ids, amount in dollars, and `→ denied: <rule>` when denied) and `_admin_why.html`.
    Override rows render as their own nodes.
- [ ] **Step 4: Run** `pytest tests -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: session timeline and admin approval of return exceptions`.

### Task 5: Orders and Usage

**Files:**
- Modify: `src/pokemanager/repos/market.py`. Add `all()` to `_UserRows` (a scan returning every row).
- Modify: `routes_admin_actions.py`. Add `GET /admin/orders?user=` and `GET /admin/usage`.
- Create: `admin_orders.html`, `admin_usage.html`.
- Test: `tests/web/test_admin_actions.py`

**Interfaces:**
- Produces: `usage_stats(rows: list[dict], orders, returns, now: int) -> dict`, with keys:
  - `active_users`;
  - `sessions_24h`, `sessions_7d`, `sessions_all`;
  - `daily`, a list of 14 `{"day","allow","deny"}`;
  - `deny_rate`;
  - `top_rules`, a list of up to 5 `(rule, count)`;
  - `per_tool`;
  - `orders_count`, `returns_count`, `refunds_cents`.

- [ ] **Step 1: Write failing tests:**
  - `test_orders_lists_all_users`: shop orders for frank and bob both appear, and `?user=frank` filters to
    frank's.
  - `test_usage_stats_counts`: unit test `usage_stats` on fixed rows, with exact numbers.
  - `test_usage_page_has_chart_and_user_table`: contains `<canvas` and the per-user table.
  - `test_usage_empty_state`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The chart loads Chart.js 4.4.1 from the same jsdelivr URL the value chart uses, with a
  stacked bar of allow/deny per day. Money is shown in dollars via the existing `money` filter.
- [ ] **Step 4: Run** `pytest tests/web -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: admin orders and usage pages`.

### Task 6: Architecture tab

**Files:**
- Create: `src/pokemanager/web/static/architecture.svg`, copied from `proposal/diagrams/compact-architecture.svg`.
- Create: `src/pokemanager/web/routes_architecture.py` (`GET /architecture`, public, uses `optional_user`).
- Create: `src/pokemanager/web/templates/architecture.html`.
- Modify: `app.py`. Mount `/static` with `StaticFiles` if it isn't mounted already, and include the router.
- Check that the Docker image copies the static folder (package data in `pyproject.toml`). Add it if not.
- Test: `tests/web/test_architecture.py`

- [ ] **Step 1: Write failing tests:**
  - `test_architecture_public`: signed out, 200, contains `src="/static/architecture.svg"` and the legend entries
    `AgentCore Gateway`, `Cedar`, `Bedrock`, `DynamoDB`, `Cognito`.
  - `test_svg_served`: `/static/architecture.svg` gives 200, and the content type contains `svg`.
  - `test_nav_has_architecture_link`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The image is `max-width:100%`. The legend is a definition list of the services from
  the spec, each with a one-line role.
- [ ] **Step 4: Run** `pytest tests -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: public architecture tab`.

### Task 7: Deploy and docs

**Files:**
- Modify: `CLAUDE.md` (status line), `docs/runbook.md` (an admin console section: approving a return exception).

- [ ] **Step 1: Run** the full suite plus lint on the changed files. Expected: green.
- [ ] **Step 2: Deploy** the gateway interceptor and the web stack. The interceptor lives in a stack found with
  `grep -rn interceptor infra/stacks`.
  - Command: `cdk deploy <that stack> PokeManagerWeb --exclusively --require-approval never -c budget_email=<email>`.
  - Expected: success.
- [ ] **Step 3: Live check.**
  - Sign in as admin: `/` lands on `/admin` and the feed renders.
  - `/architecture` loads signed out.
- [ ] **Step 4: Commit** `docs: admin console live`.
