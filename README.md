# MCP Gateway

**Open-source API Management for Model Context Protocol (MCP) servers.**

MCP Gateway sits in front of your MCP servers and provides authentication, rate limiting, tool aggregation, routing, and analytics — like Kong or Azure APIM, but purpose-built for the MCP protocol.

```
AI Client  ──►  MCP Gateway  ──►  MCP Server 1 (Weather)
                     │         ──►  MCP Server 2 (Database)
                     │         ──►  MCP Server N (...)
                     │
                ┌────┴────┐
                │  Auth   │  API key validation
                │  Rate   │  Per-consumer throttling
                │  Route  │  Tool → upstream mapping
                │  Log    │  Usage analytics
                └─────────┘
```

## Features

- **Tool Aggregation** — Expose tools from multiple MCP servers through a single endpoint
- **Authentication** — API key management with per-consumer permissions
- **Rate Limiting** — Sliding window rate limits per consumer and per tool
- **Server Registry** — Dynamically register/unregister upstream MCP servers
- **Namespace Prefixing** — Avoid tool name collisions across servers (e.g., `weather__get_forecast`)
- **Admin API** — REST endpoints for managing upstreams, consumers, and analytics
- **Usage Analytics** — Track every tool call with latency, status, and consumer attribution
- **Health Checking** — Periodic health checks with automatic status tracking
- **Zero Infrastructure** — SQLite by default, runs anywhere with `pip install`

## Quick Start

### Install

```bash
pip install mcp-gateway
```

### Run

```bash
# Start with defaults (no auth, in-memory rate limiting, SQLite storage)
mcp-gateway serve

# Or with a config file
cp gateway.example.yaml gateway.yaml
mcp-gateway serve --config gateway.yaml
```

The gateway starts on `http://localhost:8080` with:
- **MCP endpoint:** `POST /mcp` — Connect AI clients here
- **Admin API:** `/admin/*` — Manage upstreams, consumers, analytics
- **Health check:** `GET /health`

### Register an Upstream MCP Server

```bash
curl -X POST http://localhost:8080/admin/upstreams \
  -H "Content-Type: application/json" \
  -d '{
    "name": "weather",
    "transport": "http",
    "url": "http://localhost:3001/mcp",
    "namespace": "weather"
  }'
```

### Create a Consumer (API Key)

```bash
curl -X POST http://localhost:8080/admin/consumers \
  -H "Content-Type: application/json" \
  -d '{"name": "my-agent", "rate_limit": 100}'
```

Returns an API key (shown once):
```json
{
  "consumer": {"id": "...", "name": "my-agent", ...},
  "api_key": "mcpgw_abc123..."
}
```

### Connect an AI Client

Point your MCP client at `http://localhost:8080/mcp` with the API key:

```json
{
  "mcpServers": {
    "gateway": {
      "url": "http://localhost:8080/mcp",
      "headers": {
        "Authorization": "Bearer mcpgw_abc123..."
      }
    }
  }
}
```

The client sees all tools from all registered upstreams as a single unified catalog.

## Configuration

MCP Gateway is configured via `gateway.yaml`, environment variables, or CLI flags:

```yaml
server:
  host: "0.0.0.0"
  port: 8080
  log_level: "info"

auth:
  enabled: true
  admin_key: "${GATEWAY_ADMIN_KEY}"

database:
  url: "sqlite+aiosqlite:///gateway.db"

rate_limit:
  enabled: true
  default_rpm: 60

upstreams:
  - name: "weather"
    transport: "http"
    url: "http://localhost:3001/mcp"
    namespace: "weather"
```

See [gateway.example.yaml](gateway.example.yaml) for the full reference.

## Admin API

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/admin/upstreams` | Register an upstream MCP server |
| `GET` | `/admin/upstreams` | List all upstreams |
| `GET` | `/admin/upstreams/{name}` | Get upstream details |
| `DELETE` | `/admin/upstreams/{name}` | Remove an upstream |
| `POST` | `/admin/upstreams/{name}/refresh` | Refresh tool catalog |
| `POST` | `/admin/consumers` | Create a consumer (returns API key) |
| `GET` | `/admin/consumers` | List all consumers |
| `DELETE` | `/admin/consumers/{id}` | Revoke consumer access |
| `GET` | `/admin/tools` | List all aggregated tools |
| `GET` | `/admin/analytics/summary` | Aggregated usage metrics |
| `GET` | `/admin/analytics/logs` | Query call logs |

## Docker

```bash
# Build and run
docker compose up -d

# Or standalone
docker build -t mcp-gateway .
docker run -p 8080:8080 mcp-gateway
```

## Development

```bash
# Clone
git clone https://github.com/mcp-gateway/mcp-gateway.git
cd mcp-gateway

# Install in dev mode
pip install -e ".[dev]"

# Run tests
pytest

# Lint
ruff check src/ tests/

# Type check
mypy src/
```

## Architecture

```
src/mcp_gateway/
├── server.py      # FastAPI app, MCP endpoint, JSON-RPC handling
├── config.py      # YAML/env configuration management
├── models.py      # Pydantic data models
├── registry.py    # Upstream server registry & tool discovery
├── proxy.py       # Tool routing & upstream forwarding
├── auth.py        # API key authentication
├── ratelimit.py   # Sliding window rate limiter
├── admin.py       # REST admin API endpoints
├── database.py    # SQLite persistence layer
└── cli.py         # CLI entry point (click)
```

See [docs/architecture.md](docs/architecture.md) for detailed design documentation.

## Roadmap

- [x] **Phase 1:** Core gateway — proxy, registry, auth, rate limiting
- [ ] **Phase 2:** Web admin dashboard, advanced analytics
- [ ] **Phase 3:** Developer portal, multi-tenancy, RBAC
- [ ] **Phase 4:** OpenTelemetry export, circuit breakers, canary routing

See [docs/Plan.md](docs/Plan.md) for the full project plan.

## Contributing

We welcome contributions! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

MIT — see [LICENSE](LICENSE).
