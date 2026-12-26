"""Deterministic regression tests for release dates and source ranking."""

import asyncio
from datetime import date

import pytest

from app.services import catalog, discovery


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Jan 5, 2025", date(2025, 1, 5)),
        ("Feb 12, 2024", date(2024, 2, 12)),
        ("Sept 8, 2023", date(2023, 9, 8)),
        ("September 8, 2023", date(2023, 9, 8)),
        ("8 Sept 2023", date(2023, 9, 8)),
        ("2025-01-05", date(2025, 1, 5)),
    ],
)
def test_published_date_formats(text, expected):
    assert catalog.published(text) == expected


@pytest.mark.parametrize("query", ["as of February 30, 2024", "as of 2024-13-01", "as of Jan 2025",
                                 "before 2024-02-30", "before 2024-2-30"])
def test_invalid_explicit_cutoff_is_not_today(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


def test_version_suffix_is_not_a_calendar_day():
    assert catalog.published("Go 1.23 January 2025") is None


def test_cutoff_without_date_and_with_explicit_date():
    assert catalog.cutoff("latest releases") == date.today()
    assert catalog.cutoff("as of today") == date.today()
    assert catalog.cutoff("announced 2020-01-01, as of Sept 8, 2023") == date(2023, 9, 8)


def test_historical_versions_beyond_first_four(monkeypatch):
    async def fetch(url, **kwargs):
        year = url.rsplit("/", 1)[-1]
        return f"<h1>Release</h1><p>{year}-01-01</p>"

    monkeypatch.setattr(discovery, "fetch", fetch)
    versions = [
        {"title": f"Release {year}", "url": f"https://example.org/{year}"}
        for year in range(2030, 2024, -1)
    ]
    result = asyncio.run(discovery.order_versions(versions, "latest releases as of January 1, 2026"))
    assert [row["date"] for row in result] == ["2026-01-01", "2025-01-01"]


def test_version_timeout_preserves_completed_dates(monkeypatch):
    timeout = asyncio.timeout

    async def fetch(url, **kwargs):
        year = url.rsplit("/", 1)[-1]
        if year == "2030":
            await asyncio.sleep(1)
        return f"<h1>Release</h1><p>{year}-01-01</p>"

    monkeypatch.setattr(discovery, "fetch", fetch)
    monkeypatch.setattr(discovery.asyncio, "timeout", lambda _: timeout(0.05))
    versions = [
        {"title": f"Release {year}", "url": f"https://example.org/{year}"}
        for year in (2030, 2025, 2024)
    ]
    result = asyncio.run(discovery.order_versions(versions, "latest releases as of January 1, 2026"))
    assert [row["date"] for row in result] == ["2025-01-01", "2024-01-01"]


@pytest.mark.parametrize("phrase", ["measured throughput", "measured performance", "benchmark measurements"])
def test_measured_title_receives_ranking_bonus(phrase):
    items = [
        {"title": "Catalog overview", "url": "https://demo-123.sites.hack.produck.dev/plain"},
        {"title": f"Catalog {phrase}", "url": "https://demo-123.sites.hack.produck.dev/measured"},
    ]
    assert discovery.rank(items, "catalog", None, None)[0]["url"].endswith("/measured")


@pytest.mark.parametrize("phrase", ["unmeasured overview", "unrelated list", "benchmarking notes"])
def test_unrelated_title_does_not_receive_measurement_bonus(phrase):
    items = [
        {"title": "Catalog overview", "url": "https://demo-123.sites.hack.produck.dev/plain"},
        {"title": f"Catalog {phrase}", "url": "https://demo-123.sites.hack.produck.dev/other"},
    ]
    assert discovery.rank(items, "catalog", None, None)[0]["url"].endswith("/plain")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Which releases since January 5, 2020 and before 2024-01-01?", date(2024, 1, 1)),
        ("Releases after 2020-01-05 through February 12, 2024", date(2024, 2, 12)),
        ("Releases as of Jan. 5, 2020", date(2020, 1, 5)),
        ("Releases before Sept. 8, 2023", date(2023, 9, 8)),
    ],
)
def test_explicit_upper_bound_takes_precedence(query, expected):
    assert catalog.cutoff(query) == expected


@pytest.mark.parametrize("query", ["before January 2020", "before 2020", "before an unknown date"])
def test_incomplete_upper_bound_is_rejected(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


def test_individual_lookup_timeout_preserves_other_dates(monkeypatch):
    async def fetch(url, **kwargs):
        year = url.rsplit("/", 1)[-1]
        if year == "2030":
            raise TimeoutError
        await asyncio.sleep(0.01)
        return f"<h1>Release</h1><p>{year}-01-01</p>"

    monkeypatch.setattr(discovery, "fetch", fetch)
    versions = [
        {"title": f"Release {year}", "url": f"https://example.org/{year}"}
        for year in (2030, 2025, 2024)
    ]
    result = asyncio.run(discovery.order_versions(versions, "latest as of January 1, 2026"))
    assert [row["date"] for row in result] == ["2025-01-01", "2024-01-01"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("between 2020-01-01 and 2024-01-01", date(2024, 1, 1)),
        ("from 2020-01-01 to 2024-01-01", date(2024, 1, 1)),
        ("since January 5, 2020 by 2024-01-01", date(2024, 1, 1)),
        ("between Jan. 5, 2020 and Sept. 8, 2024", date(2024, 9, 8)),
    ],
)
def test_range_uses_upper_date(query, expected):
    assert catalog.cutoff(query) == expected


@pytest.mark.parametrize(
    "query", ["by 2020", "by January 2020", "between 2020-01-01 and 2024",
              "from 2020-01-01 to unknown", "between 2020-02-30 and 2024-01-01",
              "from 2020-01-01 to 2024-02-30", "by next year"]
)
def test_incomplete_range_upper_bound_is_rejected(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


@pytest.mark.parametrize("query", ["by January", "by an unknown date", "between January and March 2024"])
def test_unparseable_explicit_cutoff_is_rejected(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


def test_unparseable_range_start_is_rejected():
    with pytest.raises(ValueError):
        catalog.cutoff("between unknown and March 2024")


def test_non_temporal_by_and_from_do_not_imply_cutoffs():
    assert catalog.cutoff("articles written by Alice from London") == date.today()


@pytest.mark.parametrize("query", [
    "by the year 2020", "by 1/2/2020",
    "between 1/2/2020 and 3/4/2021",
    "between 2020-9-99 and 2024-01-01",
    "by January", "by an unknown date", "between January and March 2024",
    "before 2020", "before January 2020",
    "before 2023-02-29", "through 1900-02-29",
    "as of April 31, 2024", "as of Smarch 5, 2024",
    "as of 2024-00-01", "as of 2024-13-01", "as of 2024-01-00",
    "as of 2024-02-30 and before 2024-03-01",
    "as of 2024-02-29 and before 2024-02-30",
    "between 2024-03-01 and 2024-02-29",
    "from 2024-03-01 to 2024-02-29",
    "since 2024-03-01 by 2024-02-29",
    "between and 2024-01-01", "between 2024-01-01 and",
    "from to 2024-01-01", "from 2024-01-01 to",
    "between 2024-01-01 and unknown",
    "before unknown", "as of", "through not-a-date",
    "by tomorrow", "as of 2024-01-01 and by 2024-02-01",
    "2024-01-01 and 2024-02-01",
])
def test_reject_unsupported_invalid_or_conflicting_dates(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


@pytest.mark.parametrize(("query", "expected"), [
    ("as of Jan. 5, 2020", date(2020, 1, 5)),
    ("before 2000-02-29", date(2000, 2, 29)),
    ("through February 29, 2024", date(2024, 2, 29)),
    ("before April 30, 2024", date(2024, 4, 30)),
    ("before December 31, 2024", date(2024, 12, 31)),
    ("as   of  (Jan.   5 , 2020)?", date(2020, 1, 5)),
    ("through  8   Sept.  2023.", date(2023, 9, 8)),
    ("between (2020-01-01) and (2024-01-01)", date(2024, 1, 1)),
    ("from 2020-01-01 to 2024-01-01", date(2024, 1, 1)),
    ("between 2020-01-01 and 2024-01-01", date(2024, 1, 1)),
    ("since January 5, 2020 by 2024-01-01", date(2024, 1, 1)),
    ("from January 5, 2020 through March 1, 2024", date(2024, 3, 1)),
    ("announced 2020-01-01, as of 2024-01-01", date(2024, 1, 1)),
    ("before 2024-01-01 and through 2024-01-01", date(2024, 1, 1)),
    ("2024-02-29", date(2024, 2, 29)),
])
def test_supported_cutoff_dates_and_ranges(query, expected):
    assert catalog.cutoff(query) == expected


@pytest.mark.parametrize("query", [
    "reports written by 2 authors", "compare 3 products from 4 companies",
    "articles written by Alice from London", "HTTP 200 and 404 responses",
])
def test_non_temporal_numbers_and_prepositions_use_default(query):
    assert catalog.cutoff(query) == date.today()


@pytest.mark.parametrize("query", [
    "by Smarch 2024", "by 1.2.2020",
    "between 1.2.2020 and 3.4.2021",
])
def test_unsupported_date_like_cutoffs_are_rejected(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


def test_unmarked_number_sequence_is_not_a_date():
    assert catalog.cutoff("compare level 2 2020 results") == date.today()


@pytest.mark.parametrize("query", [
    "by 2024-01-01 and 2024-02-01",
    "between 2020-01-01 and 2024-01-01 or 2025-01-01",
])
def test_unmarked_extra_cutoff_dates_are_ambiguous(query):
    with pytest.raises(ValueError):
        catalog.cutoff(query)


def test_comma_between_range_endpoints():
    assert catalog.cutoff("between January 5, 2020, and March 1, 2024") == date(2024, 3, 1)
