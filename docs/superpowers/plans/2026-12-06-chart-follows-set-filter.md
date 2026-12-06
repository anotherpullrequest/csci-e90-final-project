# Chart Follows the Set Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The collection value chart covers only the set or series picked in the collection page's dropdown.

**Architecture:** `GET /api/portfolio` accepts the page's `filter=set:<id>|series:<id>` value, keeps the owned items whose catalog card is in that set or series, and answers with a `scope` label. The collection page passes its current selection into the chart URL; the chart script appends the range with `&` when the URL already has a query, and shows the label under the value.

**Tech Stack:** FastAPI + Jinja + Chart.js, boto3 DynamoDB (moto in tests).

**Spec:** decided in chat on 2026-12-06 (short design): chart, big value, change figures and market-move line all follow the selection; "All sets" keeps the whole collection; a muted label such as "151 only" / "Scarlet & Violet series only" says what the chart covers; a selection whose cards have no price history shows "No price history yet"; card-page charts unchanged.

## Global Constraints

- Filter values are exactly those the page already uses: `set:<set_id>`, `series:<series_id>`, or empty.
- Cards without series data belong to the `other` series (`collection_view.OTHER`), as the dropdown already groups them.
- An unknown set or series id behaves like no filter (the dropdown can only send known ids; a stale link must not 400).

## Review Focus

- `filter=set:` with an id that no owned card has → empty points, `scope` still set (Task 2 test).
- Owned items whose card is missing from the catalog never match a set or series filter (Task 1 test).
- Range switching after a filtered load must not re-fetch without the filter (Task 3: the ranges come from the filtered response).
- The `?` / `&` join when the chart URL already carries a query (Task 3 test on the rendered script).
- `series:other` selects cards with no series data (Task 1 test).

---

### Task 1: Scope the items

**Files:**
- Modify: `src/pokemanager/web/collection_view.py` (add `scope_items`)
- Modify: `src/pokemanager/repos/tables.py` (`CatalogRepo.get_many`)
- Test: `tests/web/test_collection_view.py`, `tests/repos/test_tables.py`

**Interfaces:**
- Produces: `scope_items(items: list[InventoryItem], cards: dict[str, CatalogCard], filter_: str) -> tuple[list[InventoryItem], str | None]` — the items in scope and the label (`"<set name> only"`, `"<series name> series only"`, or `None` for no/unknown filter).
- Produces: `CatalogRepo.get_many(card_ids: Iterable[str]) -> dict[str, CatalogCard]`.

- [ ] Write `test_scope_items_by_set_series_other_and_unknown` and `test_catalog_get_many`; run, see them fail.
- [ ] Implement both; run `pytest tests/web/test_collection_view.py tests/repos/test_tables.py -q`.

### Task 2: Filtered portfolio API

**Files:**
- Modify: `src/pokemanager/web/routes_charts.py` (`portfolio` gains `filter: str = Query("", alias="filter")`)
- Test: `tests/web/test_charts.py`

**Interfaces:**
- Consumes Task 1.
- Produces: every range payload carries `"scope": label | None`; with a filter the items, histories, `earliest` and contributions are the scoped ones; no scoped history → empty payloads with `scope` set.

- [ ] Write `test_portfolio_filter_by_set_scopes_the_series_and_labels_it` and `test_portfolio_filter_with_no_history_is_empty`; run, fail.
- [ ] Implement; run `pytest tests/web/test_charts.py -q`.

### Task 3: Page wiring

**Files:**
- Modify: `src/pokemanager/web/routes_collection.py` (pass `chart_total`, `chart_scope`), `templates/collection.html` (chart URL with `?filter=`), `templates/_value_chart.html` (`.chart-scope` line, `&`/`?` join, `d.scope`).
- Test: `tests/web/test_collection.py`

- [ ] Write `test_chart_follows_the_set_filter` (URL contains `/api/portfolio?filter=set%3Asv03.5`, page shows the scope label, script joins with `&`); run, fail.
- [ ] Implement; run the full suite; deploy `PokeManagerWeb`; verify in the local moto harness with the browser.
