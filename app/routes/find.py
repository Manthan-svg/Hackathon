from datetime import datetime, timezone
from time import perf_counter

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.models import ErrorDetail, ErrorResponse, FindRequest, FindResponse
from app.services.ranking import NOISE, rank, words
from app.services.search import SearchError, candidates, demo_enabled

router = APIRouter()


@router.post(
    "/find", response_model=FindResponse, summary="Find ranked webpages",
    responses={status: {"model": ErrorResponse} for status in (429, 502, 503, 504)},
)
async def find_route(payload: FindRequest, limit: int = Query(3, ge=1, le=5)):
    """Return three ranked links by default. Use limit=5 for wider coverage."""
    start = perf_counter()
    if not words(payload.query) - NOISE:
        warnings = ["DEMO_DATA"] if demo_enabled() else []
        return FindResponse(query=payload.query, results=[], total_results=0,
                            warnings=warnings + ["NO_RESULTS"], processing_time_ms=0)
    try:
        items, warnings = await candidates(payload.query)
    except SearchError as exc:
        error = ErrorDetail(code=exc.code, message=str(exc), suggestion=exc.suggestion)
        return JSONResponse(status_code=exc.status, content=ErrorResponse(error=error).model_dump())

    results = rank(payload, items, datetime.now(timezone.utc).date())[:limit]
    if not results:
        warnings.append("NO_RESULTS")
    if any(item.date is None for item in results):
        warnings.append("DATE_UNKNOWN")
    return FindResponse(
        query=payload.query, total_results=len(results), results=results, warnings=warnings,
        processing_time_ms=round((perf_counter() - start) * 1000),
    )
