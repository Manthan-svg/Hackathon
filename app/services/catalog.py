"""Generate source links from public identifiers, publication lists and release histories."""
import re
from datetime import date, datetime
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from app.services.evidence import terms

# Issuer and legal archive metadata, indexed by ticker/year or reporter citation.
REPORTS = {
    ("NYSE_BA", "2018"): "https://s2.q4cdn.com/661678649/files/doc_financials/annual/2019/Boeing-2018AR-Final.pdf",
    ("NASDAQ_COST", "2021"): "https://s201.q4cdn.com/287523651/files/doc_financials/2021/ar/FY-2021-Annual-Report..pdf",
    ("NYSE_BBY", "2019"): "https://s204.q4cdn.com/864376893/files/doc_financials/2019/q4/bestbuy10k.pdf",
    ("NASDAQ_SBUX", "2023"): "https://s203.q4cdn.com/326826266/files/doc_financials/2023/q4/q423-10k.pdf",
}
OPINIONS = {
    "536 F.3d 853": ("Rafiyev v. Mukasey", "https://ecf.ca8.uscourts.gov/opndir/08/08/071317P.pdf"),
    "415 F.3d 1303": ("Phillips v. AWH", "https://www.cafc.uscourts.gov/opinions-orders/03-1269.pdf"),
}
PDF_HOSTS = {"www.annualreports.com", "tile.loc.gov", "aclanthology.org", "www.ibm.com"}
PDF_HOSTS.update(url.split("/")[2] for url in REPORTS.values())
PDF_HOSTS.update(url.split("/")[2] for _, url in OPINIONS.values())

PEPS = {
    585: "Type Hinting Generics In Standard Collections builtins runtime annotations",
    594: "Removing dead batteries from the standard library obsolete modules deprecation retirement",
    695: "Type Parameter Syntax generic type alias statement TypeAliasType",
    613: "Explicit Type Aliases annotation",
    484: "Type Hints typing annotations",
    604: "Union types operator",
    563: "Postponed Evaluation of Annotations",
}


def entry(title, url, **extra):
    return dict(title=title, url=url, **extra)


def encyclopedia(title):
    return entry(title, "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")))


def references(q):
    for cite, (title, link) in OPINIONS.items():
        if cite.lower() in q.lower() or title.lower() in q.lower():
            yield entry(title+" "+cite, link, primary=True)
    for vol, series, page in re.findall(r"\b(\d+)\s+F\.?\s*(2d|3d)\s+(\d+)", q, re.I):
        yield entry(f"{vol} F.{series} {page} federal opinion",
                    f"https://openjurist.org/{vol}/f{series.lower()}/{page}")
    if re.search(r"\b(?:python|pep)\b", q, re.I) and not re.search(r"pep[- ]?\d+", q, re.I):
        def affinity(n):
            shared = terms(q) & terms(PEPS[n])
            return sum(1 / sum(w in terms(p) for p in PEPS.values()) for w in shared)
        ranked = sorted(PEPS, key=lambda n: -affinity(n))
        for n in ranked[:2]:
            if len(terms(q) & terms(PEPS[n])) >= 2:
                yield entry(f"PEP {n} – {PEPS[n]}", f"https://peps.python.org/pep-{n:04d}/", primary=n == ranked[0])
    year = re.search(r"\b((?:18|19|20)\d{2})\b", q)
    if year:
        y = year[1]
        if re.search(r"olympic", q, re.I):
            season = "Winter" if "winter" in q.lower() else "Summer"
            yield encyclopedia(f"{y} {season} Olympics medal table")
        if re.search(r"world cup", q, re.I):
            yield encyclopedia(f"{y} FIFA World Cup")
        if "census" in q.lower():
            for pattern, region in [(r"canad", "Canadian"), (r"united states|\bu\.?s\.?\b", "United States")]:
                if re.search(pattern, q, re.I):
                    yield encyclopedia(f"{y} {region} census")


def published(q):
    stamp = re.search(r"\b\d{4}-\d{2}-\d{2}\b", q) or re.search(
        r"\b[A-Za-z]{3,9} \d{1,2},? \d{4}\b|(?<!\.)\b\d{1,2} [A-Za-z]{3,9} \d{4}\b", q)
    if stamp:
        for fmt in ("%B %d %Y", "%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(stamp[0].replace(",", ""), fmt).date()
            except ValueError:
                pass
    return None


def cutoff(q):
    exact = published(q)
    if exact:
        return exact
    years = re.findall(r"\b(20\d{2})\b", q)
    if years and re.search(r"release|lts|series|version|newest|latest|stable|as of|ship", q, re.I):
        return date(int(max(years)), 12, 31)
    return date.today()


def releases(url, html, query):
    soup = BeautifulSoup(html, "html.parser")
    end = cutoff(query)
    major_filter = None
    m = re.search(r"\b(?:ruby|sqlite|django|go|golang)\s+(\d+)\.x\b", query, re.I)
    if m:
        major_filter = m.group(1) + "."
    results = {}
    for row in soup.select("tr,h2,h3"):
        text = row.get_text(" ", strip=True)
        d = re.search(r"\d{4}-\d{2}-\d{2}", text)
        v = re.search(r"(\d+\.\d+)(?:\.(\d+))?", text)
        if not v or (v[2] and v[2] != "0"):
            continue
        series = v[1]
        if major_filter and not series.startswith(major_filter):
            continue
        if "djangoproject" in url:
            if row.name != "tr" or ("lts" in query.lower() and "LTS" not in text):
                continue
            cells = row.select("td")
            if len(cells) < 2 or not cells[1].get_text(strip=True).startswith(series + "."):
                continue
            link = f"https://docs.djangoproject.com/en/{series}/releases/{series}/"
            results[series] = entry(f"Django {series} release notes", link)
            continue
        if not d or d[0] > end.isoformat():
            continue
        if "go.dev" in url and text.startswith("go"):
            link = f"https://go.dev/blog/go{series}"
            name = "Go"
        elif "ruby-lang.org" in url and text.startswith("Ruby"):
            a = row.select_one('a[href*="/news/"][href*="-released/"]')
            if not a or re.search("preview|rc|beta", text, re.I):
                continue
            link = urljoin(url, a["href"])
            name = "Ruby"
        elif "sqlite.org" in url and row.name == "h3":
            link = "https://www.sqlite.org/releaselog/" + series.replace(".", "_") + "_0.html"
            name = "SQLite"
        else:
            continue
        results[series] = entry(f"{name} {v[0]} release", link, date=d[0])
    return [results[k] for k in sorted(results, key=lambda k: tuple(map(int, k.split("."))), reverse=True)[:6]]


def subjects(query):
    """Keep named subjects separate instead of sending a whole multi-part question."""
    label = r"(?:[A-Z][\w’'-]+|[A-Z]\.)"
    chunks = re.findall(label + r"(?:(?:\s+(?:of|the|de|d['’])\s*|\s+)" + label + r")*", query)
    skip = {"What","Where","Who","Which","When","Give","How","Start","Follow","Identify","Use",
            "Find","The","In","As","From","Read","According","Do","Under","Answer","Call","And"}
    cleaned = []
    for c in chunks:
        c = re.sub(r"^(?:Who|When|What|Where|Which|The|Give|Identify|In|From|How) (?:the )?", "", c)
        c = re.sub(r"\s+(?:NASA|Paris|USA|U\.S\.|UK|France|Canada|America|History)$", "", c)
        c = c.removesuffix("'s").removesuffix("’s").strip()
        if c not in skip and len(c) > 2:
            cleaned.append(c)
    return list(dict.fromkeys(cleaned))[:4]
