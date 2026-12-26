"""Retry failed general-research retrievals using public search results."""
import asyncio
import json
from pathlib import Path
import httpx
from app.flame import app

ROOT = Path(__file__).resolve().parents[1]
IDS = {"A1-19", "A2-05", "A2-13", "A5-07"}

async def main():
    previous = json.loads((ROOT / "remaining-public-results.json").read_text())
    output = {"mode": "local retry; no official grading", "cases": []}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
        async def call(endpoint, **body):
            try:
                response = await asyncio.wait_for(client.post("/" + endpoint, json={"contract": "agent-search/1", **body}), 90)
                return response.json()
            except Exception as exc:
                return {"error": {"code": type(exc).__name__, "message": str(exc)[:200]}}
        async def run(case):
            query = case["query"]
            found = await call("find", query=query, role=None, freshness=None)
            row = {"id": case["id"], "query": query, "find": found, "pages": []}
            old = {p["url"] for a in case["attempts"] for p in a.get("pages", [])}
            candidates = found.get("results", [])
            if case["id"] != "A5-07":
                candidates = sorted(candidates, key=lambda r: r["url"] in old)
            for candidate in candidates[:3]:
                url = candidate["url"]
                inspected = await call("inspect", url=url, query=query)
                page = {"url": url, "inspect": inspected}
                row["pages"].append(page)
                if inspected.get("outline"):
                    page["open"] = await call("open", url=url, slice_id=inspected["outline"][0]["slice_id"])
                if page.get("open", {}).get("content") and case["id"] != "A5-07":
                    break
            return row
        for future in asyncio.as_completed([run(c) for c in previous["cases"] if c["id"] in IDS]):
            row = await future
            output["cases"].append(row)
            (ROOT / "public-retrieval-retries.json").write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")
            print(row["id"], "opened", sum(bool(p.get("open", {}).get("content")) for p in row["pages"]), flush=True)

if __name__ == "__main__":
    asyncio.run(main())
