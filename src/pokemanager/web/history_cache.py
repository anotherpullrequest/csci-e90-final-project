"""In-process cache of per-card price history for the chart routes.

A history row changes once a day (RefreshPrices, 06:00 UTC), but one chart request reads a row for every owned
card: hundreds of rows with about 700 points each, which is seconds of parsing on a small Fargate task. Rows
carry no user data, so one cache serves everyone, and the web service runs as a single task, so in process is
enough. Expired rows are served as they are and refreshed in the background, so after the first read nobody
waits; `warm` lets the service take that first read at startup. A card with no history is remembered too.
"""
import threading
import time

from pokemanager.models import CardHistory

TTL = 1800  # seconds; prices move daily, so half an hour of staleness is invisible


class HistoryCache:
    def __init__(self, repo, ttl: int = TTL, now=time.monotonic, background: bool = True):
        self.repo, self.ttl, self.now, self.background = repo, ttl, now, background
        self._rows: dict[str, tuple[float, CardHistory | None]] = {}
        self._lock = threading.Lock()
        self._refresh: threading.Thread | None = None

    def get_many(self, card_ids) -> dict[str, CardHistory]:
        ids, now = list(dict.fromkeys(card_ids)), self.now()
        if unknown := [c for c in ids if c not in self._rows]:
            self._load(unknown)
        if stale := [c for c in ids if self._rows[c][0] <= now]:
            self._revalidate(stale)
        return {c: h for c in ids if (h := self._rows[c][1]) is not None}

    def get(self, card_id: str) -> CardHistory | None:
        return self.get_many([card_id]).get(card_id)

    def warm(self, card_ids) -> int:
        """Load these cards now (meant for a startup thread); returns how many have history."""
        return len(self.get_many(card_ids))

    def wait(self) -> None:
        """Block until a background refresh in flight has finished (tests)."""
        if self._refresh:
            self._refresh.join()

    def clear(self) -> None:
        self._rows.clear()

    def _load(self, ids: list[str]) -> None:
        fetched = self.repo.get_many(ids)
        expires = self.now() + self.ttl
        for c in ids:
            self._rows[c] = (expires, fetched.get(c))

    def _revalidate(self, ids: list[str]) -> None:
        """Serve the stale rows now; one refresh at a time runs behind the request."""
        if not self.background:
            self._load(ids)
            return
        with self._lock:
            if self._refresh and self._refresh.is_alive():
                return
            self._refresh = threading.Thread(target=self._load, args=(ids,), daemon=True)
            self._refresh.start()
