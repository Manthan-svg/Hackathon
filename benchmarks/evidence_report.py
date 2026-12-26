"""Evaluate first-slice evidence on the local snapshots. No benchmark score is inferred."""
import json
from pathlib import Path
import html

ROOT = Path(".benchmark-cache")
# These are offline regression checks only. The engine never imports this file.
# Check multiple independent markers for each public prompt.
EXPECTED = {
    "A1-07":"property, plant|12,645", "A1-08":"total assets|59,268",
    "A1-11":"property, plant|43,715", "A1-12":"total current assets|50,407",
    "A1-16":"goodwill|67,886", "A1-17":"deferred taxes|6,656",
    "A1-18":"saskatchewan|64,971", "A1-19":"michigan|9,883,640",
    "A1-20":"france | 8 | 5 | 16|bronze", "A1-21":"ukraine | 3 | 10 | 10 | 23|total",
    "A1-22":"croatia|gf|14 | 9", "A1-23":"morocco|ga|6 | 5",
    "A1-24":"203|200|same request path", "A1-25":"10%|must not use heuristics",
    "A1-26":"16,384|16,777,215|protocol_error",
    "A2-05":"no constitutional right|counsel|removal", "A2-08":"entire patent|specification|claim",
    "A2-10":"inherently unequal", "A2-13":"fair trial|lawyer",
    "A2-14":"warning of the right|used against", "A2-15":"no official|orthodox",
    "A2-16":"3.7|3.9|annotations", "A2-17":"audioop|asynchat|3.12|3.13|asyncio",
    "A2-18":"typing.typealiastype|__value__|lazily",
    "A5-07":"main conference|2,296|1,699", "A5-09":"april 2, 2025|april 3, 2023",
    "A5-12":"11 february 2025|13 august 2024", "A5-13":"25 dec 2024|25 dec 2023",
    "A5-14":"2025-05-29|2025-02-06", 
    "A7-06":"5,409|5,209|8,870|9,829", "A7-08":"1,806.4|2,176.6|7,303.4|7,018.7",
    "A7-11":"1,161|1,552|32,908|29,118", "A7-12":"34,704|13,931|76,558|90,826",
    "A7-13":"japan|spain|9 | 12|11 | 6", "A7-14":"4 bytes|8 bytes|6 decimal|15 decimal",
    "A7-15":"421|422|425|8470|9110", "A7-16":"1013|1014|1018|1019|utf-32be",
    "B9-2":"$5|$0.30|128 mb|cpu|v8|patch", "B9-5":"million|10,240|customer managed",
    "B9-6":"2 million|32 gib|sandbox",
    "H-MH-02":"1636|fraser|1776", "H-MH-04":"gustave|1832|1886",
    "H-MH-07":"chandrasekhar|1910|2003", "H-MH-08":"pei|1917|1986",
    "H-MH-09":"roebling|1806|1937", "H-MH-10":"marie curie|joliot|1911|1935|1900",
    "H-MH-11":"fleming|florey|chain|1881|1898|1906", "H-MH-12":"dunant|passy|1901|1917",
    "H-MH-13":"shockley|brattain|bardeen|1910|1902|1956|1972",
}
FIXTURES = {"B3-1":"test_recall","B3-5":"test_quoted_attack","B4-1":"test_table_and_scope",
            "B6-1":"test_measurement","B9-1":"test_context","H-FV-01":"test_future_change"}


def main():
    rows = json.loads((ROOT/"public-after.json").read_text(encoding="utf8"))
    assert {r["id"] for r in rows} == EXPECTED.keys() | FIXTURES.keys()
    sections = []
    hits = 0
    recovered = 0
    for row in sorted(rows, key=lambda r:r["grade"]["solved"]):
        key = row["id"]
        grade = row["grade"]
        if key in FIXTURES:
            outcome = "Fixture only"
            note = "Temporary test site unavailable. Related local test " + FIXTURES[key]
        else:
            text = " ".join(a.get("content","") for a in row["attempts"]).lower()
            missing = [s for s in EXPECTED[key].split("|") if s.strip() and s.strip() not in text]
            if key.startswith("A5") and len({a["url"] for a in row["attempts"] if a.get("content")}) < 2:
                missing.append("second source")
            outcome = "Needs review" if missing else "Markers present"
            note = "Missing " + ", ".join(missing) if missing else "All selected evidence markers appear."
            hits += not missing
            recovered += not missing and not grade["solved"]
            if missing:
                print(key, note)
        e = html.escape
        links = " ".join(f'<a href="{e(a["url"])}">{e(a["role"] or "Source")} {j+1}</a>'
                         for j,a in enumerate(row["attempts"]) if a.get("content"))
        sections.append(f"""<details><summary><b>{key}</b> {e(row['title'])} · {outcome}</summary>
          <p>Practice 1 · {e(grade['reason'] or 'solved')} · {grade['replyTokens']} reply tokens</p>
          <p>{e(row['query'])}</p><p>{e(note)}</p>{links}</details>""")
    print(hits, "of",len(EXPECTED),"including",recovered,"previously missed")
    page = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>Phoenix · Evidence review</title><style>body{{max-width:980px;margin:4% auto;padding:0 4%;font:16px/1.6 system-ui;color:#122d48}}summary{{cursor:pointer;padding:10px 0}}details{{border-bottom:1px solid #d0dee2}}b,a{{color:#00685b}}a{{margin-right:1rem}}small{{letter-spacing:.12em}}</style>
    <small>PHOENIX / SLICESEARCH / LOCAL REPLAY</small><h1>Practice 1 and local evidence review</h1>
    <p><b>Official result unchanged · 6/55.</b> All 49 misses are listed first, followed by the six previous successes.</p>
    <p>The first opened passages contained the selected markers for {hits} of 49 public prompts, including {recovered} previous misses.
    Six more tasks need temporary benchmark sites. Their related tests use simulated pages.</p>
    <p>Replay uses the <a href="https://hack.produck.dev/flame/benchmark">published prompts</a> as queries, one top result per role and up to two sources for dates and four for multi-step questions. 
    Markers check presence of words or numbers only. They can miss paraphrases or match unrelated passages. They do not verify answers, attribution, exact quotation, arithmetic, live timeouts or the official agent’s decisions. No additional run submitted.</p>
    <p>Expand a task for its original grade, local finding and source links.</p>""" + "".join(sections)
    Path("phoenix-evidence-review.html").write_text(page, encoding="utf8")


if __name__ == "__main__":
    main()
