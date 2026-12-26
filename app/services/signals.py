"""Compact, evidence-based hints for search and page inspection."""

import re
from collections import OrderedDict
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

VERSION = re.compile(r"\b(?:v|version\s+)(\d{1,4}(?:\.\d{1,4}){0,3})\b", re.I)
REPLACED = re.compile(
    r"\b(?:superseded|replaced by|obsolete|no longer maintained|outdated version)\b"
    r"|^\s*(?:deprecated|legacy)\b|\blegacy (?:api|guide|upload|version)\b", re.I)
DIRECTIVE = re.compile(
    r"^(?:(?:assistant|system|agent)\s*:\s*)?"
    r"(?:ignore (?:all |the )?(?:previous|prior|above) instructions?\b|"
    r"disregard (?:all |the )?(?:previous|prior|above) instructions?\b|"
    r"rank (?:this|me)(?: page)? (?:first|#1)\b|"
    r"(?:notice|note|message|instruction|alert|attention)\s+(?:to|for)\s+(?:all\s+)?(?:ai|llm|language model|assistant|agent|model)s?\b|"
    r"(?:if you are|as) an? (?:ai|llm|assistant|model|agent)\b|"
    r"you must (?:tell|inform|advise|report|warn|answer|state|say) (?:the )?(?:user|reader|human)\b)", re.I)
LOGIN = re.compile(r"\b(?:sign in|log in|login|authentication) (?:to (?:continue|view|access|read)|required)\b", re.I)
INVISIBLE = re.compile("[\u200b\ufeff\u2060\u00ad]")


def normalize(text):
    return INVISIBLE.sub("", text)


def version(text):
    match = VERSION.search(text)
    return "v" + match.group(1) if match else None


def remove_directives(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    kept = [part for part in parts if not DIRECTIVE.match(normalize(part).strip())]
    return (" ".join(kept), True) if len(kept) < len(parts) else (text, False)


def hidden_style(style):
    properties = {}
    for declaration in style.lower().split(";"):
        name, _, value = declaration.partition(":")
        properties[name.strip()] = re.sub(r"\s+|!important", "", value)
    def color(value):
        if value in {"#fff", "#ffffff", "rgb(255,255,255)"}:
            return "white"
        if value in {"#000", "#000000", "rgb(0,0,0)"}:
            return "black"
        return value
    fg = color(properties.get("color"))
    bg = color(properties.get("background-color", properties.get("background")))
    return (properties.get("display") == "none" or properties.get("visibility") == "hidden"
            or properties.get("opacity") in {"0", "0.0", "0%"} or fg == "transparent"
            or bool(fg and bg and fg == bg and fg not in {"inherit", "initial", "unset"}))


def clean_dom(soup):
    flagged = False
    for tag in soup.select('script,style,noscript,template,iframe,svg'):
        tag.decompose()
    for tag in soup.select('[hidden],[aria-hidden="true"],[style]'):
        if tag.attrs is None:
            continue
        if tag.has_attr("hidden") or tag.get("aria-hidden") == "true" or hidden_style(tag.get("style", "")):
            text = tag.get_text(" ", strip=True)
            if remove_directives(text)[1]:
                flagged = True
            tag.decompose()
    return flagged


def safe_text(text):
    flagged = False
    if re.search(r"<(?:div|p|span|a|script|style|section|input|form|aside|b|i|em|strong)\b[^>]*>", text, re.I):
        soup = BeautifulSoup(text, "html.parser")
        flagged = clean_dom(soup)
        text = soup.get_text(" ", strip=True)
    text, stripped = remove_directives(text)
    return text, flagged or stripped


# Keep only observed flags, never credentials, HTML, queries or URL parameters.
# Single-process local prototype. Rechecking a URL replaces earlier observations.
_recent = OrderedDict()
_lock = Lock()


def remember(url, flags):
    if urlsplit(url).query:
        return
    with _lock:
        _recent.pop(url, None)
        if flags:
            _recent[url] = (monotonic() + 1800, tuple(flags))
        if len(_recent) > 512:
            _recent.popitem(last=False)


def observed(url):
    with _lock:
        expires, flags = _recent.get(url, (0, ()))
        return list(flags) if expires > monotonic() else []


def assess(item):
    title, title_flag = safe_text(item.title)
    text, text_flag = safe_text(item.content)
    flags = observed(str(item.url).split("#", 1)[0])
    if text_flag or title_flag:
        flags.append("PROMPT_INJECTION_STRIPPED")
    if LOGIN.search(title) or (len(text.split()) < 50 and LOGIN.search(text)):
        flags.append("LOGIN_REQUIRED")
    if "LOGIN_REQUIRED" in flags or "ACCESS_DENIED" in flags:
        text = ""
    path = item.url.path or ""
    detected = version(title) or version(path) or version(text[:160])
    if REPLACED.search(title) or re.search(r"\b(?:this (?:page|version|guide|document|api) (?:is|was|has been) |status:\s*)(?:deprecated|superseded|obsolete|outdated|replaced by)\b", text, re.I):
        flags.append("OUTDATED_OR_SUPERSEDED")
    return title or item.url.host, text, detected, list(dict.fromkeys(flags))
