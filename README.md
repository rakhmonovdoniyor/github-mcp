# GitHub Assistant MCP

[![Tests](https://github.com/YOUR_GITHUB_USERNAME/github-assistant-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/YOUR_GITHUB_USERNAME/github-assistant-mcp/actions/workflows/tests.yml)

An asynchronous [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server that lets an AI client inspect a user's GitHub repositories, summarize recent work, and safely propose README improvements through pull requests.

## Why this project?

GitHub Assistant MCP turns common portfolio-maintenance tasks into MCP tools while preserving a reviewable Git workflow. It reads repository metadata with the GitHub REST API and never writes directly to a default branch.

## Features

| Tool | What it does |
| --- | --- |
| `list_repos` | Lists recently updated repositories with language, description, and URL. |
| `get_repo_summary` | Returns repository metadata, languages, a README excerpt, and five recent commits. |
| `recent_activity` | Aggregates commits across repositories active in a chosen date range. |
| `propose_readme` | Creates a unique branch, writes a README update, and opens a pull request for review. |

## Safety and reliability

- GitHub token stays in a local `.env` file, which is ignored by Git.
- All write operations happen on a new `github-assistant/...` branch and end in a pull request.
- Inputs are validated before requests are made.
- GitHub authentication, permission, rate-limit, and API failures return actionable errors.
- Repository activity requests are concurrency-limited to avoid unnecessary API pressure.
- If PR creation fails after a branch is created, the server attempts to clean up that branch.

## Tech stack

Python 3.11+, MCP Python SDK / FastMCP, HTTPX, asyncio, GitHub REST API, pytest, pytest-asyncio, and respx.

## Setup

```bash
git clone https://github.com/YOUR_GITHUB_USERNAME/github-assistant-mcp.git
cd github-assistant-mcp
python -m venv .venv
```

Activate the virtual environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install the project and development dependencies:

```bash
pip install -e ".[dev]"
```

Create your local environment file:

```bash
cp .env.example .env
```

On Windows PowerShell, use `Copy-Item .env.example .env` instead. Replace the placeholder with a GitHub fine-grained personal access token.

### GitHub token permissions

Create a fine-grained token restricted to only the repositories this server should access. For private repository reads, grant **Contents: Read-only** and **Metadata: Read-only**. To use `propose_readme`, grant **Contents: Read and write** and **Pull requests: Read and write**. Keep the token short-lived and rotate it if exposed.

## Run with an MCP client

The server communicates over standard input/output:

```bash
python server.py
```

Example MCP client configuration (replace the absolute path):

```json
{
  "mcpServers": {
    "github-assistant": {
      "command": "python",
      "args": ["C:/absolute/path/to/github-assistant-mcp/server.py"]
    }
  }
}
```

Do not place a real token in an MCP configuration committed to source control; this project loads it from `.env`.

## Test

```bash
pytest -q
```

The suite mocks GitHub HTTP calls, so tests do not need a real token or network access.

## Architecture

```text
MCP client
    │ stdio
    ▼
FastMCP server (server.py)
    │ async HTTPX requests
    ▼
GitHub REST API
    │
    └── propose_readme → proposal branch → README commit → pull request
```

## Project structure

```text
.
├── server.py                 # MCP tools and GitHub API integration
├── tests/test_server.py      # Mocked asynchronous API tests
├── .env.example              # Safe token configuration template
├── pyproject.toml            # Project metadata and dependencies
└── .github/workflows/tests.yml
```

## License

MIT. Add a `LICENSE` file before publishing.
