"""Turn static HTML into ordered, labeled blocks."""

import re
from datetime import date

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from app.routes import PageError

HIDDEN = re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)", re.I)


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    published = None
    for tag in soup.select('meta[property="article:modified_time"], meta[property="article:published_time"], meta[name="date"]'):
        try:
            published = date.fromisoformat(tag.get("content", "")[:10]).isoformat()
            break
        except ValueError:
            pass
    for tag in soup.select('script,style,noscript,template,nav,footer,aside,iframe,svg,[hidden],[aria-hidden="true"]'):
        tag.decompose()
    for tag in soup.select("[style]"):
        if HIDDEN.search(tag.get("style", "")):
            tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    warnings = [] if published else ["DATE_UNKNOWN"]
    if root.find("table"):
        warnings.append("UNSUPPORTED_CONTENT")
        for table in root.find_all("table"):
            table.decompose()
    if root.select_one('input[type="password"]'):
        raise PageError(403, "ACCESS_DENIED", "The page contains a login form.")
    blocks = []
    heading = "Overview"
    buffer = []

    def flush(kind="text"):
        value = " ".join("".join(buffer).split())
        if value:
            blocks.append((heading, kind, value))
        buffer.clear()

    def walk(node):
        nonlocal heading
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            buffer.append(str(node))
            return
        if not isinstance(node, Tag) or node.name in {"head", "title", "form"}:
            return
        if node.name in {"h1", "h2", "h3", "h4", "h5", "h6", "pre", "li"}:
            flush()
            value = node.get_text().strip()
            if value and node.name in {"pre", "li"}:
                blocks.append((heading, "code" if node.name == "pre" else "list", value))
            elif value:
                heading = value[:160]
            return
        boundary = node.name in {"p", "div", "article", "section", "br", "ul", "ol", "blockquote"}
        if boundary:
            flush()
        for child in node.children:
            walk(child)
        if boundary:
            flush()

    walk(root)
    flush()
    if not blocks:
        raise PageError(422, "NO_CONTENT", "No readable static text was found.")
    return (title or blocks[0][0])[:200], published, blocks, warnings
