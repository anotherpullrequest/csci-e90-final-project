# Series filter, "show missing", and a bigger catalog: design (short)

An add-on to Plan 1b (`2026-11-28-collection-value-chart-design.md`). Status: approved by the author on 2026-11-30 (in conversation, with the changes in §3).

## 1. Intent
The author wants the collection organized like pkmn.gg:
- grouped by **series → set**;
- a **filter** for a series or a set;
- a **"Show missing" switch** that fills in the cards they don't own, styled differently ("grey border or something").

The catalog grows from one set to most of the modern era, so the filter means something. Frank gets a much bigger collection.

## 2. Goals, non-goals, anti-goals
- **Goals:**
  - **Catalog:** all 19 Scarlet & Violet sets, plus **Delta Reign** (`me06`) and **30th Celebration** (`30th`) from the Mega Evolution series. About 4,000 cards.
  - **Organized collection page:** series and set headings, a filter, and the missing switch.
  - **Frank:** **500 cards**, with a good share from 30th Celebration.
- **Non-goals:**
  - other series;
  - the 30th Classic Collection (TCGdex has no images for it);
  - filtering the chart by set (the chart stays whole-collection);
  - a client-side search box.
- **Anti-goals:**
  - a sample price history, or a purchase date, before the card's set was released;
  - a "missing" view so large it stalls the page.

## 3. Decisions
- **Approach (one sensible way):** filter on the server through query parameters, `/?set=<set_id>|series=<series_id>&missing=1`. Links are shareable and there's no client state. A client-side filter would have to send all ~4,000 catalog tiles on every page load, so it doesn't fit.
- **Catalog model:** `CatalogCard` gains `series_id`, `series_name` and `release_date` (`"YYYY-MM-DD"`, the set's release date), all defaulting to None for old rows. `fetch_set` fills them from the set endpoint's `serie` and `releaseDate`.
- **Seed:** a new `--series sv` flag loads every set in a TCGdex series (`GET /v2/en/series/{id}`); `--sets` stays for single sets. The deploy runbook uses `--series sv --sets me06 --sets 30th`.
- **Sample history starts at release.** For each card, `days = min(--history-days, days from release_date to the anchor day)`; at least 1. A card with no `release_date` keeps the full `--history-days`.
- **Frank: 500 cards.** *(Author: "give Frank 500 cards", plus "add some 30th celebration cards".)*
  - The **25 most valuable** priced cards overall;
  - **50 from 30th Celebration**: its 10 most valuable plus 40 random (fewer if fewer are priced). These don't double up with the top 25;
  - the rest drawn at random from all priced cards, with a fixed seed.
  - **`added_at`** falls uniformly between `max(today − 700 days, set release date)` and today.
  - `seed-frank-001`…`500`, in date order.
- **Re-pick** *(author approved)*: a new seed flag `--repick-frank` deletes Frank's `seed-frank-*` items first. His live uploads stay. Without the flag, the existing rule holds: if any `seed-frank-*` exists, the seed doesn't change his cards.
- **Collection page:**
  - **Filter:** a `<select>` (auto-submits; with no JS, a Go button). Options:
    - "All sets";
    - per series, newest first: "All <series>", then each catalog set in that series, newest first, labeled "<set> · owned / total".
  - **All sets or a series:** owned cards grouped by series heading → set heading, each set with its "N / total collected" bar. Within a set, cards go in collector-number order (numeric part first, then text: "199" < "TG01").
  - **Single set:** the set's progress bar and its owned cards in number order.
  - **Show missing** (single set only): every catalog card in the set, in number order. Missing cards get the `.tile.missing` class: dashed grey border, greyscale and faded image, a muted "Missing" label in place of the price, and no link. For All or a series, the switch is disabled with the hint "Pick a set to see what's missing".
  - An unknown `set` or `series` value falls back to All; it doesn't error.
  - **Chart and header totals:** unchanged, whole collection.
- **Daily refresh:** the Lambda timeout goes from 5 to **10 minutes** (about 4,000 fetches at concurrency 8, plus about 8,000 DynamoDB writes on one thread). The spec's other refresh rules stay.
- **Performance:** each collection page load scans the catalog (about 4,000 rows) once. That's acceptable for the demo; caching is left as a later minor.

## 4. Left to the builder
- Exact styles: chips, headings, the missing tile.
- Whether the select auto-submits with a few lines of inline JS or with htmx.
- How the collector-number sort handles odd ids, as long as it's stable.
