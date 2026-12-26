"""Deterministic general-retrieval checks for the Flame HTTP contract."""

from fastapi.testclient import TestClient

from app import flame


def post(client, route, **fields):
    return client.post(route, json={"contract": "agent-search/1", **fields})


def test_table_evidence_survives_find_inspect_open(monkeypatch):
    url = "https://example.org/report"

    async def discover(query):
        return [{"url": url, "title": "Annual report", "primary": True}]

    async def document(request):
        return (
            "<table><tr><th>Balance sheet</th><th></th><th></th></tr>"
            "<tr><th>Item</th><th>2023</th><th>2022</th></tr>"
            + "".join(f"<tr><td>Expense {i}</td><td>{i * 100}</td><td>{i * 90}</td></tr>"
                      for i in range(40))
            + "<tr><td>Total assets</td><td>5000</td><td>4500</td></tr></table>"
        )

    monkeypatch.setattr(flame.discovery, "discover", discover)
    monkeypatch.setattr(flame, "document", document)
    with TestClient(flame.app) as client:
        found = post(client, "/find", query="total assets", role=None, freshness=None).json()
        assert found["results"][0]["url"] == url
        inspected = post(client, "/inspect", url=url, query="total assets").json()
        assert inspected["warnings"] == []
        selected = inspected["outline"][0]
        assert selected["kind"] == "table"
        opened = post(client, "/open", url=url, slice_id=selected["slice_id"]).json()
        assert opened["slice_id"] == selected["slice_id"]
        assert "Item | 2023 | 2022" in opened["content"]
        assert "Total assets | 5000 | 4500" in opened["content"]


def test_find_with_no_sources(monkeypatch):
    async def discover(query):
        return []

    monkeypatch.setattr(flame.discovery, "discover", discover)
    with TestClient(flame.app) as client:
        result = post(client, "/find", query="unmatched topic", role=None, freshness=None)
        assert result.status_code == 200
        assert result.json() == {"results": []}


def test_find_timeout_is_reported(monkeypatch):
    async def discover(query):
        raise TimeoutError

    monkeypatch.setattr(flame.discovery, "discover", discover)
    with TestClient(flame.app) as client:
        result = post(client, "/find", query="annual report", role=None, freshness=None).json()
        assert result["error"]["code"] == "internal"


def test_open_unknown_slice_returns_not_found():
    with TestClient(flame.app) as client:
        result = post(client, "/open", url="https://example.org/report", slice_id="missing").json()
        assert result["error"]["code"] == "not_found"
