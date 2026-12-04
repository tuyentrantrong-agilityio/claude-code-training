"""Small in-process rate limiter (fixed window). The route dependencies are in api/deps.py.

Counters live in the memory of one process. With several API instances each one counts on
its own, so the real limit is the configured value times the number of instances. A shared
store (PostgreSQL or Redis) is the next step for that case; see docs/recapz/12-security.md.

A limit of 0 in the settings turns that rule off.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.core.errors import AppError
from app.core.settings import get_settings

PRUNE_AT = 10_000  # entries; expired ones are dropped when the table grows past this


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}  # key -> (window start, hits)

    def hit(self, key: str, limit: int, window_seconds: int) -> int | None:
        """Count one request. None when allowed, else the seconds until the window ends."""
        now = self._clock()
        if len(self._windows) > PRUNE_AT:
            self._prune(now, window_seconds)
        start, count = self._windows.get(key, (now, 0))
        if now - start >= window_seconds:
            start, count = now, 0
        if count >= limit:
            return max(1, math.ceil(start + window_seconds - now))
        self._windows[key] = (start, count + 1)
        return None

    def _prune(self, now: float, window_seconds: int) -> None:
        # Windows differ per rule; the longest one is one hour, so keep anything newer.
        longest = max(window_seconds, 3600)
        self._windows = {k: v for k, v in self._windows.items() if now - v[0] < longest}

    def reset(self) -> None:
        self._windows.clear()


@dataclass(frozen=True)
class Rule:
    setting: str  # name of the Settings field that holds the limit
    window_seconds: int
    message: str


RULES: dict[str, Rule] = {
    "sign_in": Rule("rate_limit_sign_in_per_minute", 60, "Too many sign-in attempts."),
    "upload": Rule("rate_limit_upload_per_hour", 3600, "Too many uploads."),
    "ask": Rule("rate_limit_ask_per_minute", 60, "Too many questions."),
    "token_create": Rule("rate_limit_token_create_per_hour", 3600, "Too many tokens created."),
}

limiter = RateLimiter()


def retry_after_for(rule_name: str, key: str) -> int | None:
    """Count a request for the rule; None when allowed, else the Retry-After seconds."""
    rule = RULES[rule_name]
    limit: int = getattr(get_settings(), rule.setting)
    if limit <= 0:
        return None
    return limiter.hit(f"{rule_name}:{key}", limit, rule.window_seconds)


def rate_limited(rule_name: str, retry_after: int) -> AppError:
    return AppError(
        "rate_limited",
        f"{RULES[rule_name].message} Try again in {retry_after} seconds.",
        status_code=429,
        details={"retry_after_seconds": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


def check(rule_name: str, key: str) -> None:
    """Raise a 429 AppError when the key is over the limit of the rule."""
    retry_after = retry_after_for(rule_name, key)
    if retry_after is not None:
        raise rate_limited(rule_name, retry_after)
