"""Local replay of unresolved, public general-research prompts. No grading submission."""
import asyncio
import json
import sys
from pathlib import Path
from bs4 import BeautifulSoup
import httpx
from app.flame import app

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "A1-19", "A2-05", "A2-08", "A2-13", "A2-16", "A5-07", "A5-09",
    "A5-12", "A5-13", "A5-14", "B6-1", "B9-1",
    "H-MH-02", "H-MH-04", "H-MH-07", "H-MH-08", "H-MH-09",
    "H-MH-10", "H-MH-11", "H-MH-12", "H-MH-13",
}

async def main():
    evidence = BeautifulSoup((ROOT / "phoenix-evidence-review.html").read_text(), "html.parser")
    comparison = BeautifulSoup((ROOT / "phoenix-practice2-vs-3.html").read_text(), "html.parser")
    heading = next(h for h in comparison.select("h2") if "Still unsolved" in h.get_text())
    section = heading.find_next_sibling("section")
    unresolved = {b.get_text(strip=True) for b in section.select("td b")}
    selected = ALLOWED & unresolved
    output_name = "remaining-public-results.json"
    if "--successful-only" in sys.argv:
        previous = json.loads((ROOT / output_name).read_text())
        selected &= {
            c["id"] for c in previous["cases"]
            if c["attempts"] and all(
                a.get("find", {}).get("results") and a.get("pages")
                and all(p.get("open", {}).get("content") for p in a["pages"])
                for a in c["attempts"]
            )
        }
        output_name = "successful-public-results.json"
    tasks = []
    for item in evidence.select("details"):
        code = item.select_one("summary b")
        if code and code.get_text(strip=True) in selected:
            tasks.append((code.get_text(strip=True), item.find_all("p", recursive=False)[1].get_text(" ", strip=True)))
    output = {"mode": "local live retrieval; no official grading", "excluded_ids": sorted(unresolved - selected), "cases": []}
    lock = asyncio.Semaphore(3)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
        async def call(endpoint, **data):
            try:
                response = await asyncio.wait_for(client.post("/" + endpoint, json={"contract": "agent-search/1", **data}), 45)
                return response.json()
            except Exception as exc:
                return {"error": {"code": type(exc).__name__, "message": str(exc)[:200]}}
        async def run(key, query):
            async with lock:
                row = {"id": key, "query": query, "attempts": []}
                roles = ["disaster relief coordinator", "planner of a large open-air festival", "local official setting up a community cooking course"] if key == "B9-1" else [None]
                for role in roles:
                    q = "what is a mobile kitchen" if key == "B9-1" else query
                    found = await call("find", query=q, role=role, freshness=None)
                    attempt = {"role": role, "find": found}
                    row["attempts"].append(attempt)
                    results = found.get("results", [])
                    for result in results[:2 if key.startswith("A5") else 1]:
                        url = result["url"]
                        inspect = await call("inspect", url=url, query=q)
                        detail = {"url": url, "inspect": inspect}
                        attempt.setdefault("pages", []).append(detail)
                        if inspect.get("outline"):
                            detail["open"] = await call("open", url=url, slice_id=inspect["outline"][0]["slice_id"])
                print(key, "sources", sum(len(a.get("pages", [])) for a in row["attempts"]), flush=True)
                return row
        for future in asyncio.as_completed([run(k, q) for k, q in tasks]):
            output["cases"].append(await future)
            (ROOT / output_name).write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")
    print("Completed", len(output["cases"]), "excluded", len(output["excluded_ids"]))

if __name__ == "__main__":
    asyncio.run(main())
