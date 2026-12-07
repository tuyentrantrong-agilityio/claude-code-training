import pytest
from fastapi import Response

from app.api.v1.auth import _set_session_cookie
from app.core.settings import Settings
from tests.unit.prod_settings import PRODUCTION_KWARGS


def _cookie(app_env: str) -> str:
    if app_env == "production":
        settings = Settings(**PRODUCTION_KWARGS)
    else:
        settings = Settings(app_env=app_env, secret_key="test-secret-key")
    response = Response()
    _set_session_cookie(response, settings, "token-value")
    return response.headers["set-cookie"]


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_session_cookie_is_http_only_lax_and_site_wide(app_env: str) -> None:
    flags = [part.strip().lower() for part in _cookie(app_env).split(";")]
    assert "httponly" in flags
    assert "samesite=lax" in flags
    assert "path=/" in flags


def test_session_cookie_is_secure_outside_development() -> None:
    assert "secure" in _cookie("production").lower().split("; ")
    assert "secure" not in _cookie("development").lower().split("; ")
