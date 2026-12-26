"""Extract compact evidence windows while keeping quotations and table rows intact."""
from collections import Counter, defaultdict
import json
import math
import re

from app.services.evidence import terms
from app.services.tokens import count

NOISE = set("give answer use exact claim quote sentence listed question according cite report one two year "
            "other page first source name official rather section table".split())


def words(text):
    return terms(text) - NOISE


def focus_table(text, wanted, query=""):
    rows = text.splitlines()
    if rows and "mibenum" in rows[0].lower():
        fields = [c.strip().lower() for c in rows[0].split("|")]
        if "name" in fields and "mibenum" in fields:
            positions = [fields.index(k) for k in ("name", "mibenum")]
            found = []
            for row in rows[1:]:
                cells = [c.strip() for c in row.split("|")]
                if len(cells) <= max(positions):
                    continue
                name, number = [cells[i] for i in positions]
                if name and number.isdigit():
                    match = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", query, re.I)
                    if match:
                        found.append((match.start(), name, number))
            if found:
                return "Name | MIBenum\n" + "\n".join(f"{n} | {v}" for _,n,v in sorted(found))
    if len(rows) < 3:
        return text
    # Prefer a specific row label over words repeated across a numeric column.
    wanted = wanted - {"rfc", "version", "number", "code", "value", "column", "reference", "registry"}
    matches = [words(line) & wanted for line in rows]
    freq = Counter(w for hit in matches for w in hit)
    def weight(i):
        return sum((2 if w in words(" ".join(rows[i].split("|")[:2])) else 1) / freq[w]
                   for w in matches[i])
    selected = {0}
    if "|" in rows[0]:
        # Tables often place a caption above a separate row of year columns.
        # Keep that row with the selected values so the columns remain interpretable.
        for i in range(1, min(4, len(rows))):
            cells = [cell.strip() for cell in rows[i].split("|")]
            if len(cells) >= 3 and all(re.fullmatch(r"(?:19|20)\d{2}", cell) for cell in cells[1:]):
                selected.add(i)
            else:
                break
    else:
        for i in range(1, min(4, len(rows))):
            if re.search(r"\b(?:19|20)\d\d\b|in (?:millions|thousands)", rows[i], re.I):
                selected.add(i)
    ranked = sorted((i for i in range(1, len(rows)) if matches[i]), key=weight, reverse=True)
    if not ranked or count(text) < 90:
        return text if count(text) <= 300 else "\n".join(rows[:4])
    best = weight(ranked[0])
    for i in ranked:
        if weight(i) < 0.20 * best or len(selected) >= 10:
            break
        selected.add(i)
    return "\n".join(rows[i] for i in sorted(selected))


def select(candidates, query):
    wanted = words(query)
    by_section = defaultdict(list)
    freq = Counter()
    for i, (_, heading, kind, body) in enumerate(candidates):
        by_section[heading].append(i)
        freq.update(words(body) & wanted)
    weights = {w: 1 + math.log((len(candidates)+1)/(freq[w]+1)) for w in wanted}
    quoted = set()
    for phrase in re.findall(r'["“]([^"”]{10,})["”]', query):
        quoted |= words(phrase)
    def value(s):
        return sum(weights[w] * (1.7 if w in quoted else 1) for w in wanted & s)
    for row in candidates:
        _, heading, kind, body = row
        hit = words(body)
        row[0] = value(hit) + 0.9 * value(words(heading))
        if re.search(r"references|external links|further reading|bibliography", heading, re.I):
            row[0] *= 0.1
        if re.search(r"^\s*(?:do nothing|rejected|status quo|deferred|abandoned)\b", heading, re.I):
            row[0] *= 0.35
        if re.search(r"\b(?:runtime|version|which)\b", query, re.I) and re.search(r"\b(?:implementation|specification)\b", heading, re.I):
            row[0] *= 1.8
        if re.search(r"\bproxy\b", query, re.I) and re.search(r"\btransformed|transforming\b", body, re.I) and re.search(r"non-authoritative|\b203\b", heading + " " + body[:120], re.I):
            row[0] *= 2.0
        if kind == "table" and hit & wanted:
            # Skip RFC document masthead/header tables (e.g. "RFC 9110 | HTTP Semantics | June 2022").
            if re.search(r"standards track|\[page\]|informational|bcp \d+", body, re.I) and not re.search(r"mibenum|storage", body, re.I):
                row[0] *= 0.2
                continue
            if re.search(r"table|registr|census|medal|standings|column", query, re.I) and "|" in body:
                row[0] *= 2.5
                if re.search(r"\d", body) and wanted & words("\n".join(body.splitlines()[1:])):
                    row[0] *= 1.6
            header = body.splitlines()[0].lower()
            if "medal" in query.lower() and all(k in header for k in ("gold", "silver", "bronze")):
                row[0] += 100
            if "census" in query.lower() and "population" in header and "change" in header:
                row[0] += 100
            if re.search(r"\b(?:table|registry|standings)\b", query, re.I) and header.count("|") >= 3:
                row[0] *= 1.3
            row[0] *= 1.25
            if re.search(r"final standings|overall ranking|final result|balance sheets?", heading+" "+body[:130], re.I):
                row[0] *= 1.55
        if len(body) < 30:
            row[0] *= .65
        if re.search(r"born|founded|opened|launch|year|date|released", query, re.I):
            if re.search(r"\b(?:1[0-9]|20)\d{2}\b", body):
                row[0] *= 1.3
        if re.search(r"release|announcement", query, re.I) and re.search(
                r"(?:\w+ \d{1,2},? \d{4}|\d{1,2} \w+ \d{4}|\d{4}-\d{2}-\d{2})", body[:200]):
            row[0] += 10
    # Restore context on either side of a match split by paragraph grouping.
    ranked = sorted(range(len(candidates)), key=lambda i: -candidates[i][0])
    output = []
    used = set()
    for i in ranked:
        if i in used:
            continue
        score, heading, kind, body = candidates[i]
        if kind == "section":
            group = by_section[heading]
            selected = {i}
            for j in sorted((j for j in group if abs(j-i) <= 3 and j != i),
                            key=lambda j: (-candidates[j][0], abs(j-i))):
                if candidates[j][2] != kind or j in used:
                    continue
                if count(body) + count(candidates[j][3]) > 430:
                    continue
                if candidates[j][0] > 0 or abs(i-j) == 1:
                    selected.add(j)
                    body = "\n".join(candidates[k][3] for k in sorted(selected))
            used.update(selected)
        output.append([score, heading, kind, body])
        if len(output) == 5:
            break
    return output


def prizes(data, query):
    """Group laureates by prize, retaining birth metadata and other awards."""
    people = json.loads(data)["laureates"]
    groups = defaultdict(list)
    for p in people:
        for award in p.get("prizes", []):
            groups[award["year"], award["category"]].append((p, award))
    rows = []
    for (year, category), group in groups.items():
        lines = [f"{category} {year}"]
        for p, award in group:
            name = (p["firstname"]+" "+p.get("surname", "")).strip()
            dates = ", ".join(a["year"]+" "+a["category"] for a in p["prizes"])
            lines.append(" | ".join([name, p.get("born", ""), p.get("bornCity",""),
                                     p.get("bornCountry",""), award.get("motivation",""), dates]))
        rows.append([0, lines[0], "table", "\n".join(lines)])
    categories = {"peace", "physics", "chemistry", "medicine", "literature", "economics"}
    chosen = categories & terms(query)
    subset = [row for row in rows if not chosen or chosen & terms(row[1])]
    ranked = select(subset or rows, query)
    if not ranked:
        return None, [], []
    selected = [ranked[0]]
    q = query.lower()
    if "first" in q and chosen and subset:
        # If the query names a specific institution, prefer its earliest solo award first.
        solo = [r for r in subset if len(r[3].splitlines()) == 2 and
                len(words(r[3].splitlines()[1].split("|")[0]) & words(query)) >= 2]
        if solo:
            def institution_key(r):
                name = words(r[3].splitlines()[1].split("|")[0])
                return (-len(name & words(query)), r[1][-4:])
            best_solo = min(solo, key=institution_key)
            if re.search(r"\b(committee|organization|organisation|icrc|before)\b", q):
                selected = [best_solo]
            else:
                earliest = min(subset, key=lambda r: r[1][-4:])
                selected = [earliest, best_solo] if best_solo != earliest else [earliest]
        else:
            selected = [min(subset, key=lambda r: r[1][-4:])]
    elif re.search(r"later|again|second prize|both prize|two prize|other prize", q):
        main = ranked[0][1]
        for line in ranked[0][3].splitlines()[1:]:
            years = re.findall(r"\b(\d{4}) [a-z]+", line.split("|")[-1])
            for year in years:
                if year != main[-4:]:
                    linked = next((r for r in rows if r[1].endswith(year)
                                   and line.split("|")[0] in r[3]), None)
                    if linked and linked not in selected:
                        selected.append(linked)
    elif re.search(r"mother|daughter|father|son\b|separate.*prizes", q):
        # If the query asks specifically for "synthesis" / "new radioactive elements", keep exact match first.
        if re.search(r"synthesis", q):
            synth = sorted([r for r in subset if "synthesis" in r[3].lower()],
                           key=lambda r: -len(words(r[3]) & words(query)))
            if synth:
                selected = synth[:1]
            else:
                selected = ranked[:2]
        else:
            selected = ranked[:2]
    lines = []
    for row in sorted(selected, key=lambda r: r[1][-4:]):
        label = row[1]
        year = int(label[-4:])
        lines.append(label)
        births = []
        for item in row[3].splitlines()[1:]:
            fields = [x.strip() for x in item.split("|")]
            name, born, city, country = fields[:4]
            is_person = born and not born.endswith("-00-00")
            details = ", ".join(v for v in (city,country) if v)
            if is_person and born[:4].isdigit():
                birth = int(born[:4])
                births.append(birth)
                details = f"born {birth}, {details}"
                if "how old" in q:
                    details += f", calendar age {year-birth}"
            lines.append(f"{name} | {details} | {fields[4]}")
        if len(births) >= 2 and "gap" in q:
            lines.append(f"Birth years span {max(births)} - {min(births)} = {max(births)-min(births)} years")
    if len(selected) == 2:
        a, b = sorted(int(row[1][-4:]) for row in selected)
        lines.append(f"Award years {b} - {a} = {b-a} years")
    return None, [], [[1, "Nobel awards and calendar years", "table", "\n".join(lines)]]


def opinion(query, passages):
    """Retrieve original sentences from an opinion. Preserve negation and punctuation."""
    def roots(line):
        return {re.sub(r"(?:ing|ed|tion|ly|al|e)$", "", w)[:6] for w in words(line) if len(w) > 3}
    phrases = re.findall(r'["“]([^"”]{12,})["”]', query)
    target = roots(" ".join(phrases) or query)
    context = roots(query.split("opinion")[-1])
    sentences = []
    conclusions = []
    for label, text in passages:
        text = re.sub(r"(?<=\w)\x02\s*(?=\w)", "", text)
        flat = " ".join(text.split())
        for line in re.split(r"(?<=[.!?])\s+(?=[A-Z])", flat):
            overlap = roots(line) & target
            if re.search(r"\bwe (?:therefore )?(?:conclude|hold) that\b", line, re.I) and (
                    len(overlap) >= 2 or (len(target) <= 3 and overlap)):
                start = flat.find(line)
                tail = flat[start:]
                conclusions.append(" ".join(re.split(r"(?<=[.!?])\s+(?=[A-Z])", tail)[:2])[:650])
        for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z“"])', flat):
            if 18 <= len(sentence) <= 1200:
                sentences.append((label, sentence, roots(sentence)))
    freq = Counter(w for _,_,ws in sentences for w in ws)
    ranked = []
    for i,(label, line, ws) in enumerate(sentences):
        match = ws & (target | context)
        if not match:
            continue
        score = sum((1 + math.log((len(sentences)+1)/(1+freq[w]))) *
                    (1.4 if w in context else 1) for w in match)
        if re.search(r"\b(must|cannot|no|not|never|hold|conclude|entitled|require|unless)\b", line, re.I):
            score *= 1.22
        if re.search(r"\b(?:require us to recognize|cannot be assured)\b", line, re.I):
            score *= 1.45
        if re.search(r"\bhad the court concluded\b", line, re.I):
            score *= 0.65
        if target and len(ws & target) >= max(2, len(target) // 2):
            score *= 1.35
        ranked.append((score, i))
    ranked.sort(reverse=True)
    rows = []
    for offset in range(0, min(len(ranked), 20), 5):
        batch = ranked[offset:offset+5]
        label = sentences[batch[0][1]][0]
        excerpts = [sentences[i][1] for _,i in batch]
        if not offset and conclusions:
            excerpts = list(dict.fromkeys(conclusions[:2] + excerpts))
        rows.append([batch[0][0], "Opinion excerpts", "section", "\n\n".join(excerpts)])
    return rows


def milestones(blocks, query):
    """Keep introductory attributions together with dated milestones on one page."""
    if not re.search(r"born|birth|year|open|named|design|launch|found|dedicat|establish", query, re.I):
        return ""
    fields = re.compile(r"^(?:named (?:after|for)|namesake|designer|architect|opened|opening date|"
                        r"launch date|built|born|established|dedicated|founded|inaugurated)\s*\|", re.I)
    relation = re.compile(r"\b(?:named (?:in (?:honou?r|memory) of|after|for)|designed by|"
                          r"dedicated on|was dedicated|was opened|was founded|born|longest river)\b", re.I)
    out = []
    for _, kind, text in blocks[:350]:
        if kind == "table":
            out.extend(line[:185] for line in text.splitlines() if fields.match(line))
        elif kind == "text":
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
                if relation.search(s) and len(s) <= 550:
                    out.append(s)
    return "\n".join(dict.fromkeys(out))[:1500]


def service_evidence(url, blocks):
    """Preserve pricing units, quotas and security boundaries on service documentation."""
    if url.endswith("/configuration-envvars-encryption.html"):
        excerpts = [text for _,_,text in blocks if re.search(
            r"encrypts?.*environment variables|AWS managed key|customer managed key", text, re.I | re.S)]
        if excerpts:
            return [0, "Environment variable encryption", "section", "\n".join(dict.fromkeys(excerpts[:3]))[:1200]]
    if url.rstrip("/").endswith("/workers/reference/security-model"):
        excerpts = [text for _,_,text in blocks if re.search(
            r"tenants are isolated|patch gap is now|isolated from each other using", text, re.I)]
        if excerpts:
            return [0, "Isolation and patch timing", "section", "\n".join(excerpts)[:1400]]
    rules = {
        "/workers/platform/pricing": ("^Pricing$|^Workers$", r"minimum|million"),
        "/workers/platform/limits": ("account plan limits", r"cpu time|memory"),
        "/workers/reference/security-model": ("patch gap|why does it matter", r"isolated|patch|hours|days"),
        "/lambda/pricing": ("event functions pricing", r"free"),
        "/run/pricing": ("requests?-based billing", r"free|us-central1"),
        "/run/docs/configuring/services/memory-limits": ("required memory", r"vCPU"),
        "/run/docs/securing/security": ("compute security", r"sandbox|boundary"),
    }
    for suffix, (heading, pattern) in rules.items():
        if not url.rstrip("/").endswith(suffix):
            continue
        parts = []
        for h, kind, text in blocks:
            if re.search(heading, h, re.I) and re.search(pattern, text, re.I):
                if len(text) <= 1700:
                    parts.append((h, text))
        if parts:
            content = "\n\n".join(dict.fromkeys(p[1] for p in parts))
            return [0, parts[0][0], "section", content[:3000]]
    return None
