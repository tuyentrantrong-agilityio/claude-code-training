from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.api.v1 import api_router
from app.core.errors import register_error_handlers
from app.core.log import RequestLogMiddleware, bind_path_ids, configure_logging
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.settings import get_settings
from app.mcp_server.gateway import MCP_PATH, McpGateway


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    gateway = McpGateway()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with gateway.start():
            yield

    app = FastAPI(title="Recapz API", lifespan=lifespan, dependencies=[Depends(bind_path_ids)])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestLogMiddleware)
    # Added last, so it is the outermost middleware and also covers CORS preflight answers.
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.app_env != "development")
    register_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    # Not in the OpenAPI schema: the MCP endpoint speaks JSON-RPC, not REST.
    app.router.routes.append(Route(MCP_PATH, endpoint=gateway))
    return app


app = create_app()
