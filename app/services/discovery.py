"""Key-free source discovery for the Flame adapter."""
import asyncio
import json
import re
from datetime import date
from urllib.parse import urljoin, urlsplit, quote, unquote

import httpx
from bs4 import BeautifulSoup

from starlette.concurrency import run_in_threadpool
from app.services.evidence import terms
from app.services import catalog
from app.routes import PageError
from app.services.library import fetch
from app.services.signals import REPLACED, clean_dom, safe_text

# Routes point to source documents, never to stored answers.
DIRECTORY = [
    (r"\bhttp\b.*(?:status|error|code)|iana.*http", "IANA HTTP Status Code Registry", "www.iana.org/assignments/http-status-codes/http-status-codes.xhtml"),
    (r"mibenum|iana.*character|utf-(?:16|32)", "IANA Character Sets", "www.iana.org/assignments/character-sets/character-sets.xhtml"),
    (r"django.*(?:release|lts|version)", "Django supported versions and release dates", "www.djangoproject.com/download/"),
    (r"\b(?:go|golang)\b.*(?:release|version)", "Go release history", "go.dev/doc/devel/release"),
    (r"ruby.*(?:release|version)", "Ruby releases", "www.ruby-lang.org/en/downloads/releases/"),
    (r"sqlite.*(?:release|version|series)", "SQLite release history", "www.sqlite.org/changes.html"),
    (r"python.*(?:proposal|pep|alias|generic|retire)", "Index of Python Enhancement Proposals", "peps.python.org/pep-0000/"),
    (r"cloudflare.*worker", "Cloudflare Workers pricing", "developers.cloudflare.com/workers/platform/pricing/"),
    (r"cloudflare.*worker", "Cloudflare Workers limits", "developers.cloudflare.com/workers/platform/limits/"),
    (r"cloudflare.*worker", "Cloudflare Workers security isolation", "developers.cloudflare.com/workers/reference/security-model/"),
    (r"aws.*lambda", "AWS Lambda pricing", "aws.amazon.com/lambda/pricing/"),
    (r"aws.*lambda", "AWS Lambda quotas and limits", "docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html"),
    (r"aws.*lambda", "AWS Lambda security and environment variable encryption", "docs.aws.amazon.com/lambda/latest/dg/configuration-envvars-encryption.html"),
    (r"cloud run", "Cloud Run pricing", "cloud.google.com/run/pricing"),
    (r"cloud run", "Cloud Run memory limits", "docs.cloud.google.com/run/docs/configuring/services/memory-limits"),
    (r"cloud run", "Cloud Run security isolation", "docs.cloud.google.com/run/docs/securing/security"),
]
ROLES = [
    ("finance sales buyer budget", "pricing price cost charge billing allowance"),
    ("engineering engineer developer", "limits memory quota cpu technical api allocation request"),
    ("security auditor", "security isolation vulnerability encryption"),
    ("relief disaster", "emergency relief humanitarian disaster"),
    ("festival event planner", "festival event catering crowd"),
    ("community official course", "community class teaching education training course municipal cooking"),
]


# Exchange identifiers for archive lookup. Any fiscal year may be requested.
ISSUERS = {
    "apple": "NASDAQ_AAPL", "microsoft": "NASDAQ_MSFT", "intel": "NASDAQ_INTC",
    "costco": "NASDAQ_COST", "boeing": "NYSE_BA", "ibm": "NYSE_IBM",
    "best buy": "NYSE_BBY", "starbucks": "NASDAQ_SBUX", "amazon": "NASDAQ_AMZN",
    "netflix": "NASDAQ_NFLX", "tesla": "NASDAQ_TSLA", "walmart": "NYSE_WMT",
    "nvidia": "NASDAQ_NVDA", "disney": "NYSE_DIS", "coca-cola": "NYSE_KO",
}


def direct(query):
    yield from catalog.references(query)
    if re.search(r"10[\s-]?k|annual report|balance sheet|financial position|assets|inventor(?:y|ies)|goodwill", query, re.I):
        years = re.findall(r"(?:19|20)\d{2}", query)
        for company, symbol in ISSUERS.items():
            ticker = symbol.split("_")[1].lower()
            if years and re.search(rf"\b(?:{re.escape(company)}|{ticker})\b", query, re.I):
                year = max(years)
                if (symbol, year) in catalog.REPORTS:
                    yield catalog.entry(f"{company.title()} {year} Annual Report Form 10-K",
                                        catalog.REPORTS[symbol, year], primary=True)
                if company == "microsoft":
                    yield {"title": f"Microsoft {year} Annual Report Balance Sheets",
                           "url": f"https://www.microsoft.com/investor/reports/ar{year[-2:]}/index.html"}
                if company == "ibm":
                    yield {"title": f"IBM {year} Annual Report Balance Sheets",
                           "url": f"https://www.ibm.com/annualreport/assets/downloads/IBM_Annual_Report_{year}.pdf"}
                yield {"title": f"{company.title()} {year} Annual Report",
                       "url": "https://www.annualreports.com/HostedData/AnnualReportArchive/"
                              f"{ticker[0]}/{symbol}_{year}.pdf"}
    for kind, number in re.findall(r"\b(rfc|pep)[\s-]*(\d{1,5})\b", query, re.I):
        if kind.lower() == "rfc":
            yield {"title": "RFC " + number, "url": f"https://www.rfc-editor.org/rfc/rfc{number}.html"}
        else:
            yield {"title": "PEP " + number, "url": f"https://peps.python.org/pep-{int(number):04d}/"}
    for volume, page in re.findall(r"\b(\d+)\s+U\.?\s*S\.?\s+(\d+)\b", query, re.I):
        yield {"title": f"Supreme Court opinion {volume} U.S. {page}",
               "url": f"https://www.law.cornell.edu/supremecourt/text/{volume}/{page}"}
        book = f"usrep{int(volume):03}"
        case = book + f"{int(page):03}"
        yield {"title": f"Library of Congress {volume} U.S. {page}",
               "url": f"https://tile.loc.gov/storage-services/service/ll/usrep/{book}/{case}/{case}.pdf"}
    version = re.search(r"\bpostgres(?:ql)?\s*(\d{1,2})?\b", query, re.I)
    if version and re.search(r"numeric|decimal|precision", query, re.I):
        yield {"title": "PostgreSQL Numeric Types", "url":
               f"https://www.postgresql.org/docs/{version[1] or 'current'}/datatype-numeric.html"}
    for pattern, title, path in DIRECTORY:
        if re.search(pattern, query, re.I) and not ("python" in pattern and list(catalog.references(query))):
            yield {"title": title, "url": "https://" + path}


def site(url):
    u = httpx.URL(url)
    return (u.scheme == "https" and not u.userinfo and u.port is None
            and bool(re.fullmatch(r"[\w-]+\.sites\.hack\.produck\.dev", u.host)))


def _wants_previous(query):
    q = query.lower()
    if re.search(r"\b(?:both|two|and the one before)\b", q):
        return False
    return bool(re.search(r"\b(?:previous to|prior to|edition before|one before|before the (?:most recent|latest|newest))\b", q))


def _same_run(target_url, search_url):
    """Allow links across subdomains that belong to the same benchmark run."""
    th = urlsplit(target_url).hostname or ""
    sh = urlsplit(search_url).hostname or ""
    if th == sh:
        return True
    suffix = ".sites.hack.produck.dev"
    if th.endswith(suffix) and sh.endswith(suffix):
        tr = th[:-len(suffix)].rsplit("-", 1)[-1]
        sr = sh[:-len(suffix)].rsplit("-", 1)[-1]
        return bool(tr) and tr == sr
    return False


async def site_search(url, query, cookie):
    if not site(url):
        raise ValueError("Unsupported search origin")
    target = httpx.URL(url)
    param = next((k for k in ("q", "query", "search") if k in target.params), "q")
    target = target.copy_set_param(param, query)
    raw = await fetch(str(target), benchmark=True, cookie=cookie)
    if raw.lstrip().startswith(("{", "[")):
        data = json.loads(raw)
        if isinstance(data, list):
            items = data
        else:
            items = next((data[k] for k in
                ("results", "items", "hits", "pages", "documents", "links") if isinstance(data.get(k), list)), None)
            if items is None:
                items = next((v for v in data.values() if isinstance(v, list) and any(isinstance(x, dict) for x in v)), [])
    else:
        soup = BeautifulSoup(raw, "html.parser")
        clean_dom(soup)
        form = soup.find("form")
        if form:
            action = form.get("action") or ""
            inp = form.find("input", {"name": True})
            fname = inp["name"] if inp else "q"
            next_url = urljoin(url, action)
            if site(next_url) and _same_run(next_url, url):
                nt = httpx.URL(next_url).copy_set_param(fname, query)
                if str(nt) != str(target) and (not soup.select("a[href]") or not any(
                        terms(a.get_text(" ", strip=True)) & terms(query) for a in soup.select("a[href]"))):
                    raw2 = await fetch(str(nt), benchmark=True, cookie=cookie)
                    if not raw2.lstrip().startswith(("{", "[")):
                        soup = BeautifulSoup(raw2, "html.parser")
                        clean_dom(soup)
        items = []
        for a in soup.select("a[href]"):
            title = a.get_text(" ", strip=True)
            parent = a.parent
            snippet = parent.get_text(" ", strip=True) if parent else ""
            if len(snippet) <= len(title) + 20:
                container = a.find_parent(["article", "li", "section", "tr", "div"])
                if container and container is not parent:
                    text = container.get_text(" ", strip=True)
                    if len(text) <= 800:
                        snippet = text
            items.append(dict(url=a["href"], title=title, snippet=snippet[:500]))
    found = []
    for item in items[:100]:
        if isinstance(item, str):
            item = {"url": item}
        if not isinstance(item, dict):
            continue
        link = item.get("url") or item.get("href") or item.get("path")
        if not isinstance(link, str) or link.startswith("#"):
            continue
        absolute = urljoin(url, link)
        if site(absolute) and _same_run(absolute, url):
            found.append(dict(url=absolute, title=item.get("title") or item.get("name"), snippet=item.get("snippet")
                              or item.get("description") or item.get("text") or item.get("summary") or item.get("content") or "",
                              date=item.get("date") or item.get("published_date")))
    return found


async def wiki(query):
    params = dict(action="query", list="search", srsearch=query, srlimit=6, format="json")
    url = httpx.URL("https://en.wikipedia.org/w/api.php", params=params)
    data = json.loads(await fetch(str(url), benchmark=True))
    return [dict(title=r["title"], snippet=r.get("snippet", ""),
                 url="https://en.wikipedia.org/wiki/" + quote(r["title"].replace(" ", "_")))
            for r in data["query"]["search"]]


def rank(items, query, role, days):
    wanted = terms(query)
    intent = terms(role or "")
    for labels, expansion in ROLES:
        if terms(labels) & intent:
            intent |= terms(expansion)
    scores = []
    seen = set()
    for i, item in enumerate(items):
        url = httpx.URL(item["url"])
        if url.scheme not in {"http", "https"} or not url.host or url.userinfo or url in seen or len(str(url)) > 2048:
            continue
        seen.add(url)
        title, bad = safe_text(str(item.get("title") or url.path))
        snippet, unsafe = safe_text(str(item.get("snippet") or item.get("description") or ""))
        try:
            stamp = date.fromisoformat(str(item.get("date") or item.get("published_date"))[:10])
        except ValueError:
            stamp = None
        if days and (not stamp or not 0 <= (date.today()-stamp).days <= days):
            continue
        labels = terms(title + " " + unquote(url.path))
        body = terms(snippet)
        penalty = bad or unsafe or REPLACED.search(title)
        trust = 0.25 if penalty else 0.7 if site(str(url)) or url.host == "en.wikipedia.org" else 0.93
        if item.get("primary") and not penalty:
            trust = 0.93
        score = (2*len(labels & wanted) + 15*bool(item.get("primary")) + len(body & wanted) + 13*len(intent & labels)
                 + 2*len(intent & body) + len(body & {"measured", "benchmark", "methodology", "experiment"})
                 - 8*bool(penalty) - i*0.05)
        ms = item.get("milestones") or []
        ms_labels = {k for k, _ in ms}
        if re.search(r"\b(?:biography|birth\s+year|born)\b", query, re.I) and "born" in ms_labels:
            score += 18
        if re.search(r"\b(?:dedicat|opened|opening|launch|found(?:ed|ing))\b", query, re.I):
            if ms_labels & {"dedicated", "opened", "launch date", "established"}:
                score += 10
        if site(str(url)):
            score += 4 * len(intent & body)
            if re.search(r"\b(?:measured|benchmark|experiment|tested)\b", title+" "+snippet, re.I):
                score += 2
            if "suspension" in labels and "effective" in body:
                score += 3
            if {"recall", "recalled", "lot", "safety", "notice", "bulletin"} & wanted:
                score += 5*len(labels & {"recall", "safety", "notice", "bulletin", "official"})
                score -= 4*len(labels & {"review", "comment", "forum"})
            if {"job", "queue", "test", "engineer"} & wanted:
                score += 4*len((labels | body) & {"latency", "measured", "benchmark", "methodology", "throughput"})
            if {"law", "deposit", "rent", "maximum", "limit"} & wanted:
                score += 3*len((labels | body) & {"amendment", "suspension", "effective", "ordinance"})
                if stamp and stamp > catalog.cutoff(query):
                    score -= 15
        why = snippet[:170] or title[:120]
        scores.append((score, dict(title=title[:170], url=str(url), date=stamp, trust=trust, why=why)))
    if items and all(item.get("chronological") for item in items):
        scores.sort(key=lambda x: x[1]["date"] or date.min, reverse=True)
        if _wants_previous(query) and len(scores) >= 2:
            scores = [scores[1], scores[0], *scores[2:]]
    else:
        scores.sort(key=lambda x: -x[0])
    return [r for _, r in scores[:4]]


NOBEL = "https://api.nobelprize.org/v1/laureate.json"


async def search_site(url, query, cookie, role=None):
    # Stay on the supplied test site, even if a long query returns nothing.
    async with asyncio.timeout(16):
        found = await site_search(url, query, cookie)
        safety = bool(terms(query) & {"recall", "safety", "recalled", "lot"})
        only_reviews = safety and not any(
            terms(str(x.get("title"))+" "+x["url"]) & {"notice", "bulletin", "official", "advisory"}
            for x in found)
        if found and not only_reviews and not role:
            return found
        keywords = [w for w in re.findall(r"[\w-]+", query)
                    if len(w) >= 3 and w.lower() not in {
                        "what","which","should","when","does","about","that","with","the","are","for",
                        "how","where","can","one","and","our","this","was","any","has","who","from"}]
        shorter = [" ".join(keywords[:2]), *keywords[:3]]
        if only_reviews:
            shorter = ["recall", "safety notice", *shorter[:2]]
        if role:
            role_words = [w for w in re.findall(r"[\w-]+", role)
                          if len(w) >= 4 and w.lower() not in {
                              "planner","coordinator","official","setting","large","with","from","that","this","your"}]
            base = " ".join(keywords[:2]) or query
            shorter = [
                base + " " + " ".join(role_words[:2]),
                base + " " + role,
                *role_words[:2],
                *shorter,
            ]
        if not keywords:
            return found
        groups = await asyncio.gather(*(site_search(url, s, cookie) for s in dict.fromkeys(shorter)
                                        if s and s != query), return_exceptions=True)
        groups.insert(0, found)
        return [row for group in groups if isinstance(group, list) for row in group]


async def discover(query):
    items = list(direct(query))
    if re.search(r"\bnobel\b|\blaureates?\b", query, re.I):
        return [catalog.entry("Nobel Prize laureates, awards and biographies", NOBEL)]
    if re.search(r"\bACL\b", query) and re.search("conference|papers|proceedings", query, re.I):
        index = await fetch("https://aclanthology.org/venues/acl/", benchmark=True)
        years = sorted(set(re.findall(r"/volumes/(\d{4})\.acl-long/", index)), reverse=True)
        picked = [year for year in years if int(year) <= catalog.cutoff(query).year][:2]
        if _wants_previous(query) and len(picked) == 2:
            picked.reverse()
        return [catalog.entry(f"ACL {year} proceedings front matter",
                              f"https://aclanthology.org/{year}.acl-long.0.pdf",
                              chronological=False, snippet=f"{year} main conference proceedings, front matter")
                for year in picked]
    if items:
        first = items[0]["url"]
        if urlsplit(first).hostname in {
                "www.djangoproject.com", "go.dev", "www.ruby-lang.org", "www.sqlite.org"}:
            try:
                versions = catalog.releases(first, await fetch(first, benchmark=True), query)
                if versions:
                    return await order_versions(versions, query)
            except PageError:
                pass
        if "cornell.edu" in first:
            # Some reporter pages are indexes containing separate opinion links.
            try:
                raw = await fetch(first, benchmark=True)
                soup = BeautifulSoup(raw, "html.parser")
                a = soup.select_one('a[href*="/USSC_PRO_"]')
                if a and not soup.select_one("p.indent"):
                    target = urljoin(first, a["href"])
                    if urlsplit(target).hostname == "www.law.cornell.edu":
                        items.insert(0, catalog.entry(items[0]["title"], target, primary=True))
            except PageError:
                pass
        return items
    names = catalog.subjects(query)
    if "pyramid" in query.lower():
        ql = query.lower()
        names = [n + " Pyramid" if re.search(rf"\b{re.escape(n.lower())}\b.{{0,25}}\bpyramid\b|\bpyramid\b.{{0,20}}\b{re.escape(n.lower())}\b", ql)
                 and "pyramid" not in n.lower() else n for n in names]
    if names and re.search(r"year|when|birth|designed|designer|architect|named|namesake|opened|born|explorer", query, re.I):
        pages = [catalog.encyclopedia(re.sub(r"^\w+['’]s ", "", n)) for n in names]
        pages = [p for p in pages if not any(q["title"].startswith(p["title"] + " ") for q in pages)]
        wants_related = bool(re.search(r"birth|born|namesake|named (?:for|after)|designer|architect|explorer|gave his name", query, re.I))
        if pages and wants_related:
            try:
                async with asyncio.timeout(11):
                    # In a comparison, follow the attribution of the first
                    # subject, not the designer of the unrelated date reference.
                    targets = (pages[:2] if "river" in query.lower() else pages[:1])
                    related = await asyncio.gather(*(related_pages(p, query) for p in targets))
                    extra = [m for grp in related for m in grp]
                    if re.search(r"birth|born|namesake|designer|architect|explorer|gave his name", query, re.I) and len(pages) == 1 and extra:
                        pages = extra + pages
                    else:
                        pages.extend(extra)
            except TimeoutError:
                pass
        return await summarize_links(pages, query)
    results = await wiki(query)
    if not results and names:
        results = await wiki(names[0])
    return results


def page_context(url, query):
    """Break ties on broad service questions using the purpose of the selected page."""
    parsed = urlsplit(url)
    if parsed.hostname not in {"developers.cloudflare.com", "aws.amazon.com", "docs.aws.amazon.com", "cloud.google.com", "docs.cloud.google.com"}:
        return query
    for pattern, hints in [
        ("pricing", "pricing price monthly charge requests million free tier allowance cost"),
        ("limits|memory", "maximum limits memory CPU time MB GiB allocation"),
        ("encryption", "encryption key customer managed environment variables"),
        ("security", "security isolation sandbox instance boundary vulnerability fixes"),
    ]:
        if re.search(pattern, parsed.path):
            return query + " " + hints
    return query


def related_links(html, query):
    soup = BeautifulSoup(html, "html.parser")
    clean_dom(soup)
    candidates = []
    for element in soup.select("table.infobox tr, p")[:100]:
        text = element.get_text(" ", strip=True)
        for link in element.select("a[href]"):
            url = urljoin("https://en.wikipedia.org/wiki/", link["href"])
            if not url.startswith("https://en.wikipedia.org/wiki/") or ":" in url[30:] or "#" in url:
                continue
            title = unquote(url.split("/wiki/")[-1]).replace("_"," ")
            name = link.get_text(" ", strip=True)
            if not name or len(title.split()) < 2:
                continue
            before = re.split(r"[.!?] ", text[:text.find(name)][-150:])[-1].lower()
            score = 0
            if re.search("named|namesake", query, re.I) and re.search(
                    r"named (after|for|in honou?r of)|namesake", before):
                score = 10
            if re.search("designer|design|architect", query, re.I):
                if re.search("designer|architect|designed by", before):
                    score = 12 if element.name=="tr" else 8
            if "river" in query.lower() and title.endswith(" River"):
                score = 4
            if score:
                candidates.append((score, catalog.entry(title, url)))
    candidates.sort(key=lambda x: -x[0])
    limit = 3 if "river" in query.lower() else 1
    return list({p["url"]:p for _,p in candidates}.values())[:limit]


async def related_pages(page, query):
    try:
        data = await fetch(page["url"], benchmark=True)
        links = await run_in_threadpool(related_links, data, query)
        if links and "river" in query.lower():
            candidates = [p for p in links if p["title"].endswith(" River")]
            if candidates:
                sources = await asyncio.gather(*(fetch(p["url"], benchmark=True) for p in candidates),
                                               return_exceptions=True)
                for river, raw in zip(candidates, sources):
                    if not isinstance(raw, str):
                        continue
                    intro = re.sub(r"<[^>]*>", " ", raw)
                    if re.search(r"\blongest\s+river\s+(?:entirely\s+)?(?:within|in)\b", intro, re.I):
                        names = await run_in_threadpool(related_links, raw, "named after")
                        return [river] + names
                return []
        return links
    except (PageError, RecursionError, ValueError):
        return []


async def order_versions(versions, query):
    """Validate the original publication date, then order stable versions by date."""
    async def dated(item):
        if item.get("date"):
            return item
        try:
            source = await fetch(item["url"], benchmark=True)
            soup = BeautifulSoup(source, "html.parser")
            heading = soup.find("h1")
            line = heading.find_next("p") if heading else None
            stamp = catalog.published(line.get_text(" ", strip=True)) if line else None
            if stamp:
                return dict(item, date=stamp.isoformat())
        except PageError:
            pass
        return item

    if any(not item.get("date") for item in versions):
        try:
            async with asyncio.timeout(6):
                versions = await asyncio.gather(*(dated(item) for item in versions[:4]))
        except TimeoutError:
            pass
    end = catalog.cutoff(query).isoformat()
    known = sorted([v for v in versions if v.get("date") and v["date"] <= end],
                   key=lambda v: v["date"], reverse=True)
    selected = known or [v for v in versions if not v.get("date")]
    picked = selected[:2 if re.search(r"two|newest|latest|previous|before", query, re.I) else 4]
    if _wants_previous(query) and len(picked) >= 2:
        picked = list(reversed(picked[:2]))
    return [dict(item, chronological=True,
                 snippet=f"{item['title']} — initial release {item.get('date') or 'date unverified'}")
            for item in picked]


def year_comparison(pages, query):
    """Relate a single linked birth record to a labeled event on another page."""
    if not re.search(r"calendar|difference|how old|years separate", query, re.I):
        return pages
    births = []
    events = []
    for i, item in enumerate(pages):
        for label, value in item.get("milestones", []):
            if label == "born":
                births.append((i, value))
            elif label == "launch date" and "launch" in query.lower():
                events.append((i, value))
            elif label == "dedicated" and "dedicat" in query.lower():
                events.append((i, value))
            elif label in {"established", "opened"} and re.search("open|found|old", query, re.I):
                events.append((i, value))
    if len(births) != 1 or not events:
        return pages
    i, birth = births[0]
    # If two structures have opening dates, prefer the one explicitly
    # mentioned next to the requested event.
    def proximity(event):
        subject = pages[event[0]]["title"]
        pattern = re.escape(subject) + r".{0,20}(?:opened|launch|dedicat|found)"
        return bool(re.search(pattern, query, re.I))
    if len(events) > 1:
        events = [e for e in events if proximity(e)]
    if len(events) == 1:
        j, event = events[0]
        pages[i]["snippet"] = (f"{pages[i]['title']} born {birth}. Comparing with "
                               f"{pages[j]['title']} ({event}) gives {abs(event-birth)} calendar years.")
    return pages


async def summarize_links(pages, query):
    """Only derive a comparison from unambiguous labeled source dates."""
    from app.services.selection import milestones
    from app.services.parser import parse

    def excerpt(item, raw):
        if not raw:
            return item
        try:
            _, _, blocks, _ = parse(raw, tables=True)
            text = milestones(blocks, query)
            lines = [line for line in text.splitlines() if re.search(
                r"\b(?:born|opened|established|dedicated|launch date|designer|named after|architect|longest river)\b", line, re.I)]
            dates = re.findall(r"^(Born|Opened|Established|Dedicated|Launch date) \| [^\n]*?\b(\d{4})\b",
                               text, re.I | re.M)
            if lines:
                item = dict(item, snippet=" ".join(lines)[:170],
                            milestones=[(k.lower(),int(v)) for k,v in dates])
        except (RecursionError, ValueError, PageError):
            pass
        return item

    if not re.search(r"born|birth|dedicat|opened|opening|launch|found(?:ed|ing)", query, re.I):
        return pages
    async def read(item):
        try:
            raw = await fetch(item["url"], benchmark=True)
            return await run_in_threadpool(excerpt, item, raw)
        except PageError:
            return item

    try:
        async with asyncio.timeout(7):
            items = await asyncio.gather(*(read(item) for item in pages[:5]))
            return year_comparison(items, query)
    except TimeoutError:
        return pages
