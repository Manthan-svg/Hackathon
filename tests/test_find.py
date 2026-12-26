"""Offline integration tests, including the HTTP request sent to Tavily."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from app.main import app
from app.models import FindResponse
from app.services import search

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(monkeypatch, tmp_path):
    monkeypatch.setattr(search, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("SLICESEARCH_DEMO", "0")
    monkeypatch.setenv("TAVILY_API_KEY", "test-secret")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as session:
        # No test can accidentally spend provider credits.
        def block_network(*args, **kwargs):
            pytest.fail("unexpected outbound connection")
        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", block_network)
        yield session


def provider(monkeypatch, body, status=200):
    async def respond(self, request):
        assert str(request.url) == "https://api.tavily.com/search"
        assert request.headers["Authorization"] == "Bearer test-secret"
        payload = json.loads(request.content)
        assert payload["query"] == "upload limits"
        assert payload["search_depth"] == "basic"
        assert payload["include_published_date"] is True
        assert "role" not in payload and "freshness" not in payload
        if status == 504:
            raise httpx.ReadTimeout("test-secret")
        return httpx.Response(status, json=body)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)


def row(path, **kwargs):
    return {"url": "https://example.com/" + path, "title": "Upload limits",
            "content": "A short preview", "score": 0.8, **kwargs}


async def test_demo(client, monkeypatch):
    monkeypatch.setenv("SLICESEARCH_DEMO", "1")
    response = await client.post("/find", json={"query": "ExampleCloud upload limits"})
    data = FindResponse.model_validate(response.json())
    assert data.total_results == 3 and "DEMO_DATA" in data.warnings


async def test_missing_key(client, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY")
    response = await client.post("/find", json={"query": "upload limits"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


async def test_rank_and_filter(client, monkeypatch):
    rows = [row("docs#part", score=0.7), row("docs", score=1,
            published_date="Tue, 11 Mar 2025 17:00:00 GMT"), {}, row("bad", url="file:///x")]
    provider(monkeypatch, {"results": rows + [row(str(i)) for i in range(7)]})
    response = await client.post("/find?limit=5", json={"query": "upload limits"})
    data = FindResponse.model_validate(response.json())
    assert data.total_results == len(data.results) == 5
    assert [r.rank for r in data.results] == [1, 2, 3, 4, 5]
    assert len({str(r.url) for r in data.results}) == 5
    assert str(data.results[0].url) == "https://example.com/docs"
    assert data.results[0].date.isoformat() == "2025-03-11"
    assert set(data.warnings) == {"PARTIAL_RESULTS", "DATE_UNKNOWN"}


async def test_search_budget(client, monkeypatch):
    provider(monkeypatch, {"results": [row(str(i), content="preview " * 70) for i in range(5)]})
    for suffix, size in [("", 3), ("?limit=1", 1), ("?limit=5", 5)]:
        response = await client.post("/find" + suffix, json={"query": "upload limits"})
        data = FindResponse.model_validate(response.json())
        assert data.total_results == len(data.results) == size
        assert all(len(r.snippet) <= 103 for r in data.results)
    assert (await client.post("/find?limit=6", json={"query": "upload limits"})).status_code == 422


@pytest.mark.parametrize("role, first", [("developer", "api"), ("sales", "pricing"),
                                        ("security", "advisory")])
async def test_roles(client, monkeypatch, role, first):
    provider(monkeypatch, {"results": [row("pricing"), row("api"), row("advisory")]})
    response = await client.post("/find", json={"query": "upload limits", "role": role})
    assert response.json()["results"][0]["url"].endswith(first)


async def test_freshness_is_soft(client, monkeypatch):
    today = datetime.now(timezone.utc).date().isoformat()
    provider(monkeypatch, {"results": [row("old", published_date="2000-01-01"),
                                       row("new", published_date=today)]})
    response = await client.post("/find", json={"query": "upload limits", "freshness": "day"})
    assert [r["date"] for r in response.json()["results"]] == [today, "2000-01-01"]


async def test_empty(client, monkeypatch):
    provider(monkeypatch, {"results": []})
    response = await client.post("/find", json={"query": "upload limits"})
    assert response.json()["warnings"] == ["NO_RESULTS"]


@pytest.mark.parametrize("source, expected", [(401, 503), (429, 429), (432, 429),
                                              (500, 502), (504, 504), (200, 502)])
async def test_failures(client, monkeypatch, source, expected):
    provider(monkeypatch, {"error": "test-secret"}, source)
    response = await client.post("/find", json={"query": "upload limits"})
    assert response.status_code == expected
    assert not response.json()["success"] and "test-secret" not in response.text
