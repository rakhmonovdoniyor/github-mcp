import asyncio
import base64
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(Path(__file__).parent / ".env", encoding="utf-8-sig")

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
API = "https://api.github.com"
MAX_README_BYTES = 1_000_000
MAX_CONCURRENT_REQUESTS = 10
REPO_NAME_PATTERN = re.compile(r"^(?!\.{1,2}$)[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

mcp = FastMCP("github-assistant")


class GitHubAPIError(RuntimeError):
    """A user-friendly error raised when GitHub rejects an API request."""


def _headers() -> dict:
    if not GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN topilmadi. .env faylni tekshiring.")
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _validate_repo_name(repo: str) -> str:
    if not REPO_NAME_PATTERN.fullmatch(repo):
        raise ValueError(
            "repo GitHub repository nomi bo'lishi kerak "
            "(1-100 belgi; harf, raqam, '.', '_' yoki '-')."
        )
    return repo


def _validate_limit(limit: int) -> int:
    if not 1 <= limit <= 100:
        raise ValueError("limit 1 va 100 oralig'ida bo'lishi kerak.")
    return limit


def _validate_days(days: int) -> int:
    if not 1 <= days <= 365:
        raise ValueError("days 1 va 365 oralig'ida bo'lishi kerak.")
    return days


def _validate_readme_content(content: str) -> str:
    if not content.strip():
        raise ValueError("content bo'sh bo'lishi mumkin emas.")
    if len(content.encode("utf-8")) > MAX_README_BYTES:
        raise ValueError("content 1 MB dan kichik bo'lishi kerak.")
    return content


def _raise_for_status(response: httpx.Response, action: str) -> None:
    """Turn GitHub HTTP errors into safe, actionable MCP tool errors."""
    if response.is_success:
        return

    try:
        detail = response.json().get("message", "Unknown GitHub error")
    except (ValueError, AttributeError):
        detail = "Unknown GitHub error"

    if response.status_code in {403, 429}:
        reset_at = response.headers.get("X-RateLimit-Reset")
        suffix = f" Rate limit resets at Unix time {reset_at}." if reset_at else ""
        raise GitHubAPIError(f"GitHub rate limit or permission error while {action}.{suffix}")
    if response.status_code == 401:
        raise GitHubAPIError("GitHub token is invalid or expired.")
    if response.status_code == 404:
        raise GitHubAPIError(f"GitHub resource was not found while {action}.")
    raise GitHubAPIError(f"GitHub request failed while {action} ({response.status_code}): {detail}")


async def _authenticated_owner(client: httpx.AsyncClient) -> str:
    response = await client.get(f"{API}/user")
    _raise_for_status(response, "reading the authenticated user")
    return response.json()["login"]


@mcp.tool()
async def list_repos(limit: int = 20) -> list[dict]:
    """Foydalanuvchining GitHub repolari ro'yxatini qaytaradi
    (oxirgi yangilanganlari birinchi). Har bir repo uchun nomi,
    tavsifi, asosiy tili va oxirgi push vaqti beriladi."""
    _validate_limit(limit)
    async with httpx.AsyncClient(headers=_headers(), timeout=15.0) as client:
        r = await client.get(
            f"{API}/user/repos",
            params={"per_page": limit, "sort": "updated", "affiliation": "owner"},
        )
        _raise_for_status(r, "listing repositories")

    return [
        {
            "name": repo["name"],
            "description": repo["description"],
            "language": repo["language"],
            "pushed_at": repo["pushed_at"],
            "url": repo["html_url"],
        }
        for repo in r.json()
    ]


@mcp.tool()
async def get_repo_summary(repo: str) -> dict:
    """Bitta repo haqida to'liq ma'lumot qaytaradi: tavsif, tillar,
    README matni (qisqartirilgan) va oxirgi 5 ta commit.
    `repo` bu repo nomi, masalan "task-manager-api"."""
    _validate_repo_name(repo)
    async with httpx.AsyncClient(headers=_headers(), timeout=15.0) as client:
        owner = await _authenticated_owner(client)
        base = f"{API}/repos/{owner}/{repo}"

        info = await client.get(base)
        _raise_for_status(info, f"reading repository '{repo}'")
        langs = await client.get(f"{base}/languages")
        commits = await client.get(f"{base}/commits", params={"per_page": 5})
        readme = await client.get(f"{base}/readme")

    readme_text = None
    if readme.status_code == 200:
        try:
            raw = base64.b64decode(readme.json()["content"], validate=True)
            readme_text = raw.decode("utf-8", "replace")[:3000]
        except (KeyError, ValueError, TypeError):
            readme_text = "README could not be decoded."

    recent_commits = []
    if commits.status_code == 200:
        recent_commits = [
            {
                "message": c["commit"]["message"].splitlines()[0],
                "date": c["commit"]["author"]["date"],
            }
            for c in commits.json()
        ]

    data = info.json()
    return {
        "name": data["name"],
        "description": data["description"],
        "stars": data["stargazers_count"],
        "languages": langs.json() if langs.status_code == 200 else {},
        "created_at": data["created_at"],
        "pushed_at": data["pushed_at"],
        "readme": readme_text,
        "recent_commits": recent_commits,
        "url": data["html_url"],
    }


@mcp.tool()
async def propose_readme(repo: str, content: str) -> dict:
    """Repo uchun yangi README.md matnini alohida branch'ga yuklaydi va
    Pull Request ochadi (main ga to'g'ridan-to'g'ri yozmaydi).
    `repo` bu repo nomi, `content` bu README'ning to'liq Markdown matni.
    Pull Request havolasini qaytaradi."""
    _validate_repo_name(repo)
    _validate_readme_content(content)
    async with httpx.AsyncClient(headers=_headers(), timeout=20.0) as client:
        owner = await _authenticated_owner(client)
        base = f"{API}/repos/{owner}/{repo}"

        info = await client.get(base)
        _raise_for_status(info, f"reading repository '{repo}'")
        default_branch = info.json()["default_branch"]

        ref = await client.get(f"{base}/git/ref/heads/{default_branch}")
        _raise_for_status(ref, "reading the default branch")
        sha = ref.json()["object"]["sha"]

        branch = f"github-assistant/readme-{int(time.time_ns())}"
        created = await client.post(
            f"{base}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": sha}
        )
        _raise_for_status(created, "creating a proposal branch")

        try:
            payload = {
                "message": "docs: propose README update via github-assistant MCP",
                "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                "branch": branch,
            }
            existing = await client.get(f"{base}/contents/README.md", params={"ref": branch})
            if existing.status_code == 200:
                payload["sha"] = existing.json()["sha"]
            elif existing.status_code != 404:
                _raise_for_status(existing, "reading the existing README")

            put = await client.put(f"{base}/contents/README.md", json=payload)
            _raise_for_status(put, "updating README.md")

            pr = await client.post(
                f"{base}/pulls",
                json={
                    "title": "docs: update README",
                    "head": branch,
                    "base": default_branch,
                    "body": (
                        "README update proposed by github-assistant MCP. "
                        "Review the generated content before merging."
                    ),
                },
            )
            _raise_for_status(pr, "creating the pull request")
        except Exception:
            cleanup = await client.delete(f"{base}/git/refs/heads/{branch}")
            if not cleanup.is_success:
                # Keep the original error: the caller needs to know which operation failed.
                pass
            raise

    return {"branch": branch, "pull_request": pr.json()["html_url"]}


@mcp.tool()
async def recent_activity(days: int = 30) -> dict:
    """Oxirgi N kun ichida foydalanuvchi qaysi repolarda ishlaganini
    ko'rsatadi: har bir repo uchun commitlar soni va xabarlari.
    "Oxirgi oyda nima ustida ishladim?" kabi savollar uchun."""
    _validate_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    since = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

    async with httpx.AsyncClient(headers=_headers(), timeout=20.0) as client:
        owner = await _authenticated_owner(client)

        repos = await client.get(
            f"{API}/user/repos",
            params={"per_page": 100, "sort": "pushed", "affiliation": "owner"},
        )
        _raise_for_status(repos, "listing repositories")

        active = [
            r
            for r in repos.json()
            if r["pushed_at"]
            and datetime.fromisoformat(r["pushed_at"].replace("Z", "+00:00")) >= cutoff
        ]

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

        async def fetch(repo: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                resp = await client.get(
                    f"{API}/repos/{owner}/{repo['name']}/commits",
                    params={"since": since, "author": owner, "per_page": 30},
                )
            if not resp.is_success:
                return {"repo": repo["name"], "error": resp.status_code}

            messages = [c["commit"]["message"].splitlines()[0] for c in resp.json()]
            return {
                "repo": repo["name"],
                "language": repo["language"],
                "commit_count": len(messages),
                "recent_messages": messages[:5],
            }

        results = await asyncio.gather(*(fetch(r) for r in active))

    results = [r for r in results if r.get("commit_count", 0) > 0]
    results.sort(key=lambda r: r["commit_count"], reverse=True)

    return {
        "days": days,
        "total_commits": sum(r["commit_count"] for r in results),
        "repos": results,
    }


if __name__ == "__main__":
    mcp.run()
