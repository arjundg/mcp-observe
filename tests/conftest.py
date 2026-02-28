"""Shared test fixtures for MCP Gateway tests."""

from __future__ import annotations

import asyncio
from typing import AsyncGenerator

import pytest
import pytest_asyncio

from mcp_gateway.config import GatewayConfig
from mcp_gateway.database import Database


@pytest_asyncio.fixture
async def db(tmp_path) -> AsyncGenerator[Database, None]:
    """Create an in-memory database for testing."""
    db_path = str(tmp_path / "test.db")
    database = Database(f"sqlite+aiosqlite:///{db_path}")
    await database.connect()
    yield database
    await database.close()


@pytest.fixture
def config() -> GatewayConfig:
    """Return a test configuration."""
    return GatewayConfig(
        auth={"enabled": False},
        rate_limit={"enabled": False},
    )
