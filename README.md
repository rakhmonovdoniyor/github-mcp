# github-mcp

An MCP (Model Context Protocol) server written in Python that lets an AI assistant work with your GitHub repositories.

## Tools

| Tool | What it does | Parameters |
| --- | --- | --- |
| `list_repos` | Lists your repositories, most recently updated first, with description, main language and last push time | `limit` (default: 20) |
| `get_repo_summary` | Shows one repository's description, languages, shortened README and last 5 commits | `repo` |
| `recent_activity` | Shows which repositories you committed to in the last N days, with commit counts and messages | `days` (default: 30) |
| `propose_readme` | Pushes a new README to a separate branch and opens a pull request. It never writes directly to `main` | `repo`, `content` |

## Example prompts

- "What did I work on in the last month?"
- "Summarize my task-manager-api repository."
- "Write a better README for this project and open a pull request."
