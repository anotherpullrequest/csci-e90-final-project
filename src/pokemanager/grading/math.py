"""Worth-it math. Integer cents; computed in code, never by the model."""
from pokemanager.models import CardPrices, GradeEstimate, GradingResult


def worth_it(est: GradeEstimate, prices: CardPrices, fee_cents: int, shipping_cents: int) -> GradingResult:
    expected = round(sum(p * prices.psa_cents.get(g, prices.raw_cents) for g, p in est.grade_probabilities.items()))
    gain = expected - prices.raw_cents - fee_cents - shipping_cents
    return GradingResult(expected, prices.raw_cents, fee_cents, shipping_cents, gain, gain > 0)
