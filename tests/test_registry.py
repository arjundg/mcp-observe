"""Tests for the upstream server registry."""

from __future__ import annotations

import pytest

from mcp_gateway.database import Database
from mcp_gateway.models import TransportType, UpstreamCreate
from mcp_gateway.registry import Registry


@pytest.mark.asyncio
async def test_register_upstream(db: Database) -> None:
    """Test registering and listing an upstream."""
    registry = Registry(db)

    req = UpstreamCreate(
        name="test-server",
        transport=TransportType.HTTP,
        url="http://localhost:3001/mcp",
        namespace="test",
    )
    upstream = await registry.register(req)

    assert upstream.name == "test-server"
    assert upstream.namespace == "test"
    assert upstream.transport == TransportType.HTTP

    # Should appear in list
    upstreams = await registry.list_upstreams()
    assert len(upstreams) == 1
    assert upstreams[0].name == "test-server"


@pytest.mark.asyncio
async def test_register_duplicate_upstream(db: Database) -> None:
    """Test that registering a duplicate name raises an error."""
    registry = Registry(db)

    req = UpstreamCreate(name="dup", transport=TransportType.HTTP, url="http://localhost:3001/mcp")
    await registry.register(req)

    with pytest.raises(ValueError, match="already exists"):
        await registry.register(req)


@pytest.mark.asyncio
async def test_unregister_upstream(db: Database) -> None:
    """Test removing an upstream."""
    registry = Registry(db)

    req = UpstreamCreate(name="to-remove", transport=TransportType.HTTP, url="http://localhost:3001/mcp")
    await registry.register(req)
    assert len(await registry.list_upstreams()) == 1

    deleted = await registry.unregister("to-remove")
    assert deleted is True
    assert len(await registry.list_upstreams()) == 0

    # Deleting non-existent should return False
    assert await registry.unregister("to-remove") is False


@pytest.mark.asyncio
async def test_get_upstream(db: Database) -> None:
    """Test getting a specific upstream by name."""
    registry = Registry(db)

    req = UpstreamCreate(name="findme", transport=TransportType.HTTP, url="http://localhost:3001/mcp")
    await registry.register(req)

    found = await registry.get_upstream("findme")
    assert found is not None
    assert found.name == "findme"

    not_found = await registry.get_upstream("nope")
    assert not_found is None
