"""Turn static HTML into ordered, labeled blocks."""

from datetime import date
import re

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from app.routes import PageError
from app.services.signals import LOGIN, clean_dom, remove_directives


def parse(html, *, tables=False):
    soup = BeautifulSoup(html, "html.parser")
    flagged = clean_dom(soup)
    if tables:
        for tag in soup.select("sup.reference, .mw-editsection, .sortkey, .mw-cite-backlink, "
                               ".interlanguage-link, #p-lang-btn, .vector-menu, .vector-dropdown, "
                               ".vector-page-toolbar, .mw-jump-link, .noprint"):
            tag.decompose()
    title, title_flag = remove_directives(soup.title.get_text(" ", strip=True) if soup.title else "")
    published = None
    for tag in soup.select('meta[property="article:modified_time"], meta[property="article:published_time"], meta[name="date"]'):
        try:
            published = date.fromisoformat(tag.get("content", "")[:10]).isoformat()
            break
        except ValueError:
            pass
    for tag in soup.select("nav,footer,aside"):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    warnings = [] if published else ["DATE_UNKNOWN"]
    if not tables and root.find("table"):
        warnings.append("UNSUPPORTED_CONTENT")
        for table in root.find_all("table"):
            table.decompose()
    visible = root.get_text(" ", strip=True)
    if root.select_one('input[type="password"]') or (len(visible.split()) < 50 and LOGIN.search(visible)):
        raise PageError(403, "ACCESS_DENIED", "This page requires login.", "Choose a public source.")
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
        if tables and node.name == "table":
            flush()
            caption = node.find("caption")
            label = caption.get_text(" ", strip=True) if caption else heading
            rows = []
            header = []
            for row in node.find_all("tr"):
                if row.find_parent("table") is not node:
                    continue
                cells = row.find_all(["td", "th"], recursive=False)
                values = []
                for cell in cells:
                    text = " ".join(cell.get_text(" ", strip=True).split())
                    span = cell.get("colspan")
                    try:
                        n = max(1, min(int(span), 10)) if span else 1
                    except (ValueError, TypeError):
                        n = 1
                    values.extend([text] * n)
                if not any(values):
                    continue
                line = " | ".join(values)
                if not rows and (all(c.name == "th" for c in cells) or
                                 (len(header) < 3 and re.search(r"\b(?:19|20)\d\d\b", line))):
                    header.append(line)
                else:
                    rows.append(line)
            if not header and rows and not any(c.isdigit() for c in rows[0]):
                header.append(rows.pop(0))
            if header or rows:
                blocks.append((label[:160], "table", "\n".join(header + rows)))
            return
        if node.name in {"h1", "h2", "h3", "h4", "h5", "h6", "pre", "li"}:
            flush()
            if tables and node.name == "li" and node.find("table"):
                for child in node.children:
                    walk(child)
                flush()
                return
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
    cleaned = []
    for name, kind, text in blocks:
        name, bad_heading = remove_directives(name)
        text, stripped = remove_directives(text)
        flagged = flagged or bad_heading or stripped
        if text:
            cleaned.append((name or "Overview", kind, text))
    blocks = cleaned
    if flagged or title_flag:
        warnings.append("PROMPT_INJECTION_STRIPPED")
    if not blocks:
        raise PageError(422, "NO_CONTENT", "No readable static text was found.")
    return (title or blocks[0][0])[:200], published, blocks, warnings
