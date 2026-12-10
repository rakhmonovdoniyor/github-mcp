import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import Response

import server

API = "https://api.github.com"
BASE = f"{API}/repos/me/demo"


@pytest.fixture(autouse=True)
def fake_token(monkeypatch):
    monkeypatch.setattr(server, "GITHUB_TOKEN", "test-token")


def mock_user(respx_mock):
    respx_mock.get(f"{API}/user").mock(return_value=Response(200, json={"login": "me"}))


def test_headers_require_token(monkeypatch):
    monkeypatch.setattr(server, "GITHUB_TOKEN", None)
    with pytest.raises(RuntimeError):
        server._headers()


def test_headers_contain_bearer_token():
    assert server._headers()["Authorization"] == "Bearer test-token"


async def test_list_repos_maps_fields(respx_mock):
    respx_mock.get(f"{API}/user/repos").mock(
        return_value=Response(
            200,
            json=[
                {
                    "name": "a",
                    "description": None,
                    "language": "Python",
                    "pushed_at": "2026-01-01T00:00:00Z",
                    "html_url": "https://github.com/me/a",
                    "private": False,
                }
            ],
        )
    )

    result = await server.list_repos(limit=5)

    assert result == [
        {
            "name": "a",
            "description": None,
            "language": "Python",
            "pushed_at": "2026-01-01T00:00:00Z",
            "url": "https://github.com/me/a",
        }
    ]


async def test_get_repo_summary_collects_everything(respx_mock):
    mock_user(respx_mock)
    respx_mock.get(BASE).mock(
        return_value=Response(
            200,
            json={
                "name": "demo",
                "description": "Demo app",
                "stargazers_count": 3,
                "created_at": "2026-01-01T00:00:00Z",
                "pushed_at": "2026-02-01T00:00:00Z",
                "html_url": "https://github.com/me/demo",
            },
        )
    )
    respx_mock.get(f"{BASE}/languages").mock(return_value=Response(200, json={"Python": 100}))
    respx_mock.get(f"{BASE}/commits").mock(
        return_value=Response(
            200,
            json=[
                {
                    "commit": {
                        "message": "First commit\n\nlong body",
                        "author": {"date": "2026-02-01T00:00:00Z"},
                    }
                }
            ],
        )
    )
    long_readme = base64.b64encode(("A" * 5000).encode()).decode()
    respx_mock.get(f"{BASE}/readme").mock(
        return_value=Response(200, json={"content": long_readme})
    )

    result = await server.get_repo_summary("demo")

    assert result["languages"] == {"Python": 100}
    assert result["recent_commits"][0]["message"] == "First commit"
    assert len(result["readme"]) == 3000  # README qisqartiriladi


async def test_get_repo_summary_without_readme(respx_mock):
    mock_user(respx_mock)
    respx_mock.get(BASE).mock(
        return_value=Response(
            200,
            json={
                "name": "demo",
                "description": None,
                "stargazers_count": 0,
                "created_at": "2026-01-01T00:00:00Z",
                "pushed_at": "2026-01-01T00:00:00Z",
                "html_url": "https://github.com/me/demo",
            },
        )
    )
    respx_mock.get(f"{BASE}/languages").mock(return_value=Response(200, json={}))
    respx_mock.get(f"{BASE}/commits").mock(return_value=Response(200, json=[]))
    respx_mock.get(f"{BASE}/readme").mock(return_value=Response(404, json={}))

    result = await server.get_repo_summary("demo")

    assert result["readme"] is None
    assert result["recent_commits"] == []


async def test_get_repo_summary_unknown_repo_raises(respx_mock):
    mock_user(respx_mock)
    respx_mock.get(BASE).mock(return_value=Response(404, json={"message": "Not Found"}))

    with pytest.raises(httpx.HTTPStatusError):
        await server.get_repo_summary("demo")


async def test_propose_readme_opens_pr_on_new_branch(respx_mock):
    mock_user(respx_mock)
    respx_mock.get(BASE).mock(return_value=Response(200, json={"default_branch": "main"}))
    respx_mock.get(f"{BASE}/git/ref/heads/main").mock(
        return_value=Response(200, json={"object": {"sha": "abc123"}})
    )
    respx_mock.post(f"{BASE}/git/refs").mock(return_value=Response(201, json={}))
    respx_mock.get(f"{BASE}/contents/README.md").mock(
        return_value=Response(200, json={"sha": "oldsha"})
    )
    put_route = respx_mock.put(f"{BASE}/contents/README.md").mock(
        return_value=Response(200, json={})
    )
    respx_mock.post(f"{BASE}/pulls").mock(
        return_value=Response(201, json={"html_url": "https://github.com/me/demo/pull/1"})
    )

    result = await server.propose_readme("demo", "# Hello")

    sent = json.loads(put_route.calls.last.request.content)
    assert sent["branch"].startswith("claude/readme-")
    assert sent["branch"] != "main"  # main ga hech qachon to'g'ridan-to'g'ri yozilmaydi
    assert sent["sha"] == "oldsha"
    assert result["pull_request"].endswith("/pull/1")


async def test_recent_activity_skips_old_repos(respx_mock):
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    repos = [
        {"name": "fresh", "language": "Python", "pushed_at": now.strftime(fmt)},
        {
            "name": "stale",
            "language": "Go",
            "pushed_at": (now - timedelta(days=400)).strftime(fmt),
        },
    ]
    mock_user(respx_mock)
    respx_mock.get(f"{API}/user/repos").mock(return_value=Response(200, json=repos))
    respx_mock.get(f"{API}/repos/me/fresh/commits").mock(
        return_value=Response(
            200,
            json=[
                {"commit": {"message": "Add feature\n\nbody"}},
                {"commit": {"message": "Fix bug"}},
            ],
        )
    )

    result = await server.recent_activity(days=30)

    assert result["total_commits"] == 2
    assert [r["repo"] for r in result["repos"]] == ["fresh"]
    assert result["repos"][0]["recent_messages"][0] == "Add feature"