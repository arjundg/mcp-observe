# Contributing to MCP Gateway

Thank you for your interest in contributing to MCP Gateway! This guide will help you get started.

## Development Setup

### Prerequisites

- Python 3.12+
- pip

### Install

```bash
# Clone the repository
git clone https://github.com/mcp-gateway/mcp-gateway.git
cd mcp-gateway

# Create a virtual environment
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# or: .venv\Scripts\activate  # Windows

# Install in development mode with dev dependencies
pip install -e ".[dev]"
```

### Running the Gateway

```bash
# Start with default config
mcp-gateway serve

# Start with auto-reload for development
mcp-gateway serve --reload --log-level debug
```

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=mcp_gateway --cov-report=html

# Run a specific test file
pytest tests/test_auth.py
```

### Code Quality

```bash
# Lint
ruff check src/ tests/

# Auto-fix lint issues
ruff check --fix src/ tests/

# Format
ruff format src/ tests/

# Type check
mypy src/
```

## Project Structure

```
src/mcp_gateway/
├── server.py      # FastAPI app & MCP endpoint
├── config.py      # Configuration management
├── models.py      # Pydantic data models
├── registry.py    # Upstream server registry
├── proxy.py       # Tool routing & forwarding
├── auth.py        # Authentication
├── ratelimit.py   # Rate limiting
├── admin.py       # Admin REST API
├── database.py    # Database layer
└── cli.py         # CLI entry point
```

## How to Contribute

### Reporting Issues

- Use GitHub Issues to report bugs or request features
- Include steps to reproduce for bugs
- Include the MCP Gateway version and Python version

### Submitting Changes

1. Fork the repository
2. Create a feature branch from `main`: `git checkout -b feature/my-feature`
3. Write your code and tests
4. Ensure all tests pass: `pytest`
5. Ensure code quality: `ruff check src/ tests/ && mypy src/`
6. Commit with a clear message: `git commit -m "Add support for X"`
7. Push and open a Pull Request

### Pull Request Guidelines

- Keep PRs focused on a single change
- Update documentation if needed
- Add tests for new functionality  
- Ensure all CI checks pass
- Write a clear PR description

### Coding Standards

- Follow existing code style (enforced by ruff)
- Use type hints everywhere
- Write docstrings for public functions and classes
- Keep functions focused and small
- Prefer async where I/O is involved

## Areas to Contribute

We especially welcome contributions in these areas:

- **Upstream transports:** Support for additional MCP transports
- **Rate limiting backends:** Redis, PostgreSQL-based rate limiting
- **Authentication providers:** OAuth2, JWT, OIDC integration
- **Observability:** OpenTelemetry integration, Prometheus metrics
- **Web dashboard:** React-based admin UI
- **Documentation:** Guides, tutorials, examples
- **Testing:** More unit tests, integration tests, load tests

## Questions?

Open a GitHub Discussion or Issue if you have questions about contributing.
