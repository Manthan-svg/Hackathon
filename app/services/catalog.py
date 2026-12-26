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


# Supported dates are ISO YYYY-MM-DD or English month/day/year and
# day/month-name/year. Month names may be abbreviated and followed by a dot.
# Numeric slash dates, partial dates, relative dates other than today/now,
# and reversed ranges are deliberately rejected for cutoffs.
_MONTHS = {
    name.lower(): number
    for number, names in enumerate((
        ("January", "Jan"), ("February", "Feb"), ("March", "Mar"),
        ("April", "Apr"), ("May",), ("June", "Jun"), ("July", "Jul"),
        ("August", "Aug"), ("September", "Sep", "Sept"),
        ("October", "Oct"), ("November", "Nov"), ("December", "Dec"),
    ), 1)
    for name in names
}
_DATE_TOKEN = re.compile(
    r"(?<![\w./-])(?:\d{4}-\d+-\d+|\d+/\d+/\d+|"
    r"[A-Za-z]{3,9}\.?\s+\d{1,2}(?:\s*,\s*|\s+)\d{4}|"
    r"\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4})(?![\w/-])"
)
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_MONTH_FIRST = re.compile(
    r"([A-Za-z]+)\.?\s+(\d{1,2})(?:\s*,\s*|\s+)(\d{4})", re.I
)
_DAY_FIRST = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", re.I)
_MONTH_WORD = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b"
_TEMPORAL_CUE = re.compile(
    r"(?:\d{4}\b|\d+\s*[/\-]\s*\d*|\d+\.\d+\.\d{4}\b|"
    r"[A-Za-z]{3,9}\.?\s+(?:\d{4}\b|\d{1,2}(?:\s*,\s*|\s+)\d{4}\b)|"
    r"\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}\b|(?:" + _MONTH_WORD + r")|"
    r"today\b|now\b|tomorrow\b|yesterday\b|"
    r"(?:the\s+)?(?:year|month|date|time|end|start|beginning)\b|"
    r"(?:an?|some|the)\s+(?:(?:unknown|unspecified|invalid|missing)\s+)?"
    r"(?:date|time|year|month)\b|(?:next|last|early|late|mid|unknown|unspecified)\b)",
    re.I,
)


def _parse_date(value):
    """Parse one whole supported date, rejecting malformed calendar values."""
    iso = _ISO.fullmatch(value)
    month_first = _MONTH_FIRST.fullmatch(value)
    day_first = _DAY_FIRST.fullmatch(value)
    if iso:
        year, month, day = map(int, iso.groups())
    elif month_first:
        name, day, year = month_first.groups()
        month = _MONTHS.get(name.lower())
    elif day_first:
        day, name, year = day_first.groups()
        month = _MONTHS.get(name.lower())
    else:
        raise ValueError("Unsupported date format.")
    if month is None:
        raise ValueError("Invalid month.")
    try:
        return date(int(year), int(month), int(day))
    except ValueError as exc:
        raise ValueError("Invalid calendar date.") from exc



def _date_shaped(token):
    """Exclude ordinary words followed by numbers from date extraction."""
    value = token[0]
    if re.match(r"\d{4}-|\d+/", value):
        return True
    month_first = _MONTH_FIRST.fullmatch(value)
    day_first = _DAY_FIRST.fullmatch(value)
    name = month_first[1] if month_first else day_first[2] if day_first else ""
    return name.lower() in _MONTHS or "," in value


def published(q):
    """Extract a source date. Unrecognized or invalid dates return None."""
    tokens = [t for t in _DATE_TOKEN.finditer(q) if _date_shaped(t)]
    if not tokens:
        return None
    token = next((t for t in tokens if _ISO.fullmatch(t[0])), tokens[0])
    try:
        return _parse_date(token[0])
    except ValueError:
        return None


def _date_position(q, pos):
    # Permit whitespace and a surrounding parenthesis or bracket.
    match = re.match(r"\s*(?:[(\[]\s*)?", q[pos:])
    return pos + match.end()


def _read_cutoff_date(q, pos, allow_today=False):
    pos = _date_position(q, pos)
    if allow_today:
        relative = re.match(r"(?:today|now)\b", q[pos:], re.I)
        if relative:
            return date.today(), pos + relative.end()
    token = _DATE_TOKEN.match(q, pos)
    if not token:
        raise ValueError("An explicit cutoff must contain a complete supported date.")
    value = _parse_date(token[0])
    end = token.end()
    closing = re.match(r"\s*[)\]]", q[end:])
    return value, end + (closing.end() if closing else 0)



def _reject_unmarked_date_list(q, end):
    # A further bare date connected to an upper bound is ambiguous.
    join = re.match(r"\s*,?\s*(?:and|or|to)\s+", q[end:], re.I)
    if not join:
        return
    pos = _date_position(q, end + join.end())
    explicit = re.match(r"(?:as\s+of|prior\s+to|before|through|until|by|since|after)\b", q[pos:], re.I)
    if not explicit and _TEMPORAL_CUE.match(q, pos):
        raise ValueError("Multiple dates require explicit bounds.")


def cutoff(q):
    """Return the explicit upper date, or today when no date is specified.

    Explicit ranges require two valid dates in chronological order. Multiple
    upper bounds must agree. An unmarked complete date remains a cutoff for
    compatibility with existing callers.
    """
    lower_bounds, upper_bounds, consumed = [], [], []
    range_markers = re.compile(r"\b(between|from)\b", re.I)
    for marker in range_markers.finditer(q):
        start = _date_position(q, marker.end())
        connector = r"and" if marker[1].lower() == "between" else r"(?:to|through|until|before)"
        # A date-like endpoint or an immediately adjacent connector indicates
        # a temporal range. Ordinary phrases such as "from London to Paris" do not.
        join = re.search(r"\b" + connector + r"\b", q[start:], re.I)
        upper_start = _date_position(q, start + join.end()) if join else None
        temporal = bool(_TEMPORAL_CUE.match(q, start)) or (
            upper_start is not None and _TEMPORAL_CUE.match(q, upper_start)
        )
        if not temporal:
            continue
        lower, end = _read_cutoff_date(q, start)
        separator = re.match(r"\s*,?\s*" + connector + r"\b\s*", q[end:], re.I)
        if not separator:
            raise ValueError("An explicit range must have two endpoints.")
        upper, end = _read_cutoff_date(q, end + separator.end(), allow_today=True)
        _reject_unmarked_date_list(q, end)
        if lower > upper:
            raise ValueError("Range start is after its end.")
        lower_bounds.append(lower)
        upper_bounds.append(upper)
        consumed.append((marker.start(), end))

    markers = re.compile(r"\b(as\s+of|prior\s+to|before|through|until|by|since|after)\b", re.I)
    for marker in markers.finditer(q):
        if any(start <= marker.start() < end for start, end in consumed):
            continue
        kind = " ".join(marker[1].lower().split())
        pos = _date_position(q, marker.end())
        # "by" also introduces authors, and "since/after" can be non-temporal.
        if kind in {"by", "since", "after"} and not _TEMPORAL_CUE.match(q, pos):
            continue
        value, end = _read_cutoff_date(q, pos, allow_today=kind not in {"since", "after"})
        if kind not in {"since", "after"}:
            _reject_unmarked_date_list(q, end)
        (lower_bounds if kind in {"since", "after"} else upper_bounds).append(value)

    # Validate all date-shaped tokens, including dates preceding an explicit
    # bound, so an invalid endpoint cannot be hidden by a valid later date.
    dates = [_parse_date(token[0]) for token in _DATE_TOKEN.finditer(q) if _date_shaped(token)]
    if upper_bounds:
        if len(set(upper_bounds)) != 1:
            raise ValueError("Conflicting cutoff dates.")
        upper = upper_bounds[0]
        if any(lower > upper for lower in lower_bounds):
            raise ValueError("Range start is after its end.")
        return upper
    if lower_bounds:
        raise ValueError("A lower date bound requires an upper cutoff.")
    if len(set(dates)) > 1:
        raise ValueError("Multiple dates require an explicit cutoff.")
    return dates[0] if dates else date.today()


def releases(url, html, query):
    soup = BeautifulSoup(html, "html.parser")
    end = cutoff(query)
    results = {}
    for row in soup.select("tr,h2,h3"):
        text = row.get_text(" ", strip=True)
        d = re.search(r"\d{4}-\d{2}-\d{2}", text)
        v = re.search(r"(\d+\.\d+)(?:\.(\d+))?", text)
        if not v or (v[2] and v[2] != "0"):
            continue
        series = v[1]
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
    chunks = [re.sub(r"^(?:Who|When|What|Where|Which|The|Give|Identify|In|From|How) (?:the )?", "", c) for c in chunks]
    return list(dict.fromkeys(c.removesuffix("'s").removesuffix("’s") for c in chunks
                              if c not in skip and len(c) > 2))[:4]
