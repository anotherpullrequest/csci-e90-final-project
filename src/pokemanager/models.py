"""Dataclasses shared by the pipeline, repos and web app. Money is integer cents."""
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class CatalogCard:
    card_id: str
    name: str
    set_id: str
    set_name: str
    local_id: str
    set_card_count: int
    image_url: str | None
    series_id: str | None = None
    series_name: str | None = None
    release_date: str | None = None  # the set's release date, "YYYY-MM-DD"
    rarity: str | None = None  # TCGdex rarity text ("Double rare"), filled in by the daily price refresh


@dataclass(frozen=True)
class IdentifyResult:
    name: str
    set_name: str
    collector_number: str
    variant: str
    confidence: float


@dataclass(frozen=True)
class MatchResult:
    best: CatalogCard | None
    alternatives: list[CatalogCard] = field(default_factory=list)


@dataclass(frozen=True)
class SubScore:
    score: float  # 1–10
    note: str


@dataclass(frozen=True)
class GradeEstimate:
    centering_lr: str
    centering_tb: str
    centering: SubScore
    corners: SubScore
    edges: SubScore
    surface: SubScore
    grade_probabilities: dict[int, float]
    grade_low: int
    grade_high: int
    confidence: float


@dataclass(frozen=True)
class CardPrices:
    card_id: str
    raw_cents: int
    psa_cents: dict[int, int]
    pinned: bool = False  # demo prices the daily refresh must not change


@dataclass(frozen=True)
class CardHistory:
    card_id: str
    points: dict[str, int]  # "YYYY-MM-DD" -> cents
    sample_until: str | None = None  # last date holding sample (generated) data
    variant: str | None = None  # TCGplayer variant the points come from


@dataclass(frozen=True)
class GradingResult:
    expected_graded_cents: int
    raw_cents: int
    fee_cents: int
    shipping_cents: int
    est_gain_cents: int
    worth_it: bool


UploadStatus = Literal["uploaded", "identifying", "grading", "ready", "failed", "confirmed"]


@dataclass(frozen=True)
class Upload:
    user_sub: str
    upload_id: str
    status: UploadStatus
    identify: IdentifyResult | None
    best_card_id: str | None
    alternative_ids: list[str]
    error: str | None
    created_at: int | None = None  # epoch seconds


@dataclass(frozen=True)
class InventoryItem:
    user_sub: str
    item_id: str
    card_id: str
    front_key: str | None
    back_key: str | None
    added_at: str
    grade: str | None = None  # e.g. "PSA 10" for a slabbed card
    at_grader: bool = False


@dataclass(frozen=True)
class User:
    sub: str
    email: str
    role: Literal["collector", "admin"]
