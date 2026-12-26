"""Extractive matching only. Never synthesize answers."""

import re

STOP = set("a an and are as at be by can do does for from how i in is it many of on or per "
           "the this to what when where which who why with you your".split())


def terms(text):
    words = set(re.findall(r"[^\W_]+", text.casefold())) - STOP
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words}


def quote(query, content, title):
    # Allow a leading product name as context, but keep the actual question terms.
    wanted = terms(query)
    if title.strip() and query.casefold().startswith(title.split()[0].casefold() + " "):
        wanted = wanted - terms(title.split()[0]) or wanted
    numeric = re.search(r"\bhow (many|much)\b", query, re.I)
    matches = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", content):
        sentence = sentence.strip()
        if numeric and not re.search(r"\d", sentence):
            continue
        if wanted and len(sentence) <= 600 and wanted <= terms(sentence):
            matches.append(sentence)
    # Prefer a focused statement over a long paragraph mentioning the same terms.
    return min(matches, key=len, default=None)
