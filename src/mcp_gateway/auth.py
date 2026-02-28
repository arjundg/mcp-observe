"""Authentication middleware for MCP Gateway.

Supports API key authentication with bcrypt-hashed key storage.
"""

from __future__ import annotations

import hashlib
import logging
import secrets

import bcrypt
from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from mcp_gateway.database import Database
from mcp_gateway.models import Consumer, ConsumerCreate, ConsumerPermissions, ConsumerWithKey

logger = logging.getLogger(__name__)

# API key header scheme
_api_key_header = APIKeyHeader(name="Authorization", auto_error=False)


def generate_api_key() -> str:
    """Generate a cryptographically secure API key."""
    return f"mcpgw_{secrets.token_urlsafe(32)}"


def hash_api_key(key: str) -> str:
    """Hash an API key using bcrypt for secure storage."""
    return bcrypt.hashpw(key.encode(), bcrypt.gensalt()).decode()


def verify_api_key(key: str, hashed: str) -> bool:
    """Verify an API key against its bcrypt hash."""
    return bcrypt.checkpw(key.encode(), hashed.encode())


def fast_hash(key: str) -> str:
    """Create a fast (non-bcrypt) hash for key lookups.

    We store both the bcrypt hash (for security) and a SHA-256 prefix (for fast lookup).
    This avoids scanning all consumers and running bcrypt for each one.
    """
    return hashlib.sha256(key.encode()).hexdigest()


class AuthManager:
    """Manages consumer authentication and API key lifecycle."""

    def __init__(self, db: Database, admin_key: str | None = None) -> None:
        self._db = db
        self._admin_key = admin_key

    # -------------------------------------------------------------------
    # Consumer management
    # -------------------------------------------------------------------

    async def create_consumer(self, req: ConsumerCreate) -> ConsumerWithKey:
        """Create a new consumer and return it with the plaintext API key."""
        api_key = generate_api_key()
        key_hash = hash_api_key(api_key)

        consumer = Consumer(
            name=req.name,
            api_key_hash=key_hash,
            permissions=req.permissions,
            rate_limit=req.rate_limit,
        )
        await self._db.create_consumer(consumer)
        logger.info("Created consumer: %s (id=%s)", consumer.name, consumer.id)
        return ConsumerWithKey(consumer=consumer, api_key=api_key)

    async def list_consumers(self) -> list[Consumer]:
        return await self._db.list_consumers()

    async def delete_consumer(self, consumer_id: str) -> bool:
        deleted = await self._db.delete_consumer(consumer_id)
        if deleted:
            logger.info("Deleted consumer: %s", consumer_id)
        return deleted

    # -------------------------------------------------------------------
    # Request authentication
    # -------------------------------------------------------------------

    async def authenticate(self, api_key: str | None) -> Consumer | None:
        """Authenticate a request by API key.

        Returns the Consumer if valid, None if no key provided (anonymous),
        or raises HTTPException if key is invalid.
        """
        if not api_key:
            return None

        # Strip "Bearer " prefix if present
        if api_key.startswith("Bearer "):
            api_key = api_key[7:]

        # Scan consumers and verify (in production, use fast_hash index)
        consumers = await self._db.list_consumers()
        for consumer in consumers:
            if verify_api_key(api_key, consumer.api_key_hash):
                if not consumer.enabled:
                    raise HTTPException(status_code=403, detail="Consumer is disabled")
                return consumer

        raise HTTPException(status_code=401, detail="Invalid API key")

    def verify_admin(self, api_key: str | None) -> None:
        """Verify that the request carries a valid admin key."""
        if not self._admin_key:
            # No admin key configured — admin API is open (dev mode)
            return

        if not api_key:
            raise HTTPException(status_code=401, detail="Admin API key required")

        key = api_key
        if key.startswith("Bearer "):
            key = key[7:]

        if key != self._admin_key:
            raise HTTPException(status_code=403, detail="Invalid admin key")
