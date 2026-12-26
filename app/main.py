"""Start with python -m uvicorn app.main:app --reload."""

import sqlite3

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.models import ErrorDetail, ErrorResponse
from app.routes import PageError, find, inspect, open

app = FastAPI(
    title="SliceSearch",
    version="1.0.0",
    description="Find a URL, inspect its sections, then open a slice within 30 minutes.",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid request"},
    },
)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    issue = exc.errors()[0]
    field = ".".join(map(str, issue["loc"]))
    body = ErrorResponse(error=ErrorDetail(
        code="VALIDATION_ERROR",
        message=f"{field}: {issue['msg']}",
        suggestion="Check the request format in /docs.",
    ))
    return JSONResponse(status_code=422, content=body.model_dump())


@app.exception_handler(PageError)
async def page_error(request: Request, exc: PageError):
    detail = ErrorDetail(code=exc.code, message=str(exc), suggestion=exc.suggestion)
    return JSONResponse(status_code=exc.status, content=ErrorResponse(error=detail).model_dump())


@app.exception_handler(sqlite3.Error)
async def storage_error(request: Request, exc: sqlite3.Error):
    return await page_error(request, PageError(
        503, "STORAGE_UNAVAILABLE", "Could not access the page cache.",
        "Check database permissions and retry.",
    ))


app.include_router(find.router)
app.include_router(inspect.router)
app.include_router(open.router)
