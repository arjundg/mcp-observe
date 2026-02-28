"""Database layer for MCP Gateway.

Uses aiosqlite for async SQLite access. All persistence goes through this module.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from mcp_gateway.models import (
    AnalyticsSummary,
    CallLog,
    CallStatus,
    Consumer,
    ConsumerPermissions,
    HealthStatus,
    Tool,
    TransportType,
    Upstream,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS upstreams (
    id TEXT PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    transport TEXT NOT NULL DEFAULT 'http',
    url TEXT,
    command TEXT,  -- JSON array
    namespace TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    health_status TEXT NOT NULL DEFAULT 'unknown',
    health_check_interval INTEGER NOT NULL DEFAULT 30,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tools (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    original_name TEXT NOT NULL,
    upstream_id TEXT NOT NULL REFERENCES upstreams(id) ON DELETE CASCADE,
    upstream_name TEXT NOT NULL,
    description TEXT DEFAULT '',
    input_schema TEXT DEFAULT '{}',  -- JSON
    UNIQUE(name)
);

CREATE TABLE IF NOT EXISTS consumers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    api_key_hash TEXT NOT NULL,
    permissions TEXT DEFAULT '{}',  -- JSON
    rate_limit INTEGER NOT NULL DEFAULT 60,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_logs (
    id TEXT PRIMARY KEY,
    consumer_id TEXT NOT NULL,
    consumer_name TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    upstream_id TEXT NOT NULL,
    upstream_name TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_call_logs_created_at ON call_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_call_logs_consumer_id ON call_logs(consumer_id);
CREATE INDEX IF NOT EXISTS idx_call_logs_tool_name ON call_logs(tool_name);
CREATE INDEX IF NOT EXISTS idx_tools_upstream_id ON tools(upstream_id);
"""


class Database:
    """Async database interface for MCP Gateway."""

    def __init__(self, url: str) -> None:
        # Extract file path from SQLite URL (e.g., "sqlite+aiosqlite:///gateway.db")
        path = url
        for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
            if path.startswith(prefix):
                path = path[len(prefix):]
                break
        self._db_path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open the database connection and ensure schema exists."""
        logger.info("Connecting to database: %s", self._db_path)
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(_SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "Database not connected"
        return self._conn

    # -------------------------------------------------------------------
    # Upstreams
    # -------------------------------------------------------------------

    async def create_upstream(self, upstream: Upstream) -> None:
        await self.conn.execute(
            """INSERT INTO upstreams
               (id, name, transport, url, command, namespace, enabled,
                health_status, health_check_interval, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                upstream.id,
                upstream.name,
                upstream.transport.value,
                upstream.url,
                json.dumps(upstream.command) if upstream.command else None,
                upstream.namespace,
                int(upstream.enabled),
                upstream.health_status.value,
                upstream.health_check_interval,
                upstream.created_at.isoformat(),
                upstream.updated_at.isoformat(),
            ),
        )
        await self.conn.commit()

    async def get_upstream(self, name: str) -> Upstream | None:
        cursor = await self.conn.execute(
            "SELECT * FROM upstreams WHERE name = ?", (name,)
        )
        row = await cursor.fetchone()
        return _row_to_upstream(row) if row else None

    async def list_upstreams(self) -> list[Upstream]:
        cursor = await self.conn.execute("SELECT * FROM upstreams ORDER BY name")
        rows = await cursor.fetchall()
        return [_row_to_upstream(r) for r in rows]

    async def update_upstream_health(self, name: str, status: HealthStatus) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.conn.execute(
            "UPDATE upstreams SET health_status = ?, updated_at = ? WHERE name = ?",
            (status.value, now, name),
        )
        await self.conn.commit()

    async def delete_upstream(self, name: str) -> bool:
        cursor = await self.conn.execute(
            "DELETE FROM upstreams WHERE name = ?", (name,)
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    # -------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------

    async def set_tools_for_upstream(self, upstream_id: str, tools: list[Tool]) -> None:
        """Replace all tools for an upstream with a new set."""
        await self.conn.execute(
            "DELETE FROM tools WHERE upstream_id = ?", (upstream_id,)
        )
        for tool in tools:
            await self.conn.execute(
                """INSERT OR REPLACE INTO tools
                   (id, name, original_name, upstream_id, upstream_name, description, input_schema)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    tool.id,
                    tool.name,
                    tool.original_name,
                    tool.upstream_id,
                    tool.upstream_name,
                    tool.description,
                    json.dumps(tool.input_schema),
                ),
            )
        await self.conn.commit()

    async def list_tools(self) -> list[Tool]:
        cursor = await self.conn.execute("SELECT * FROM tools ORDER BY name")
        rows = await cursor.fetchall()
        return [_row_to_tool(r) for r in rows]

    async def get_tool(self, name: str) -> Tool | None:
        cursor = await self.conn.execute(
            "SELECT * FROM tools WHERE name = ?", (name,)
        )
        row = await cursor.fetchone()
        return _row_to_tool(row) if row else None

    # -------------------------------------------------------------------
    # Consumers
    # -------------------------------------------------------------------

    async def create_consumer(self, consumer: Consumer) -> None:
        await self.conn.execute(
            """INSERT INTO consumers
               (id, name, api_key_hash, permissions, rate_limit, enabled, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                consumer.id,
                consumer.name,
                consumer.api_key_hash,
                consumer.permissions.model_dump_json(),
                consumer.rate_limit,
                int(consumer.enabled),
                consumer.created_at.isoformat(),
            ),
        )
        await self.conn.commit()

    async def get_consumer_by_key_hash(self, key_hash: str) -> Consumer | None:
        cursor = await self.conn.execute(
            "SELECT * FROM consumers WHERE api_key_hash = ? AND enabled = 1",
            (key_hash,),
        )
        row = await cursor.fetchone()
        return _row_to_consumer(row) if row else None

    async def list_consumers(self) -> list[Consumer]:
        cursor = await self.conn.execute("SELECT * FROM consumers ORDER BY name")
        rows = await cursor.fetchall()
        return [_row_to_consumer(r) for r in rows]

    async def delete_consumer(self, consumer_id: str) -> bool:
        cursor = await self.conn.execute(
            "DELETE FROM consumers WHERE id = ?", (consumer_id,)
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    # -------------------------------------------------------------------
    # Call logs / Analytics
    # -------------------------------------------------------------------

    async def record_call(self, log: CallLog) -> None:
        await self.conn.execute(
            """INSERT INTO call_logs
               (id, consumer_id, consumer_name, tool_name, upstream_id,
                upstream_name, latency_ms, status, error_message, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                log.id,
                log.consumer_id,
                log.consumer_name,
                log.tool_name,
                log.upstream_id,
                log.upstream_name,
                log.latency_ms,
                log.status.value,
                log.error_message,
                log.created_at.isoformat(),
            ),
        )
        await self.conn.commit()

    async def get_analytics_summary(
        self,
        since: datetime | None = None,
    ) -> AnalyticsSummary:
        """Compute aggregated analytics, optionally filtered by time."""
        where = ""
        params: list[Any] = []
        if since:
            where = "WHERE created_at >= ?"
            params = [since.isoformat()]

        # Total counts
        cursor = await self.conn.execute(
            f"SELECT COUNT(*) as total, "
            f"SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) as successes, "
            f"SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) as errors, "
            f"AVG(latency_ms) as avg_lat "
            f"FROM call_logs {where}",
            params,
        )
        row = await cursor.fetchone()
        total = row["total"] if row else 0
        successes = row["successes"] if row else 0
        errors = row["errors"] if row else 0
        avg_lat = row["avg_lat"] if row and row["avg_lat"] else 0.0

        # p95 latency
        p95 = 0.0
        if total > 0:
            offset = max(0, int(total * 0.95) - 1)
            cursor = await self.conn.execute(
                f"SELECT latency_ms FROM call_logs {where} ORDER BY latency_ms LIMIT 1 OFFSET ?",
                [*params, offset],
            )
            p95_row = await cursor.fetchone()
            p95 = p95_row["latency_ms"] if p95_row else 0.0

        # By tool
        cursor = await self.conn.execute(
            f"SELECT tool_name, COUNT(*) as cnt FROM call_logs {where} GROUP BY tool_name",
            params,
        )
        by_tool = {r["tool_name"]: r["cnt"] for r in await cursor.fetchall()}

        # By consumer
        cursor = await self.conn.execute(
            f"SELECT consumer_name, COUNT(*) as cnt FROM call_logs {where} GROUP BY consumer_name",
            params,
        )
        by_consumer = {r["consumer_name"]: r["cnt"] for r in await cursor.fetchall()}

        # By upstream
        cursor = await self.conn.execute(
            f"SELECT upstream_name, COUNT(*) as cnt FROM call_logs {where} GROUP BY upstream_name",
            params,
        )
        by_upstream = {r["upstream_name"]: r["cnt"] for r in await cursor.fetchall()}

        return AnalyticsSummary(
            total_calls=total,
            success_count=successes,
            error_count=errors,
            avg_latency_ms=round(avg_lat, 2),
            p95_latency_ms=round(p95, 2),
            calls_by_tool=by_tool,
            calls_by_consumer=by_consumer,
            calls_by_upstream=by_upstream,
        )

    async def list_call_logs(
        self,
        limit: int = 100,
        consumer_id: str | None = None,
        tool_name: str | None = None,
    ) -> list[CallLog]:
        conditions: list[str] = []
        params: list[Any] = []
        if consumer_id:
            conditions.append("consumer_id = ?")
            params.append(consumer_id)
        if tool_name:
            conditions.append("tool_name = ?")
            params.append(tool_name)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor = await self.conn.execute(
            f"SELECT * FROM call_logs {where} ORDER BY created_at DESC LIMIT ?",
            [*params, limit],
        )
        rows = await cursor.fetchall()
        return [_row_to_call_log(r) for r in rows]


# ---------------------------------------------------------------------------
# Row → Model helpers
# ---------------------------------------------------------------------------

def _row_to_upstream(row: aiosqlite.Row) -> Upstream:
    return Upstream(
        id=row["id"],
        name=row["name"],
        transport=TransportType(row["transport"]),
        url=row["url"],
        command=json.loads(row["command"]) if row["command"] else None,
        namespace=row["namespace"],
        enabled=bool(row["enabled"]),
        health_status=HealthStatus(row["health_status"]),
        health_check_interval=row["health_check_interval"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _row_to_tool(row: aiosqlite.Row) -> Tool:
    return Tool(
        id=row["id"],
        name=row["name"],
        original_name=row["original_name"],
        upstream_id=row["upstream_id"],
        upstream_name=row["upstream_name"],
        description=row["description"],
        input_schema=json.loads(row["input_schema"]) if row["input_schema"] else {},
    )


def _row_to_consumer(row: aiosqlite.Row) -> Consumer:
    return Consumer(
        id=row["id"],
        name=row["name"],
        api_key_hash=row["api_key_hash"],
        permissions=ConsumerPermissions(**json.loads(row["permissions"])),
        rate_limit=row["rate_limit"],
        enabled=bool(row["enabled"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _row_to_call_log(row: aiosqlite.Row) -> CallLog:
    return CallLog(
        id=row["id"],
        consumer_id=row["consumer_id"],
        consumer_name=row["consumer_name"],
        tool_name=row["tool_name"],
        upstream_id=row["upstream_id"],
        upstream_name=row["upstream_name"],
        latency_ms=row["latency_ms"],
        status=CallStatus(row["status"]),
        error_message=row["error_message"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )
