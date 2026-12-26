from time import perf_counter

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from app import database
from app.models import ErrorResponse, InspectRequest, InspectResponse, SliceSummary
from app.routes import PageError
from app.services import chunker, fetcher, parser
from app.services.demo import sample_html
from app.services.search import demo_enabled
from app.services.signals import remember

router = APIRouter()


def build_outline(payload, mode, page, html, start, full):
    url = str(payload.url)
    if page is None:
        try:
            title, published, blocks, warnings = parser.parse(html)
        except PageError as exc:
            if mode == "live" and exc.code == "ACCESS_DENIED":
                remember(url, ["LOGIN_REQUIRED", "LOGIN_SHELL_200"])
            raise
        except RecursionError:
            raise PageError(422, "NO_CONTENT", "HTML nesting is too deep.") from None
        if mode == "demo":
            warnings.append("DEMO_DATA")
        else:
            remember(url, [w for w in warnings if w == "PROMPT_INJECTION_STRIPPED"])
        page = dict(title=title, date=published, warnings=warnings, sections=chunker.split_sections(blocks))

    sections = page["sections"]
    page_id, inspection = database.save_inspection(
        url=url, query=payload.query, title=page["title"], date=page["date"],
        sections=sections, warnings=page["warnings"], page_id=page.get("id"), mode=mode + "-v3",
    )
    slices = [
        SliceSummary(slice_id=f"{inspection}_s{index:03d}", heading=s["heading"],
                     type=s["type"], token_count=s["token_count"],
                     relevance_score=chunker.relevance(payload.query, s))
        for index, s in enumerate(sections, 1)
    ]
    best = max(slices, key=lambda s: s.relevance_score)
    warnings = list(page["warnings"])
    recommended = best.slice_id if best.relevance_score >= 0.3 else None
    if not recommended:
        warnings.append("LOW_RELEVANCE")
    total_slices = len(slices)
    if not full and total_slices > 3:
        # Select by relevance, then display in source order. Keep the original IDs.
        top = sorted(range(total_slices), key=lambda i: -slices[i].relevance_score)[:3]
        slices = [slices[i] for i in sorted(top)]
        warnings.append("OUTLINE_SHORTENED")
    return InspectResponse(
        url=payload.url, title=page["title"], page_id=page_id, date=page["date"],
        total_tokens=sum(s["token_count"] for s in sections), total_slices=total_slices,
        recommended_slice_id=recommended, slices=slices, warnings=warnings,
        processing_time_ms=round((perf_counter()-start)*1000),
    )


@router.post("/inspect", response_model=InspectResponse, summary="Inspect a page outline",
             responses={n: {"model": ErrorResponse} for n in (403, 404, 413, 415, 429, 502, 503, 504)})
async def inspect_route(payload: InspectRequest, full: bool = False):
    """Show the three best sections in source order. Set full=true for the whole outline."""
    start = perf_counter()
    mode = "demo" if demo_enabled() else "live"
    url = str(payload.url)
    page = await run_in_threadpool(database.cached_page, url, mode + "-v3")
    html = None
    if page is None:
        try:
            html = sample_html(url) if mode == "demo" else await fetcher.fetch(url)
        except PageError as exc:
            if mode == "live" and exc.code == "ACCESS_DENIED":
                remember(url, ["LOGIN_REQUIRED" if exc.upstream_status == 401 else "ACCESS_DENIED"])
            raise
    return await run_in_threadpool(build_outline, payload, mode, page, html, start, full)
