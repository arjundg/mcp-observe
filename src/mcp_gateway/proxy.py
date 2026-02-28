"""MCP proxy — routes tool calls to the correct upstream MCP server."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from mcp_gateway.models import (
    CallLog,
    CallStatus,
    Consumer,
    Tool,
    TransportType,
    Upstream,
)
from mcp_gateway.registry import Registry

logger = logging.getLogger(__name__)


class Proxy:
    """Forwards MCP tool calls to the correct upstream and records analytics."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry
        self._http_client: httpx.AsyncClient | None = None

    async def startup(self) -> None:
        self._http_client = httpx.AsyncClient(timeout=60.0)

    async def shutdown(self) -> None:
        if self._http_client:
            await self._http_client.aclose()

    # -------------------------------------------------------------------
    # Core proxy methods
    # -------------------------------------------------------------------

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        consumer: Consumer | None = None,
    ) -> tuple[Any, CallLog]:
        """Route a tools/call to the correct upstream and return the result.

        Returns:
            A tuple of (result, call_log) where result is the MCP tool result
            and call_log contains timing/status information.
        """
        start = time.monotonic()

        # Resolve tool → upstream
        tool = await self._registry.get_tool(tool_name)
        if not tool:
            raise ToolNotFoundError(f"Tool '{tool_name}' not found in the gateway catalog")

        upstream = await self._registry.get_upstream(tool.upstream_name)
        if not upstream:
            raise UpstreamNotFoundError(
                f"Upstream '{tool.upstream_name}' for tool '{tool_name}' not found"
            )

        if not upstream.enabled:
            raise UpstreamDisabledError(
                f"Upstream '{upstream.name}' is disabled"
            )

        # Check consumer permissions
        if consumer:
            self._check_permissions(consumer, tool, upstream)

        # Forward the call
        try:
            result = await self._forward_tool_call(upstream, tool, arguments)
            elapsed_ms = (time.monotonic() - start) * 1000

            call_log = CallLog(
                consumer_id=consumer.id if consumer else "anonymous",
                consumer_name=consumer.name if consumer else "anonymous",
                tool_name=tool_name,
                upstream_id=upstream.id,
                upstream_name=upstream.name,
                latency_ms=round(elapsed_ms, 2),
                status=CallStatus.SUCCESS,
            )
            return result, call_log

        except Exception as exc:
            elapsed_ms = (time.monotonic() - start) * 1000
            call_log = CallLog(
                consumer_id=consumer.id if consumer else "anonymous",
                consumer_name=consumer.name if consumer else "anonymous",
                tool_name=tool_name,
                upstream_id=upstream.id,
                upstream_name=upstream.name,
                latency_ms=round(elapsed_ms, 2),
                status=CallStatus.ERROR,
                error_message=str(exc),
            )
            raise ToolCallError(str(exc), call_log=call_log) from exc

    async def list_tools(self, consumer: Consumer | None = None) -> list[Tool]:
        """Return the aggregated tool catalog, filtered by consumer permissions."""
        all_tools = await self._registry.list_tools()

        if not consumer:
            return all_tools

        return [t for t in all_tools if self._tool_allowed(consumer, t)]

    # -------------------------------------------------------------------
    # Internal forwarding
    # -------------------------------------------------------------------

    async def _forward_tool_call(
        self,
        upstream: Upstream,
        tool: Tool,
        arguments: dict[str, Any],
    ) -> Any:
        """Forward a tool call to the upstream MCP server."""
        if upstream.transport == TransportType.HTTP:
            return await self._forward_http(upstream, tool, arguments)
        elif upstream.transport == TransportType.STDIO:
            return await self._forward_stdio(upstream, tool, arguments)
        else:
            raise ValueError(f"Unsupported transport: {upstream.transport}")

    async def _forward_http(
        self,
        upstream: Upstream,
        tool: Tool,
        arguments: dict[str, Any],
    ) -> Any:
        """Forward via HTTP JSON-RPC to the upstream."""
        assert self._http_client is not None
        assert upstream.url is not None

        response = await self._http_client.post(
            upstream.url,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": tool.original_name,
                    "arguments": arguments,
                },
            },
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

        if "error" in data:
            raise RuntimeError(f"Upstream error: {data['error']}")

        return data.get("result", {})

    async def _forward_stdio(
        self,
        upstream: Upstream,
        tool: Tool,
        arguments: dict[str, Any],
    ) -> Any:
        """Forward via stdio subprocess to the upstream."""
        assert upstream.command is not None

        proc = await asyncio.create_subprocess_exec(
            *upstream.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            # Initialize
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
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write((init_req + "\n").encode())
            await proc.stdin.drain()
            await asyncio.wait_for(proc.stdout.readline(), timeout=10.0)

            # Call tool
            call_req = json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": tool.original_name,
                    "arguments": arguments,
                },
            })
            proc.stdin.write((call_req + "\n").encode())
            await proc.stdin.drain()

            line = await asyncio.wait_for(proc.stdout.readline(), timeout=30.0)
            data = json.loads(line.decode())

            if "error" in data:
                raise RuntimeError(f"Upstream error: {data['error']}")

            return data.get("result", {})
        finally:
            proc.kill()
            await proc.wait()

    # -------------------------------------------------------------------
    # Permissions
    # -------------------------------------------------------------------

    def _check_permissions(self, consumer: Consumer, tool: Tool, upstream: Upstream) -> None:
        """Raise PermissionError if consumer isn't allowed to call this tool."""
        if not self._tool_allowed(consumer, tool):
            raise PermissionError(
                f"Consumer '{consumer.name}' is not authorized to call tool '{tool.name}'"
            )

    def _tool_allowed(self, consumer: Consumer, tool: Tool) -> bool:
        """Check if a consumer is permitted to use a tool."""
        perms = consumer.permissions

        # Check upstream-level permissions
        if perms.allowed_upstreams is not None:
            if tool.upstream_name not in perms.allowed_upstreams:
                return False

        # Check tool-level permissions
        if perms.allowed_tools is not None:
            if tool.name not in perms.allowed_tools:
                return False

        return True


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ToolNotFoundError(Exception):
    pass


class UpstreamNotFoundError(Exception):
    pass


class UpstreamDisabledError(Exception):
    pass


class ToolCallError(Exception):
    def __init__(self, message: str, call_log: CallLog | None = None) -> None:
        super().__init__(message)
        self.call_log = call_log
