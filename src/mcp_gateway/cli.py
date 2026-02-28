"""CLI entry point for MCP Gateway."""

from __future__ import annotations

import click
import uvicorn

from mcp_gateway import __version__
from mcp_gateway.config import load_config


@click.group()
@click.version_option(version=__version__)
def main() -> None:
    """MCP Gateway — API Management for Model Context Protocol servers."""
    pass


@main.command()
@click.option("--config", "-c", default=None, help="Path to gateway.yaml config file")
@click.option("--host", "-h", default=None, help="Host to bind to (overrides config)")
@click.option("--port", "-p", default=None, type=int, help="Port to bind to (overrides config)")
@click.option(
    "--log-level",
    "-l",
    default=None,
    type=click.Choice(["debug", "info", "warning", "error"]),
    help="Log level (overrides config)",
)
@click.option("--reload", is_flag=True, help="Enable auto-reload for development")
def serve(
    config: str | None,
    host: str | None,
    port: int | None,
    log_level: str | None,
    reload: bool,
) -> None:
    """Start the MCP Gateway server."""
    cfg = load_config(config)

    # CLI overrides
    bind_host = host or cfg.server.host
    bind_port = port or cfg.server.port
    level = log_level or cfg.server.log_level

    click.echo(f"🚀 MCP Gateway v{__version__}")
    click.echo(f"   Listening on {bind_host}:{bind_port}")
    click.echo(f"   MCP endpoint: http://{bind_host}:{bind_port}/mcp")
    click.echo(f"   Admin API:    http://{bind_host}:{bind_port}/admin")
    click.echo(f"   Health:       http://{bind_host}:{bind_port}/health")
    click.echo()

    uvicorn.run(
        "mcp_gateway.server:create_app",
        factory=True,
        host=bind_host,
        port=bind_port,
        log_level=level,
        reload=reload,
    )


if __name__ == "__main__":
    main()
