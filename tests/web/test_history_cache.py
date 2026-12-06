import threading

from pokemanager.models import CardHistory
from pokemanager.web.history_cache import HistoryCache


class CountingRepo:
    def __init__(self, rows):
        self.rows, self.calls, self.gate = rows, [], None

    def get_many(self, ids):
        self.calls.append(sorted(ids))
        if self.gate:
            self.gate.wait()
        return {i: self.rows[i] for i in ids if i in self.rows}


def _cache(clock, ttl=100, background=False):
    repo = CountingRepo({"a": CardHistory("a", {"2026-11-30": 100}, None, None),
                         "b": CardHistory("b", {"2026-11-30": 200}, "2026-11-28", "holofoil")})
    return repo, HistoryCache(repo, ttl=ttl, now=lambda: clock[0], background=background)


def test_second_read_is_served_from_memory():
    clock = [0.0]
    repo, cache = _cache(clock)
    first = cache.get_many(["a", "b", "missing"])
    assert set(first) == {"a", "b"} and first["b"].variant == "holofoil"
    assert cache.get_many({"b", "a", "missing"}) == first
    assert repo.calls == [["a", "b", "missing"]]


def test_only_unknown_or_expired_cards_are_fetched():
    clock = [0.0]
    repo, cache = _cache(clock, ttl=100)
    cache.get_many(["a"])
    clock[0] = 50
    cache.get_many(["a", "b"])
    assert repo.calls == [["a"], ["b"]]
    clock[0] = 101
    cache.get_many(["a", "b"])
    assert repo.calls[-1] == ["a"]


def test_expired_rows_are_served_stale_while_refreshing_in_the_background():
    clock = [0.0]
    repo, cache = _cache(clock, ttl=100, background=True)
    cache.get_many(["a"])
    repo.rows["a"] = CardHistory("a", {"2026-11-30": 999}, None, None)
    repo.gate = threading.Event()
    clock[0] = 101
    assert cache.get_many(["a"])["a"].points == {"2026-11-30": 100}  # stale, returned at once
    assert cache.get_many(["a"])["a"].points == {"2026-11-30": 100} and len(repo.calls) == 2  # one refresh at a time
    repo.gate.set()
    cache.wait()
    assert cache.get_many(["a"])["a"].points == {"2026-11-30": 999} and len(repo.calls) == 2


def test_get_warm_and_clear():
    clock = [0.0]
    repo, cache = _cache(clock)
    assert cache.warm(["a", "b", "missing"]) == 2
    assert cache.get("a").points == {"2026-11-30": 100} and cache.get("missing") is None
    assert len(repo.calls) == 1
    cache.clear()
    cache.get("a")
    assert len(repo.calls) == 2
