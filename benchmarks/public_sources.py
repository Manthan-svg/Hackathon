"""Local reference snapshots for manual checks. No grading service calls."""
import asyncio
from pathlib import Path
import hashlib
import json
import sys
from bs4 import BeautifulSoup
from app.services.discovery import direct
from app.services.fetcher import fetch

ROOT = Path(".benchmark-cache")
SNAPS = ROOT / "public-pages"
SNAPS.mkdir(exist_ok=True)


def prompts():
    soup = BeautifulSoup((ROOT / "instructions.html").read_bytes(), "html.parser")
    tasks = json.loads((ROOT / "phoenix-grade.json").read_text(encoding="utf8"))["tasks"]
    for t in tasks:
        node = soup.find("code", string=t["id"])
        t["query"] = node.find_next("p").get_text(" ", strip=True)
    return tasks


def path(url):
    return SNAPS / hashlib.sha256(url.encode()).hexdigest()


async def download(urls):
    sem = asyncio.Semaphore(3)

    async def get(url):
        if path(url).exists():
            return
        async with sem:
            try:
                data = await fetch(url, benchmark=True)
                path(url).write_bytes(data if isinstance(data, bytes) else data.encode())
                print(url, len(data))
            except Exception as e:
                print(url, str(e)[:80])
    await asyncio.gather(*(get(u) for u in dict.fromkeys(urls)))


if __name__ == "__main__":
    urls = [r["url"] for t in prompts() for r in direct(t["query"])] if not sys.argv[1:] else sys.argv[1:]
    asyncio.run(download(urls))
