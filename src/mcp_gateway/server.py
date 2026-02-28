"""Main MCP Gateway server.

Combines the MCP proxy endpoint, admin API, and health check
into a single FastAPI application.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from mcp_gateway import __version__
from mcp_gateway.admin import init_admin, router as admin_router
from mcp_gateway.auth import AuthManager
from mcp_gateway.config import GatewayConfig, UpstreamConfig, load_config
from mcp_gateway.database import Database
from mcp_gateway.models import TransportType, UpstreamCreate
from mcp_gateway.proxy import Proxy, ToolCallError, ToolNotFoundError
from mcp_gateway.ratelimit import RateLimiter
from mcp_gateway.registry import Registry

logger = logging.getLogger(__name__)


def create_app(config: GatewayConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""

    if config is None:
        config = load_config()

    # Shared state — initialized in lifespan
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # --- Startup ---
        logging.basicConfig(
            level=getattr(logging, config.server.log_level.upper(), logging.INFO),
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )
        logger.info("Starting MCP Gateway v%s", __version__)

        # Database
        db = Database(config.database.url)
        await db.connect()
        state["db"] = db

        # Registry
        registry = Registry(db)
        state["registry"] = registry

        # Pre-register configured upstreams
        for upstream_cfg in config.upstreams:
            try:
                existing = await registry.get_upstream(upstream_cfg.name)
                if not existing:
                    await registry.register(
                        UpstreamCreate(
                            name=upstream_cfg.name,
                            transport=TransportType(upstream_cfg.transport),
                            url=upstream_cfg.url,
                            command=upstream_cfg.command,
                            namespace=upstream_cfg.namespace,
                            enabled=upstream_cfg.enabled,
                            health_check_interval=upstream_cfg.health_check_interval,
                        )
                    )
                    logger.info("Pre-registered upstream: %s", upstream_cfg.name)
            except Exception:
                logger.exception("Failed to pre-register upstream: %s", upstream_cfg.name)

        await registry.startup()

        # Auth
        auth_manager = AuthManager(db, admin_key=config.auth.admin_key)
        state["auth"] = auth_manager

        # Rate limiter
        rate_limiter = RateLimiter(default_rpm=config.rate_limit.default_rpm)
        state["rate_limiter"] = rate_limiter

        # Proxy
        proxy = Proxy(registry)
        await proxy.startup()
        state["proxy"] = proxy

        # Admin API wiring
        init_admin(registry, auth_manager, db)

        logger.info("MCP Gateway ready on %s:%d", config.server.host, config.server.port)
        yield

        # --- Shutdown ---
        logger.info("Shutting down MCP Gateway")
        await proxy.shutdown()
        await registry.shutdown()
        await db.close()

    app = FastAPI(
        title="MCP Gateway",
        description="API Management for Model Context Protocol servers",
        version=__version__,
        lifespan=lifespan,
    )

    # CORS (permissive for development)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include admin API routes
    app.include_router(admin_router)

    # -------------------------------------------------------------------
    # MCP Endpoint (Streamable HTTP)
    # -------------------------------------------------------------------

    @app.post("/mcp")
    async def mcp_endpoint(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        """Main MCP JSON-RPC endpoint.

        AI clients connect here. The gateway handles authentication,
        rate limiting, and proxies to the correct upstream.
        """
        proxy: Proxy = state["proxy"]
        auth_manager: AuthManager = state["auth"]
        rate_limiter: RateLimiter = state["rate_limiter"]

        # Parse JSON-RPC request
        try:
            body = await request.json()
        except Exception:
            return _jsonrpc_error(None, -32700, "Parse error")

        method = body.get("method")
        params = body.get("params", {})
        req_id = body.get("id")

        # Authenticate (if enabled)
        consumer = None
        if config.auth.enabled:
            try:
                consumer = await auth_manager.authenticate(authorization)
            except HTTPException as exc:
                return _jsonrpc_error(req_id, -32000, exc.detail)

        # Rate limit check
        if config.rate_limit.enabled and consumer:
            result = rate_limiter.check(consumer.id, consumer.rate_limit)
            if not result.allowed:
                return _jsonrpc_error(
                    req_id, -32000, "Rate limit exceeded", data={
                        "limit": result.limit,
                        "remaining": result.remaining,
                    }
                )

        # Route by MCP method
        try:
            if method == "initialize":
                return _jsonrpc_result(req_id, {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "mcp-gateway",
                        "version": __version__,
                    },
                })

            elif method == "tools/list":
                tools = await proxy.list_tools(consumer)
                return _jsonrpc_result(req_id, {
                    "tools": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "inputSchema": t.input_schema,
                        }
                        for t in tools
                    ]
                })

            elif method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments", {})
                result, call_log = await proxy.call_tool(
                    tool_name, arguments, consumer
                )
                # Record analytics asynchronously
                db: Database = state["db"]
                await db.record_call(call_log)
                return _jsonrpc_result(req_id, result)

            elif method == "notifications/initialized":
                # Client notification — no response needed for notifications
                return JSONResponse(content=None, status_code=204)

            elif method == "ping":
                return _jsonrpc_result(req_id, {})

            else:
                return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

        except ToolNotFoundError as exc:
            return _jsonrpc_error(req_id, -32602, str(exc))
        except PermissionError as exc:
            return _jsonrpc_error(req_id, -32000, str(exc))
        except ToolCallError as exc:
            if exc.call_log:
                db = state["db"]
                await db.record_call(exc.call_log)
            return _jsonrpc_error(req_id, -32000, str(exc))
        except Exception as exc:
            logger.exception("Unexpected error handling MCP request")
            return _jsonrpc_error(req_id, -32603, "Internal error")

    # -------------------------------------------------------------------
    # Health check
    # -------------------------------------------------------------------

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


# ---------------------------------------------------------------------------
# JSON-RPC helpers
# ---------------------------------------------------------------------------

def _jsonrpc_result(req_id: Any, result: Any) -> JSONResponse:
    return JSONResponse(content={
        "jsonrpc": "2.0",
        "id": req_id,
        "result": result,
    })


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return JSONResponse(
        content={"jsonrpc": "2.0", "id": req_id, "error": error},
        status_code=200,  # JSON-RPC errors are still 200
    )
