"""The API routes under /api/v1, read from the generated OpenAPI schema.

The schema is the public way to list routes (FastAPI keeps its router tree private), so
new routes show up here without any edit. A route declared with include_in_schema=False
would be missed; none exist, and the route tests below would need an explicit entry.
"""

import re
import uuid

from app.main import app

API_PREFIX = "/api/v1"
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def operations() -> list[tuple[str, str]]:
    """Sorted (METHOD, path template) pairs for every route under /api/v1."""
    found = [
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith(API_PREFIX)
        for method in item
        if method in HTTP_METHODS
    ]
    return sorted(found)


def path_params(path: str) -> list[str]:
    return re.findall(r"{(\w+)}", path)


def fill(path: str, values: dict[str, object] | None = None) -> str:
    """Replace each {param}: from values when given, else with a random UUID."""
    values = values or {}
    return re.sub(r"{(\w+)}", lambda m: str(values.get(m.group(1), uuid.uuid4())), path)
