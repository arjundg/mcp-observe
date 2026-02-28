"""Admin REST API for managing the MCP Gateway.

Provides endpoints for upstream registration, consumer management,
tool catalog browsing, and analytics.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Header

from mcp_gateway.auth import AuthManager
from mcp_gateway.database import Database
from mcp_gateway.models import (
    AnalyticsSummary,
    Consumer,
    ConsumerCreate,
    ConsumerWithKey,
    Tool,
    Upstream,
    UpstreamCreate,
)
from mcp_gateway.registry import Registry

router = APIRouter(prefix="/admin", tags=["admin"])

# These will be injected at server startup
_registry: Registry | None = None
_auth_manager: AuthManager | None = None
_db: Database | None = None


def init_admin(registry: Registry, auth_manager: AuthManager, db: Database) -> None:
    """Inject dependencies into the admin module. Called at server startup."""
    global _registry, _auth_manager, _db
    _registry = registry
    _auth_manager = auth_manager
    _db = db


def _get_registry() -> Registry:
    assert _registry is not None
    return _registry


def _get_auth() -> AuthManager:
    assert _auth_manager is not None
    return _auth_manager


def _get_db() -> Database:
    assert _db is not None
    return _db


async def _require_admin(authorization: str | None = Header(default=None)) -> None:
    """Dependency that verifies admin authentication."""
    _get_auth().verify_admin(authorization)


# ---------------------------------------------------------------------------
# Upstream management
# ---------------------------------------------------------------------------


@router.post("/upstreams", response_model=Upstream)
async def register_upstream(
    req: UpstreamCreate,
    _: None = Depends(_require_admin),
) -> Upstream:
    """Register a new upstream MCP server."""
    try:
        return await _get_registry().register(req)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/upstreams", response_model=list[Upstream])
async def list_upstreams(
    _: None = Depends(_require_admin),
) -> list[Upstream]:
    """List all registered upstream MCP servers."""
    return await _get_registry().list_upstreams()


@router.get("/upstreams/{name}", response_model=Upstream)
async def get_upstream(
    name: str,
    _: None = Depends(_require_admin),
) -> Upstream:
    """Get details for a specific upstream."""
    upstream = await _get_registry().get_upstream(name)
    if not upstream:
        raise HTTPException(status_code=404, detail=f"Upstream '{name}' not found")
    return upstream


@router.delete("/upstreams/{name}")
async def delete_upstream(
    name: str,
    _: None = Depends(_require_admin),
) -> dict[str, str]:
    """Remove an upstream MCP server and its tools."""
    deleted = await _get_registry().unregister(name)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Upstream '{name}' not found")
    return {"status": "deleted", "name": name}


@router.post("/upstreams/{name}/refresh", response_model=list[Tool])
async def refresh_upstream_tools(
    name: str,
    _: None = Depends(_require_admin),
) -> list[Tool]:
    """Refresh the tool catalog for an upstream."""
    try:
        return await _get_registry().refresh_tools(name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Consumer management
# ---------------------------------------------------------------------------


@router.post("/consumers", response_model=ConsumerWithKey)
async def create_consumer(
    req: ConsumerCreate,
    _: None = Depends(_require_admin),
) -> ConsumerWithKey:
    """Create a new consumer and return the API key (shown once)."""
    return await _get_auth().create_consumer(req)


@router.get("/consumers", response_model=list[Consumer])
async def list_consumers(
    _: None = Depends(_require_admin),
) -> list[Consumer]:
    """List all consumers (API key hashes are hidden)."""
    consumers = await _get_auth().list_consumers()
    # Mask the key hash in responses
    for c in consumers:
        c.api_key_hash = "***"
    return consumers


@router.delete("/consumers/{consumer_id}")
async def delete_consumer(
    consumer_id: str,
    _: None = Depends(_require_admin),
) -> dict[str, str]:
    """Revoke a consumer's access."""
    deleted = await _get_auth().delete_consumer(consumer_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Consumer not found")
    return {"status": "deleted", "id": consumer_id}


# ---------------------------------------------------------------------------
# Tool catalog
# ---------------------------------------------------------------------------


@router.get("/tools", response_model=list[Tool])
async def list_tools(
    _: None = Depends(_require_admin),
) -> list[Tool]:
    """List all tools in the aggregated catalog."""
    return await _get_registry().list_tools()


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


@router.get("/analytics/summary", response_model=AnalyticsSummary)
async def get_analytics_summary(
    hours: int = 24,
    _: None = Depends(_require_admin),
) -> AnalyticsSummary:
    """Get aggregated analytics for the last N hours."""
    since = datetime.now(timezone.utc).replace(
        hour=datetime.now(timezone.utc).hour - min(hours, 720),
    ) if hours < 720 else None
    return await _get_db().get_analytics_summary(since=since)


@router.get("/analytics/logs")
async def get_analytics_logs(
    limit: int = 100,
    consumer_id: str | None = None,
    tool_name: str | None = None,
    _: None = Depends(_require_admin),
) -> list[dict[str, Any]]:
    """Query recent call logs."""
    logs = await _get_db().list_call_logs(
        limit=min(limit, 1000),
        consumer_id=consumer_id,
        tool_name=tool_name,
    )
    return [log.model_dump() for log in logs]
