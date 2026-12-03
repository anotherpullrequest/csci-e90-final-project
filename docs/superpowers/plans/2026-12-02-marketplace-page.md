# Marketplace Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Collectors browse community listings on a Marketplace page and buy through the Gateway (Cedar-governed).

**Architecture:**
- **Page:** a new `routes_market.py` reads `repos.listings.active()`, `repos.catalog` and `repos.prices`.
- **Buy:** calls `GatewayClient.call_tool(token, session, "buy_listing", {"listing_id": id}, "button")` and renders
  the result with `routes_actions.outcome_html`. A Confirm form appears when the outcome carries a confirmation.

**Tech Stack:** FastAPI, Jinja, htmx 1.9.12, moto tests.

**Spec:** `docs/superpowers/specs/2026-12-02-marketplace-page-design.md`

## Global Constraints

- Buy goes only through the Gateway with the user's token. Never write orders or wallets from the web app.
- Every POST uses `same_origin`. Admins get no Marketplace tab, and `/marketplace` returns 403 for admins.
- Listing descriptions are untrusted text: autoescaped, never `|safe`.
- Lint only changed files.

## Review Focus

1. **A listing sold between page load and click:** the tool returns "listing is no longer available", shown as an
   error fragment, not a crash. Test in Task 2.
2. **A confirm-only deny:** shows the Confirm form posting to `/confirmations/<cid>`. Test in Task 2.
3. **An injection-text description:** escaped in the page. Test in Task 1.
4. **The Gateway down:** "That didn't work" fragment. Test in Task 2.
5. **An unknown card id on a listing:** still renders, with the id as the name. Test in Task 1.

---

### Task 1: Marketplace page and nav

**Files:**
- Create: `src/pokemanager/web/routes_market.py`, `templates/marketplace.html`
- Modify: `app.py` (include the router), `templates/base.html` (collector nav `Marketplace`)
- Test: `tests/web/test_marketplace.py`

**Interfaces:**
- Produces: `market_rows(repos, user_sub: str, q: str = "", set_id: str = "") -> list[dict]`. Each row has
  `listing_id`, `card_id`, `name`, `set_name`, `set_id`, `image`, `price_cents`, `market_cents|None`, `pct|None`,
  `condition`, `seller`, `verified`, `description`, `mine`.
  - Sorted by `price_cents` ascending.
  - `q` matches the name, set name or listing id, case-insensitively.
  - `mine` means `owner_sub == user_sub`.
- Produces: `cheapest_by_card(repos) -> dict[str, int]`, mapping a card id to the lowest active listing price (for
  Task 3).

- [ ] **Step 1: Failing tests:**
  - `test_marketplace_lists_cheapest_first`: two listings, and the cheaper one appears first.
  - `test_marketplace_shows_market_pct_and_verified`: a listing at 8000 with market 5000 shows `+60% vs market`, plus
    a `verified` badge for a verified seller.
  - `test_marketplace_search_and_set_filter`.
  - `test_marketplace_escapes_description`: a description with `<script>` renders as `&lt;script&gt;`.
  - `test_own_listing_has_no_buy`: `owner_sub == "ash"` shows "Your listing", and that listing has no
    `hx-post="/listings/...`.
  - `test_unknown_card_still_renders`.
  - `test_marketplace_empty_state`: "Nothing for sale right now".
  - `test_marketplace_nav_for_collector_not_admin`, and `/marketplace` as admin gives 403.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The images use the catalog `image_url` the collection page uses (check
  `collection_view` for the size suffix). The budget comes from
  `repos.wallets.budget_left(sub, month_of(now))`.
- [ ] **Step 4: Run** `pytest tests/web -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: marketplace page`.

### Task 2: Buy button

**Files:**
- Modify: `routes_market.py` (`POST /listings/{listing_id}/buy`)
- Test: `tests/web/test_marketplace.py`, using a fake gateway (the pattern in `tests/web/test_confirm.py`).

- [ ] **Step 1: Failing tests:**
  - `test_buy_allow`: an allow outcome gives "Bought L-1 for $50.00". The gateway was called with
    `("buy_listing", {"listing_id": "L-1"}, "button")`.
  - `test_buy_deny_shows_rule`: "Not allowed: over-market-price".
  - `test_buy_confirm_shows_form`: an outcome with `confirmation=("cid-1", 15000)` gives
    `hx-post="/confirmations/cid-1"` and `$150.00`.
  - `test_buy_sold_out_error`: an error outcome gives "That didn't work".
  - `test_buy_cross_origin_403`.
  - `test_buy_sets_chat_note`: the store's `chat_note` mentions `buy_listing L-1`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The confirm form markup matches `routes_chat.tool_html`'s confirm branch. Reuse it by calling `tool_html` with
    an event dict, or factor a shared `confirm_form(cid, cents, rule)`.
  - The chat note is `Clicked Buy on the Marketplace: buy_listing <id> → <decision>`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: buy from the marketplace through the Gateway`.

### Task 3: Missing cards link to listings, then deploy

**Files:**
- Modify: `routes_collection.py` (pass `for_sale = cheapest_by_card(repos)` when `view.show_missing`),
  `templates/collection.html` (the missing tile).
- Test: `tests/web/test_collection_view.py` or `test_collection.py`.

- [ ] **Step 1: Failing test** `test_missing_tile_links_to_marketplace`: with a set selected, missing on, and an
  active listing for a missing card, the tile shows `For sale from $` and `href="/marketplace?q=`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: green.
- [ ] **Step 5: Commit** `feat: missing cards link to marketplace listings`.
- [ ] **Step 6: Deploy** `PokeManagerWeb`, then live check: `/marketplace` renders listings when signed in as a
  collector.
