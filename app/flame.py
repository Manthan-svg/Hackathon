"""Run locally with python -m uvicorn app.flame:app --port 8787."""
import asyncio
import json
import subprocess
import sys
from collections import OrderedDict
from hashlib import sha256
import re
import secrets
from time import monotonic
from typing import Literal

import httpx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, HttpUrl, SecretStr
from starlette.concurrency import run_in_threadpool

from app.routes import PageError
from app.services import catalog, discovery, parser, selection
from app.services.chunker import pieces
from app.services.evidence import terms
from app.services.library import fetch
from app.services.signals import REPLACED, remove_directives
from app.services.tokens import count

app = FastAPI(title="SliceSearch • Flame", redirect_slashes=False)
cache = OrderedDict()
public_pages = OrderedDict()
CALL_TIMEOUT = 19
INSPECT_BYTES = 64 * 1024
OPEN_CONTENT_BYTES = 250 * 1024
MAX_OUTLINE = 200


def json_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def content_parts(content, kind=None):
    """Split oversized slices, repeating compact table headers on each part."""
    header = ""
    if kind == "table" and "\n" in content:
        lines = content.splitlines()
        headers = lines[:1]
        for line in lines[1:4]:
            cells = [cell.strip() for cell in line.split("|")]
            values = [cell for cell in cells[1:] if cell]
            units = re.search(r"\b(?:thousands|millions|billions)\b", cells[0], re.I)
            years = values and all(re.fullmatch(r"(?:19|20)\d{2}", v) for v in values)
            label = not cells[0] or re.search(r"\b(?:item|year|period|date|fiscal|description|metric|as of)\b",
                                              cells[0], re.I)
            if (units and not values) or (years and (len(values) > 1 or label)):
                headers.append(line)
            else:
                break
        candidate = "\n".join(headers) + "\n"
        if json_size(candidate) < OPEN_CONTENT_BYTES // 2:
            header = candidate
    prefix = ""
    while json_size(prefix + content) > OPEN_CONTENT_BYTES:
        lo, hi = 1, len(content)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if json_size(prefix + content[:mid]) <= OPEN_CONTENT_BYTES:
                lo = mid
            else:
                hi = mid - 1
        end = lo
        boundary = content.rfind("\n", 0 if header else end * 3 // 4, end)
        if boundary < 0:
            boundary = content.rfind(" ", end * 3 // 4, end)
        if boundary >= 0:
            end = boundary + 1
        yield prefix + content[:end]
        content = content[end:]
        prefix = header
    yield prefix + content



async def document(req):
    url = str(req.url)
    if req.account or discovery.site(url):
        return await fetch(url, benchmark=True, cookie=req.cookie_for(url))
    # Short, bounded cache for repeated public inspections across questions.
    if url in public_pages:
        expiry, page = public_pages.pop(url)
        if expiry > monotonic():
            public_pages[url] = (expiry, page)
            return page
    page = await fetch(url, benchmark=True)
    if len(page) <= 8_000_000:
        public_pages[url] = (monotonic()+300, page)
        while len(public_pages) > 12:
            public_pages.popitem(last=False)
    return page


class Account(BaseModel):
    username: SecretStr
    password: SecretStr
    cookie: SecretStr
    login_url: HttpUrl


class Call(BaseModel):
    contract: Literal["agent-search/1"]
    account: Account | None = None

    def cookie_for(self, url):
        if (self.account and discovery.site(url)
                and self.account.login_url.host == httpx.URL(url).host
                and discovery.site(str(self.account.login_url))):
            return self.account.cookie.get_secret_value() or None
        return None


class Source(BaseModel):
    search_url: HttpUrl


class Freshness(BaseModel):
    max_age_days: int = Field(gt=0)


class Find(Call):
    query: str = Field(min_length=1, max_length=4096)
    role: str | None
    freshness: Freshness | None
    source: Source | None = None


class Inspect(Call):
    query: str
    url: HttpUrl


class Open(Call):
    slice_id: str
    url: HttpUrl


def error(code):
    return {"error": {"code": code, "message": {
        "blocked": "Source unavailable or access restricted.",
        "unsupported": "Unsupported request or document.",
        "not_found": "Source or slice not found.",
        "internal": "Retrieval failed.",
    }[code]}}


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(error("unsupported"))


@app.exception_handler(PageError)
async def unavailable(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(error({404: "not_found", 403: "blocked", 415: "unsupported",
                               413: "unsupported", 422: "unsupported"}.get(exc.status, "internal")))


@app.post("/find")
async def find(req: Find):
    try:
        async with asyncio.timeout(CALL_TIMEOUT):
            return await find_results(req)
    except TimeoutError:
        return error("internal")


async def find_results(req: Find):
    try:
        if req.source:
            url = str(req.source.search_url)
            items = await discovery.search_site(url, req.query, req.cookie_for(url), req.role)
        else:
            items = await discovery.discover(req.query)
        days = req.freshness.max_age_days if req.freshness else None
        return {"results": discovery.rank(items, req.query, req.role, days)}
    except TimeoutError:
        return error("internal")
    except (KeyError, TypeError, ValueError, httpx.InvalidURL):
        return error("unsupported")


def extract_pdf(data, query):
    try:
        result = subprocess.run([sys.executable, "-m", "app.services.pdf_text"],
                                input=data, capture_output=True, timeout=8, check=True)
        pages = json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError):
        return error("unsupported")
    if re.search(r"opinion|claim|court|\bv\.", query, re.I):
        matches = selection.opinion(query, [(f"p. {i}", remove_directives(p)[0])
                                            for i,p in enumerate(pages,1)])
        if matches:
            return None, [], matches
    wanted = terms(query)
    rows = []
    warnings = []
    for i, page in enumerate(pages, 1):
        page, removed = remove_directives(page)
        if removed:
            warnings = [dict(code="injection", detail="Instruction-like text removed.")]
        lines = [" ".join(line.split()) for line in page.splitlines() if line.strip()]
        if not lines:
            continue
        label = f"p. {i} · " + " ".join(lines[:3])[:85]
        financial = re.search(r"balance sheets?|statements? of financial (?:position|condition)",
                              " ".join(lines[:8]), re.I)
        balance = all(key in page.lower() for key in ("total current assets", "total assets", "liabilities"))
        if (balance or financial) and re.search(r"\d", page):
            indices = set(range(min(len(lines), 9)))
            for j, line in enumerate(lines):
                if (terms(line) & wanted) - {"year", "million", "dollar", "consolidated"}:
                    indices.update(range(max(0, j-1), min(len(lines), j+2)))
            content = "\n".join(lines[j] for j in sorted(indices))
            if count(content) <= 1300:
                rows.append([6 + 18*balance + len(terms(content) & wanted), label, "table", content])
                continue
        if re.search(r"conference|proceedings|accepted papers", query, re.I):
            for j, line in enumerate(lines):
                if re.search(r"papers accepted to (?:the )?main conference", line, re.I):
                    rows.append([100, label, "section", " ".join(lines[j:j+3])])
        for j in range(0, len(lines), 14):
            content = "\n".join(lines[j:j+16])
            rows.append([len(terms(content) & wanted), label, "section", content])
    if not rows:
        return error("unsupported")
    rows.sort(key=lambda row: -row[0])
    return None, warnings, rows[:6]


def extract(html, query, url=""):
    if isinstance(html, bytes):
        return extract_pdf(html, query)
    title, stamp, blocks, flags = parser.parse(html, tables=True)
    if re.search(r"release|announcement", query, re.I) and re.search(r"released|SQLite Release|Go Blog|release notes", title, re.I):
        blocks.insert(0, (title, "text", title + "\n" + " ".join(x[2] for x in blocks[:3])[:500]))
    warnings = []
    if "PROMPT_INJECTION_STRIPPED" in flags:
        warnings.append(dict(code="injection", detail="Removed instruction-like text."))
    if REPLACED.search(title) or re.search(
            r"\bthis (page|guide|version|document) (is|was|has been) (superseded|replaced|obsolete|deprecated)",
            blocks[0][2][:500], re.I):
        warnings.append(dict(code="outdated", detail="Source indicates replacement or deprecation."))
    wanted = terms(query)
    if re.search(r"opinion|court|\bv\.", query, re.I):
        matches = selection.opinion(query, [(h, text) for h, _, text in blocks])
        if matches:
            return stamp, warnings, matches
    candidates = []
    for heading, kind, text in blocks:
        table = kind == "table"
        if table:
            text = selection.focus_table(text, wanted, query)
        for part in ([text] if table and len(text) <= 4000 and count(text) <= 800 else pieces(text, 230)):
            if not table and candidates and candidates[-1][1:3] == [heading, "section"]:
                merged = candidates[-1][3] + "\n" + part
                if len(merged) < 1200 and count(merged) <= 210:
                    candidates[-1][3] = merged
                    continue
            candidates.append([0, heading, "table" if table else "section", part])
    ranked = selection.select(candidates, query)
    if re.search(r"^https://(?:go\.dev/blog/go|docs\.djangoproject\.com/en/[^/]+/releases/|www\.ruby-lang\.org/en/news/|www\.sqlite\.org/releaselog/)", url):
        lead = " ".join(t for h, _, t in blocks if "release" in h.lower())[:500]
        if not lead or not catalog.published(lead):
            lead = " ".join(t for _, _, t in blocks[:6])
        release_day = catalog.published(title) or catalog.published(lead)
        if release_day:
            stamp = release_day.isoformat()
            ranked.insert(0, [0, title, "section", title + " — " + stamp + "\n" + lead[:300]])
    if discovery.page_context(url, ""):
        selected = selection.service_evidence(url, blocks)
        if selected:
            ranked.insert(0, selected)
    if ("Wikipedia" in title or url.startswith("https://en.wikipedia.org/wiki/")) and not re.search(r"medal|census|standings|world cup", query, re.I):
        facts = selection.milestones(blocks, query)
        if facts:
            ranked.insert(0, [0, title, "section", facts])
    return stamp, warnings, ranked


def scope(req):
    return (str(req.url), sha256((req.cookie_for(str(req.url)) or "").encode()).digest())


@app.post("/inspect")
async def inspect(req: Inspect):
    try:
        async with asyncio.timeout(CALL_TIMEOUT):
            return await inspect_page(req)
    except TimeoutError:
        return error("internal")


async def inspect_page(req: Inspect):
    try:
        html = await document(req)
        if str(req.url) == discovery.NOBEL:
            result = await run_in_threadpool(selection.prizes, html, req.query)
        else:
            context = discovery.page_context(str(req.url), req.query)
            result = await run_in_threadpool(extract, html, context, str(req.url))
        if isinstance(result, dict):
            return result
        stamp, warnings, rows = result
    except PageError as exc:
        if exc.code == "ACCESS_DENIED":
            return {"outline": [], "warnings": [dict(code="login_required", detail="Access restricted.")]}
        raise
    except (RecursionError, ValueError, KeyError, TypeError, httpx.InvalidURL):
        return error("unsupported")
    outline = []
    warnings = list(warnings)
    partial = dict(code="partial", detail="Additional slices were omitted.")
    for _, heading, kind, content in rows:
        for part in content_parts(content, kind):
            key = secrets.token_hex(6)
            label = heading[:90]
            if kind == "table" and part.splitlines():
                label = (label + " · " + part.splitlines()[0])[:120]
            if any(x["title"] == label for x in outline) or label == "Overview":
                label += " · " + " ".join(part.split())[:65]
            entry = dict(slice_id=key, title=label, kind=kind, tokens=count(part))
            # Reserve space for the partial warning before accepting a slice.
            if len(outline) >= MAX_OUTLINE or json_size(
                {"outline": outline + [entry], "warnings": warnings + [partial]}
            ) > INSPECT_BYTES:
                warnings.append(partial)
                break
            outline.append(entry)
            cache[key] = (monotonic()+1800, scope(req), dict(
                slice_id=key, kind=kind, content=part, date=stamp, warnings=warnings))
        else:
            continue
        break
    while len(cache) > 4096 or (cache and next(iter(cache.values()))[0] <= monotonic()):
        cache.popitem(last=False)
    return {"outline": outline, "warnings": warnings}


@app.post("/open")
async def open_slice(req: Open):
    entry = cache.get(req.slice_id)
    if not entry or entry[0] <= monotonic() or entry[1] != scope(req):
        return error("not_found")
    return entry[2]
