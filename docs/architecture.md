# MCP Gateway — Architecture

## Overview

MCP Gateway is a reverse proxy and API management layer for MCP (Model Context Protocol) servers. It accepts MCP connections from AI clients, applies policies (authentication, rate limiting), and routes tool/resource/prompt requests to the appropriate upstream MCP servers.

## System Architecture

```
                    ┌─────────────────────────────────────┐
                    │         AI Client / Agent            │
                    │   (Claude Desktop, Custom Agent)     │
                    └──────────────┬──────────────────────┘
                                   │
                         MCP over Streamable HTTP
                                   │
                    ┌──────────────▼──────────────────────┐
                    │         MCP Gateway Server           │
                    │                                      │
                    │  1. Auth Middleware                   │
                    │     └─ Validate API key / token      │
                    │                                      │
                    │  2. Rate Limiter                     │
                    │     └─ Check consumer quotas         │
                    │                                      │
                    │  3. Tool Router                      │
                    │     └─ Resolve tool → upstream       │
                    │     └─ Apply namespace prefixes      │
                    │                                      │
                    │  4. Proxy                            │
                    │     └─ Forward to upstream server    │
                    │     └─ Collect response              │
                    │                                      │
                    │  5. Analytics Collector              │
                    │     └─ Record call metrics           │
                    │                                      │
                    └──┬──────────┬──────────┬────────────┘
                       │          │          │
              ┌────────▼───┐ ┌───▼───┐ ┌────▼────────┐
              │ Upstream 1 │ │  ...  │ │ Upstream N  │
              │ (HTTP)     │ │       │ │ (stdio)     │
              └────────────┘ └───────┘ └─────────────┘
```

## Request Flow

### `tools/list` Request

1. Client sends `tools/list` via MCP protocol
2. Gateway auth middleware validates the API key
3. Gateway returns the aggregated tool catalog (pre-built from registry)
4. Tools are filtered based on consumer's permissions
5. Namespace prefixes are applied if configured

### `tools/call` Request

1. Client sends `tools/call` with tool name and arguments
2. Auth middleware validates API key
3. Rate limiter checks consumer hasn't exceeded quota
4. Tool router resolves tool name → upstream server
5. If namespaced, strip prefix before forwarding
6. Proxy forwards the request to the upstream MCP server
7. Upstream response is returned to the client
8. Analytics collector records the call (async, non-blocking)

## Component Details

### Gateway Server (`server.py`)

The main entry point. Runs a FastAPI application that:
- Exposes the MCP endpoint at `/mcp` (Streamable HTTP)
- Exposes the Admin API at `/admin/...`  
- Exposes health check at `/health`
- Manages lifecycle (startup: connect to upstreams, shutdown: cleanup)

### Server Registry (`registry.py`)

Manages the catalog of upstream MCP servers:

```python
# Each upstream is registered with:
{
    "name": "weather-service",
    "transport": "http",           # "http" or "stdio"
    "url": "http://localhost:3001/mcp",  # for HTTP transport
    "command": null,               # for stdio transport: ["python", "-m", "weather_mcp"]
    "namespace": "weather",        # optional prefix for tool names
    "enabled": true,
    "health_check_interval": 30,   # seconds
}
```

On registration, the registry:
1. Connects to the upstream via MCP client
2. Calls `tools/list` to discover available tools
3. Stores the tool catalog
4. Starts periodic health checks

### Tool Router / Proxy (`proxy.py`)

Maintains a mapping of `tool_name → upstream_server`:

```
weather__get_forecast  →  weather-service (upstream)
db__query             →  database-service (upstream)
search                →  search-service (upstream)
```

When a `tools/call` arrives:
1. Look up the tool name in the routing table
2. If namespaced, strip the prefix (e.g., `weather__get_forecast` → `get_forecast`)
3. Forward to the upstream as a standard MCP `tools/call`
4. Return the result to the client

### Authentication (`auth.py`)

Middleware that intercepts every MCP request:

- Extracts API key from the `Authorization` header or query parameter
- Validates against the consumer database
- Attaches consumer context to the request (ID, permissions, rate limits)
- Rejects unauthorized requests with appropriate error

### Rate Limiter (`ratelimit.py`)

Sliding window rate limiter:

- Configurable per-consumer limits (e.g., 100 calls/minute)
- Configurable per-tool limits (e.g., 10 calls/minute for expensive tools)
- In-memory storage by default (dict of deques)
- Redis backend for distributed deployments
- Returns rate limit info in response metadata

### Analytics (`analytics.py`)

Non-blocking analytics collector:

- Records every tool call with: consumer_id, tool_name, upstream, latency_ms, status, timestamp
- Writes to SQLite asynchronously via a background queue
- Exposes query endpoints through the Admin API

### Admin API (`admin.py`)

RESTful management API:

```
POST   /admin/upstreams          # Register an upstream server
GET    /admin/upstreams          # List all upstreams
DELETE /admin/upstreams/{name}   # Remove an upstream
POST   /admin/upstreams/{name}/refresh  # Refresh tool catalog

POST   /admin/consumers          # Create a consumer (returns API key)
GET    /admin/consumers          # List consumers
DELETE /admin/consumers/{id}     # Revoke consumer access

GET    /admin/tools              # List all aggregated tools
GET    /admin/analytics          # Query usage analytics
GET    /admin/analytics/summary  # Aggregated metrics
```

## Database Schema

### `upstreams` Table
| Column | Type | Description |
|--------|------|------------|
| id | TEXT (UUID) | Primary key |
| name | TEXT UNIQUE | Human-readable name |
| transport | TEXT | "http" or "stdio" |
| url | TEXT | URL for HTTP transport |
| command | TEXT (JSON) | Command for stdio transport |
| namespace | TEXT | Tool name prefix |
| enabled | BOOLEAN | Whether upstream is active |
| health_status | TEXT | "healthy", "unhealthy", "unknown" |
| created_at | DATETIME | Registration timestamp |
| updated_at | DATETIME | Last update timestamp |

### `tools` Table
| Column | Type | Description |
|--------|------|------------|
| id | TEXT (UUID) | Primary key |
| name | TEXT | Tool name (as exposed to consumers) |
| original_name | TEXT | Tool name on the upstream |
| upstream_id | TEXT (FK) | Reference to upstream |
| description | TEXT | Tool description |
| input_schema | TEXT (JSON) | JSON Schema for tool input |
| created_at | DATETIME | Discovery timestamp |

### `consumers` Table
| Column | Type | Description |
|--------|------|------------|
| id | TEXT (UUID) | Primary key |
| name | TEXT | Consumer name |
| api_key_hash | TEXT | Hashed API key |
| permissions | TEXT (JSON) | Allowed tools/upstreams |
| rate_limit | INTEGER | Requests per minute |
| enabled | BOOLEAN | Whether consumer is active |
| created_at | DATETIME | Creation timestamp |

### `call_logs` Table
| Column | Type | Description |
|--------|------|------------|
| id | TEXT (UUID) | Primary key |
| consumer_id | TEXT (FK) | Who made the call |
| tool_name | TEXT | Tool that was called |
| upstream_id | TEXT (FK) | Which upstream handled it |
| latency_ms | REAL | Response time in milliseconds |
| status | TEXT | "success" or "error" |
| error_message | TEXT | Error details if failed |
| created_at | DATETIME | Call timestamp |

## Configuration

The gateway is configured via a YAML file (`gateway.yaml`) or environment variables:

```yaml
server:
  host: "0.0.0.0"
  port: 8080
  log_level: "info"

auth:
  enabled: true
  admin_key: "${GATEWAY_ADMIN_KEY}"  # Required for admin API

database:
  url: "sqlite:///gateway.db"        # SQLite by default

rate_limit:
  enabled: true
  default_rpm: 60                     # Default requests per minute
  backend: "memory"                   # "memory" or "redis"

upstreams:                            # Pre-configured upstreams
  - name: "weather"
    transport: "http"
    url: "http://localhost:3001/mcp"
    namespace: "weather"
```

## Security Considerations

- API keys are stored as bcrypt hashes, never in plaintext
- Admin API requires a separate admin key
- All upstream connections use TLS in production
- Input validation on all tool arguments before proxying
- Rate limiting prevents abuse
- Consumer permissions prevent unauthorized tool access
