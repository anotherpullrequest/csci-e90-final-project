# Collection value chart: design

An add-on to PokeManager layers 1–2 (Plan 1, already deployed). It is built as a small separate plan ("Plan 1b") before the Plan 2 assistant work.

Parent spec: `docs/superpowers/specs/2026-11-27-pokemanager-design.md`. Status: draft for approval, 2026-11-28.

## 1. Intent

The author wants the collection to read like a **stock portfolio**:
- a big current value, with how much it changed;
- a line chart of the whole collection's value over time, with selectable time frames;
- the same chart for a single card.

It makes the demo feel like a real product. It also adds AWS work: a scheduled job that records real market prices every day.

The author also asked for about **100 cards in Frank's collection**, so the portfolio chart has something substantial to show.

## 2. Goals, non-goals, anti-goals

**Goals**
1. **Collection page:** current total value, change over the selected range in $ and %, today's change, and a line chart with range buttons **1W · 1M · 3M · 1Y · All**.
2. **Card page:** the same chart and ranges for that card's market price.
3. **Real prices from now on:** a daily job records each catalog card's TCGplayer market price (USD) from TCGdex, and also updates the card's current raw price.
4. **Seeded past:** about 2 years of believable daily sample prices for every priced catalog card, ending at the card's real price. These are clearly labeled as sample data on the chart.
5. **Frank has 100 seeded cards**, bought at different dates over the past two years, so his line steps up the way a real collection grows.

**Non-goals**
- Intraday or 24-hour charts. TCGdex prices update about once a day, so a 24-hour chart would be one or two points. The author's "now" is covered by the current value plus today's change.
- Graded (PSA) price history. There's no free source for it.
- Currencies other than USD, quantities per item (each item is one physical card), realized gains or selling, and live updates or websockets.

**Anti-goals**
- **Sample data passing as real.** Anywhere sample points appear, the chart must mark them, with a caption naming the cut-over date.
- **A portfolio line that counts cards before you owned them.** Each card contributes only from the date it was added.
- **A chart that breaks the page** when price data is missing. Show "No price history yet" instead.

## 3. Constraints
- **This is a demo site for the course, not a real product.** Generated sample data is fine as long as it's labeled. There are no real money, real users or SLAs, and nothing gets hardened beyond what the demo and the course need.
- Plan 1's constraints still apply:
  - integer cents;
  - CDK only;
  - `cdk deploy --all` and `cdk destroy --all` must both work;
  - no secrets in logs;
  - every per-user lookup keyed by `user_sub`;
  - another user's item returns 404.
- The browser chart library is loaded by exact pinned version from an allowed CDN (cdnjs or jsdelivr), like htmx today. No build step.
- TCGdex is a free public API. The daily job must be polite: limited concurrency, one run per day.

## 4. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. Chart.js in the browser**, fed by a small JSON endpoint | Range buttons redraw instantly, with hover tooltips and green/red styling. Close to a stock app with little code. The drawing isn't covered by Python tests, but the series math is. | **Chosen by the author** |
| B. TradingView Lightweight Charts | The most finance-like (crosshair, axis price label). Its licence requires a TradingView logo or link on the chart, and styling it takes more work. | Not chosen |
| C. Server-drawn SVG swapped in by htmx | No library and fully testable HTML. No hover or crosshair, so it feels like a report. | Not chosen |

**History data:** the author chose **seeded sample history plus real data from now on**. The alternatives were real data only, which would be nearly flat at demo time, or all-simulated data.

## 5. Design

### 5.1 Prices (source of truth)
- **Market price:** the TCGdex card endpoint `GET https://api.tcgdex.net/v2/en/cards/{card_id}` → `pricing.tcgplayer`.
  - Use the `marketPrice` of the first variant present, in this order: `holofoil`, `normal`, `reverse-holofoil`. Convert it to integer cents.
  - *(My call: a card has no "owned variant" field yet, and holofoil is the collectible version of most cards worth charting.)*
  - A card with no TCGplayer price gets no history and no raw price.
- **Raw price:** the daily job and the seed update **`prices.raw_cents`** for every card with a market price, so collection totals become real.
  - **`psa_cents` is never touched.** The 5 placeholder graded prices in `data/seed/prices.json` stay, and the author replaces them once the demo cards are chosen.
  - **Consequence:** for those 5 cards, the worth-it math now compares a *real* raw price with *placeholder* graded prices. For example, Charizard ex 199 now has a raw price of about $278 against a placeholder PSA 9 of $300, so it's no longer "worth grading". This is expected until the author enters real PSA values. *(My call; flagged for the author.)*
  - Cards with no graded prices keep today's rule: a missing grade price counts as raw, so grading is never "worth it" on them.

### 5.2 Price history storage
- **New DynamoDB table `price_history`:** partition key `card_id`, one item per card. *(My call: one item per card makes the portfolio query a single `BatchGetItem` for up to 100 cards, instead of 100 queries over thousands of rows.)*
  - `points`: a map from `"YYYY-MM-DD"` to integer cents. About 2 years of daily points is roughly 10 KB, well under the 400 KB item limit.
  - `sample_until`: `"YYYY-MM-DD"`, the last date that holds sample data, or absent if the card has none.
- **Repo `PriceHistoryRepo`:**
  - `get_many(card_ids) -> dict[str, CardHistory]`;
  - `get(card_id)`;
  - `put_point(card_id, date, cents)`, which sets one map key so the job can re-run safely;
  - `put_sample(card_id, points, sample_until)`, which writes sample points but **never overwrites a date that already holds a real point**.
- **Model `CardHistory(card_id, points: dict[str, int], sample_until: str | None)`.**

### 5.3 Seeded sample history
- `scripts/seed.py --history-days 730` (default 730) generates sample history for every catalog card with a market price.
- **Generator:** a deterministic geometric random walk seeded by `card_id`, with daily volatility around 2% and a slight drift. It is walked *backwards* from the card's real price on the seed day, so the series ends exactly where the real data begins.
  - Prices are floored at 1 cent.
  - The volatility and drift values are the builder's call.
  - `sample_until` = the day before the seed day. The seed day itself holds the first real point.
- **Re-running the seed is safe:** existing real points are kept.
  - If a card already has `sample_until`, it is kept, and the walk is anchored on the card's **earliest real point** rather than today's price. A re-run on a later day then regenerates the same sample, which still joins the real data with no jump. *(My call, after the builder check.)*
  - Only a card with no history yet is anchored on today's price, with `sample_until` = yesterday.

### 5.4 Daily price refresh (AWS)
- **EventBridge Scheduler** (CDK `aws_scheduler`) runs a schedule at `cron(0 6 * * ? *)` UTC that invokes a new Lambda, `refresh_prices_handler`, built from the same pipeline image as the other Lambdas.
- **The Lambda:**
  - lists the catalog;
  - fetches each card from TCGdex with up to 8 concurrent requests, a 10 s timeout and 1 retry;
  - writes `put_point(card_id, today_utc, cents)` and updates `prices.raw_cents`;
  - logs counts (fetched, priced, failed) only.
- **Failures:** one failed card doesn't fail the run, but a run where every card fails raises an error.
- **Sizing:** timeout 5 minutes, memory 512 MB.
- **IAM:**
  - catalog: read;
  - prices: read/write;
  - price_history: read/write;
  - nothing else.
- The Lambda is not in a VPC, so it has internet access.
- **The seed script runs the same refresh once** after generating sample history, so the deploy day gets its real point right away.

### 5.5 Portfolio series (tested Python, `pokemanager/portfolio.py`)
- **Price on a day:** `price_on(history, day)` is the latest point on or before `day` (carry forward). Before the first point, there is no price.
- **Card series:** `card_series(history, start, end) -> list[(day, cents | None)]`, one entry per day.
- **Portfolio series:** `portfolio_series(items, histories, start, end) -> list[(day, cents)]`.
  - Each day's value is the sum, over items whose `added_at` date is on or before that day, of `price_on(card, day)`.
  - Items with no price on that day add 0.
  - Days before the first owned item have value 0.
- **Ranges:**
  - `1W` = 7 days, `1M` = 30, `3M` = 90, `1Y` = 365;
  - `All` = from the earliest `added_at` in the collection, or the earliest history point for a single card, up to today;
  - every range ends **today (UTC)**, and points are daily (at most about 730).
- **Summary:** `start_cents`, `end_cents`, `change_cents = end − start` and `change_pct` (None when start is 0), plus today vs yesterday as `day_change_cents` and `day_change_pct`.
- **Changes are market moves only** *(amended 2026-11-30, after the live demo showed "All +574,040%")*: buying a card raises the value but isn't a gain. For each card added after the range's first day, its value on the day it was added is subtracted from `change_cents`, and `change_pct` is taken over (start value + those additions). Today's change works the same way, so a card uploaded today doesn't show as today's gain. `start_cents` and `end_cents` stay the plain series values.
- **The headline follows the line** *(amended 2026-12-06, after the 3M view showed a rising line under a red "−7.7%")*: the chart's big change and "today" use `total_change_cents` / `total_change_pct` and `day_total_change_cents` / `day_total_change_pct`, the plain moves of the series, so their colour and the line's always agree. The market move (`change_*`) is kept and shown on a second line, "Market move ▼ … · cards added +…", only when `added_cents` (the contributions in the range) is non-zero.
- **Header value:** the collection page's big current value is `end_cents` of the series. That is today's prices for the cards owned today, so it matches the existing "Total raw value".

### 5.6 Endpoints
- **`GET /api/portfolio?range=1M[&filter=set:<id>|series:<id>]`** *(filter added 2026-12-06)*: with the collection page's dropdown value the chart covers only the owned cards in that set or series, and `scope` names it ("151 only", "Scarlet & Violet series only"); without it, or with an unknown id, the whole collection and `scope: null`. A scope whose cards have no price history answers like an empty collection. → `{"range", "points": [{"date", "cents"}], "sample_until", "scope", "start_cents", "end_cents", "change_cents", "change_pct", "day_change_cents", "day_change_pct", "added_cents", "total_change_cents", "total_change_pct", "day_total_change_cents", "day_total_change_pct"}`.
  - The data is the current user's collection. `sample_until` is the latest `sample_until` across the cards involved.
  - An unknown range returns 400. A user with no cards gets empty `points`.
- **`GET /api/items/{item_id}/history?range=1M`** → the same shape, for that item's card.
  - It returns 404 if the item isn't the user's. Price history isn't secret, but going through the user's item keeps the "only your own items" rule simple.

### 5.7 UI
```
Collection page
┌──────────────────────────────────────────────────────────────┐
│ My collection                                                │
│ $1,284.50                                                    │
│ ▲ $112.30 (9.6%) past 1M      Today ▼ $3.10 (0.2%)           │
│ [1W] [1M] [3M] [1Y] [All]                                    │
│  ╭─────────────────────────────────────────────╮             │
│  │ ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄╱‾‾╲__╱‾‾‾‾‾‾‾  │ ← filled line│
│  ╰─────────────────────────────────────────────╯             │
│  Prices before Nov 28, 2026 are sample data.                 │
│ [card grid as today]                                         │
└──────────────────────────────────────────────────────────────┘
```
- **Chart.js**, pinned exactly (for example `chart.js@4.4.1` from cdnjs or jsdelivr), drawn as a filled line chart with date labels on the x axis (category scale, so no date adapter is needed).
- **Tooltip:** the date and the value in dollars.
- **Colour:** the line is green when `change_cents ≥ 0` and red otherwise.
- **Range buttons:** they re-fetch the JSON and redraw without reloading. The selected button is highlighted, and the default range is **1M**.
- **Sample data:** sample points (dates ≤ `sample_until`) are drawn dashed and lighter, and a caption below the chart names the cut-over date. The caption is hidden when the range has no sample points.
- **Card page:** the same component, smaller, placed above the grade panel. The header shows the card's current market price and its change.
- **Empty states:** "No price history yet" when every point is missing, and nothing at all for a user with no cards (the existing "No cards yet" panel).

### 5.8 Seed changes (Frank's 100 cards)
- **Frank gets 100 seeded items** (`seed-frank-001`…`100`), picked deterministically from the seeded sets' cards that have a market price:
  - the **10 most valuable**, plus **90 random** others (fixed seed);
  - `added_at` dates spread across the last 700 days, so the portfolio line climbs in steps;
  - `front_key = None`, so tiles use the catalog image.

  *(My call on the mix: a few big cards make the chart interesting, and random commons keep it realistic.)*
- **The first run picks; later runs leave them alone.** If any `seed-frank-*` item already exists, the seed doesn't re-pick or re-date Frank's cards. *(My call, after the builder check: market prices and "the last 700 days" both move from day to day, so a re-run that re-picked would quietly swap cards under existing item ids.)* To get a fresh pick, delete Frank's `seed-frank-*` items first. The runbook will say how.
- **Frank's live uploads** (scene 1) still add to his collection on top of these.
- **Bob keeps his 2 seeded cards** from `collections.json`. The 100 are generated in code rather than listed in the JSON.
- **The runbook's users table changes:** Frank becomes "100 cards plus your live uploads".

### 5.9 Infra and config
- `TABLE_SPECS` gains `price_history` (`card_id` HASH).
- `Settings` gains `table_price_history`, which is required. It's passed to the pipeline Lambdas, the refresh Lambda and the web container.
- `PipelineStack` adds the refresh Lambda and the Scheduler schedule.
- The web task role gets read access to `price_history`.

### 5.10 Look and feel (inspiration)
The author pointed at tcgcollector.com and pkmn.gg. tcgcollector.com refuses automated fetches, so only pkmn.gg was checked (set and card pages, logged out). Its price charts load client-side and weren't visible. Patterns worth borrowing, as small touches within this plan:
- **Set progress on the collection page:** "**37 / 207 collected · 18%**" for the 151 set, with a thin progress bar. It's cheap to compute from the catalog and inventory, and it reads well in a demo.
- **Card tiles:** the image, the name, the "**#199**" collector number, and the current value. Tiles stay as they are today, plus the number.
- **Card page:** a "Variant" line, showing which TCGplayer price variant the chart uses (holofoil, normal or reverse holo).

Not borrowed for now: grid, table and binder view toggles; private notes; quantities.

## 6. Tests (the builder writes these; listed so nothing is missed)
- **Series math:**
  - carry-forward;
  - item added mid-range;
  - days before the first item are 0;
  - missing price adds 0;
  - change and change_pct (start 0 → None);
  - day change;
  - every range length;
  - `All` start date.
- **Sample generator:** deterministic for the same card id, ends exactly at the given price, never ≤ 0, length = days.
- **Repo:** `put_sample` never overwrites real points; `get_many` with more than 100 ids, or batched.
- **Refresh:** variant preference; a card with no price is skipped; one failure doesn't fail the run; all failures raise; `raw_cents` is updated and `psa_cents` preserved.
- **Seed:**
  - Frank gets exactly 100 items.
  - A re-run (even on a later day, with changed prices) leaves his existing `seed-frank-*` items unchanged.
  - A re-run doesn't wipe real points.
  - A re-run keeps `sample_until` and the sample series.
- **Endpoints:** shape, 400 on a bad range, 404 on another user's item, an empty collection.
- **CDK:** Scheduler schedule with the cron expression; refresh Lambda IAM limited to the three tables; web role can read `price_history`.

## 7. Later (not this plan)
- **An "About this project" tab:** the project proposal, the architecture, website references (TCGdex, TCGplayer data via TCGdex, pkmn.gg, tcgcollector.com), and how Claude was used. The author will add it later. The nav should have room for one more tab.

## 8. Left to the builder
- The random-walk volatility and drift.
- Chart styling details and the exact Chart.js version (pinned, from an allowed CDN).
- Downsampling, if a range ever exceeds about 800 points (not needed now).
- Test for the set progress line: counts distinct catalog cards owned per set (duplicates count once).
