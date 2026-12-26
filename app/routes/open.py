import json
from time import perf_counter

from fastapi import APIRouter

from app import database
from app.models import ErrorResponse, Evidence, OpenRequest, OpenResponse
from app.services.evidence import quote
from app.services.tokens import metrics

router = APIRouter()


@router.post("/open", response_model=OpenResponse, summary="Open a saved section",
             responses={n: {"model": ErrorResponse} for n in (404, 410, 503)})
def open_route(payload: OpenRequest):
    """Use the URL and inspection-specific ID from /inspect within 30 minutes."""
    start = perf_counter()
    page, section, total = database.read_slice(str(payload.url), payload.slice_id)
    match = quote(page["query"], section["content"], page["title"])
    warnings = json.loads(page["warnings"])
    evidence = []
    if match:
        evidence.append(Evidence(quote=match, section=section["heading"], source_url=payload.url))
    else:
        warnings.append("INSUFFICIENT_EVIDENCE")
    return OpenResponse(
        url=payload.url, page_id=page["id"], slice_id=payload.slice_id,
        heading=section["heading"], type=section["type"], content=section["content"],
        evidence=evidence, evidence_status="found" if evidence else "insufficient",
        metrics=metrics(total, section["token_count"]), warnings=warnings,
        processing_time_ms=round((perf_counter()-start)*1000),
    )
