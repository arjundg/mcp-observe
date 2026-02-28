"""Tests for authentication."""

from __future__ import annotations

import pytest

from mcp_gateway.auth import (
    AuthManager,
    generate_api_key,
    hash_api_key,
    verify_api_key,
)
from mcp_gateway.database import Database
from mcp_gateway.models import ConsumerCreate


def test_generate_api_key() -> None:
    """Generated keys should have the correct prefix and be unique."""
    key1 = generate_api_key()
    key2 = generate_api_key()
    assert key1.startswith("mcpgw_")
    assert key2.startswith("mcpgw_")
    assert key1 != key2


def test_hash_and_verify() -> None:
    """API key hashing and verification should work correctly."""
    key = "mcpgw_test_key_123"
    hashed = hash_api_key(key)
    assert hashed != key
    assert verify_api_key(key, hashed) is True
    assert verify_api_key("wrong_key", hashed) is False


@pytest.mark.asyncio
async def test_create_and_authenticate_consumer(db: Database) -> None:
    """Test full consumer creation and authentication flow."""
    auth = AuthManager(db)

    result = await auth.create_consumer(
        ConsumerCreate(name="test-agent", rate_limit=100)
    )
    assert result.api_key.startswith("mcpgw_")
    assert result.consumer.name == "test-agent"

    # Authenticate with the key
    consumer = await auth.authenticate(result.api_key)
    assert consumer is not None
    assert consumer.name == "test-agent"

    # Authenticate with Bearer prefix
    consumer = await auth.authenticate(f"Bearer {result.api_key}")
    assert consumer is not None


@pytest.mark.asyncio
async def test_authenticate_invalid_key(db: Database) -> None:
    """Invalid API key should raise an error."""
    from fastapi import HTTPException

    auth = AuthManager(db)

    with pytest.raises(HTTPException) as exc_info:
        await auth.authenticate("mcpgw_invalid_key")
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_authenticate_no_key(db: Database) -> None:
    """No API key should return None (anonymous)."""
    auth = AuthManager(db)
    result = await auth.authenticate(None)
    assert result is None


@pytest.mark.asyncio
async def test_delete_consumer(db: Database) -> None:
    """Test consumer deletion."""
    auth = AuthManager(db)

    result = await auth.create_consumer(ConsumerCreate(name="to-delete"))
    assert await auth.delete_consumer(result.consumer.id) is True
    assert await auth.delete_consumer(result.consumer.id) is False  # already deleted


@pytest.mark.asyncio
async def test_admin_verification() -> None:
    """Test admin key verification."""
    from fastapi import HTTPException

    db_mock = None  # Admin verification doesn't need DB
    auth = AuthManager(db=None, admin_key="secret-admin-key")  # type: ignore

    # Valid admin key — should not raise
    auth.verify_admin("secret-admin-key")
    auth.verify_admin("Bearer secret-admin-key")

    # Invalid admin key
    with pytest.raises(HTTPException) as exc_info:
        auth.verify_admin("wrong-key")
    assert exc_info.value.status_code == 403

    # No key
    with pytest.raises(HTTPException):
        auth.verify_admin(None)


@pytest.mark.asyncio
async def test_admin_no_key_configured() -> None:
    """When no admin key is configured, admin API should be open."""
    auth = AuthManager(db=None, admin_key=None)  # type: ignore
    # Should not raise
    auth.verify_admin(None)
    auth.verify_admin("anything")
