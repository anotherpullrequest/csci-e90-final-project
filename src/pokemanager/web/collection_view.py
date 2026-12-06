"""Collection page view model: series -> set grouping, the filter options, and "missing" tiles. Pure functions."""
import re

from pokemanager.models import CardPrices, CatalogCard, InventoryItem

OTHER = ("other", "Other sets")  # series for cards without series data
UNKNOWN_SET = ("unknown", "Unknown set")  # set for items whose card isn't in the catalog
_LEADING_DIGITS = re.compile(r"^(\d+)(.*)$")


SORTS = ("number", "value", "rarity")
# Lowest to highest. TCGdex rarity text, compared case-insensitively; anything unlisted sorts below Common.
RARITY_ORDER = ("common", "uncommon", "rare", "holo rare", "rare holo", "pikachu rare", "double rare", "ultra rare",
                "ace spec rare", "illustration rare", "shiny rare", "shiny ultra rare", "amazing rare", "radiant rare",
                "special illustration rare", "hyper rare", "mega rare", "secret rare")
_RARITY_RANK = {name: i for i, name in enumerate(RARITY_ORDER)}


def rarity_rank(rarity: str | None) -> int:
    """Higher is rarer; unknown or unlisted text ranks below every listed tier."""
    return _RARITY_RANK.get((rarity or "").strip().casefold(), -1)


def collector_sort_key(local_id: str) -> tuple:
    """Numbers first in numeric order ("2" < "10"), then the rest as text ("TG01")."""
    m = _LEADING_DIGITS.match(local_id or "")
    return (0, int(m.group(1)), m.group(2)) if m else (1, 0, local_id or "")


def _series_of(card: CatalogCard) -> tuple[str, str]:
    return (card.series_id, card.series_name or card.series_id) if card.series_id else OTHER


def _newest_first(key_dates: dict[str, str | None]) -> list[str]:
    """Ids ordered newest release first; missing dates last; ties by id."""
    dated = sorted(sorted(k for k, d in key_dates.items() if d), key=lambda k: key_dates[k], reverse=True)
    return dated + sorted(k for k, d in key_dates.items() if not d)  # sorted() is stable: ties keep id order


class _Catalog:
    """Index of the catalog by set and series, with the display order."""

    def __init__(self, cards: list[CatalogCard]):
        self.by_id = {c.card_id: c for c in cards}
        self.set_cards: dict[str, list[CatalogCard]] = {}
        self.set_name: dict[str, str] = {}
        self.set_series: dict[str, str] = {}
        self.series_name: dict[str, str] = {}
        set_dates: dict[str, str | None] = {}
        for c in cards:
            sid, sname = _series_of(c)
            self.set_cards.setdefault(c.set_id, []).append(c)
            self.set_name[c.set_id] = c.set_name
            self.set_series[c.set_id] = sid
            self.series_name[sid] = sname
            set_dates[c.set_id] = max(filter(None, (set_dates.get(c.set_id), c.release_date)), default=None)
        series_dates: dict[str, str | None] = {}
        for set_id, d in set_dates.items():
            sid = self.set_series[set_id]
            series_dates[sid] = max(filter(None, (series_dates.get(sid), d)), default=None)
        series_dates.pop(OTHER[0], None)
        self.series_order = _newest_first(series_dates) + ([OTHER[0]] if OTHER[0] in self.series_name else [])
        order = _newest_first(set_dates)
        self.sets_in_series = {sid: [s for s in order if self.set_series[s] == sid] for sid in self.series_order}


def scope_items(items: list[InventoryItem], cards: dict[str, CatalogCard],
                filter_: str) -> tuple[list[InventoryItem], str | None]:
    """The items the page's `set:<id>` / `series:<id>` filter keeps, and a label for the value chart
    ("151 only", "Scarlet & Violet series only"). No, empty or unknown filter: every item and None."""
    kind, _, value = (filter_ or "").partition(":")
    if kind == "set":
        kept = [i for i in items if (c := cards.get(i.card_id)) and c.set_id == value]
        name = next((c.set_name for c in cards.values() if c.set_id == value), None)
        return (kept, f"{name} only") if name else (items, None)
    if kind == "series":
        kept = [i for i in items if (c := cards.get(i.card_id)) and _series_of(c)[0] == value]
        name = next((_series_of(c)[1] for c in cards.values() if _series_of(c)[0] == value), None)
        return (kept, f"{name} series only") if name else (items, None)
    return items, None


def filter_options(cards: list[CatalogCard], items: list[InventoryItem]) -> list[dict]:
    cat = _Catalog(cards)
    owned = {i.card_id for i in items}
    return [{"series_id": sid, "series_name": cat.series_name[sid], "sets": [
        {"set_id": s, "set_name": cat.set_name[s], "total": len(cat.set_cards[s]),
         "owned": sum(1 for c in cat.set_cards[s] if c.card_id in owned)} for s in cat.sets_in_series[sid]]}
        for sid in cat.series_order]


def _tile_key(t: dict, sort: str) -> tuple:
    """Owned before missing; then the chosen order; collector number breaks every tie."""
    number = collector_sort_key(t["card"].local_id)
    if sort == "value":  # most valuable first, unpriced last
        return (t["missing"], t["raw_cents"] is None, -(t["raw_cents"] or 0), number)
    if sort == "rarity":
        return (t["missing"], -rarity_rank(t["card"].rarity), number)
    return (number, t["missing"])


def collection_view(items: list[InventoryItem], cards: list[CatalogCard], prices: dict[str, CardPrices],
                    set_id: str | None, series_id: str | None, missing: bool, sort: str = "number") -> dict:
    cat = _Catalog(cards)
    sort = sort if sort in SORTS else "number"
    selected_set = set_id if set_id in cat.set_cards else None
    selected_series = series_id if (selected_set is None and series_id in cat.sets_in_series) else None
    show_missing = bool(missing and selected_set)

    def raw(card_id: str) -> int | None:
        p = prices.get(card_id)
        return p.raw_cents if p else None

    owned_by_set: dict[str, list[InventoryItem]] = {}
    unknown: list[InventoryItem] = []
    for item in items:
        card = cat.by_id.get(item.card_id)
        if card:
            owned_by_set.setdefault(card.set_id, []).append(item)
        else:
            unknown.append(item)

    def set_group(s: str) -> dict | None:
        owned_items = owned_by_set.get(s, [])
        owned_ids = {i.card_id for i in owned_items}
        tiles = [{"card": cat.by_id[i.card_id], "item": i, "raw_cents": raw(i.card_id), "missing": False}
                 for i in owned_items]
        if show_missing and s == selected_set:
            tiles += [{"card": c, "item": None, "raw_cents": None, "missing": True}
                      for c in cat.set_cards[s] if c.card_id not in owned_ids]
        if not tiles:
            return None
        tiles.sort(key=lambda t: _tile_key(t, sort))
        total = len(cat.set_cards[s])
        return {"set_id": s, "set_name": cat.set_name[s], "owned": len(owned_ids), "total": total,
                "pct": len(owned_ids) * 100 // total if total else 0, "tiles": tiles}

    groups = []
    for sid in cat.series_order:
        if selected_series and sid != selected_series:
            continue
        sets = [g for s in cat.sets_in_series[sid] if (selected_set is None or s == selected_set)
                for g in [set_group(s)] if g]
        if sets:
            groups.append({"series_id": sid, "series_name": cat.series_name[sid], "sets": sets})
    if unknown and selected_set is None and selected_series is None:
        tiles = [{"card": None, "item": i, "raw_cents": raw(i.card_id), "missing": False} for i in unknown]
        unknown_set = {"set_id": UNKNOWN_SET[0], "set_name": UNKNOWN_SET[1], "owned": len(unknown), "total": 0,
                       "pct": 0, "tiles": tiles}
        if groups and groups[-1]["series_id"] == OTHER[0]:
            groups[-1]["sets"].append(unknown_set)
        else:
            groups.append({"series_id": OTHER[0], "series_name": OTHER[1], "sets": [unknown_set]})
    return {"selected_set": selected_set, "selected_series": selected_series, "show_missing": show_missing,
            "sort": sort, "groups": groups}
