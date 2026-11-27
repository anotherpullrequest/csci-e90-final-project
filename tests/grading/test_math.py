from pokemanager.grading.math import worth_it
from pokemanager.models import CardPrices
from tests.fakes import estimate as est


def test_worth_it_positive():
    r = worth_it(est({9: 0.5, 8: 0.5}), CardPrices("c", 10000, {9: 30000, 8: 15000}), 2500, 1000)
    assert (r.expected_graded_cents, r.est_gain_cents, r.worth_it) == (22500, 9000, True)
    assert (r.raw_cents, r.fee_cents, r.shipping_cents) == (10000, 2500, 1000)


def test_not_worth_it_cheap_card():
    r = worth_it(est({9: 1.0}), CardPrices("c", 300, {9: 2000}), 2500, 1000)
    assert r.est_gain_cents == -1800 and r.worth_it is False


def test_missing_grade_price_counts_as_raw():
    r = worth_it(est({10: 0.2, 9: 0.8}), CardPrices("c", 10000, {9: 20000}), 2500, 1000)
    assert r.expected_graded_cents == 18000


def test_zero_gain_is_not_worth_it():
    r = worth_it(est({9: 1.0}), CardPrices("c", 1000, {9: 4500}), 2500, 1000)
    assert r.est_gain_cents == 0 and r.worth_it is False
