from app.mcp_server.gateway import bearer_token
from app.services.tokens import PREFIX_LENGTH, TOKEN_PREFIX, new_token


def scope(value: bytes | None) -> dict[str, object]:
    return {"headers": [] if value is None else [(b"authorization", value)]}


def test_bearer_token_parsing() -> None:
    assert bearer_token(scope(b"Bearer abc")) == "abc"
    assert bearer_token(scope(b"bearer  abc ")) == "abc"
    for value in (None, b"Bearer", b"Bearer  ", b"Basic abc", b"abc"):
        assert bearer_token(scope(value)) is None


def test_new_tokens_are_random_and_prefixed() -> None:
    a, b = new_token(), new_token()
    assert a != b and a.startswith(TOKEN_PREFIX) and len(a) >= 40
    assert len(a[:PREFIX_LENGTH]) == PREFIX_LENGTH
