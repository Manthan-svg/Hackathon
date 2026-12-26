"""Check ordering and source identity independently of live sites and machine caches."""
import asyncio
from urllib.parse import parse_qs, urlsplit
from hashlib import sha256

import pytest
from app.services import catalog, discovery, library, selection


def test_follow_opinion_index(monkeypatch):
    async def index(url, **kwargs):
        return '<a href="/supremecourt/text/123/456/USSC_PRO_opinion">Opinion</a>'
    monkeypatch.setattr(discovery,"fetch",index)
    rows = asyncio.run(discovery.discover("123 U.S. 456"))
    assert rows[0]["url"] == "https://www.law.cornell.edu/supremecourt/text/123/456/USSC_PRO_opinion"


def test_dated_lts_original_order(monkeypatch):
    async def page(url, **kwargs):
        if url.endswith("download/"):
            return "".join(f"<tr><td>{v} LTS</td><td>{v}.8</td></tr>" for v in ("2.2","4.2","3.2"))
        days = {"2.2":"June 4, 2019", "3.2":"April 6, 2021", "4.2":"April 3, 2023"}
        return "<h1>Release</h1><p>"+days[url.split("/")[-2]]+"</p>"
    monkeypatch.setattr(discovery,"fetch",page)
    q = "Django LTS versions as of January 1, 2023"
    rows = asyncio.run(discovery.discover(q))
    assert [x["date"] for x in rows] == ["2021-04-06","2019-06-04"]


@pytest.mark.parametrize("product,targets",[
    ("Cloudflare Workers paid plan",["pricing/","limits/","security-model/"]),
    ("AWS Lambda launch review",["pricing/","gettingstarted-limits.html","configuration-envvars-encryption.html"]),
    ("Google Cloud Run production review",["pricing","memory-limits","security"]),
])
def test_cross_functional_first_sources(product,targets):
    sources = list(discovery.direct(product))
    for role,suffix in zip(["finance","engineering","security"],targets):
        first = discovery.rank(sources,product,role,None)[0]["url"]
        assert first.endswith(suffix)
        if "Google" in product and role != "finance":
            assert first.startswith("https://docs.cloud.google.com/")


def test_short_job_phrase_and_alternate_shape(monkeypatch):
    async def page(url, **kwargs):
        if "query=job+queue" in url:
            return '{"hits":[{"name":"Test","path":"/results","summary":"measured throughput"}]}'
        return '{"hits":[]}'
    monkeypatch.setattr(discovery,"fetch",page)
    rows = asyncio.run(discovery.search_site("https://test-123.sites.hack.produck.dev/search?query=",
                                             "Which job queue should we use", None))
    assert rows[0]["url"].endswith("/results")


def test_encoding_column_and_query_order():
    content = "Name | MIBenum | Aliases\nA-1 | 123 | Z-3\nB-2 | 456 | A-1\nZ-3 | 789 | -"
    assert selection.focus_table(content,set(),"Z-3 then A-1") == "Name | MIBenum\nZ-3 | 789\nA-1 | 123"


def test_public_cache_excludes_sensitive_urls(tmp_path,monkeypatch):
    monkeypatch.setattr(library,"ROOT",tmp_path)
    for url in ("https://one.sites.hack.produck.dev/post","https://www.iana.org/?key=x"):
        (tmp_path/sha256(url.encode()).hexdigest()).write_text("private")
        assert library.snapshot(url) is None


def test_grouped_prizes_keep_only_the_matching_group():
    data = '{"laureates":[{"firstname":"A","born":"1903-03-01","prizes":[{"year":"1950","category":"physics","motivation":"solar"}]},' \
           '{"firstname":"B","born":"1899-01-04","prizes":[{"year":"1950","category":"physics","motivation":"solar"}]},' \
           '{"firstname":"C","born":"1810-03-03","prizes":[{"year":"1920","category":"physics","motivation":"light"}]}]}'
    content = selection.prizes(data,"solar physics laureates birth gap")[2][0][3]
    assert "1903 - 1899 = 4 years" in content and "1810" not in content


def test_biography_from_uncached_public_pages(monkeypatch):
    async def source(url, **kwargs):
        return "<table><tr><th>" + ("Born" if "Writer" in url else "Opened") + "</th><td>" + (
            "1930" if "Writer" in url else "2000") + "</td></tr></table>"
    monkeypatch.setattr(discovery, "fetch", source)
    items = [catalog.encyclopedia(name) for name in ["Example Writer","Library"]]
    rows = asyncio.run(discovery.summarize_links(items,"birth year and opened, difference in years"))
    assert "70 calendar years" in rows[0]["snippet"]


@pytest.mark.parametrize("query,role,expected", [
    ("mobile kitchen","disaster relief coordinator","relief"),
    ("mobile kitchen","planner of a large open-air festival","festival"),
    ("mobile kitchen","local official setting up a community cooking course","community"),
    ("job queue benchmark",None,"measurements"),
    ("lot safety recall",None,"notice"),
    ("rent deposit limit 3 June 2026",None,"ordinance"),
])
def test_site_workflow(monkeypatch, query, role, expected):
    import json
    from fastapi.testclient import TestClient
    from app import flame
    host = "https://demo-678.sites.hack.produck.dev/"
    titles = dict(relief="Mobile kitchen emergency disaster relief",festival="Mobile kitchen event festival",
                  community="Mobile kitchen cooking course", list="Best job queue list",
                  measurements="Job queue benchmark measured throughput", review="Lot review",
                  notice="Official safety recall notice", future="Rent deposit limit amendment",
                  ordinance="Rent deposit limit ordinance")
    async def source(url, **kwargs):
        assert url.startswith(host)
        if "/search?" in url:
            requested = parse_qs(urlsplit(url).query)["q"][0]
            return json.dumps({"results":[dict(title=v,url="/"+k,date="2027-01-01" if k=="future" else "2025-01-01")
                for k,v in titles.items() if requested.split()[0].lower() in v.lower()]})
        return "<main><p>" + titles[url.split("/")[-1]] + "</p></main>"
    monkeypatch.setattr(discovery, "fetch", source)
    monkeypatch.setattr(flame, "fetch", source)
    with TestClient(flame.app) as client:
        def post(endpoint, **payload):
            return client.post("/"+endpoint,json=dict(contract="agent-search/1",**payload)).json()
        top=post("find",query=query,role=role,freshness=None,source={"search_url":host+"search"})["results"][0]
        assert top["url"] == host+expected
        item=post("inspect",url=top["url"],query=query)["outline"][0]
        assert titles[expected] in post("open",url=top["url"],slice_id=item["slice_id"])["content"]
