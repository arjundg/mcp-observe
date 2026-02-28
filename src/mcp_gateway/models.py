"""Pydantic data models for MCP Gateway entities."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class TransportType(str, Enum):
    HTTP = "http"
    STDIO = "stdio"


class HealthStatus(str, Enum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class CallStatus(str, Enum):
    SUCCESS = "success"
    ERROR = "error"


# ---------------------------------------------------------------------------
# Upstream (registered MCP server)
# ---------------------------------------------------------------------------

class UpstreamCreate(BaseModel):
    """Request body for registering a new upstream MCP server."""

    name: str = Field(..., min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    transport: TransportType = TransportType.HTTP
    url: str | None = None
    command: list[str] | None = None
    namespace: str | None = Field(
        default=None,
        max_length=50,
        pattern=r"^[a-zA-Z0-9_]+$",
        description="Prefix added to tool names to avoid conflicts (e.g., 'weather')",
    )
    enabled: bool = True
    health_check_interval: int = Field(default=30, ge=5, le=3600)


class Upstream(BaseModel):
    """A registered upstream MCP server."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    transport: TransportType = TransportType.HTTP
    url: str | None = None
    command: list[str] | None = None
    namespace: str | None = None
    enabled: bool = True
    health_status: HealthStatus = HealthStatus.UNKNOWN
    health_check_interval: int = 30
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Tool (discovered from upstream)
# ---------------------------------------------------------------------------

class Tool(BaseModel):
    """A tool exposed through the gateway, discovered from an upstream."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str  # as exposed to consumers (may include namespace prefix)
    original_name: str  # as known to the upstream
    upstream_id: str
    upstream_name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Consumer (API key holder)
# ---------------------------------------------------------------------------

class ConsumerCreate(BaseModel):
    """Request body for creating a new consumer."""

    name: str = Field(..., min_length=1, max_length=100)
    permissions: ConsumerPermissions = Field(default_factory=lambda: ConsumerPermissions())
    rate_limit: int = Field(default=60, ge=1, description="Requests per minute")


class ConsumerPermissions(BaseModel):
    """What a consumer is allowed to access."""

    allowed_tools: list[str] | None = None  # None = all tools
    allowed_upstreams: list[str] | None = None  # None = all upstreams


class Consumer(BaseModel):
    """A registered consumer with an API key."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    api_key_hash: str = ""
    permissions: ConsumerPermissions = Field(default_factory=ConsumerPermissions)
    rate_limit: int = 60
    enabled: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConsumerWithKey(BaseModel):
    """Consumer response that includes the plaintext API key (only on creation)."""

    consumer: Consumer
    api_key: str  # plaintext, shown once


# ---------------------------------------------------------------------------
# Analytics / Call logs
# ---------------------------------------------------------------------------

class CallLog(BaseModel):
    """A record of a single tool call through the gateway."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    consumer_id: str
    consumer_name: str
    tool_name: str
    upstream_id: str
    upstream_name: str
    latency_ms: float
    status: CallStatus
    error_message: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AnalyticsSummary(BaseModel):
    """Aggregated analytics summary."""

    total_calls: int = 0
    success_count: int = 0
    error_count: int = 0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    calls_by_tool: dict[str, int] = Field(default_factory=dict)
    calls_by_consumer: dict[str, int] = Field(default_factory=dict)
    calls_by_upstream: dict[str, int] = Field(default_factory=dict)
