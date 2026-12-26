"""Run from project root with python -m benchmarks.compare before|after."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import httpx
from rank_bm25 import BM25Okapi

from app.main import app
from app.services import parser, fetcher
from app.services.tokens import count
from app.services.evidence import terms
from app.services.search import Candidate

CACHE = Path(".benchmark-cache")
BASE = "https://docs.python.org/3/library/"
# Search phrases paired with literal answer checks, independent of section IDs.
CASES = {
    "pathlib": ("empty pathsegments assumed", "current directory"),
    "logging": ("root logger created level", "level WARNING"),
    "sqlite3": ("INSERT statement implicitly opens", "transaction"),
    "itertools": ("iterator returns accumulated sums", "binary functions"),
    "shutil": ("disk usage statistics attributes", "total, used and free"),
    "subprocess": ("negative value child terminated", "signal N"),
    "zipfile": ("multipart ZIP files", "does not handle multipart"),
    "datetime": ("timedelta object represents", "duration"),
    "csv": ("spaces immediately following delimiter", "ignored"),
    "json": ("ignores name-value pair", "last name-value pair"),
}


async def download():
    CACHE.mkdir(exist_ok=True)
    for name in CASES:
        path = CACHE / (name + ".html")
        if not path.exists():
            path.write_text(await fetcher.fetch(BASE + name + ".html"), encoding="utf-8")


def local_index(pages):
    # BM25 paragraph retrieval. Each page contributes its highest-ranking paragraph.
    passages = []
    for url, html in pages.items():
        title, _, blocks, _ = parser.parse(html)
        for heading, kind, text in blocks:
            if kind == "text":
                passages.append((url, title, heading, text))
    index = BM25Okapi([sorted(terms(h+" "+t)) for _, _, h, t in passages])

    async def search(query):
        scores = index.get_scores(sorted(terms(query)))
        peak = max(1, max(scores))
        results = {}
        for i in scores.argsort()[::-1]:
            url, title, _, content = passages[i]
            if url not in results:
                results[url] = Candidate(url=url, title=title, content=content,
                                         score=float(scores[i]/peak))
        return list(results.values()), ["LOCAL_INDEX"]

    return search


async def main(label):
    if label == "download":
        return await download()
    assert label in {"before", "after"}
    pages = {BASE+n+".html": (CACHE/(n+".html")).read_text(encoding="utf-8") for n in CASES}
    hashes = {url: hashlib.sha256(text.encode()).hexdigest() for url, text in pages.items()}
    output = {"hashes": hashes, "runs": []}

    async def snapshot(url):
        return pages[url]

    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
        "SLICESEARCH_DB": str(Path(temp)/"bench.db"), "SLICESEARCH_DEMO": "0",
    }), patch("app.routes.find.candidates", local_index(pages)), patch.object(fetcher, "fetch", snapshot):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bench") as client:
            for name, (query, expected) in CASES.items():
                run = dict(name=name, query=query, expected=expected, steps=[])
                async def post(route, payload):
                    response = await client.post("/"+route, json=payload)
                    response.raise_for_status()
                    data = response.json()
                    run["steps"].append(dict(endpoint=route, request=payload, response=data,
                                             status=response.status_code, tokens=count(response.text)))
                    return data

                found = await post("find", dict(query=query, role="developer", freshness="any"))
                url = str(found["results"][0]["url"])
                outline = await post("inspect", dict(url=url, query=query))
                sid = outline["recommended_slice_id"]
                assert sid, (name, url)
                result = await post("open", dict(url=url, slice_id=sid))
                assert result["slice_id"] == sid and outline["page_id"] == result["page_id"]
                evidence = result["evidence"]
                quote = evidence[0]["quote"] if evidence else ""
                correct = (url == BASE+name+".html" and bool(quote) and quote in result["content"]
                           and expected.casefold() in quote.casefold() and evidence[0]["source_url"] == url
                           and any(quote in text for _,_,text in parser.parse(pages[url])[2]))
                run.update(url=url, page_tokens=outline["total_tokens"], correct=correct,
                           total=sum(s["tokens"] for s in run["steps"]))
                print(name, url.split("/")[-1], run["page_tokens"], [s["tokens"] for s in run["steps"]],
                      correct, quote[:130], flush=True)
                output["runs"].append(run)
    (CACHE/(label+".json")).write_text(json.dumps(output), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
