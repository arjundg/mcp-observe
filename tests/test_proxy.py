"""Tests for the proxy and tool routing."""

from __future__ import annotations

import pytest

from mcp_gateway.database import Database
from mcp_gateway.models import Consumer, ConsumerPermissions, Tool
from mcp_gateway.proxy import Proxy, ToolNotFoundError
from mcp_gateway.registry import Registry


@pytest.mark.asyncio
async def test_list_tools_empty(db: Database) -> None:
    """Empty registry should return no tools."""
    registry = Registry(db)
    proxy = Proxy(registry)
    await proxy.startup()

    tools = await proxy.list_tools()
    assert tools == []

    await proxy.shutdown()


@pytest.mark.asyncio
async def test_list_tools_filtered_by_permissions(db: Database) -> None:
    """Consumer permissions should filter the tool list."""
    registry = Registry(db)
    proxy = Proxy(registry)
    await proxy.startup()

    # Manually insert tools into DB for this test
    tool1 = Tool(
        name="weather__get_forecast",
        original_name="get_forecast",
        upstream_id="up1",
        upstream_name="weather",
        description="Get weather",
    )
    tool2 = Tool(
        name="db__query",
        original_name="query",
        upstream_id="up2",
        upstream_name="database",
        description="Run query",
    )
    await db.set_tools_for_upstream("up1", [tool1])
    await db.set_tools_for_upstream("up2", [tool2])

    # Consumer with restricted perms
    consumer = Consumer(
        name="restricted",
        api_key_hash="xxx",
        permissions=ConsumerPermissions(allowed_tools=["weather__get_forecast"]),
    )

    tools = await proxy.list_tools(consumer)
    assert len(tools) == 1
    assert tools[0].name == "weather__get_forecast"

    # Consumer with upstream-level perms
    consumer2 = Consumer(
        name="db-only",
        api_key_hash="xxx",
        permissions=ConsumerPermissions(allowed_upstreams=["database"]),
    )

    tools2 = await proxy.list_tools(consumer2)
    assert len(tools2) == 1
    assert tools2[0].name == "db__query"

    await proxy.shutdown()


@pytest.mark.asyncio
async def test_call_tool_not_found(db: Database) -> None:
    """Calling a non-existent tool should raise ToolNotFoundError."""
    registry = Registry(db)
    proxy = Proxy(registry)
    await proxy.startup()

    with pytest.raises(ToolNotFoundError):
        await proxy.call_tool("nonexistent_tool", {})

    await proxy.shutdown()
