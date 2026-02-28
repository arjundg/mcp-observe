# MCP Gateway — Project Plan

> **Project:** MCP Gateway — API Management for Model Context Protocol  
> **Status:** Active Development  
> **License:** MIT  

## Vision

An open-source API Management (APIM) platform purpose-built for MCP (Model Context Protocol) servers. Think **Kong/Azure APIM but for MCP** — a gateway that sits in front of your MCP servers, providing authentication, rate limiting, tool aggregation, routing, analytics, and a developer portal.

## Problem Statement

As MCP adoption grows, teams face critical infrastructure challenges:

- **No centralized access control** — Each MCP server manages its own auth (or has none), making it impossible to enforce consistent security policies across a fleet of servers.
- **No rate limiting or abuse protection** — AI agents can hammer MCP tools with unlimited requests; there's no throttling or quota enforcement.
- **No unified discovery** — Consumers (AI clients, agents) must know the exact address and transport of each MCP server they need. There's no service catalog.
- **No aggregation** — An agent needing tools from 5 different MCP servers must maintain 5 separate connections. No single-endpoint experience.
- **No usage visibility** — Teams can't see who's calling what, how often, or at what cost. No dashboards, no billing data, no audit trail.
- **No lifecycle management** — No versioning, no canary deployments, no graceful deprecation of tools.

Existing MCP "gateways" (Docker MCP Toolkit, IBM Context Forge) provide basic proxying but lack the policy engine, developer experience, and operational tooling that production deployments require.

## Core Concepts

| Concept | Description |
|---------|------------|
| **Upstream** | A registered MCP server (backend) that the gateway proxies to. |
| **Consumer** | An AI client or agent that accesses MCP tools through the gateway. |
| **Route** | A mapping that determines which upstream handles a given tool call. |
| **Policy** | A rule applied to a route — authentication, rate limiting, transformation, etc. |
| **Tool Catalog** | The aggregated set of tools from all registered upstreams, presented as a single MCP endpoint. |

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                      AI Clients                          │
│            (Claude, GPT, Custom Agents)                  │
└──────────────────────┬───────────────────────────────────┘
                       │  MCP Protocol (Streamable HTTP)
                       ▼
┌──────────────────────────────────────────────────────────┐
│                    MCP Gateway                           │
│  ┌────────────┐ ┌────────────┐ ┌──────────────────────┐ │
│  │    Auth     │ │Rate Limiter│ │    Tool Router       │ │
│  │ (API Key,  │ │ (Per-key,  │ │ (Aggregates tools,   │ │
│  │  OAuth2)   │ │  Per-tool) │ │  routes to upstream)  │ │
│  └────────────┘ └────────────┘ └──────────────────────┘ │
│  ┌────────────┐ ┌────────────┐ ┌──────────────────────┐ │
│  │  Registry  │ │ Analytics  │ │    Admin API         │ │
│  │ (Server    │ │ (Usage,    │ │ (REST management     │ │
│  │  catalog)  │ │  metrics)  │ │  endpoints)          │ │
│  └────────────┘ └────────────┘ └──────────────────────┘ │
└──────────┬──────────────┬──────────────┬────────────────┘
           │              │              │
  ┌────────▼──────┐ ┌─────▼─────┐ ┌─────▼──────┐
  │ MCP Server 1  │ │ MCP Server│ │ MCP Server │
  │  (Weather)    │ │    2 (DB) │ │   N (...)  │
  └───────────────┘ └───────────┘ └────────────┘
```

## Core Features

### Phase 1 — Foundation (Weeks 1–3)

#### 1.1 MCP Proxy Server
- Expose a single MCP endpoint (Streamable HTTP transport) that AI clients connect to
- Implement full MCP protocol: `initialize`, `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get`
- Proxy requests to registered upstream MCP servers
- Support upstream connections via HTTP (SSE/Streamable) and stdio (subprocess)

#### 1.2 Server Registry
- Register/unregister upstream MCP servers via Admin API
- Store server metadata: name, URL/command, transport type, health status
- Auto-discover tools from registered servers on startup and on-demand refresh
- Health checking with configurable intervals

#### 1.3 Tool Aggregation & Routing
- Aggregate tools from all registered upstreams into a unified `tools/list` response
- Route `tools/call` to the correct upstream based on tool name
- Handle tool name conflicts with configurable namespace prefixing (e.g., `weather__get_forecast`)
- Support tool filtering per consumer (expose only authorized tools)

#### 1.4 Authentication
- API key authentication for consumers
- Key management via Admin API (create, revoke, list)
- Per-key permissions: which tools/servers a key can access
- Request signing validation (optional)

### Phase 2 — Production Readiness (Weeks 4–5)

#### 2.1 Rate Limiting
- Per-consumer rate limits (requests per minute/hour/day)
- Per-tool rate limits
- Sliding window algorithm with in-memory storage (Redis optional)
- Rate limit headers in responses

#### 2.2 Analytics & Metrics
- Track every tool call: consumer, tool, upstream, latency, status, timestamp
- SQLite storage for zero-infrastructure analytics
- Query API: filter by consumer, tool, time range, status
- Aggregation endpoints: call volume, latency percentiles, error rates

#### 2.3 Admin Dashboard (Web UI)
- Server registry management (add/remove/health)
- Consumer & API key management
- Real-time analytics dashboards
- Tool catalog browser

### Phase 3 — Enterprise Features (Weeks 6–8)

#### 3.1 Advanced Policies
- Request/response transformation (modify tool inputs/outputs)
- Tool versioning and deprecation
- Canary routing (send % of traffic to new server version)
- Circuit breaker patterns for failing upstreams

#### 3.2 Developer Portal
- Public-facing tool catalog with documentation
- Self-service API key provisioning
- Usage dashboards per consumer
- Interactive tool playground (test tools from the browser)

#### 3.3 Multi-Tenancy
- Organization/workspace isolation
- Role-based access control (RBAC) for admin operations
- Tenant-scoped analytics and billing

#### 3.4 Observability
- OpenTelemetry trace export (Jaeger, Grafana Tempo)
- Structured logging with correlation IDs
- Health check endpoints for monitoring systems
- Prometheus metrics endpoint

## Tech Stack

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Gateway Server | Python 3.12+ / FastAPI | Async, matches MCP ecosystem, MCP SDK available |
| MCP Protocol | `mcp` Python SDK | Official SDK, handles JSON-RPC and transports |
| Config Storage | SQLite (→ PostgreSQL) | Zero-infra for dev, upgradeable for prod |
| Rate Limiting | In-memory (→ Redis) | Simple default, Redis for distributed deploys |
| Admin API | FastAPI | Same stack as gateway, clean REST endpoints |
| Web Dashboard | React + TypeScript | Modern, rich UI for admin portal |
| Deployment | Docker / Docker Compose | Standard containerized deployment |

## Project Structure

```
mcp-gateway/
├── src/
│   └── mcp_gateway/
│       ├── __init__.py          # Package init, version
│       ├── server.py            # Main MCP gateway server
│       ├── config.py            # Configuration management
│       ├── models.py            # Data models (Pydantic)
│       ├── registry.py          # Upstream server registry
│       ├── proxy.py             # MCP proxy & tool routing
│       ├── auth.py              # Authentication middleware
│       ├── ratelimit.py         # Rate limiting engine
│       ├── analytics.py         # Usage analytics collector
│       ├── admin.py             # Admin REST API
│       └── database.py          # Database layer (SQLite)
├── tests/
│   ├── __init__.py
│   ├── conftest.py              # Shared fixtures
│   ├── test_registry.py
│   ├── test_proxy.py
│   ├── test_auth.py
│   └── test_ratelimit.py
├── web/                         # Admin dashboard (Phase 2)
├── docs/
│   ├── Plan.md                  # This file
│   └── architecture.md          # Detailed architecture
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── .gitignore
├── LICENSE
├── CONTRIBUTING.md
└── README.md
```

## Success Metrics

- **Functional:** A single MCP endpoint that aggregates tools from multiple upstream servers with auth + rate limiting
- **Performance:** < 10ms overhead per proxied tool call
- **Developer Experience:** `pip install mcp-gateway && mcp-gateway serve` to get running
- **Community:** Open source with clear contributing guide, CI/CD, and documentation

## Comparable Projects

| Project | Scope | How We Differ |
|---------|-------|---------------|
| Docker MCP Toolkit | Container-based MCP hosting | We add APIM policies (auth, rate limiting, analytics) |
| IBM Context Forge | Enterprise MCP platform | We're open-source and lightweight |
| Archestra AI Gateway | MCP gateway + observability | We focus on APIM features with better DX |
| Kong / Tyk / APIM | Traditional API gateways | We're MCP-native, understand the protocol natively |

## Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| MCP protocol evolving rapidly | Pin to stable spec version, abstract protocol layer |
| Upstream MCP servers unreliable | Circuit breakers, health checks, graceful degradation |
| Performance overhead of proxy | Async I/O, connection pooling, minimal middleware chain |
| Competing with commercial products | Focus on open-source DX, composability, extensibility |
