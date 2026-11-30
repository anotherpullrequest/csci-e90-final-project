# Collection Value Chart (Plan 1b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the collection and card pages a stock-portfolio value chart backed by real daily TCGplayer prices plus labeled sample history, and seed Frank with 100 cards.

**Architecture:** A new `price_history` table (one item per card: a `points` map from date to cents). A daily EventBridge Scheduler → Lambda job fetches TCGdex prices and writes today's point plus `prices.raw_cents`. Pure Python in `pokemanager/portfolio.py` turns histories and inventory into daily series. Two JSON endpoints feed a Chart.js component that is included in both pages.

**Tech Stack:** Python 3.12, FastAPI + Jinja, httpx, boto3/DynamoDB (moto in tests), AWS CDK (`aws_scheduler`, `aws_scheduler_targets`), Chart.js 4.4.1 from jsdelivr.

**Spec:** `docs/superpowers/specs/2026-11-28-collection-value-chart-design.md`. Parent: `docs/superpowers/specs/2026-11-27-pokemanager-design.md`.

**Branch:** `feat/pokemanager-plan-1` (continue on it; Plan 1 is unmerged).

## Global Constraints

- Money is integer cents everywhere; dollars → cents with `round(price * 100)`.
- Dates are UTC `"YYYY-MM-DD"` strings in storage and JSON; `added_at` dates are `added_at[:10]`.
- Every per-user lookup is keyed by `user_sub`; another user's item returns 404.
- `psa_cents` is never written by the refresh or the history seed.
- TCGdex card URL: `https://api.tcgdex.net/v2/en/cards/{card_id}`; price = `pricing.tcgplayer[<variant>].marketPrice`, variant order `holofoil`, `normal`, `reverse-holofoil`.
- Refresh: max 8 concurrent requests, 10 s timeout, 1 retry; Lambda timeout 5 min, memory 512 MB; schedule `cron(0 6 * * ? *)` UTC.
- Ranges: `1W`=7, `1M`=30, `3M`=90, `1Y`=365 days, `All`; every range ends today (UTC); default `1M`.
- Chart.js pinned exactly: `https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js`. No build step.
- Sample data is always labeled: dashed and lighter line, plus the caption "Prices before <Mon D, YYYY> are sample data." Hidden when the range has no sample points.
- Logs carry counts only, never secrets.
- Tests: `.venv/bin/python -m pytest -q`. Lint: `.venv/bin/ruff check src tests infra scripts`.

## Review Focus

1. **An item whose card has no price history** (a live upload of a card without a TCGplayer price). The portfolio adds 0 for it, and its card page shows "No price history yet" with no 500. Pinned in Task 4 (`test_portfolio_ignores_card_without_history`) and Task 5 (`test_item_history_without_prices_is_empty_not_error`).
2. **TCGdex returns 404, or `marketPrice` is null/missing** for a card. The card is skipped as "no price", isn't counted as a failure, and doesn't break the run. Pinned in Task 2 (`test_null_market_price_falls_through`) and Task 3 (`test_404_card_is_unpriced_not_failed`).
3. **The refresh runs twice on the same day.** The second run overwrites today's point; there's no duplicate and no error. Pinned in Task 3 (`test_refresh_twice_same_day_overwrites`).
4. **A missing or odd `range` parameter.** A missing one defaults to `1M`; an unknown one (including lowercase `1m`) returns 400. Pinned in Task 5 (`test_range_defaults_and_rejects_unknown`).
5. **The session expires while the page is open.** The chart's fetch gets a redirect or non-JSON response. The chart shows "Couldn't load prices" instead of throwing. Not unit-testable (JS); checked by hand in Task 6, Step 5.

---

## File structure

| File | Responsibility |
|---|---|
| `src/pokemanager/models.py` (modify) | add `CardHistory` |
| `src/pokemanager/config.py` (modify) | add `table_price_history` |
| `src/pokemanager/repos/tables.py` (modify) | `price_history` spec, `PriceHistoryRepo`, `PricesRepo.set_raw` / `get_many` |
| `src/pokemanager/catalog/pricing.py` (new) | parse/fetch a card's TCGplayer market price |
| `src/pokemanager/prices/__init__.py`, `prices/refresh.py` (new) | the daily refresh, independent of Lambda |
| `src/pokemanager/prices/sample.py` (new) | the deterministic backward random walk |
| `src/pokemanager/portfolio.py` (new) | series math, ranges, summary, set progress |
| `src/pokemanager/pipeline/handlers.py`, `pipeline/steps.py` (modify) | `refresh_prices_handler`; Deps knows the new table |
| `src/pokemanager/web/routes_charts.py` (new) | `/api/portfolio`, `/api/items/{id}/history` |
| `src/pokemanager/web/templates/_value_chart.html` (new) | the Chart.js component (markup + inline JS) |
| `collection.html`, `card.html`, `routes_collection.py`, `app.py` (modify) | header, chart, set progress, variant line |
| `scripts/seed.py` (modify) | refresh + sample history + Frank's 100 |
| `infra/stacks/pipeline.py` (modify) | refresh Lambda and schedule |
| `docs/runbook.md`, `CLAUDE.md` (modify) | Frank's 100 cards, how to re-pick, the refresh job |

---

### Task 1: Price history storage and config

**Files:**
- Modify: `src/pokemanager/models.py`, `src/pokemanager/config.py`, `src/pokemanager/repos/tables.py`, `src/pokemanager/pipeline/steps.py` (`Deps.from_env` names), `tests/config_env.py`, `tests/fakes.py` (`test_settings`), `tests/conftest.py` (`repos` fixture names)
- Test: `tests/repos/test_price_history.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `CardHistory(card_id: str, points: dict[str, int], sample_until: str | None = None, variant: str | None = None)`, a frozen dataclass.
  - `Settings.table_price_history: str`, required, placed after `table_sessions`.
  - `TABLE_SPECS["price_history"] = ("card_id", None, {}, None)`; `build_repos(...).price_history`.
  - `PriceHistoryRepo`:
    - `get(card_id) -> CardHistory | None`
    - `get_many(card_ids: Iterable[str]) -> dict[str, CardHistory]` (missing ids absent)
    - `put_point(card_id, day: str, cents: int, variant: str | None = None) -> None`
    - `put_sample(card_id, points: dict[str, int], sample_until: str) -> None`
  - `PricesRepo`:
    - `set_raw(card_id, raw_cents: int) -> None` (creates the item with `psa_cents={}` if absent, never changes an existing `psa_cents`)
    - `get_many(card_ids) -> dict[str, CardPrices]`

*(My call: `CardHistory` gains `variant`. Spec 5.10 needs a Variant line on the card page, and the spec's model has nowhere to store it.)*

- [ ] **Step 1: Write the failing tests** in `tests/repos/test_price_history.py` (use the `repos` fixture):

```python
def test_put_point_creates_then_adds_keys(repos):
    repos.price_history.put_point("c1", "2026-11-28", 1000, "holofoil")
    repos.price_history.put_point("c1", "2026-11-29", 1100, "holofoil")
    h = repos.price_history.get("c1")
    assert h.points == {"2026-11-28": 1000, "2026-11-29": 1100} and h.variant == "holofoil" and h.sample_until is None

def test_put_sample_never_overwrites_real_points(repos):
    repos.price_history.put_point("c1", "2026-11-29", 1100)
    repos.price_history.put_sample("c1", {"2026-11-27": 900, "2026-11-28": 950, "2026-11-29": 1}, "2026-11-28")
    h = repos.price_history.get("c1")
    assert h.points == {"2026-11-27": 900, "2026-11-28": 950, "2026-11-29": 1100} and h.sample_until == "2026-11-28"

def test_put_sample_rerun_replaces_old_sample_keeps_real(repos):
    repos.price_history.put_sample("c1", {"2026-11-27": 900}, "2026-11-27")
    repos.price_history.put_point("c1", "2026-11-28", 1000)
    repos.price_history.put_sample("c1", {"2026-11-27": 905}, "2026-11-27")
    assert repos.price_history.get("c1").points == {"2026-11-27": 905, "2026-11-28": 1000}

def test_get_many_batches_over_100(repos):
    for i in range(130):
        repos.price_history.put_point(f"c{i}", "2026-11-29", i + 1)
    got = repos.price_history.get_many([f"c{i}" for i in range(130)] + ["missing"])
    assert len(got) == 130 and got["c129"].points == {"2026-11-29": 130}

def test_set_raw_preserves_psa_and_creates_missing(repos):
    from pokemanager.models import CardPrices
    repos.prices.put(CardPrices("a", 100, {9: 30000}))
    repos.prices.set_raw("a", 27800)
    repos.prices.set_raw("b", 50)
    assert repos.prices.get("a") == CardPrices("a", 27800, {9: 30000})
    assert repos.prices.get("b") == CardPrices("b", 50, {})
    assert set(repos.prices.get_many(["a", "b", "zz"])) == {"a", "b"}
```

Also add `"TABLE_PRICE_HISTORY": "price_history"` to `REQUIRED_ENV`. Add an assertion to the existing config test that `Settings.from_env().table_price_history == "price_history"`.

- [ ] **Step 2: Run, verify RED.** `.venv/bin/python -m pytest tests/repos/test_price_history.py tests/test_config.py -q`. Expected: failures on `price_history` / `table_price_history` attribute errors.

- [ ] **Step 3: Implement.**
  - **Model, config and specs:** add the model, the setting and the TABLE_SPECS entry.
  - **Wiring:** add `price_history` to the `build_repos` class map, to `Deps.from_env` names, to the `conftest.repos` names tuple and to `test_settings`.
  - **`put_point`:** DynamoDB can't `SET points.#d` when `points` doesn't exist, and can't combine that with `if_not_exists(points)` in one expression (overlapping paths). So:
    1. `SET points.#d = :c, variant = :v` with `ConditionExpression=attribute_exists(points)`;
    2. on `ConditionalCheckFailedException`, `SET points = :m, variant = :v` with `attribute_not_exists(points)`;
    3. if that also fails (a race), retry step 1 once.

    Only set `variant` when it's not None.
  - **`put_sample`:**
    1. read the item;
    2. take as real the existing points with date > existing `sample_until` (or all points if there's none);
    3. write `points = {d: c for d, c in sample.items() if d <= sample_until and d not in real} | real` and `sample_until`, keeping `variant`.
  - **`get_many` (both repos):** `batch_get_item` in chunks of 100, looping on `UnprocessedKeys`.
  - **`set_raw`:** `SET raw_cents = :r, psa_cents = if_not_exists(psa_cents, :empty)`.

- [ ] **Step 4: Run, verify GREEN, then the full suite.** `.venv/bin/python -m pytest -q`. Expected: all pass (105 + new).

- [ ] **Step 5: Commit.** `git commit -m "feat: price_history table, repo and raw-price updates"`

---

### Task 2: TCGdex market price

**Files:**
- Create: `src/pokemanager/catalog/pricing.py`
- Test: `tests/catalog/test_pricing.py`

**Interfaces:**
- Produces:
  - `VARIANT_ORDER = ("holofoil", "normal", "reverse-holofoil")`
  - `CARD_API = "https://api.tcgdex.net/v2/en/cards/{card_id}"`
  - `market_price(card_json: dict) -> tuple[int, str] | None`, returning (cents, variant)
  - `fetch_market_price(card_id: str, client: httpx.Client) -> tuple[int, str] | None`:
    - None on HTTP 404;
    - raises `httpx.HTTPError` on any other failure;
    - 10 s timeout.

- [ ] **Step 1: Write the failing tests:**

```python
TCG = {"unit": "USD", "updated": "2026-11-29T16:33:46.964Z",
       "holofoil": {"marketPrice": 281.26, "lowPrice": 240}, "normal": {"marketPrice": 1.0}}

def test_prefers_holofoil():
    assert market_price({"pricing": {"tcgplayer": TCG}}) == (28126, "holofoil")

def test_falls_back_to_normal_then_reverse():
    assert market_price({"pricing": {"tcgplayer": {"normal": {"marketPrice": 0.25}}}}) == (25, "normal")
    assert market_price({"pricing": {"tcgplayer": {"reverse-holofoil": {"marketPrice": 3.5}}}}) == (350, "reverse-holofoil")

def test_null_market_price_falls_through():
    tcg = {"holofoil": {"marketPrice": None}, "normal": {"marketPrice": 0.12}}
    assert market_price({"pricing": {"tcgplayer": tcg}}) == (12, "normal")

def test_no_pricing_is_none():
    assert market_price({}) is None and market_price({"pricing": {"tcgplayer": None}}) is None

def test_fetch_404_is_none_and_hits_card_url():
    seen = []
    def h(req):
        seen.append(str(req.url)); return httpx.Response(404)
    assert fetch_market_price("sv03.5-999", httpx.Client(transport=httpx.MockTransport(h))) is None
    assert seen == ["https://api.tcgdex.net/v2/en/cards/sv03.5-999"]
```

- [ ] **Step 2: Run, verify RED** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** `pricing.py`. A `marketPrice` that is None or ≤ 0 counts as absent.
- [ ] **Step 4: Run, verify GREEN.** `.venv/bin/python -m pytest tests/catalog -q`
- [ ] **Step 5: Commit.** `git commit -m "feat: parse TCGplayer market price from TCGdex"`

---

### Task 3: Daily refresh job (logic, handler, CDK)

**Files:**
- Create: `src/pokemanager/prices/__init__.py`, `src/pokemanager/prices/refresh.py`
- Modify: `src/pokemanager/pipeline/handlers.py`, `infra/stacks/pipeline.py`, `tests/infra/test_stacks.py` (the existing 3-function test now expects 4 commands; the refresh function is checked separately)
- Test: `tests/prices/__init__.py`, `tests/prices/test_refresh.py`, `tests/infra/test_stacks.py`

**Interfaces:**
- Consumes:
  - from Task 2: `fetch_market_price`;
  - from Task 1: `repos.catalog.all_cards()`, `repos.price_history.put_point`, `repos.prices.set_raw`.
- Produces:
  - `class RefreshError(Exception)`
  - `refresh_prices(repos, client: httpx.Client, today: str, concurrency: int = 8) -> dict` with keys `fetched` (cards attempted), `priced`, `unpriced`, `failed`.
    - Raises `RefreshError` when `failed == fetched > 0`.
    - Each card gets 1 retry on `httpx.HTTPError`.
  - `refresh_prices_handler(event, ctx) -> dict` in `pipeline/handlers.py`. It uses today's UTC date and logs only the counts.

- [ ] **Step 1: Write the failing tests** (`repos` fixture; put 3 catalog cards; httpx `MockTransport` keyed on the URL path):
  - `test_refresh_writes_point_and_raw_keeps_psa`: card A holofoil 281.26, with an existing `CardPrices("A", 100, {9: 30000})`. After `refresh_prices(repos, client, "2026-11-30")`:
    - A's history is `{"2026-11-30": 28126}` with variant `holofoil`;
    - `prices.get("A") == CardPrices("A", 28126, {9: 30000})`;
    - the counts equal `{"fetched": 3, "priced": ..., ...}` as set up.
  - `test_unpriced_card_is_skipped`: no `pricing` → no history item and no prices item; `unpriced == 1`.
  - `test_404_card_is_unpriced_not_failed`.
  - `test_one_failure_does_not_fail_run`: one card always returns 500. That card is `failed == 1` and the others are still written; the mock sees the failing URL exactly twice (1 retry).
  - `test_all_failures_raise`: every card returns 500 → `pytest.raises(RefreshError)`.
  - `test_refresh_twice_same_day_overwrites`: price 1.00 then 2.00 on the same `today` → points `{today: 200}`.
- [ ] **Step 2: Run, verify RED.**
- [ ] **Step 3: Implement** `refresh_prices` with `concurrent.futures.ThreadPoolExecutor(max_workers=concurrency)` sharing one `httpx.Client`; repo writes happen in the worker. Then add `refresh_prices_handler`: it builds `Deps.from_env()` (reuse the cached `_deps()`) and an `httpx.Client()`, and returns the counts.
- [ ] **Step 4: Run, verify GREEN.** `.venv/bin/python -m pytest tests/prices -q`
- [ ] **Step 5: Write the failing CDK tests** in `tests/infra/test_stacks.py`:
  - `test_daily_price_refresh_schedule`:
    - `templates.pipeline.has_resource_properties("AWS::Scheduler::Schedule", {"ScheduleExpression": "cron(0 6 * * ? *)", "FlexibleTimeWindow": {"Mode": "OFF"}})`.
    - The target ARN is the refresh function.
  - `test_refresh_function_sizing`: the function with command `pokemanager.pipeline.handlers.refresh_prices_handler` has `MemorySize == 512` and `Timeout == 300`.
  - `test_refresh_iam_only_three_tables`:
    - find the `AWS::IAM::Policy` whose `Roles` references the refresh function's role;
    - its `json.dumps` contains `"CatalogTable"`, `"PricesTable"` and `"PriceHistoryTable"`;
    - it contains none of `"UploadsTable"`, `"GradingTable"`, `"InventoryTable"`, `"SessionsTable"`, `"bedrock"`, `"Photos"`.
  - Update `test_three_pipeline_functions_with_handlers`: filter to the three photo-pipeline commands for the 1024/120 sizing check; the set of all commands now also includes `refresh_prices_handler`.
  - `test_web_role_can_read_price_history`: the web stack's policies JSON contains `"PriceHistoryTable"`. It passes once the table exists, because the web role already gets every table.
- [ ] **Step 6: Run, verify RED.** `.venv/bin/python -m pytest tests/infra -q`
- [ ] **Step 7: Implement in `PipelineStack`.**
  - **Refresh function:** `refresh = DockerImageFunction(self, "RefreshPrices", ...)` with the same image asset args and `cmd=[f"{HANDLERS}.refresh_prices_handler"]`, `memory_size=512`, `timeout=Duration.minutes(5)` and the same `env`.
  - **Grants:** `tables["catalog"].grant_read_data`; `tables["prices"]` and `tables["price_history"]` get `grant_read_write_data`. Don't use the `fn()` helper: it grants Bedrock, S3 and uploads.
  - **Schedule:** `scheduler.Schedule(self, "DailyPriceRefresh", schedule=scheduler.ScheduleExpression.cron(minute="0", hour="6"), target=scheduler_targets.LambdaInvoke(refresh), description="Record TCGplayer market prices daily")`.

  The pipeline env already includes `TABLE_PRICE_HISTORY` through its `tables` loop.
- [ ] **Step 8: Run, verify GREEN, then the full suite.** `.venv/bin/python -m pytest -q`
- [ ] **Step 9: Commit.** `git commit -m "feat: daily TCGdex price refresh (Lambda + EventBridge Scheduler)"`

---

### Task 4: Sample history and portfolio math

**Files:**
- Create: `src/pokemanager/prices/sample.py`, `src/pokemanager/portfolio.py`
- Test: `tests/prices/test_sample.py`, `tests/test_portfolio.py`

**Interfaces:**
- Consumes: `CardHistory`, `InventoryItem`, `CatalogCard`.
- Produces:
  - `sample_walk(card_id: str, anchor_cents: int, last_day: date, days: int) -> dict[str, int]`:
    - `days` keys, from `last_day - (days-1)` to `last_day`;
    - the value at `last_day == anchor_cents`;
    - every value ≥ 1;
    - deterministic, seeded with `random.Random(card_id)`.
  - In `portfolio.py`:
    - `RANGES = {"1W": 7, "1M": 30, "3M": 90, "1Y": 365, "All": None}`
    - `range_start(key: str, end: date, earliest: date | None) -> date`:
      - `end - timedelta(days=n)` for fixed ranges;
      - `All` → `earliest or end`;
      - unknown key → `ValueError`.
    - `price_on(points: dict[str, int], day: date) -> int | None`
    - `card_series(history: CardHistory | None, start: date, end: date) -> list[tuple[date, int | None]]`
    - `portfolio_series(items: list[InventoryItem], histories: dict[str, CardHistory], start: date, end: date) -> list[tuple[date, int]]`
    - `summarize(series) -> dict` with keys `start_cents`, `end_cents`, `change_cents`, `change_pct`, `day_change_cents` and `day_change_pct`:
      - start and end are the first and last non-None values;
      - a pct is None when its base is 0 or None;
      - pcts are floats rounded to 1 decimal place.
    - `set_progress(items: list[InventoryItem], cards: list[CatalogCard]) -> list[dict]`:
      - each dict is `{"set_id", "set_name", "owned", "total", "pct"}`, only for sets the user owns cards in;
      - `total` = the catalog cards in that set;
      - `owned` = distinct card_ids;
      - `pct` = int, rounded down.

The walk algorithm (the spec leaves volatility and drift to the builder): start at `anchor_cents` on `last_day` and step backwards. `prev = max(1, round(cur / exp(drift + vol * gauss(0, 1))))` with `vol = 0.02` and `drift = 0.0008`, so prices rise slightly over time going forward.

- [ ] **Step 1: Write the failing tests.**

`tests/prices/test_sample.py`:
```python
def test_walk_is_deterministic_and_ends_at_anchor():
    a = sample_walk("sv03.5-199", 28126, date(2026, 11, 29), 730)
    assert a == sample_walk("sv03.5-199", 28126, date(2026, 11, 29), 730)
    assert len(a) == 730 and a["2026-11-29"] == 28126 and min(a) == "2024-11-30"
    assert a != sample_walk("sv03.5-006", 28126, date(2026, 11, 29), 730)

def test_walk_never_below_one_cent():
    assert min(sample_walk("cheap", 1, date(2026, 11, 29), 730).values()) >= 1
```

`tests/test_portfolio.py` (use helper `H(points, sample_until=None)` and `item(card_id, added)`):
- `test_price_on_carries_forward_and_none_before_first`: points `{"2026-11-01": 100, "2026-11-05": 200}` → 11-03 → 100, 11-05 → 200, 11-30 → 200, 10-31 → None.
- `test_portfolio_counts_item_only_from_added_date`: A (100/day) added 11-01 and B (50) added 11-03, range 11-01..11-04 → `[100, 100, 150, 150]`.
- `test_days_before_first_item_are_zero`: items added 11-03, range from 11-01 → the first two values are 0.
- `test_portfolio_ignores_card_without_history`: an item whose card is absent from `histories` adds 0 and doesn't raise.
- `test_summarize_change_and_day_change`: values `[0, 100, 120, 110]` → start 0, end 110, change 110, `change_pct is None`, day change −10, `day_change_pct == -8.3`.
- `test_summarize_card_series_skips_none`: `[None, 200, 250]` → start 200, change 50, pct 25.0.
- `test_range_lengths`: for each fixed key, `(end - range_start(k, end, None)).days == n`; `range_start("All", end, date(2025, 1, 1)) == date(2025, 1, 1)`; `range_start("All", end, None) == end`; `pytest.raises(ValueError)` on `"1m"`.
- `test_set_progress_counts_distinct_cards`: a set with 207 catalog cards, items for 3 distinct cards plus 1 duplicate → `owned 3, total 207, pct 1`.

- [ ] **Step 2: Run, verify RED.**
- [ ] **Step 3: Implement** `sample.py` and `portfolio.py`. `price_on` uses `bisect` over sorted keys. `portfolio_series` precomputes each item's sorted keys once (100 items × 730 days must stay well under 100 ms).
- [ ] **Step 4: Run, verify GREEN.** `.venv/bin/python -m pytest tests/prices tests/test_portfolio.py -q`
- [ ] **Step 5: Commit.** `git commit -m "feat: sample price walk and portfolio series math"`

---

### Task 5: Chart JSON endpoints

**Files:**
- Create: `src/pokemanager/web/routes_charts.py`
- Modify: `src/pokemanager/web/app.py` (include the router)
- Test: `tests/web/test_charts.py`

**Interfaces:**
- Consumes:
  - from Task 4: `RANGES`, `range_start`, `card_series`, `portfolio_series` and `summarize`;
  - from Task 1: `repos.price_history.get_many`/`get`.
- Produces:
  - `today() -> date` (module-level, UTC; tests monkeypatch `routes_charts.today`).
  - `GET /api/portfolio?range=1M` → `{"range", "points": [{"date", "cents"}], "sample_until", **summarize(...)}`:
    - `sample_until` is the max over the involved cards, or None;
    - a user with no items → `points == []` and every summary value None.
  - `GET /api/items/{item_id}/history?range=1M` → the same shape for the item's card, plus `"variant"`:
    - 404 if the item isn't the user's;
    - `cents` may be null.
  - Both: `range` defaults to `"1M"`; an unknown range → 400 `{"detail": "unknown range"}`.

- [ ] **Step 1: Write the failing tests.** Use the existing `client`/`deps` fixtures and monkeypatch `today` to `date(2026, 11, 30)`. Seed `repos.price_history` with daily points for `sv03.5-199` and `sample_until="2026-11-28"`, and give the logged-in user an item added `2026-11-01T12:00:00Z`.
  - `test_portfolio_shape_and_values`: `range=1W` → 8 points; first date `2026-11-23`; last `cents` equals that day's point; `sample_until == "2026-11-28"`; all summary keys present.
  - `test_range_defaults_and_rejects_unknown`: no `range` → `"range": "1M"`, 31 points; `range=1m` → 400; `range=5Y` → 400.
  - `test_portfolio_empty_collection`: a user with no items → `points == []`, `end_cents is None`.
  - `test_item_history_other_user_404`: an item stored under another `user_sub` → 404.
  - `test_item_history_without_prices_is_empty_not_error`: an item for `sv03.5-025` (no history) → 200, every `cents` None, `end_cents` None.
  - `test_item_history_all_starts_at_first_point`: `range=All` → the first date equals the earliest history key.
- [ ] **Step 2: Run, verify RED.**
- [ ] **Step 3: Implement** the router.
  - **Portfolio All:** `earliest` = the min of the items' `added_at[:10]`.
  - **Item All:** `earliest` = the min history key.
  - **Errors:** `HTTPException(400, "unknown range")`.
  - **Auth:** use `Depends(current_user)` like the other routes.
- [ ] **Step 4: Run, verify GREEN, then the full suite.**
- [ ] **Step 5: Commit.** `git commit -m "feat: portfolio and card history JSON endpoints"`

---

### Task 6: Chart UI, set progress, variant line

**Files:**
- Create: `src/pokemanager/web/templates/_value_chart.html`
- Modify: `src/pokemanager/web/routes_collection.py`, `templates/collection.html`, `templates/card.html`, `templates/base.html` (only `.chart`/`.progress` CSS plus `.good`/`.bad` reuse; nav unchanged, it already has room)
- Test: `tests/web/test_collection.py`, `tests/web/test_card.py`

**Interfaces:**
- Consumes: Task 4 `set_progress`, Task 1 `prices.get_many`, `price_history.get`, Task 5 endpoints.
- Produces: `_value_chart.html` expects the Jinja vars `chart_url` (the endpoint path without `?range`), `chart_id` and `chart_height` (px).

Behaviour of the component (the inline `<script>` loads Chart.js once, guarded by `window.Chart`):
- **Layout:** a value line (big number + "▲/▼ $x (y%) past <range>" + "Today ▲/▼ …"), then the range buttons `1W 1M 3M 1Y All` (1M selected), the `<canvas>` and the caption `<p class="muted" hidden>`.
- **Range buttons:** a click fetches `chart_url + "?range=" + key` with `credentials: "same-origin"`, then redraws (destroy and recreate the chart).
- **Line:** green `#1f8a4c` when `change_cents >= 0`, otherwise red `#b3261e`. Filled with the same colour at 10% alpha.
- **Sample points:** the `segment.borderDash` callback returns `[4,4]` and a lighter colour for segments whose end date is ≤ `sample_until`. The caption reads "Prices before <Mon D, YYYY> are sample data.", using the day after `sample_until` via `toLocaleDateString("en-US", {month: "short", day: "numeric", year: "numeric", timeZone: "UTC"})`. The caption is shown only if a point ≤ `sample_until` is in range.
- **Axes and tooltip:** category x axis of the date strings, with `maxTicksLimit: 6`. Tooltip label `$1,234.56`. `spanGaps: true`.
- **Empty and error states:** all `cents` null → replace the canvas with "No price history yet". A non-OK response or a JSON parse error → "Couldn't load prices".

The route and template changes:
- **Collection route:**
  - build `cards = {c.card_id: c for c in repos.catalog.all_cards()}` once;
  - use `prices.get_many` for the raw values;
  - pass `progress = set_progress(items, list(cards.values()))`;
  - keep `total_cents`.
- **Collection template:** if there are rows, the header shows `total_cents | money` as the big value. Then the chart component (`chart_url="/api/portfolio"`, height 260), then one progress line per set ("<b>37 / 207</b> collected · 18%", with a `<div class="progress"><span style="width:18%">`), then the grid. Tiles keep `#local_id` (already present).
- **Card page:** a smaller chart (`chart_url="/api/items/<id>/history"`, height 180) above the grade panel, plus the line `Variant: <variant>`. Variant labels: `holofoil` → "Holofoil", `normal` → "Normal", `reverse-holofoil` → "Reverse holo". Show the line only when the history has a variant.

- [ ] **Step 1: Write the failing tests.**
  - `test_collection_has_chart_and_set_progress` (catalog has 3 cards in set 151; the user owns 2 distinct cards):
    - the response contains `id="chart-portfolio"`, `chart.js@4.4.1`, `/api/portfolio` and `2 / 3 collected`;
    - the range buttons appear as `data-range="1M"` with class `selected`.
  - `test_collection_empty_has_no_chart`: "No cards yet" is present and `chart-portfolio` is absent.
  - `test_card_page_shows_variant_and_chart` (history with variant `holofoil`): the response contains `Variant: Holofoil` and `/api/items/<id>/history`.
  - `test_card_page_without_history_has_no_variant_line`.
- [ ] **Step 2: Run, verify RED.** `.venv/bin/python -m pytest tests/web -q`
- [ ] **Step 3: Implement** the component, the templates and the route changes.
- [ ] **Step 4: Run, verify GREEN, then the full suite and lint.** `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests infra`
- [ ] **Step 5: Check by hand in a browser.** Run the app locally against moto-free fakes: the scratchpad's `e2e_web.py` pattern, or `uvicorn` with a small seeded in-memory setup. Check:
  - the buttons switch ranges;
  - the dashed sample segment and caption appear and disappear correctly;
  - green/red;
  - "No price history yet";
  - after deleting the session cookie, a range click shows "Couldn't load prices".

  If no browser tool is available, record this in the ledger as `Ruling:` and do it after deploy (Task 8).
- [ ] **Step 6: Commit.** `git commit -m "feat: value chart, set progress and variant on collection and card pages"`

---

### Task 7: Seed price history and Frank's 100 cards

**Files:**
- Modify: `scripts/seed.py`, `docs/runbook.md`, `CLAUDE.md` (status line: Plan 1b)
- Test: `tests/scripts/test_seed.py`

**Interfaces:**
- Consumes:
  - from Task 3: `refresh_prices`;
  - from Task 4: `sample_walk`;
  - from Task 1: the repos (`price_history`, `prices`, `inventory`).
- Produces:
  - `seed(sets, env, today: date | None = None, history_days: int = 730) -> dict`, with new count keys `priced`, `history`, `frank_items`.
  - `seed_history(repos, today: date, days: int) -> int` (cards given a sample).
  - `seed_frank(repos, frank_sub: str, today: date) -> int` (items created this run).
  - `FRANK_COUNT = 100`, `FRANK_TOP = 10`, `FRANK_SPREAD_DAYS = 700`.
  - CLI `--history-days` (default 730).

Order inside `seed`:
1. catalog;
2. placeholder prices (`prices.put`, as today);
3. users;
4. Bob's JSON items;
5. `refresh_prices(env.repos, env.http, today.isoformat())`, wrapped so that `RefreshError` is reported as `priced: 0` rather than aborting the seed;
6. `seed_history`;
7. `seed_frank`.

**`seed_history`**, for each history from `price_history.get_many(all catalog ids)`:
1. `real` = the points with date > `sample_until` (or all points if `sample_until` is None);
2. skip the card if `real` is empty;
3. `anchor_day` = min(real);
4. `last_day = sample_until or (anchor_day - 1 day)`;
5. `put_sample(card_id, sample_walk(card_id, real[anchor_day], last_day, days), last_day.isoformat())`.

**`seed_frank`**:
- If `inventory.list(frank_sub)` has any `item_id` starting with `seed-frank-`, return 0.
- Otherwise:
  1. `priced` = cards with a point on `today`, sorted by (−cents, card_id);
  2. take the top 10 plus `random.Random("frank").sample(rest_sorted_by_card_id, min(90, len(rest)))`;
  3. dates: `rng.randrange(0, 700)` days before today, at `"T12:00:00Z"`;
  4. ids `seed-frank-001`… in date order;
  5. `front_key=None`, `back_key=None`.

- [ ] **Step 1: Write the failing tests.** Build a `BIG_SET` fixture of 120 cards (`sv03.5-001`…`120`, the last 10 with no `pricing`). Its MockTransport serves `/v2/en/sets/sv03.5` → the set JSON and `/v2/en/cards/{id}` → `{"pricing": {"tcgplayer": {"normal": {"marketPrice": price}}}}`. `price` is a function of the id and a mutable `multiplier`, so a later run sees different prices.
  - `test_frank_gets_100_items_with_top_10`:
    - after `seed(["sv03.5"], env, today=date(2026, 11, 30), history_days=30)`, Frank has exactly 100 items, all `seed-frank-*`, with `front_key None`;
    - the 10 highest-priced card ids are all among them;
    - every `added_at[:10]` is ≥ `2025-01-04` (700 days before) and ≤ `2026-11-30`.
  - `test_rerun_later_day_keeps_frank_items`: seed on 11-30, then change `multiplier` and seed on 12-03. Frank's `[(i.item_id, i.card_id, i.added_at) ...]` is identical, and `counts["frank_items"] == 0`.
  - `test_history_seeded_and_rerun_keeps_real_and_sample`:
    1. after the first run, `sv03.5-001` has 30 sample points ending 11-29, `sample_until == "2026-11-29"`, and a real point on 11-30 equal to its refreshed price, and the 11-29 sample value equals the 11-30 real value;
    2. after a second run on 12-01 with a different multiplier, `sample_until` is still `"2026-11-29"`;
    3. the sample points are unchanged;
    4. both real points (11-30 and 12-01) are present.
  - `test_unpriced_cards_have_no_history`: `sv03.5-111` → `price_history.get` is None.
  - Keep `test_seed_is_idempotent` passing unchanged. Its SET_FIXTURE mock returns set JSON for card URLs (no `pricing`), so no card is priced and its `inventory.list("sub-frank") == []` assertion still holds ("no priced cards → no Frank items").
- [ ] **Step 2: Run, verify RED.** `.venv/bin/python -m pytest tests/scripts -q`
- [ ] **Step 3: Implement.**
  - Add `"price_history"` to both `names` lists in `main()`. The stack output key is `TablePrice_History`, from `name.title()`, so the existing f-string works.
  - Add `--history-days` and pass `today=None` (meaning `datetime.now(UTC).date()`).
  - Print the new counts.
- [ ] **Step 4: Run, verify GREEN, then the full suite and lint.**
- [ ] **Step 5: Update the docs.**
  - Runbook:
    - users table: Frank becomes "100 seeded cards plus your live uploads";
    - a "Re-pick Frank's cards" snippet: delete his `seed-frank-*` items with the AWS CLI (query `user_sub = <frank sub>`, `begins_with(item_id, "seed-frank-")`, then `delete-item` each) and re-run the seed;
    - "Operate": the `RefreshPrices` Lambda and the `DailyPriceRefresh` schedule (06:00 UTC), plus how to run it now (`aws lambda invoke --function-name <RefreshPrices name> /dev/stdout`);
    - the five stacks table: note the refresh job under Pipeline and the `price_history` table under Data;
    - the test count.
  - `CLAUDE.md`: mention Plan 1b in Project status.
- [ ] **Step 6: Commit.** `git commit -m "feat: seed sample price history, real first point, and Frank's 100 cards"`

---

### Task 8: Deploy and verify

**Files:** none new. Use the scratchpad for scripts.

Deploying changes shared AWS state, but the author already runs this stack for the demo. Plan 1's deploy used the same commands. A deploy is in scope; a destroy is not.

- [ ] **Step 1: Check the diff.** `set -a; source .env; set +a; cdk diff -c budget_email=<email> 2>&1 | tail -60`. Expected:
  - Data adds `PriceHistoryTable` and its output;
  - Pipeline adds `RefreshPrices`, its role/policy and the `AWS::Scheduler::Schedule`;
  - Web changes only its environment/policy and image;
  - **no replacement of an existing table** (look for `[-]`/`replace` on a `*Table`; if you see one, stop and ask).
- [ ] **Step 2: Deploy.** `cdk deploy --all -c budget_email=<email> --require-approval never`. Expected: all stacks `UPDATE_COMPLETE`.
- [ ] **Step 3: Seed.** `DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --sets sv03.5 --env-from-stack`. Expected: `priced` > 150, `history` ≈ `priced`, `frank_items 100`.
- [ ] **Step 4: Invoke the Lambda once.** Expected: counts JSON with `failed` ≈ 0. Check CloudWatch for a log line with counts only.
- [ ] **Step 5: Check through CloudFront** with the scratchpad `e2e_web.py` pattern, signed in as Frank:
  - `/` shows a total and `/ 207 collected`;
  - `/api/portfolio?range=All` has about 700 points, a climbing staircase, and `sample_until` = yesterday;
  - `/api/items/<id>/history?range=1M` shows the variant.

  Also do the Task 6 Step 5 browser checks if they were deferred.
- [ ] **Step 6:** No commit unless docs changed. Record the results in the ledger.

---

## Self-review notes
- **Spec coverage:**

  | Spec section | Task |
  |---|---|
  | 5.1 | 2, 3 (raw_cents), 7 |
  | 5.2 | 1 |
  | 5.3 | 4, 7 |
  | 5.4 | 3 |
  | 5.5 | 4 |
  | 5.6 | 5 |
  | 5.7 | 6 |
  | 5.8 | 7 |
  | 5.9 | 1, 3 |
  | 5.10 | 6 |
  | §6 tests | distributed as listed |
  | §7 | nothing to build (the nav is unchanged and has room) |
- **Calls I made beyond the spec:**
  - `CardHistory.variant`;
  - the refresh runs *before* the sample in the seed. The spec says after; the result is the same and it gives the anchor point;
  - `range_start` = end − n days, so `1W` has 8 points;
  - the summary uses the first and last non-None values;
  - a seed-time `RefreshError` doesn't abort the seed.
