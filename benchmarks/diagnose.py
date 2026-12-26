"""Bounded black-box replay of the missed public tasks, without contacting any server."""
import asyncio
import json
import sys
from unittest.mock import patch

import httpx

from app import flame
from app.services import discovery
from benchmarks import replay_public as replay
from benchmarks.practice_review import EXPECTED, FIXTURES, GAPS, MATH, ROLE, DATES, ROOT, check

SHORT = {
    "A1-19":"Michigan 2010 US census population state rankings",
    "A1-24":"RFC 9110 response transformed by proxy cache validation path",
    "A2-05":"Rafiyev v. Mukasey 536 F.3d 853 removal counsel constitutional right",
    "A2-08":"Phillips v. AWH 415 F.3d 1303 claim construction specification entire patent",
    "A2-13":"Gideon v. Wainwright 372 U.S. 335 fair trial lawyer",
    "A2-16":"Python built-in generics runtime annotations version",
    "A5-07":"ACL proceedings main conference papers accepted latest two editions",
    "A5-09":"Latest two Django LTS versions as of 2025-12-31",
    "A5-12":"Two stable Go versions before 2025-03-01",
    "A5-13":"Ruby 3.x stable releases through 2025-01-31",
    "A5-14":"SQLite minor versions released by 2025-06-01",
    "B9-2":"Cloudflare Workers paid plan", "B9-5":"AWS Lambda launch review",
    "H-MH-02":"Harvard University founding and longest river in British Columbia namesake birth year gap",
    "H-MH-04":"Eiffel Tower namesake birth year vs Statue of Liberty dedication year difference",
    "H-MH-07":"Chandra X-ray Observatory namesake birth year and Spitzer Space Telescope launch year difference",
    "H-MH-08":"Louvre Pyramid architect birth and Musée d'Orsay opening year difference",
    "H-MH-09":"Brooklyn Bridge designer birth year vs Golden Gate Bridge opening year difference",
    "H-MH-10":"Nobel chemistry radium mother daughter radioactive elements co-laureate how old prize year gap",
    "H-MH-11":"Penicillin shared Nobel medicine laureates birth years gap",
    "H-MH-12":"First Nobel peace prize Geneva Paris birth gap and International Committee Red Cross first solo award",
    "H-MH-13":"Transistor Nobel physics laureates and later superconductivity prize birth years and years apart",
}


def inspect_result(key, attempts):
    # Require evidence in /open. No credit for answer words only present in /find.
    row = {"id": key, "attempts": attempts}
    if not attempts or any(not a.get("content") for a in attempts):
        return "missing source or passage"
    content = " ".join(a["content"] for a in attempts).lower()
    if key in GAPS:
        if not all(w in content for w in EXPECTED[key].split("|")):
            return "missing names or dates"
        if f"{GAPS[key]} calendar years" not in content:
            return "difference absent from opened evidence"
        return "matched"
    if key in DATES:
        if len(attempts)!=2 or any(not a["content"].startswith(d) for a,d in zip(attempts,DATES[key])):
            return "first passage does not lead with the ordered release date"
    if key in MATH and "born" not in content:
        return "birth dates missing"
    status, reason = check(row)
    return "matched" if status=="Matched" else reason


async def run():
    grades = json.loads((ROOT/"phoenix-grade3.json").read_text(encoding="utf8"))
    failed = {t["id"]:t for t in grades["tasks"] if not t["grade"]["solved"]}
    assert len(failed)==26 and set(failed) - FIXTURES.keys() == SHORT.keys()
    results = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=flame.app),base_url="http://local") as client:
        async def post(endpoint, **kw):
            r = await client.post("/"+endpoint, json=dict(contract="agent-search/1", **kw))
            assert r.status_code==200 and len(r.content)<= (262144 if endpoint=="open" else 65536)
            return r.json()

        for t in replay.prompts():
            key=t["id"]
            if key not in failed:
                continue
            entry=dict(failed[key], variants=[])
            results.append(entry)
            if key in FIXTURES:
                entry["fixture"]=FIXTURES[key]
                continue
            for q in dict.fromkeys([replay.search_query(key,t["query"]),SHORT[key]]):
                attempts=[]
                limit=2 if key.startswith("A5") else 1
                for role in (["finance","engineering","security"] if key in ROLE else [None]):
                    found = await post("find",query=q,role=role,freshness=None)
                    for item in found.get("results",[])[:limit]:
                        url=item["url"]
                        a=dict(url=url,role=role,date=item["date"],why=item["why"])
                        attempts.append(a)
                        outline=await post("inspect",query=q,url=url)
                        if outline.get("outline"):
                            first=outline["outline"][0]
                            response=await post("open",url=url,slice_id=first["slice_id"])
                            a.update(content=response.get("content",""),open_date=response.get("date"),
                                     heading=first["title"],tokens=first["tokens"])
                entry["variants"].append(dict(query=q,attempts=attempts,diagnostic=inspect_result(key,attempts)))
            print(key,[v["diagnostic"] for v in entry["variants"]],flush=True)
    (ROOT/sys.argv[1]).write_text(json.dumps(results,indent=2), encoding="utf8")


if __name__=="__main__":
    with patch.object(flame,"fetch",replay.local), patch.object(discovery,"fetch",replay.local):
        asyncio.run(run())
