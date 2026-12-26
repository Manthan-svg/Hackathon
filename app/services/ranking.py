"""Explainable local ranking. Trust signals are estimates, not verification."""

import re
from datetime import date

from app.models import FindRequest, SearchResult
from app.services.search import Candidate

DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
ROLE_TERMS = {
    "developer": {"docs", "api", "sdk", "reference", "documentation", "tutorial"},
    "security": {"security", "cve", "advisory", "vulnerability", "patch"},
    "sales": {"pricing", "plans", "cost", "enterprise", "comparison"},
}


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def rank(request: FindRequest, items: list[Candidate], today: date) -> list[SearchResult]:
    query = words(request.query)
    best = {}
    for item in items:
        url = str(item.url).split("#", 1)[0]
        host = item.url.host or ""
        title = " ".join(item.title.split())[:180]
        snippet = " ".join(item.content.split())[:300]
        terms = words(f"{title} {item.url.path} {snippet}")
        hits = sorted(query & terms)
        overlap = len(hits) / max(len(query), 1)
        relevance = 0.75 * item.score + 0.25 * overlap
        reasons = [f"Search relevance {item.score:.0%}"]
        if hits:
            reasons.append("matched " + ", ".join(hits[:4])[:80])

        # A documentation hostname is a modest signal, never proof of ownership.
        trust = 50
        if host.startswith(("docs.", "developer.", "developers.")):
            trust += 15
            reasons.append("documentation host")
        if host.split(".")[0].casefold() in query or any(
            label in query and len(label) >= 4 for label in host.split(".")[1:-1]
        ):
            trust += 10
            reasons.append("domain matches query")

        weighted = 60 * relevance + 25 * trust / 100
        weight = 85
        published = item.published_date
        if published and published > today:
            published = None
        if request.freshness != "any":
            recent = published and (today - published).days < DAYS[request.freshness]
            weighted += 10 if recent else 0
            weight += 10
            if recent:
                reasons.append("within requested date range")
        if request.role != "general":
            matches = terms & ROLE_TERMS[request.role]
            weighted += 5 if matches else 0
            weight += 5
            if matches:
                reasons.append(f"{request.role} term: {min(matches)}")

        score = weighted / weight
        if url not in best or score > best[url][0]:
            best[url] = (score, dict(
                url=url, title=title, snippet=snippet if len(snippet) <= 100 else
                snippet[:100].rsplit(" ", 1)[0] + "...", date=published,
                trust_score=trust, relevance_score=round(relevance, 4),
                reason="; ".join(reasons),
            ))
    ordered = sorted(best.values(), key=lambda pair: pair[0], reverse=True)
    return [SearchResult(rank=i, **fields) for i, (_, fields) in enumerate(ordered[:5], 1)]
