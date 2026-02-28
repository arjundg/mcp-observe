"""Upstream MCP server registry.

Manages the catalog of backend MCP servers and discovers their tools.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from mcp_gateway.database import Database
from mcp_gateway.models import (
    HealthStatus,
    Tool,
    TransportType,
    Upstream,
    UpstreamCreate,
)

logger = logging.getLogger(__name__)


class Registry:
    """Manages upstream MCP server registration, discovery, and health checks."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._health_tasks: dict[str, asyncio.Task[None]] = {}

    # -------------------------------------------------------------------
    # Public API
    # -------------------------------------------------------------------

    async def register(self, req: UpstreamCreate) -> Upstream:
        """Register a new upstream MCP server and discover its tools."""
        existing = await self._db.get_upstream(req.name)
        if existing:
            raise ValueError(f"Upstream '{req.name}' already exists")

        upstream = Upstream(
            name=req.name,
            transport=req.transport,
            url=req.url,
            command=req.command,
            namespace=req.namespace,
            enabled=req.enabled,
            health_check_interval=req.health_check_interval,
        )
        await self._db.create_upstream(upstream)

        # Discover tools from the new upstream
        await self.refresh_tools(upstream.name)

        # Start health checking
        self._start_health_check(upstream)

        logger.info("Registered upstream: %s", upstream.name)
        return upstream

    async def unregister(self, name: str) -> bool:
        """Remove an upstream and its tools."""
        # Cancel health check
        task = self._health_tasks.pop(name, None)
        if task:
            task.cancel()

        deleted = await self._db.delete_upstream(name)
        if deleted:
            logger.info("Unregistered upstream: %s", name)
        return deleted

    async def list_upstreams(self) -> list[Upstream]:
        return await self._db.list_upstreams()

    async def get_upstream(self, name: str) -> Upstream | None:
        return await self._db.get_upstream(name)

    async def refresh_tools(self, name: str) -> list[Tool]:
        """Connect to an upstream and rediscover its tools."""
        upstream = await self._db.get_upstream(name)
        if not upstream:
            raise ValueError(f"Upstream '{name}' not found")

        try:
            tools_raw = await self._discover_tools(upstream)
            tools = self._build_tool_catalog(upstream, tools_raw)
            await self._db.set_tools_for_upstream(upstream.id, tools)
            await self._db.update_upstream_health(name, HealthStatus.HEALTHY)
            logger.info("Discovered %d tools from upstream '%s'", len(tools), name)
            return tools
        except Exception:
            logger.exception("Failed to discover tools from upstream '%s'", name)
            await self._db.update_upstream_health(name, HealthStatus.UNHEALTHY)
            return []

    async def list_tools(self) -> list[Tool]:
        """Return the full aggregated tool catalog."""
        return await self._db.list_tools()

    async def get_tool(self, name: str) -> Tool | None:
        return await self._db.get_tool(name)

    async def startup(self) -> None:
        """Initialize registry: refresh tools for all enabled upstreams."""
        upstreams = await self._db.list_upstreams()
        for upstream in upstreams:
            if upstream.enabled:
                await self.refresh_tools(upstream.name)
                self._start_health_check(upstream)

    async def shutdown(self) -> None:
        """Cancel all health check tasks."""
        for task in self._health_tasks.values():
            task.cancel()
        self._health_tasks.clear()

    # -------------------------------------------------------------------
    # Internal
    # -------------------------------------------------------------------

    async def _discover_tools(self, upstream: Upstream) -> list[dict[str, Any]]:
        """Connect to the upstream MCP server and list its tools.

        Returns raw tool dicts from the MCP tools/list response.
        """
        if upstream.transport == TransportType.HTTP:
            return await self._discover_tools_http(upstream)
        elif upstream.transport == TransportType.STDIO:
            return await self._discover_tools_stdio(upstream)
        else:
            raise ValueError(f"Unsupported transport: {upstream.transport}")

    async def _discover_tools_http(self, upstream: Upstream) -> list[dict[str, Any]]:
        """Discover tools from an HTTP-based MCP server."""
        import httpx

        if not upstream.url:
            raise ValueError(f"Upstream '{upstream.name}' has no URL configured")

        # Send a tools/list JSON-RPC request to the upstream
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                upstream.url,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/list",
                    "params": {},
                },
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            data = response.json()

        # Handle JSON-RPC response
        if "error" in data:
            raise RuntimeError(f"MCP error from '{upstream.name}': {data['error']}")

        result = data.get("result", {})
        return result.get("tools", [])

    async def _discover_tools_stdio(self, upstream: Upstream) -> list[dict[str, Any]]:
        """Discover tools from a stdio-based MCP server.

        Launches the process, sends an initialize + tools/list request, reads response.
        """
        import json

        if not upstream.command:
            raise ValueError(f"Upstream '{upstream.name}' has no command configured")

        proc = await asyncio.create_subprocess_exec(
            *upstream.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            # Send initialize
            init_req = json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "mcp-gateway", "version": "0.1.0"},
                },
            })
            assert proc.stdin is not None
            proc.stdin.write((init_req + "\n").encode())
            await proc.stdin.drain()

            # Read initialize response
            assert proc.stdout is not None
            await asyncio.wait_for(proc.stdout.readline(), timeout=10.0)

            # Send tools/list
            tools_req = json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            })
            proc.stdin.write((tools_req + "\n").encode())
            await proc.stdin.drain()

            # Read tools/list response
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=10.0)
            data = json.loads(line.decode())

            if "error" in data:
                raise RuntimeError(f"MCP error from '{upstream.name}': {data['error']}")

            result = data.get("result", {})
            return result.get("tools", [])
        finally:
            proc.kill()
            await proc.wait()

    def _build_tool_catalog(
        self, upstream: Upstream, tools_raw: list[dict[str, Any]]
    ) -> list[Tool]:
        """Convert raw MCP tool definitions to Tool models with namespace prefixing."""
        tools: list[Tool] = []
        for raw in tools_raw:
            original_name = raw.get("name", "")
            # Apply namespace prefix if configured
            if upstream.namespace:
                exposed_name = f"{upstream.namespace}__{original_name}"
            else:
                exposed_name = original_name

            tools.append(
                Tool(
                    name=exposed_name,
                    original_name=original_name,
                    upstream_id=upstream.id,
                    upstream_name=upstream.name,
                    description=raw.get("description", ""),
                    input_schema=raw.get("inputSchema", {}),
                )
            )
        return tools

    def _start_health_check(self, upstream: Upstream) -> None:
        """Launch a periodic health check task for an upstream."""
        if upstream.name in self._health_tasks:
            return

        async def _check_loop() -> None:
            while True:
                await asyncio.sleep(upstream.health_check_interval)
                try:
                    await self._discover_tools(upstream)
                    await self._db.update_upstream_health(upstream.name, HealthStatus.HEALTHY)
                except Exception:
                    logger.warning("Health check failed for upstream '%s'", upstream.name)
                    await self._db.update_upstream_health(upstream.name, HealthStatus.UNHEALTHY)

        self._health_tasks[upstream.name] = asyncio.create_task(_check_loop())
