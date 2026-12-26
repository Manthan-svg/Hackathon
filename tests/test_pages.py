import asyncio
import socket

import httpx
import pytest

from app import database
from app.main import app
from app.services import chunker, fetcher, parser
from app.services.tokens import metrics

pytestmark = pytest.mark.anyio
URL = "https://docs.example.com/uploads"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SLICESEARCH_DB", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("SLICESEARCH_DEMO", "1")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def inspect(client, query="ExampleCloud upload limits", url=URL):
    r = await client.post("/inspect", json={"url": url, "query": query})
    assert r.status_code == 200, r.text
    return r.json()


async def read(client, outline, url=URL):
    return await client.post("/open", json={"url": url, "slice_id": outline["recommended_slice_id"]})


async def test_demo_pipeline(client):
    query = "ExampleCloud upload limits"
    links = (await client.post("/find", json={"query": query})).json()["results"]
    assert len(links) == 3
    for link in links:
        url = link["url"]
        page = await inspect(client, query, url)
        assert page["total_slices"] == 3 and "100 files" not in str(page)
        if "news.example.com" in url:
            # The advisory mentions uploads but gives no limits. Pick a section manually.
            assert page["recommended_slice_id"] is None
            assert "LOW_RELEVANCE" in page["warnings"]
            page["recommended_slice_id"] = page["slices"][1]["slice_id"]
        response = await read(client, page, url)
        assert response.status_code == 200
        body = response.json()
        if "news.example.com" in url:
            assert body["evidence_status"] == "insufficient"
        assert body["page_id"] == page["page_id"]
        assert "DEMO_DATA" in body["warnings"]
        assert "Getting started" not in body["content"]
        metric = body["metrics"]
        assert metric["tokens_saved"] == page["total_tokens"] - metric["slice_tokens"]
        if url == URL:
            assert body["evidence"][0]["quote"] == "The upload limit is 100 files per minute."
            assert body["evidence"][0]["source_url"] == URL


async def test_query_isolation(client):
    one = await inspect(client, "How many files can I upload per minute?")
    two = await inspect(client, "unlimited free upload limits")
    assert one["page_id"] == two["page_id"]
    assert one["recommended_slice_id"] != two["recommended_slice_id"]
    body = (await read(client, two)).json()
    assert body["evidence"] == [] and "INSUFFICIENT_EVIDENCE" in body["warnings"]
    assert (await read(client, one)).json()["evidence_status"] == "found"
    weak = await inspect(client, "astronomy")
    assert weak["recommended_slice_id"] is None and "LOW_RELEVANCE" in weak["warnings"]


async def test_ids(client):
    page = await inspect(client)
    assert (await read(client, page, "https://example.com/")).status_code == 404
    assert (await read(client, {"recommended_slice_id": "iunknown_s001"})).status_code == 404
    with database.connection() as db:
        db.execute("UPDATE inspections SET expires=0")
    expired = await read(client, page)
    assert expired.status_code == 410 and expired.json()["error"]["code"] == "SLICE_EXPIRED"


async def test_versions(client, monkeypatch):
    monkeypatch.setenv("SLICESEARCH_DEMO", "0")
    pages = iter(["first", "second"])

    async def fake(url):
        return "<h2>Limits</h2><p>Upload limits " + next(pages) + "</p>"

    monkeypatch.setattr(fetcher, "fetch", fake)
    a = await inspect(client, "limits")
    with database.connection() as db:
        db.execute("UPDATE pages SET created=0")
    b = await inspect(client, "limits")
    assert a["page_id"] != b["page_id"]
    assert (await read(client, a)).json()["content"].endswith("first")
    assert (await read(client, b)).json()["content"].endswith("second")


def test_blocks():
    title, date, blocks, warnings = parser.parse("""
    <title>Test</title><meta name="date" content="2025-01-01"><nav>ignore</nav>
    <h2>About</h2><p>Read <b>this</b>.</p><div hidden>ignore</div>
    <script>ignore</script><div style="display:none">ignore</div>
    <ul><li>one</li><li>two</li></ul><pre>x = 1</pre>""")
    assert title == "Test" and date == "2025-01-01"
    assert "ignore" not in str(blocks)
    assert [s["type"] for s in chunker.split_sections(blocks)] == ["text", "list", "code"]
    long = chunker.split_sections([("Long", "text", "word " * 2100)])
    assert all(0 < s["token_count"] <= 800 for s in long)
    assert metrics(0, 0).content_reduction_percent == 0


@pytest.mark.parametrize("url", ["http://127.0.0.1", "http://[::1]", "http://10.1.1.1",
                                 "https://user:password@example.com", "http://example.org:8080"])
async def test_private(client, monkeypatch, url):
    monkeypatch.setenv("SLICESEARCH_DEMO", "0")
    r = await client.post("/inspect", json={"url": url, "query": "limits"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "URL_NOT_ALLOWED"


@pytest.mark.parametrize("mode,status", [("success",200), ("redirect",403), ("large",413),
                                         ("login",403), ("pdf",415), ("timeout",504), ("empty",422)])
async def test_fetch(client, monkeypatch, mode, status):
    monkeypatch.setenv("SLICESEARCH_DEMO", "0")

    async def dns(host, *args, **kwargs):
        ip = "127.0.0.1" if host == "internal.example.com" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    async def respond(self, request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == request.extensions["sni_hostname"] == "docs.example.com"
        if mode == "redirect":
            return httpx.Response(302, headers={"Location":"https://internal.example.com/"})
        if mode == "timeout":
            raise httpx.ReadTimeout("timeout")
        if mode == "large":
            monkeypatch.setattr(fetcher, "MAX_SIZE", 2)
        mime = "application/pdf" if mode == "pdf" else "text/html"
        text = {"login": "<input type=password>", "empty": "<script>app()</script>"}.get(
            mode, "<p>Upload limits are 100 per minute.</p>")
        return httpx.Response(200, headers={"Content-Type": mime}, text=text)

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    response = await client.post("/inspect", json={"query":"limits", "url":URL})
    assert response.status_code == status, response.text


async def test_short_outline_keeps_original_ids_and_totals(client, monkeypatch):
    monkeypatch.setenv("SLICESEARCH_DEMO", "0")
    calls = []

    async def fake(url):
        calls.append(url)
        return "".join(f"<h2>Chapter {i}</h2><p>Some text</p>" for i in range(8)) + (
            "<h2>Upload limit</h2><p>The upload limit is 5 files.</p>"
        )

    monkeypatch.setattr(fetcher, "fetch", fake)
    short = await inspect(client, "upload limit")
    assert len(short["slices"]) == 3 and short["total_slices"] == 9
    assert short["recommended_slice_id"].endswith("_s009")
    assert "OUTLINE_SHORTENED" in short["warnings"]
    assert short["recommended_slice_id"] in {s["slice_id"] for s in short["slices"]}
    full = (await client.post("/inspect?full=true", json={"url": URL, "query": "upload limit"})).json()
    assert len(full["slices"]) == 9 and "OUTLINE_SHORTENED" not in full["warnings"]
    assert short["total_tokens"] == sum(s["token_count"] for s in full["slices"])
    assert short["page_id"] == full["page_id"] and calls == [URL]
    body = (await read(client, short)).json()
    assert body["content"] == "The upload limit is 5 files."
    assert body["metrics"]["original_tokens"] == short["total_tokens"]


def test_small_prose_preserves_sentences():
    sentence = "A complete sentence ends here."
    sections = chunker.split_sections([("Title", "text", " ".join([sentence] * 90))])
    assert len(sections) > 3
    assert all(s["token_count"] <= 96 and s["content"].endswith(".") for s in sections)
    assert sum(s["content"].count(sentence) for s in sections) == 90
