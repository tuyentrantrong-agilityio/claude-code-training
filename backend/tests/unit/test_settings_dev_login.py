import pytest

from app.core.settings import Settings
from tests.unit.prod_settings import PRODUCTION_KWARGS


def test_dev_login_is_off_by_default() -> None:
    assert Settings(app_env="development").dev_login_enabled is False


def test_dev_login_is_allowed_in_development() -> None:
    assert Settings(app_env="development", dev_login_enabled=True).dev_login_enabled is True


@pytest.mark.parametrize("env", ["production", "staging", "test", ""])
def test_dev_login_is_refused_outside_development(env: str) -> None:
    with pytest.raises(ValueError, match="DEV_LOGIN_ENABLED can only be true"):
        Settings(app_env=env, dev_login_enabled=True, secret_key="x")


def test_dev_login_off_is_fine_in_production() -> None:
    assert Settings(**PRODUCTION_KWARGS).dev_login_enabled is False


def test_dev_login_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x")
    monkeypatch.setenv("DEV_LOGIN_ENABLED", "true")
    with pytest.raises(ValueError, match="DEV_LOGIN_ENABLED"):
        Settings()
