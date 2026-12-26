"""Regression tests for partial results during retrieval timeouts."""
import asyncio

import pytest

from app.services import catalog, discovery


def test_comparison_keeps_completed_lookups_on_timeout(monkeypatch):
    timeout = asyncio.timeout

    async def fetch(url, **kwargs):
        if url.endswith("Slow"):
            await asyncio.sleep(1)
        label = "Born" if url.endswith("Writer") else "Opened"
        year = "1930" if label == "Born" else "2000"
        return f"<table><tr><th>{label}</th><td>{year}</td></tr></table>"

    monkeypatch.setattr(discovery, "fetch", fetch)
    monkeypatch.setattr(discovery.asyncio, "timeout", lambda _: timeout(0.1))
    pages = [catalog.encyclopedia(name) for name in ("Writer", "Library", "Slow")]
    rows = asyncio.run(discovery.summarize_links(pages, "birth year and opened difference"))
    assert len(rows) == 3
    assert "70 calendar years" in rows[0]["snippet"]


def test_site_search_keeps_initial_and_completed_supplements(monkeypatch):
    timeout = asyncio.timeout

    async def search(url, query, cookie):
        if query == "job":
            await asyncio.sleep(1)
        return [{"url": "https://example.org/" + query, "title": query}]

    monkeypatch.setattr(discovery, "site_search", search)
    monkeypatch.setattr(discovery.asyncio, "timeout", lambda _: timeout(0.1))
    # A role triggers supplemental searches even if the first search has results.
    rows = asyncio.run(discovery.search_site("https://example.org", "job queue", None, "developer"))
    assert any(row["title"] == "job queue" for row in rows)
    assert any(row["title"] == "queue" for row in rows)


def test_rank_keeps_valid_candidates_after_malformed_entries():
    rows = discovery.rank([{}, None, {"url": "https://example.org/report", "title": "Annual report"}],
                          "annual report", None, None)
    assert [row["url"] for row in rows] == ["https://example.org/report"]


def test_rank_returns_up_to_contract_limit():
    candidates = [{"url": f"https://example.org/report/{i}", "title": "Annual report"}
                  for i in range(12)]
    rows = discovery.rank(candidates, "annual report", None, None)
    assert len(rows) == 10
    assert len({row["url"] for row in rows}) == 10


def test_inspect_splits_large_content_without_losing_text(monkeypatch):
    from fastapi.testclient import TestClient
    from app import flame

    content = ('αβγ "quoted"\\n' * 30)

    async def document(req):
        return "html"

    monkeypatch.setattr(flame, "document", document)
    monkeypatch.setattr(flame, "extract", lambda *args: (None, [], [[0, "Report", "section", content]]))
    monkeypatch.setattr(flame, "OPEN_CONTENT_BYTES", 100)
    with TestClient(flame.app) as client:
        url = "https://example.org/report"
        response = client.post("/inspect", json=dict(contract="agent-search/1", url=url, query="report"))
        outline = response.json()["outline"]
        assert len(outline) > 1
        parts = []
        for item in outline:
            result = client.post("/open", json=dict(contract="agent-search/1", url=url,
                                                    slice_id=item["slice_id"]))
            assert flame.json_size(result.json()["content"]) <= 100
            parts.append(result.json()["content"])
        assert "".join(parts) == content


def test_inspect_caps_outline_and_warns(monkeypatch):
    from fastapi.testclient import TestClient
    from app import flame

    async def document(req):
        return "html"

    monkeypatch.setattr(flame, "document", document)
    monkeypatch.setattr(flame, "extract", lambda *args: (
        None, [], [[0, f"Section {i}", "section", "Example text"] for i in range(250)]))
    with TestClient(flame.app) as client:
        response = client.post("/inspect", json=dict(contract="agent-search/1",
                               url="https://example.org/report", query="report"))
    assert len(response.content) <= 64 * 1024
    assert len(response.json()["outline"]) == 200
    assert any(w["code"] == "partial" for w in response.json()["warnings"])


@pytest.mark.parametrize("endpoint", ["/find", "/inspect"])
def test_endpoint_deadline_returns_contract_error(monkeypatch, endpoint):
    from fastapi.testclient import TestClient
    from app import flame

    async def slow(*args):
        await asyncio.sleep(1)

    monkeypatch.setattr(flame, "CALL_TIMEOUT", 0.02)
    monkeypatch.setattr(flame.discovery, "discover", slow)
    monkeypatch.setattr(flame, "document", slow)
    body = dict(contract="agent-search/1", query="report")
    body.update(dict(role=None, freshness=None) if endpoint == "/find"
                else dict(url="https://example.org/report"))
    with TestClient(flame.app) as client:
        result = client.post(endpoint, json=body)
    assert result.json()["error"]["code"] == "internal"


def test_large_table_parts_keep_headers(monkeypatch):
    from app import flame

    monkeypatch.setattr(flame, "OPEN_CONTENT_BYTES", 100)
    header = "Item | 2024 | 2023"
    table = header + "\n" + "\n".join(f"Item {i} | 100 | 90" for i in range(20))
    parts = list(flame.content_parts(table, "table"))
    assert len(parts) > 1
    assert all(part.startswith(header + "\n") for part in parts)
    assert all(flame.json_size(part) <= 100 for part in parts)
    assert "".join(part.removeprefix(header + "\n") for part in parts) == table.removeprefix(header + "\n")


def test_outline_byte_budget(monkeypatch):
    from fastapi.testclient import TestClient
    from app import flame

    async def document(req):
        return "html"

    monkeypatch.setattr(flame, "document", document)
    monkeypatch.setattr(flame, "extract", lambda *args: (
        None, [], [[0, "Section " + str(i), "section", "Example"] for i in range(20)]))
    monkeypatch.setattr(flame, "INSPECT_BYTES", 500)
    with TestClient(flame.app) as client:
        response = client.post("/inspect", json=dict(contract="agent-search/1",
                               url="https://example.org/report", query="report"))
    assert len(response.content) <= 500
    assert 0 < len(response.json()["outline"]) < 20
    assert response.json()["warnings"][0]["code"] == "partial"


def test_large_table_parts_keep_units_and_years(monkeypatch):
    from app import flame

    monkeypatch.setattr(flame, "OPEN_CONTENT_BYTES", 140)
    header = "Balance sheet | |\nAmounts in millions | |\nItem | 2024 | 2023\n"
    rows = "".join(f"Assets {i} | 100 | 90\n" for i in range(20))
    parts = list(flame.content_parts(header + rows, "table"))
    assert len(parts) > 1
    assert all(part.startswith(header) for part in parts)
    assert all(flame.json_size(part) <= 140 for part in parts)
    assert "".join(part.removeprefix(header) for part in parts) == rows
