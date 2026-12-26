"""Shared API v1 request and response formats."""

from datetime import date as Date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, field_validator

from app.services.signals import normalize

QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
SliceId = Annotated[str, Field(pattern=r"^i[a-zA-Z0-9]+_s[0-9]{3,}$", max_length=128)]
Score = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(ge=0)]
SliceType = Literal["text", "list", "code", "table", "chart"]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("query", mode="before", check_fields=False)
    @classmethod
    def clean_query(cls, value):
        if not isinstance(value, str):
            return value
        value = normalize(value)
        if not value.strip(" \n\r\t\u200c\u200d").strip():
            raise ValueError("Enter visible query text")
        return value


class FindRequest(Request):
    query: QueryText
    role: Literal["general", "developer", "security", "sales"] = "general"
    freshness: Literal["any", "day", "week", "month", "year"] = "any"


class InspectRequest(Request):
    url: HttpUrl
    query: QueryText


class OpenRequest(Request):
    url: HttpUrl
    slice_id: SliceId = Field(examples=["i83bc_s003"])


class Success(BaseModel):
    success: Literal[True] = True
    warnings: list[str] = Field(default_factory=list)
    processing_time_ms: Count


class SearchResult(BaseModel):
    rank: int = Field(ge=1)
    title: str
    url: HttpUrl
    snippet: str
    date: Date | None
    trust_score: int = Field(ge=0, le=100)
    relevance_score: Score
    reason: str
    warnings: list[str] = Field(default_factory=list, exclude_if=lambda x: not x)
    version_detected: str | None = Field(default=None, exclude_if=lambda x: x is None)
    freshness_status: str | None = Field(default=None, exclude_if=lambda x: x is None)


class FindResponse(Success):
    query: QueryText
    total_results: Count
    results: list[SearchResult] = Field(max_length=5)


class SliceSummary(BaseModel):
    slice_id: SliceId
    heading: str
    type: SliceType
    token_count: Count
    relevance_score: Score


class InspectResponse(Success):
    url: HttpUrl
    title: str
    page_id: str
    date: Date | None
    total_tokens: Count
    total_slices: Count
    recommended_slice_id: SliceId | None
    slices: list[SliceSummary]


class Evidence(BaseModel):
    quote: str
    source_url: HttpUrl
    section: str


class Metrics(BaseModel):
    original_tokens: Count
    slice_tokens: Count
    tokens_saved: Count
    content_reduction_percent: float = Field(ge=0, le=100)


class OpenResponse(Success):
    url: HttpUrl
    page_id: str
    slice_id: SliceId
    heading: str
    type: SliceType
    content: str
    evidence_status: Literal["found", "insufficient"]
    evidence: list[Evidence]
    metrics: Metrics


class ErrorDetail(BaseModel):
    code: str
    message: str
    suggestion: str


class ErrorResponse(BaseModel):
    success: Literal[False] = False
    error: ErrorDetail
