# test_rate_limiter.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The token bucket, and the history it restores across restarts: a restart must not refill a bucket already spent."""

import time

import pytest

from kyron.utils import rate_limiter
from kyron.utils.rate_limiter import PickHistory, RateLimiter


class Limiter(RateLimiter):
    """A limiter with small, legible numbers."""

    refill_period_seconds = 60
    refill_period_tokens = 20
    burst_tokens = 10

    def __init__(self, seeded=()):
        self._seeded = list(seeded)
        super().__init__()

    def _init_pick_history(self):
        super()._init_pick_history()
        if self._seeded:
            self.pick_history.add(*self._seeded)


def test_a_fresh_limiter_starts_full():
    limiter = Limiter()
    assert limiter.n_tokens == limiter.burst_tokens


def test_restored_history_consumes_tokens():
    now = time.time()
    limiter = Limiter(seeded=[now - 5] * 4)

    assert limiter.n_tokens == limiter.burst_tokens - 4


def test_expired_history_consumes_nothing():
    now = time.time()
    limiter = Limiter(seeded=[now - 600] * 8)

    assert limiter.n_tokens == limiter.burst_tokens


def test_history_larger_than_the_bucket_is_clamped():
    """Consuming more than the bucket holds would go negative."""
    now = time.time()
    limiter = Limiter(seeded=[now - 1] * 50)

    assert limiter.n_tokens == 0


def test_seed_history_reports_what_it_consumed():
    now = time.time()
    limiter = Limiter()
    limiter.pick_history.add(*[now - 1] * 3)

    assert limiter.seed_history() == 3


def test_seed_history_never_blocks():
    """Runs inside __init__ before the refill thread exists; waiting for a token here would deadlock startup."""
    now = time.time()
    limiter = Limiter(seeded=[now - 1] * 10)
    assert limiter.n_tokens == 0

    # A second seeding has nothing left to take and must still return.
    limiter.pick_history.add(now)
    assert limiter.seed_history() == 0


def test_pick_history_drops_entries_outside_the_period():
    now = time.time()
    history = PickHistory(60)
    history.add(now - 120, now - 90, now - 5, now - 1)

    assert len(history) == 2


def test_spacing_respects_the_documented_limit():
    """The refill spacing the limiter derives respects the documented limit (no wall-clock timing, which is flaky)."""
    limiter = Limiter()
    period = limiter.refill_period_seconds / limiter.refill_period_tokens

    assert limiter.refill_spacing >= period


class _SemRecarga(Limiter):
    def refill_thread_func(self):
        pass


@pytest.mark.parametrize("adiantado", [30, 3 * 3600, float("inf")])
def test_restored_history_from_a_fast_clock_waits_at_most_one_period(adiantado):
    limiter = _SemRecarga(seeded=[time.time() + adiantado] * 10)
    assert limiter.n_tokens == 0, "o histórico restaurado ainda custa tokens"
    assert limiter.refill_spacing <= 6  # 60 s para os 10 que restam do período


def test_future_entries_expire_after_one_period(monkeypatch):
    agora = [1_000_000.0]
    monkeypatch.setattr(rate_limiter, "time", lambda: agora[0])
    history = PickHistory(60)
    history.add(agora[0] + 10_000)
    assert len(history) == 1
    agora[0] += 61
    assert len(history) == 0


def test_clock_set_back_while_running_keeps_the_pace(monkeypatch):
    agora = [1_000_000.0]
    monkeypatch.setattr(rate_limiter, "time", lambda: agora[0])
    limiter = _SemRecarga()
    limiter.pick_history.add(*[agora[0]] * 10)
    agora[0] -= 3600
    assert limiter.refill_spacing <= 6


def test_full_history_waits_at_most_one_period(monkeypatch):
    agora = [1_000_000.0]
    monkeypatch.setattr(rate_limiter, "time", lambda: agora[0])
    limiter = _SemRecarga(seeded=[agora[0] + 500] * 20)
    assert 59 <= limiter.refill_spacing <= 60
