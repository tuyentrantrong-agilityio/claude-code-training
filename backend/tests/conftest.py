"""Suite-wide safety net: tests never reach the paid AI providers.

Two layers (details in docs/claude/testing.md):

1. Configuration: the provider settings are forced to the fakes and the API keys are
   emptied before any settings are read, whatever the developer's shell or .env says.
2. The network guard (tests/network_guard.py): an autouse fixture that fails any test
   that tries to connect to api.deepgram.com, api.anthropic.com or api.openai.com.
"""

import os
from collections.abc import Iterator

import pytest

from tests import network_guard

_FORCED_ENV = {
    "PROVIDER_STT_BATCH": "fake",
    "PROVIDER_STT_STREAM": "fake",
    "PROVIDER_LLM": "fake",
    "PROVIDER_EMBEDDING": "fake",
    "PROVIDER_TTS": "fake",
    "DEEPGRAM_API_KEY": "",
    "ANTHROPIC_API_KEY": "",
    "OPENAI_API_KEY": "",
}


def pytest_configure(config: pytest.Config) -> None:
    os.environ.update(_FORCED_ENV)


@pytest.fixture(autouse=True)
def network_guard_active() -> Iterator[network_guard.NetworkGuard]:
    # Own MonkeyPatch, not the test's: sharing it would delay the test's env undo until after
    # the other fixtures' teardown and leak settings between tests.
    with pytest.MonkeyPatch.context() as patcher, network_guard.installed(patcher) as guard:
        yield guard
        # Also fail when the code under test swallowed the exception.
        assert not guard.violations, "paid provider hosts were contacted: " + "; ".join(
            guard.violations
        )
