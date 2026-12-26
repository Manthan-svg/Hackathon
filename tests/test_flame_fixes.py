"""Regression tests for release cutoffs, version filters, site search, and multi-prize links."""
import asyncio
from datetime import date

from app.services import catalog, discovery, selection


def test_cutoff_year_only_for_release_queries():
    assert catalog.cutoff("Go feature series first stable release dates 2025") == date(2025, 12, 31)
    assert catalog.cutoff("As of March 1, 2025, Go releases") == date(2025, 3, 1)
    # Non-release queries keep default cutoff instead of pinning to historical year.
    assert catalog.cutoff("2010 United States census Michigan population") == date.today()


def test_releases_respect_major_version_filter():
    html = (
        '<h2><a href="/en/news/2025/12/25/ruby-4-0-0-released/">Ruby 4.0.0</a></h2>'
        '<table>'
        '<tr><td>Ruby 4.0.0</td><td>2025-12-25</td><td><a href="/en/news/2025/12/25/ruby-4-0-0-released/">Release Notes</a></td></tr>'
        '<tr><td>Ruby 3.4.0</td><td>2024-12-25</td><td><a href="/en/news/2024/12/25/ruby-3-4-0-released/">Release Notes</a></td></tr>'
        '<tr><td>Ruby 3.3.0</td><td>2023-12-25</td><td><a href="/en/news/2023/12/25/ruby-3-3-0-released/">Release Notes</a></td></tr>'
        '</table>'
    )
    items = catalog.releases("https://www.ruby-lang.org/en/downloads/releases/", html, "Ruby 3.x initial release dates 2025")
    titles = [item["title"] for item in items]
    assert titles == ["Ruby 3.4.0 release", "Ruby 3.3.0 release"]


def test_site_search_html_climbs_to_result_container(monkeypatch):
    async def fake_fetch(url, **kwargs):
        return (
            '<article><h3><a href="/bench">Queue Guide</a></h3>'
            '<p>Measured latency and benchmark throughput on one server.</p></article>'
        )

    monkeypatch.setattr(discovery, "fetch", fake_fetch)
    found = asyncio.run(discovery.site_search("https://demo-1.sites.hack.produck.dev/search", "job queue", None))
    assert len(found) == 1
    assert "measured" in found[0]["snippet"].lower()
    assert "benchmark" in found[0]["snippet"].lower()


def test_rank_boosts_measured_benchmark_snippet():
    items = [
        {"title": "Top 10 job queues", "url": "https://demo-1.sites.hack.produck.dev/list", "snippet": "Popular list of job queues"},
        {"title": "Job queue notes", "url": "https://demo-1.sites.hack.produck.dev/notes", "snippet": "We benchmarked and measured latency"},
    ]
    ranked = discovery.rank(items, "Which job queue should we use based on a real test?", None, None)
    assert ranked[0]["url"].endswith("/notes")


def test_prizes_both_prizes_links_both_years():
    data = (
        '{"laureates":['
        '{"firstname":"John","surname":"Bardeen","born":"1908-05-23","bornCity":"Madison","bornCountry":"USA",'
        '"prizes":[{"year":"1956","category":"physics","motivation":"transistor effect"},'
        '{"year":"1972","category":"physics","motivation":"superconductivity"}]},'
        '{"firstname":"William","surname":"Shockley","born":"1910-02-13","bornCity":"London","bornCountry":"UK",'
        '"prizes":[{"year":"1956","category":"physics","motivation":"transistor effect"}]}'
        ']}'
    )
    content = selection.prizes(data, "John Bardeen both prizes superconductivity")[2][0][3]
    assert "physics 1956" in content and "physics 1972" in content
    assert "1972 - 1956 = 16 years" in content


def test_same_run_allows_sibling_subdomains_only():
    assert discovery._same_run(
        "https://brindle-p471cf5570.sites.hack.produck.dev/ordinance",
        "https://search-p471cf5570.sites.hack.produck.dev/",
    )
    assert not discovery._same_run(
        "https://brindle-p999999999.sites.hack.produck.dev/ordinance",
        "https://search-p471cf5570.sites.hack.produck.dev/",
    )
    assert not discovery._same_run(
        "https://example.org/ordinance",
        "https://search-p471cf5570.sites.hack.produck.dev/",
    )


def test_site_search_keeps_sibling_run_links(monkeypatch):
    async def fake_fetch(url, **kwargs):
        return '{"results":[{"url":"https://jobs-pabc123.sites.hack.produck.dev/bench","title":"Queue Benchmark","snippet":"measured latency"}]}'

    monkeypatch.setattr(discovery, "fetch", fake_fetch)
    found = asyncio.run(discovery.site_search("https://search-pabc123.sites.hack.produck.dev/", "job queue", None))
    assert len(found) == 1
    assert found[0]["url"] == "https://jobs-pabc123.sites.hack.produck.dev/bench"


def test_parser_expands_colspan_headers():
    from app.services import parser
    html = (
        "<table>"
        "<tr><th colspan='2'>Rank/ change</th><th>State</th><th>2010</th><th>2000</th></tr>"
        "<tr><td>8</td><td></td><td>Michigan</td><td>9,883,640</td><td>9,938,444</td></tr>"
        "</table>"
    )
    _, _, blocks, _ = parser.parse(html, tables=True)
    lines = blocks[0][2].splitlines()
    assert lines[0].count("|") == lines[1].count("|") == 4


def test_rank_prefers_biography_when_query_asks_birth_year():
    items = [
        {"title": "Eiffel Tower", "url": "https://en.wikipedia.org/wiki/Eiffel_Tower", "snippet": "tower", "milestones": [("established", 1889)]},
        {"title": "Gustave Eiffel", "url": "https://en.wikipedia.org/wiki/Gustave_Eiffel", "snippet": "born 1832", "milestones": [("born", 1832)]},
    ]
    ranked = discovery.rank(items, "biography birth year of the engineer the Eiffel Tower is named for", None, None)
    assert ranked[0]["url"].endswith("/Gustave_Eiffel")
