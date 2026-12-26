"""Keep sections in document order and score them separately."""

import re

from app.services.evidence import terms
from app.services.tokens import count


def pieces(text, target=500):
    if len(text) <= 4000 and count(text) <= target:
        yield text
        return
    for part in re.split(r"(?<=[.!?])\s+|\n+", text):
        while len(part) > 4000 or count(part) > 800:
            end = min(2000, len(part))
            while count(part[:end]) > 800:
                end //= 2
            split = part.rfind(" ", end // 2, end)
            end = split if split > 0 else end
            yield part[:end]
            part = part[end:].lstrip()
        if part:
            yield part


def split_sections(blocks):
    sections = []
    for heading, kind, text in blocks:
        # Small prose slices keep /open focused. Preserve intact sentences and code.
        target = 96 if kind == "text" else 500
        for piece in pieces(text, target):
            if sections and (sections[-1]["heading"], sections[-1]["type"]) == (heading, kind):
                combined = sections[-1]["content"] + "\n" + piece
                size = count(combined)
                if size <= target:
                    sections[-1].update(content=combined, token_count=size)
                    continue
            sections.append(dict(heading=heading, type=kind, content=piece, token_count=count(piece)))
    return sections


def relevance(query, section):
    wanted = terms(query)
    if not wanted:
        return 0.0
    heading = terms(section["heading"])
    body = terms(section["content"])
    return round((0.8 * len(wanted & (heading | body)) + 0.2 * len(wanted & heading)) / len(wanted), 4)
