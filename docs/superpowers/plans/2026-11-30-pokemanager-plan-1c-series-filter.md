# Series Filter, Show Missing and Bigger Catalog (Plan 1c) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Group the collection by series → set with a filter and a "Show missing" switch, load all Scarlet & Violet sets plus Delta Reign and 30th Celebration, and give Frank 500 cards.

**Architecture:**
- The catalog cards gain series and release-date fields from TCGdex.
- A pure module (`web/collection_view.py`) turns items, catalog and prices into filter options and grouped tiles.
- The collection route reads `set` / `series` / `missing` query params.
- The seed gains `--series`, release-aware sample history, a 500-card Frank pick and `--repick-frank`.

**Tech Stack:** Python 3.12, FastAPI + Jinja, httpx, boto3 (moto in tests), AWS CDK.

**Spec:** `docs/superpowers/specs/2026-11-30-series-filter-missing-design.md`. Parent specs: `2026-11-28-collection-value-chart-design.md` and `2026-11-27-pokemanager-design.md`.

**Branch:** `feat/pokemanager-plan-1`.

## Global Constraints
- Catalog for the demo: `--series sv --sets me06 --sets 30th` (19 + 2 sets, about 4,000 cards). 30th Classic Collection is excluded.
- Query params: `set=<set_id>`, `series=<series_id>`, `missing=1`. `set` wins over `series`. An unknown value falls back to All with no error.
- Missing tiles: class `tile missing`, dashed grey border, greyscale and faded image, the label "Missing", no link. The switch works only for a single set; otherwise it's disabled with the hint "Pick a set to see what's missing".
- Ordering:
  - series newest first;
  - sets newest first (by `release_date`, then `set_id`);
  - cards by collector number: numeric part first, then text.
- Frank:
  - 500 = top 25 overall + 50 from `30th` (its top 10 + 40 random; no duplicates) + random rest;
  - fixed seed `random.Random("frank")`;
  - `added_at` uniform in `[max(today−700, set release), today]`.
- Sample history days per card = `max(1, min(history_days, (anchor_day − release_date).days))`. If there's no release date, the full `history_days`.
- Refresh Lambda timeout: 10 minutes.
- Chart and totals stay whole-collection.
- Tests: `.venv/bin/python -m pytest -q`.

## Review Focus
1. **Unknown or stale filter values** (`?set=bogus`, `?series=xy`). The page renders All, with no 500. Pinned in Task 2 (`test_unknown_filter_falls_back_to_all`).
2. **`missing=1` with All or a series.** It's ignored: owned cards only, and the switch is disabled. Pinned in Task 2 (`test_missing_ignored_without_single_set`).
3. **Old catalog rows without series or release fields** (seeded before this plan). They're grouped under "Other sets" with no crash. Pinned in Task 2 (`test_cards_without_series_group_as_other`).
4. **Odd collector numbers** ("TG01", "SV-P 001", "199a", "001"). The sort is stable and doesn't crash. Pinned in Task 2 (`test_collector_sort_key_orders_numbers_then_text`).
5. **`--repick-frank` must never delete Frank's live uploads** (item ids not starting with `seed-frank-`). Pinned in Task 4 (`test_repick_keeps_live_uploads`).

---

### Task 1: Catalog series and release date

**Files:**
- Modify: `src/pokemanager/models.py` (CatalogCard), `src/pokemanager/catalog/tcgdex.py`, `src/pokemanager/repos/tables.py` (`_card`)
- Test: `tests/catalog/test_tcgdex.py`, `tests/repos/test_tables.py`

**Interfaces:**
- Produces:
  - `CatalogCard(..., image_url, series_id: str | None = None, series_name: str | None = None, release_date: str | None = None)`, with the new fields last so existing positional constructions still work.
  - `fetch_set` fills them from the set JSON's `serie.id`, `serie.name` and `releaseDate`.
  - `fetch_series_set_ids(series_id: str, client: httpx.Client) -> list[str]` (from `GET https://api.tcgdex.net/v2/en/series/{id}` → `sets[].id`, in API order).
  - `_card()` reads the new fields with `.get`.

- [ ] **Step 1: Write the failing tests:**
  - `test_fetch_set_maps_series_and_release`: add `"serie": {"id": "sv", "name": "Scarlet & Violet"}, "releaseDate": "2023-09-22"` to a copy of `SET_FIXTURE` → `cards[0].series_id == "sv"`, `series_name == "Scarlet & Violet"`, `release_date == "2023-09-22"`.
  - `test_fetch_set_without_series_is_none`: the original fixture → all three are None.
  - `test_fetch_series_set_ids`: a MockTransport for `/v2/en/series/sv` returning `{"sets": [{"id": "sv01"}, {"id": "sv03.5"}]}` → `["sv01", "sv03.5"]`.
  - `test_catalog_roundtrip_keeps_series` (repos): put a card with the 3 fields → `get` returns an equal card; a card put without them still reads back with None.
- [ ] **Step 2: Run, verify RED.** `.venv/bin/python -m pytest tests/catalog tests/repos -q`
- [ ] **Step 3: Implement.** In `tcgdex.py` add `SERIES_API = "https://api.tcgdex.net/v2/en/series/{series_id}"`, 30 s timeout, `raise_for_status`.
- [ ] **Step 4: Run, verify GREEN, then the full suite.**
- [ ] **Step 5: Commit.** `git commit -m "feat: catalog cards carry series and set release date"`

---

### Task 2: Collection view logic

**Files:**
- Create: `src/pokemanager/web/collection_view.py`
- Test: `tests/web/test_collection_view.py`

**Interfaces:**
- Consumes: `CatalogCard` (Task 1), `InventoryItem`, `CardPrices`.
- Produces:
  - `OTHER = ("other", "Other sets")`, the series used for cards with `series_id` None.
  - `collector_sort_key(local_id: str) -> tuple`: `(0, int(leading digits), rest)` when the id starts with digits, otherwise `(1, 0, local_id)`.
  - `filter_options(cards: list[CatalogCard], items: list[InventoryItem]) -> list[dict]`. Each dict is `{"series_id", "series_name", "sets": [{"set_id", "set_name", "owned", "total"}]}`. It covers every catalog series and set (not only owned ones), ordered newest first by the max `release_date` in the series/set (None last), ties broken by id.
  - `collection_view(items, cards, prices, set_id: str | None, series_id: str | None, missing: bool) -> dict`, returning:
    - `selected_set: str | None` (only if `set_id` is in the catalog);
    - `selected_series: str | None` (only if `series_id` is in the catalog and no valid set is selected);
    - `show_missing: bool` (= `missing and selected_set is not None`);
    - `groups`: a list of series groups `{"series_id", "series_name", "sets": [set group]}`. Each set group is `{"set_id", "set_name", "owned", "total", "pct", "tiles": [tile]}`, and each tile is `{"card": CatalogCard | None, "item": InventoryItem | None, "raw_cents": int | None, "missing": bool}`.
    - Sets and series are ordered as in `filter_options`.
    - Owned tiles: one per item (duplicates show twice), sorted by `collector_sort_key`.
    - With `show_missing`, catalog cards with no item get `missing=True` tiles, merged into number order.
    - Only sets with at least one tile appear.
    - Items whose card isn't in the catalog go in a final "Other sets" / "Unknown set" group with `card=None`.

- [ ] **Step 1: Write the failing tests** (build a small catalog: series `me` with set `30th` (release 2026-09-16, cards `30th-001..005`) and `me06` (2026-11-06, 3 cards); series `sv` with `sv03.5` (2023-09-22, cards local ids `"1", "2", "10", "TG01"`); one card with no series fields):
  - `test_collector_sort_key_orders_numbers_then_text`: `sorted(["10", "2", "TG01", "001", "199a", "SV-P 001"], key=collector_sort_key) == ["001", "2", "10", "199a", "SV-P 001", "TG01"]`.
  - `test_filter_options_newest_series_and_sets_first`: series order `["me", "sv", "other"]`; the `me` sets are `["me06", "30th"]`; `owned` and `total` are right for one owned card.
  - `test_all_groups_owned_cards_by_series_then_set`: items in `30th`, `me06` and `sv03.5` → groups `me` (sets `me06`, `30th`) then `sv`; tiles are only owned cards; `pct` computed.
  - `test_series_filter_limits_groups`: `series_id="sv"` → only the `sv` group; `selected_series == "sv"`.
  - `test_single_set_with_missing_fills_in_number_order`: `set_id="sv03.5", missing=True`, owning `"10"` → tile local ids `["1", "2", "10", "TG01"]`; the `missing` flags are `[True, True, False, True]`; `show_missing` is True.
  - `test_missing_ignored_without_single_set`: `missing=True` with no set → `show_missing` False and no missing tiles.
  - `test_unknown_filter_falls_back_to_all`: `set_id="bogus"`, `series_id="xy"` → `selected_set` and `selected_series` are None and all owned groups are present.
  - `test_cards_without_series_group_as_other`: an owned card with no series → the last group has `series_name == "Other sets"`.
  - `test_item_for_card_missing_from_catalog_still_shows`: → a tile with `card is None` in the final group.
- [ ] **Step 2: Run, verify RED.**
- [ ] **Step 3: Implement `collection_view.py`** (pure functions, no I/O).
- [ ] **Step 4: Run, verify GREEN.**
- [ ] **Step 5: Commit.** `git commit -m "feat: series/set grouping, filter options and missing tiles"`

---

### Task 3: Collection page UI

**Files:**
- Modify: `src/pokemanager/web/routes_collection.py`, `templates/collection.html`, `templates/base.html` (CSS)
- Test: `tests/web/test_collection.py`

**Interfaces:**
- Consumes: Task 2 `filter_options` and `collection_view`.
- Produces: `GET /?set=&series=&missing=` (signed-in). The template context gains `options`, `view` and `query` (the current params). `set_progress` is no longer used by the page; leave the function in place.

UI:
- **Filter bar** under the chart: a `<form method="get" action="/" class="filters">` with:
  - `<select name="filter">`, values `""` (All sets), `series:<id>` and `set:<id>`, with `<optgroup label="<series>">` per series;
  - `<label><input type="checkbox" name="missing" value="1"> Show missing</label>`, disabled with a `title` hint when no single set is selected;
  - a `<noscript><button>Go</button></noscript>`.

  Inline JS submits on change. The route maps `filter=set:x` → `set_id="x"` and `filter=series:y` → `series_id="y"`. It also still accepts plain `set=` / `series=` params, so `/?set=sv03.5&missing=1` works.
- **Body:**
  - for each series group, an `<h2>`;
  - for each set group, an `<h3>` with the progress line "<b>owned / total</b> collected · pct%" and bar, then the `.grid` of tiles;
  - owned tiles as today (link, image, name, `#local_id`, value);
  - missing tiles as a `<div class="tile missing">` with the image, name, `#local_id` and "Missing".
- **CSS:** `.tile.missing { border:2px dashed #b8bec9; background:transparent; } .tile.missing img { filter:grayscale(1); opacity:.45; } .tile.missing .name, .tile.missing .muted { color:var(--muted); }`
- **Hint:** "Pick a set to see what's missing" is shown next to the disabled switch.

- [ ] **Step 1: Write the failing tests** (use the existing fixtures; add catalog cards with series and release fields where needed):
  - `test_collection_groups_and_filter_select`: the page has `<select name="filter"`, `<optgroup label="Scarlet & Violet"` (HTML-escaped `&amp;` accepted), an `<h3>` with "151", and "2 / 3" collected.
  - `test_show_missing_marks_tiles`: `GET /?set=sv03.5&missing=1` → `class="tile missing"` appears once (one unowned card of 3), and the switch is `checked`.
  - `test_missing_switch_disabled_without_set`: `GET /` → the checkbox has `disabled` and "Pick a set to see what's missing" is present.
  - `test_filter_param_maps_to_set`: `GET /?filter=set:sv03.5` gives the same set heading as `?set=sv03.5`.
  - `test_unknown_set_param_renders_all`: `GET /?set=bogus` → 200, with the owned cards present.
  - The existing collection tests (chart present, empty collection) keep passing.
- [ ] **Step 2: Run, verify RED.** `.venv/bin/python -m pytest tests/web -q`
- [ ] **Step 3: Implement** the route and template. The route still scans `catalog.all_cards()` once and uses `prices.get_many`.
- [ ] **Step 4: Run, verify GREEN, then the full suite.**
- [ ] **Step 5: Screenshot check.** Run the local moto app (scratchpad `local_chart_app.py` pattern, seeded with cards in two series) under headless Chrome, at `/`, `/?set=<id>&missing=1` and `/?series=<id>`. Confirm the grouping, the greyed dashed missing tiles and the disabled switch hint. Record the result in the ledger.
- [ ] **Step 6: Commit.** `git commit -m "feat: collection grouped by series and set, with filter and show-missing switch"`

---

### Task 4: Seed: whole series, release-aware history, Frank's 500, re-pick; refresh timeout

**Files:**
- Modify: `scripts/seed.py`, `src/pokemanager/repos/tables.py` (`InventoryRepo.delete`), `infra/stacks/pipeline.py`, `docs/runbook.md`
- Test: `tests/scripts/test_seed.py`, `tests/repos/test_tables.py`, `tests/infra/test_stacks.py`

**Interfaces:**
- Consumes:
  - from Task 1: `fetch_series_set_ids` and `CatalogCard.release_date`;
  - from Plan 1b: `refresh_prices`, `sample_walk` and `put_sample`.
- Produces:
  - `InventoryRepo.delete(user_sub: str, item_id: str) -> None`.
  - `seed(sets, env, today=None, history_days=730, series: list[str] | None = None, repick_frank: bool = False) -> dict`, where `series` ids expand through `fetch_series_set_ids`, deduplicated with `sets`, keeping order.
  - New count key `frank_removed`.
  - Constants `FRANK_COUNT = 500`, `FRANK_TOP = 25`, `FRANK_FEATURED_SET = "30th"`, `FRANK_FEATURED = 50`, `FRANK_FEATURED_TOP = 10`.
  - CLI: `--series` (repeatable) and `--repick-frank`; `--sets` is no longer required, but at least one of `--sets` / `--series` is.
  - The refresh Lambda `timeout=Duration.minutes(10)`.

`seed_frank` pick order:
1. `top` = the 25 highest-priced overall.
2. `featured` = the top 10 priced `30th` cards not in `top`, plus random ones from the remaining `30th` cards, until 50 `30th` cards are in the pick in total (the `30th` cards already in `top` count toward the 50).
3. `rest` = random from the remaining priced cards until there are 500 (or every priced card, if there are fewer).

Use one `random.Random("frank")` for every draw, sampling from lists sorted by card_id. `added_at`: `lo = max(today − 700 days, release_date or lo)`, then `lo + rng.randrange((today − lo).days + 1)` days.

`seed_history`: `days = max(1, min(days_arg, (anchor_day − release).days))` when the card's release date is known. Catalog release dates come from `catalog.all_cards()`.

- [ ] **Step 1: Write the failing tests.** Extend the Plan 1b `big_env` mock, or add `series_env`:
  - `/v2/en/series/sv` → `{"sets": [{"id": "sv03.5"}, {"id": "sv02"}]}`.
  - Set JSONs for `sv03.5`, `sv02` and `30th` carry `serie` and `releaseDate`. `30th` is released `2026-09-16` and has 80 cards; `sv02` and `sv03.5` have about 300 cards each.
  - Prices come from the card number × multiplier.

  Tests:
  - `test_series_flag_loads_every_set_in_series`: `seed([...], env, series=["sv"], ...)` puts the `sv02` and `sv03.5` cards in the catalog; `--sets 30th` adds `30th`; `counts["cards"]` is the total with no duplicates when `sv03.5` is also passed in `sets`.
  - `test_frank_gets_500_with_top_25_and_50_from_30th`: exactly 500 `seed-frank-*` items; all of the top 25 card ids by price are present; exactly 50 cards are from `30th`, including its 10 highest-priced.
  - `test_frank_added_dates_not_before_set_release`: every `30th` item has `added_at[:10] >= "2026-09-16"`; every item is ≥ today − 700 days.
  - `test_sample_history_starts_at_release`: with today `2026-11-30` and `history_days=730`, a `30th` card's earliest point is `2026-09-16` (sample through `2026-11-29`, 75 days), and an `sv02` card has 730 sample days.
  - `test_repick_frank_replaces_seeded_items`: seed once, then seed again with `repick_frank=True` and different prices → `counts["frank_removed"] == 500` and still 500 items.
  - `test_repick_keeps_live_uploads`: add `InventoryItem(frank_sub, "upl-1", ...)` before the re-pick → it's still there afterwards.
  - `test_inventory_delete` (repos): delete removes only the given item.
  - `test_refresh_function_sizing`: update the expected `Timeout` to `600`.
  - Update the Plan 1b Frank tests (`test_frank_gets_100_items_with_top_10`, `test_rerun_later_day_keeps_frank_items`) for the new counts: with the 110-priced fixture, Frank gets 110 items, with the top 25 present and no `30th` cards. Rename them `..._caps_at_priced_cards` and `test_rerun_later_day_keeps_frank_items`.
- [ ] **Step 2: Run, verify RED.**
- [ ] **Step 3: Implement** the seed, repo, infra and CLI changes.
- [ ] **Step 4: Run, verify GREEN, then the full suite.**
- [ ] **Step 5: Update the runbook.**
  - The seed command becomes `--series sv --sets me06 --sets 30th`.
  - Frank's row reads "500 seeded cards (50 from 30th Celebration) plus your live uploads".
  - Replace the AWS CLI re-pick snippet with `--repick-frank`.
  - Note: a full seed takes several minutes (about 4,000 cards); the daily refresh runs about 1–3 minutes.
  - Update the test count.
- [ ] **Step 6: Commit.** `git commit -m "feat: seed whole series, release-aware history, Frank's 500 cards, --repick-frank"`

---

### Task 5: Deploy, seed, verify

- [ ] **Step 1: Check Docker and the diff.** Confirm `docker info` shows a Server; if it doesn't, ask the author to start Docker Desktop. Run `cdk diff`: expect only Lambda and image updates and the refresh `Timeout` change, with no table replacement.
- [ ] **Step 2: Deploy.** `cdk deploy --all -c budget_email=<email> --require-approval never` → all stacks complete.
- [ ] **Step 3: Seed.** `DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --series sv --sets me06 --sets 30th --env-from-stack --repick-frank`. Expect about 4,000 cards, `priced` close to that, `history` ≈ `priced`, `frank_removed 100` and `frank_items 500`. TCGdex has returned 503s and burst blocks before: if `priced` is far below the card count, re-run without `--repick-frank` (safe).
- [ ] **Step 4: Invoke the refresh Lambda once.** Expect `failed` ≈ 0, finishing within 10 minutes.
- [ ] **Step 5: Check through CloudFront as Frank** (scratchpad `e2e_chart.py` plus new checks):
  - `/` lists series groups for Mega Evolution and Scarlet & Violet;
  - `/?set=30th&missing=1` contains `tile missing` and about 50 owned tiles;
  - `/?series=sv` holds only Scarlet & Violet;
  - `/api/portfolio?range=All` ends at about Frank's total.

---

## Self-review notes
- **Spec coverage:**

  | Spec item | Task |
  |---|---|
  | catalog model | 1 |
  | `--series` | 1 (fetch), 4 (CLI) |
  | history from release | 4 |
  | Frank 500 + 30th | 4 |
  | re-pick | 4 |
  | page filter, missing, ordering, fallback | 2, 3 |
  | refresh timeout | 4 |
  | performance note | nothing to build |
- **Calls I made beyond the spec:**
  - the 30th cards already in the top 25 count toward the 50;
  - the `filter=set:x|series:y` param from the select also accepts plain `set=` / `series=`;
  - missing tiles aren't links.
