import pytest
from pydantic import ValidationError

from app.core.settings import DEV_SECRET_KEY, Settings
from tests.unit.prod_settings import PRODUCTION_ENV, PRODUCTION_KWARGS

REAL = {
    "provider_stt_batch": "deepgram",
    "provider_llm": "anthropic",
    "provider_embedding": "openai",
}


def _prod(**changes: object) -> Settings:
    return Settings(**{**PRODUCTION_KWARGS, **changes})  # type: ignore[arg-type]


def test_a_complete_production_configuration_starts() -> None:
    settings = _prod()
    assert settings.app_env == "production"
    assert settings.dev_login_enabled is False


def test_real_providers_start_without_the_fake_opt_in() -> None:
    settings = _prod(allow_fake_providers=False, **REAL)
    assert settings.provider_llm == "anthropic"


def test_unused_stream_and_tts_adapters_may_stay_fake() -> None:
    settings = _prod(
        allow_fake_providers=False, provider_stt_stream="fake", provider_tts="fake", **REAL
    )
    assert (settings.provider_stt_stream, settings.provider_tts) == ("fake", "fake")


@pytest.mark.parametrize(
    "secret",
    [
        DEV_SECRET_KEY,
        "short",
        "a" * 31,
        "a" * 40,
        "change-me-" + "x1y2z3w4" * 4,
        "REPLACE_WITH_A_RANDOM_VALUE_0123456789",
        "your-secret-key-goes-here-0123456789",
        "example-secret-key-0123456789abcdef",
    ],
)
def test_production_refuses_a_placeholder_or_short_secret(secret: str) -> None:
    with pytest.raises(ValueError, match="SECRET_KEY must be a random value"):
        _prod(secret_key=secret)


def test_production_refuses_a_missing_secret() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY is required"):
        _prod(secret_key="")


def test_a_32_character_random_secret_is_accepted() -> None:
    assert _prod(secret_key="0123456789abcdef0123456789abcdef").secret_key.startswith("0123")


def test_production_refuses_dev_login() -> None:
    with pytest.raises(ValueError, match="DEV_LOGIN_ENABLED"):
        _prod(dev_login_enabled=True)


@pytest.mark.parametrize("field", ["provider_stt_batch", "provider_llm", "provider_embedding"])
def test_production_refuses_a_fake_provider_without_the_opt_in(field: str) -> None:
    changes: dict[str, object] = {"allow_fake_providers": False, **REAL, field: "fake"}
    with pytest.raises(ValueError, match="ALLOW_FAKE_PROVIDERS=true") as info:
        _prod(**changes)
    assert field.upper() in str(info.value)


def test_fake_providers_are_fine_with_the_explicit_opt_in() -> None:
    settings = _prod(allow_fake_providers=True)
    assert settings.provider_llm == "fake"


def test_the_fake_opt_in_does_nothing_in_development() -> None:
    assert Settings(app_env="development").allow_fake_providers is False


@pytest.mark.parametrize("url", ["http://recapz.test", "http://localhost:5173", "recapz.test", ""])
def test_production_refuses_a_front_end_url_that_would_drop_secure_cookies(url: str) -> None:
    with pytest.raises(ValueError, match="FRONTEND_URL must start with https://"):
        _prod(frontend_url=url)


def test_google_redirect_must_be_https_once_google_is_configured() -> None:
    with pytest.raises(ValueError, match="GOOGLE_REDIRECT_URI"):
        _prod(google_client_id="id", google_redirect_uri="http://recapz.test/cb")
    ok = _prod(google_client_id="id", google_redirect_uri="https://recapz.test/cb")
    assert ok.google_client_id == "id"


def test_all_problems_are_reported_together() -> None:
    with pytest.raises(ValueError) as info:
        Settings(app_env="production", secret_key="short")
    message = str(info.value)
    assert "SECRET_KEY" in message
    assert "ALLOW_FAKE_PROVIDERS" in message
    assert "FRONTEND_URL" in message


def test_other_environments_keep_the_relaxed_rules() -> None:
    assert Settings(app_env="development").frontend_url == "http://localhost:5173"
    assert Settings(app_env="test", secret_key="x").secret_key == "x"


def test_production_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in PRODUCTION_ENV.items():
        monkeypatch.setenv(name, value)
    assert Settings().allow_fake_providers is True
    monkeypatch.setenv("ALLOW_FAKE_PROVIDERS", "false")
    with pytest.raises(ValidationError):
        Settings()
