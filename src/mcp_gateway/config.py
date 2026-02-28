"""Configuration management for MCP Gateway.

Supports loading from YAML file, environment variables, or defaults.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


class ServerConfig(BaseModel):
    """Gateway HTTP server settings."""

    host: str = "0.0.0.0"
    port: int = 8080
    log_level: str = "info"


class AuthConfig(BaseModel):
    """Authentication settings."""

    enabled: bool = True
    admin_key: str | None = None


class DatabaseConfig(BaseModel):
    """Database connection settings."""

    url: str = "sqlite+aiosqlite:///gateway.db"


class RateLimitConfig(BaseModel):
    """Rate limiting settings."""

    enabled: bool = True
    default_rpm: int = 60
    backend: str = "memory"  # "memory" or "redis"
    redis_url: str = "redis://localhost:6379/0"


class UpstreamConfig(BaseModel):
    """Configuration for a pre-configured upstream MCP server."""

    name: str
    transport: str = "http"  # "http" or "stdio"
    url: str | None = None
    command: list[str] | None = None
    namespace: str | None = None
    enabled: bool = True
    health_check_interval: int = 30


class GatewayConfig(BaseSettings):
    """Root configuration for MCP Gateway."""

    server: ServerConfig = Field(default_factory=ServerConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    upstreams: list[UpstreamConfig] = Field(default_factory=list)

    model_config = {"env_prefix": "MCPGW_", "env_nested_delimiter": "__"}


def load_config(config_path: str | Path | None = None) -> GatewayConfig:
    """Load configuration from a YAML file, falling back to env vars and defaults.

    Args:
        config_path: Path to a YAML configuration file. If None, checks for
                     ``gateway.yaml`` in the current directory, then uses defaults.

    Returns:
        Fully resolved GatewayConfig instance.
    """
    data: dict[str, Any] = {}

    if config_path is None:
        config_path = Path("gateway.yaml")

    config_path = Path(config_path)
    if config_path.exists():
        with open(config_path) as f:
            data = yaml.safe_load(f) or {}

    # Resolve environment variable references in YAML values (e.g., "${GATEWAY_ADMIN_KEY}")
    data = _resolve_env_vars(data)

    return GatewayConfig(**data)


def _resolve_env_vars(obj: Any) -> Any:
    """Recursively resolve ``${VAR}`` references in config values."""
    if isinstance(obj, str) and obj.startswith("${") and obj.endswith("}"):
        var_name = obj[2:-1]
        return os.environ.get(var_name, "")
    if isinstance(obj, dict):
        return {k: _resolve_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_vars(item) for item in obj]
    return obj
