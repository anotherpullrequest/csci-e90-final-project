"""Match a vision IdentifyResult to a catalog card. The collector number is the primary key."""
import re
from difflib import SequenceMatcher
from typing import Protocol

from pokemanager.models import CatalogCard, IdentifyResult, MatchResult

MIN_RATIO_WITH_NUMBER = 0.6
MIN_RATIO_NAME_ONLY = 0.8


class CatalogIndex(Protocol):
    def by_local_id(self, local_id: str) -> list[CatalogCard]: ...

    def all_cards(self) -> list[CatalogCard]: ...


def parse_collector_number(text: str) -> tuple[str, int | None] | None:
    text = (text or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"([A-Za-z]*\d+[A-Za-z]*)\s*/\s*([A-Za-z]*\d+)", text)
    if m:
        local, total = m.group(1), m.group(2)
        total_digits = re.sub(r"\D", "", total)
        return (local.lstrip("0") or "0", int(total_digits) if total_digits else None)
    return (text.lstrip("0") or "0", None)


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, (a or "").casefold(), (b or "").casefold()).ratio()


def match_card(ident: IdentifyResult, index: CatalogIndex) -> MatchResult:
    parsed = parse_collector_number(ident.collector_number)
    total = parsed[1] if parsed else None
    candidates = index.by_local_id(parsed[0]) if parsed else []
    threshold = MIN_RATIO_WITH_NUMBER
    if not candidates:
        candidates, threshold = index.all_cards(), MIN_RATIO_NAME_ONLY

    def score(c: CatalogCard) -> float:
        return (_ratio(c.name, ident.name) + 0.5 * _ratio(c.set_name, ident.set_name)
                + (1.0 if total is not None and c.set_card_count == total else 0.0))

    ranked = sorted(candidates, key=score, reverse=True)
    if ranked and _ratio(ranked[0].name, ident.name) >= threshold:
        return MatchResult(best=ranked[0], alternatives=ranked[1:4])
    return MatchResult(best=None, alternatives=ranked[:3])
