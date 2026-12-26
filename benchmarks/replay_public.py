"""Offline diagnostic replay. Public prompts and snapshots only. Never contacts the grader."""
import asyncio
import json
import sys
from unittest.mock import patch
import httpx
from app import flame
from app.services import discovery
from app.routes import PageError
from benchmarks.public_sources import ROOT, path, prompts


async def local(url, **kwargs):
    p = path(url)
    if not p.exists():
        raise PageError(404, "PAGE_NOT_FOUND", "No snapshot")
    data = p.read_bytes()
    return data if data.startswith(b"%PDF") else data.decode("utf8")


def search_query(key, prompt):
    # Role prompts ask for the same short product query under each role.
    return {"B9-2":"Cloudflare Workers paid plan", "B9-5":"AWS Lambda launch review",
            "B9-6":"Google Cloud Run production review"}.get(key, prompt)


async def replay():
    rows = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=flame.app), base_url="http://test") as client:
        async def call(endpoint, **body):
            r = await client.post("/"+endpoint, json={"contract":"agent-search/1", **body})
            return r.json()

        for t in prompts():
            q = search_query(t["id"], t["query"])
            t["search_query"] = q
            roles = ["finance", "engineering", "security"] if t["id"].startswith("B9") and t["id"]!="B9-1" else [None]
            t["attempts"] = []
            rows.append(t)
            for role in roles:
                results = await call("find", query=q, role=role, freshness=None)
                for r in results.get("results", [])[:4 if t["id"].startswith("H-") else 2 if t["id"].startswith("A5") else 1]:
                    url = r["url"]
                    attempt = dict(role=role, url=url, date=r.get("date"), why=r.get("why"))
                    t["attempts"].append(attempt)
                    outline = await call("inspect", query=q, url=url)
                    if outline.get("outline"):
                        first = outline["outline"][0]
                        answer = await call("open", url=url, slice_id=first["slice_id"])
                        attempt.update(heading=first["title"], content=answer.get("content",""), open_date=answer.get("date"))
            print(t["id"], sum(bool(a.get("content")) for a in t["attempts"]))
    (ROOT/sys.argv[1]).write_text(json.dumps(rows, indent=2), encoding="utf8")


if __name__ == "__main__":
    with patch.object(flame, "fetch", local), patch.object(discovery, "fetch", local):
        asyncio.run(replay())
