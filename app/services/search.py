"""Fetch search candidates. Never fetch result URLs or log credentials."""

import asyncio
import os
from datetime import date
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel, Field, HttpUrl, ValidationError, field_validator

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Candidate(BaseModel):
    title: str = Field(min_length=1)
    url: HttpUrl
    content: str
    score: float = Field(ge=0, le=1)
    published_date: date | None = None

    @field_validator("published_date", mode="before")
    @classmethod
    def parse_date(cls, value):
        if not isinstance(value, str):
            return None
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            try:
                return parsedate_to_datetime(value).date()
            except (ValueError, TypeError, OverflowError):
                return None


class SearchError(Exception):
    def __init__(self, status: int, code: str, message: str, suggestion: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.suggestion = suggestion


def upstream_error():
    return SearchError(502, "UPSTREAM_ERROR", "Search provider unavailable or invalid response.",
                       "Retry later or check the provider dashboard.")


async def tavily(query: str, key: str) -> list:
    try:
        async with asyncio.timeout(10), httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "query": query, "search_depth": "basic", "max_results": 10,
                    "include_published_date": True, "include_answer": False,
                    "include_raw_content": False,
                },
            )
    except (TimeoutError, httpx.TimeoutException):
        raise SearchError(504, "TIMEOUT", "Search timed out.", "Try again later.") from None
    except (httpx.HTTPError, UnicodeError):
        raise upstream_error() from None

    if response.status_code in (429, 432, 433):
        raise SearchError(429, "RATE_LIMITED", "Provider limit reached.",
                          "Check your Tavily quota before retrying.")
    if response.status_code in (401, 403):
        raise SearchError(503, "PROVIDER_ACCESS_DENIED", "Tavily denied access.",
                          "Check TAVILY_API_KEY and account access.")
    if not response.is_success:
        raise upstream_error()
    try:
        body = response.json()
    except ValueError:
        raise upstream_error() from None
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise upstream_error()
    return body["results"]


def demo_enabled():
    return os.getenv("SLICESEARCH_DEMO", dotenv_values(ENV_FILE, interpolate=False).get("SLICESEARCH_DEMO")) == "1"


async def candidates(query: str) -> tuple[list[Candidate], list[str]]:
    settings = dotenv_values(ENV_FILE, interpolate=False)
    if demo_enabled():
        from app.services.demo import sample_results

        return sample_results(query), ["DEMO_DATA"]

    key = (os.getenv("TAVILY_API_KEY", settings.get("TAVILY_API_KEY")) or "").strip()
    if not key:
        raise SearchError(503, "PROVIDER_NOT_CONFIGURED", "Tavily key missing.",
                          "Set TAVILY_API_KEY in .env or enable SLICESEARCH_DEMO=1.")
    rows = await tavily(query, key)
    valid = []
    for row in rows:
        try:
            item = Candidate.model_validate(row)
        except ValidationError:
            continue
        if item.title.strip() and not (item.url.username or item.url.password):
            valid.append(item)
    if rows and not valid:
        raise upstream_error()
    return valid, ["PARTIAL_RESULTS"] if len(valid) != len(rows) else []
