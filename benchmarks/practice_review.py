"""Offline diagnostics for the 30 misses from practice 2. No scores are predicted."""
import json
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from benchmarks.evidence_report import EXPECTED, FIXTURES, ROOT

DATES = {
    "A5-09": ["2025-04-02","2023-04-03"], "A5-12": ["2025-02-11","2024-08-13"],
    "A5-13": ["2024-12-25","2023-12-25"], "A5-14": ["2025-05-29","2025-02-06"],
}
ROLE = {
    "B9-2": [("developers.cloudflare.com/workers/platform/pricing/","$5","$0.30"),
             ("developers.cloudflare.com/workers/platform/limits/","128 mb","5 min"),
             ("developers.cloudflare.com/workers/reference/security-model/","v8 isolates","24 hours")],
    "B9-5": [("aws.amazon.com/lambda/pricing/","one million","free tier"),
             ("docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html","10,240 mb","memory"),
             ("docs.aws.amazon.com/lambda/latest/dg/configuration-envvars-encryption.html","customer managed key","prefer")],
    "B9-6": [("cloud.google.com/run/pricing","2 million","iowa"),
             ("docs.cloud.google.com/run/docs/configuring/services/memory-limits","8 vcpu","32 gib"),
             ("docs.cloud.google.com/run/docs/securing/security","virtual machine monitor","instance")],
}
GAPS = {"H-MH-02":140,"H-MH-04":54,"H-MH-07":93,"H-MH-08":69,"H-MH-09":131}
MATH = {"H-MH-10":["24 years","calendar age 35"],"H-MH-11":["25 years"],
        "H-MH-12":["6 years","16 years"],"H-MH-13":["16 years"]}


def check(row):
    key = row["id"]
    attempts = row["attempts"]
    content = " ".join(a.get("content","").lower() for a in attempts)
    if key in FIXTURES:
        return "Simulation", FIXTURES[key]
    missing = [x for x in EXPECTED[key].split("|") if x not in content]
    kind = "Evidence terms"
    if key in DATES:
        kind = "Two original releases, dates newest first on both endpoints"
        if any([a.get(field) for a in attempts] != DATES[key] for field in ("date","open_date")):
            missing.append("date order")
    if key == "A5-07":
        kind = "Two proceedings in edition order with main conference totals"
        if len(attempts)!=2 or any(str(y) not in a["url"] or n not in a.get("content","")
                for a,y,n in zip(attempts,[2026,2025],["2,296","1,699"])):
            missing.append("edition match")
    if key in ROLE:
        kind = "First-party URL and evidence for each of three roles"
        if [a["role"] for a in attempts] != ["finance","engineering","security"]:
            missing.append("roles")
        for a,(url,*need) in zip(attempts,ROLE[key]):
            if a["url"] != "https://"+url or not all(s in a.get("content","").lower() for s in need):
                missing.append(a["role"])
    if key in GAPS:
        kind = "Linked sources and calendar-year comparison"
        if not any(f"{GAPS[key]} calendar years" in a.get("why","") for a in attempts):
            missing.append("calendar difference")
    if key in MATH:
        kind = "Laureate records and computed year differences"
        missing.extend(s for s in MATH[key] if s not in content)
    if key == "A7-16":
        kind = "Exact encoding order and MIBenum mapping"
        if content.splitlines()[1:] != ["utf-16be | 1013","utf-16le | 1014","utf-32be | 1018","utf-32le | 1019"]:
            missing.append("mapping")
    if key in ("A2-05","A2-08"):
        kind = "Court publication host and evidence terms"
        if not attempts or not urlsplit(attempts[0]["url"]).hostname.endswith(".uscourts.gov"):
            missing.append("court host")
    if missing:
        return "Review", kind + " · missing " + ", ".join(missing)
    return "Matched", kind


def main():
    prior = json.loads((ROOT/"phoenix-grade2.json").read_text(encoding="utf8"))
    local = json.loads((ROOT/"phoenix-local3.json").read_text(encoding="utf8"))
    rows = {r["id"]:r for r in local}
    assert len(rows) == 55 and prior["solved"] == 25
    out = []
    for task in prior["tasks"]:
        r = rows[task["id"]]
        status, note = check(r)
        out.append((task["grade"]["solved"],r["id"],status,note))
        if status == "Review":
            print(task["id"],note)
    page = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>Phoenix | Practice 2 follow-up</title><style>body{max-width:1000px;margin:4% auto;padding:0 4%;font:16px/1.55 system-ui;color:#143551}
    details{border-bottom:1px solid #cedbe9;padding:10px 0}summary{cursor:pointer}small,b,a{color:#006b59}
    a{margin-right:1em}h2{margin-top:2em}</style><small>PHOENIX / SLICeSEARCH / OFFLINE</small>
    <h1>Practice 2 follow-up</h1><p>Official score unchanged at <b>25/55</b>. This report checks the local engine on the published practice prompts. It does not simulate the official agent or establish a new score.</p>
    <p>Checks use cached public documents, one top slice per source, up to two release results and up to four linked sources. The role checks use a common short query. Simulations use substitute pages because the temporary sites are unavailable. A match cannot prove official citation acceptance, correct final answers or live performance.</p>"""
    for previous, heading in [(False,"Previous misses"),(True,"Previously solved")]:
        group = [r for r in out if r[0]==previous]
        counts = {s:sum(r[2]==s for r in group) for s in ("Matched","Simulation","Review")}
        print(heading,counts)
        page+=f"<h2>{heading} · {len(group)}</h2><p>{counts['Matched']} matched · {counts['Simulation']} simulated · {counts['Review']} need review</p>"
        for t in sorted(prior["tasks"], key=lambda t: [5,9,10,1,2,3,4,6,7].index(t["blocker"])):
            if t["grade"]["solved"]!=previous:
                continue
            key=t["id"]
            row=rows[key]
            status,note=check(row)
            page+=f"<details><summary><b>{escape(key)}</b> {escape(t['title'])} · {status}</summary><p>Official result · {t['grade']['reason'] or 'solved'}</p><p>{escape(note)}</p><p>{escape(row['search_query'])}</p>"
            for a in row["attempts"]:
                if a.get("content"):
                    page+=f"""<a href="{escape(a['url'])}">{escape(a['role'] or a['heading'])}</a>"""
            page+="</details>"
    assert page.count("<details>")==55
    Path("phoenix-practice2-review.html").write_text(page.replace("SLICeSEARCH","SLICESEARCH"), encoding="utf8")


if __name__=="__main__":
    main()
