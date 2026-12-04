import pytest

from app.core import ratelimit
from app.core.errors import AppError
from app.core.ratelimit import RateLimiter
from app.core.settings import get_settings


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_allows_up_to_the_limit_then_reports_seconds_to_wait() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    assert [limiter.hit("k", 3, 60) for _ in range(3)] == [None, None, None]
    clock.now += 20
    assert limiter.hit("k", 3, 60) == 40


def test_window_resets_after_it_ends() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    for _ in range(2):
        limiter.hit("k", 2, 60)
    assert limiter.hit("k", 2, 60) == 60
    clock.now += 60
    assert limiter.hit("k", 2, 60) is None


def test_keys_are_counted_separately() -> None:
    limiter = RateLimiter(Clock())
    assert limiter.hit("a", 1, 60) is None
    assert limiter.hit("a", 1, 60) is not None
    assert limiter.hit("b", 1, 60) is None


def test_retry_after_is_at_least_one_second() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    limiter.hit("k", 1, 60)
    clock.now += 59.9
    assert limiter.hit("k", 1, 60) == 1


def test_expired_entries_are_pruned(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    monkeypatch.setattr(ratelimit, "PRUNE_AT", 2)
    for key in ("a", "b", "c"):
        limiter.hit(key, 1, 60)
    clock.now += 4000
    limiter.hit("d", 1, 60)
    assert list(limiter._windows) == ["d"]


def test_check_raises_a_429_with_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    ratelimit.limiter.reset()
    monkeypatch.setattr(get_settings(), "rate_limit_sign_in_per_minute", 2)
    ratelimit.check("sign_in", "1.2.3.4")
    ratelimit.check("sign_in", "1.2.3.4")
    with pytest.raises(AppError) as caught:
        ratelimit.check("sign_in", "1.2.3.4")
    error = caught.value
    assert (error.status_code, error.code) == (429, "rate_limited")
    assert int(error.headers["Retry-After"]) in range(1, 61)
    assert error.details["retry_after_seconds"] == int(error.headers["Retry-After"])
    ratelimit.check("sign_in", "5.6.7.8")  # another client is not affected
    ratelimit.limiter.reset()


def test_a_limit_of_zero_turns_the_rule_off(monkeypatch: pytest.MonkeyPatch) -> None:
    ratelimit.limiter.reset()
    monkeypatch.setattr(get_settings(), "rate_limit_upload_per_hour", 0)
    for _ in range(50):
        ratelimit.check("upload", "user")
    ratelimit.limiter.reset()


def test_defaults_match_the_documented_limits() -> None:
    settings = get_settings()
    assert settings.rate_limit_sign_in_per_minute == 10
    assert settings.rate_limit_upload_per_hour == 20
    assert settings.rate_limit_ask_per_minute == 30
    assert settings.rate_limit_token_create_per_hour == 10
