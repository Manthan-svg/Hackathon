"""Immutable page snapshots shared by query-specific inspections."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from app.routes import PageError

TTL = 1800
DEFAULT_DB = Path(__file__).resolve().parents[1] / "slicesearch.sqlite3"


@contextmanager
def connection():
    db = sqlite3.connect(os.getenv("SLICESEARCH_DB") or DEFAULT_DB)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS pages(
                id TEXT PRIMARY KEY, url TEXT, title TEXT, date TEXT, created REAL,
                sections TEXT, warnings TEXT, mode TEXT);
            CREATE INDEX IF NOT EXISTS by_url ON pages(url, mode, created);
            CREATE TABLE IF NOT EXISTS inspections(
                id TEXT PRIMARY KEY, page_id TEXT, query TEXT, expires REAL);
            CREATE INDEX IF NOT EXISTS by_page ON inspections(page_id, expires);
        """)
        with db:
            yield db
    finally:
        db.close()


def cached_page(url, mode):
    with connection() as db:
        row = db.execute("""SELECT * FROM pages WHERE url=? AND mode=? AND created>?
                            ORDER BY created DESC LIMIT 1""", (url, mode, time.time()-TTL)).fetchone()
        if row:
            return dict(id=row["id"], title=row["title"], date=row["date"],
                        sections=json.loads(row["sections"]), warnings=json.loads(row["warnings"]))


def save_inspection(*, url: str, query: str, title: str, date: str | None,
                    sections: list[dict], page_id=None, warnings=(), mode="live") -> tuple[str, str]:
    now = time.time()
    inspection_id = "i" + uuid4().hex
    with connection() as db:
        # Keep expired identifiers briefly for 410 responses, without their queries.
        db.execute("UPDATE inspections SET query=NULL WHERE expires<=? AND query IS NOT NULL", (now,))
        db.execute("DELETE FROM inspections WHERE expires<?", (now-86400,))
        db.execute("""DELETE FROM pages WHERE created<=? AND NOT EXISTS
                      (SELECT 1 FROM inspections WHERE page_id=pages.id AND expires>?)""",
                   (now-TTL, now))
        if not page_id or not db.execute("SELECT 1 FROM pages WHERE id=? AND url=?",
                                         (page_id, url)).fetchone():
            page_id = "p" + uuid4().hex
            db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?)",
                       (page_id, url, title, date, now, json.dumps(sections), json.dumps(warnings), mode))
        db.execute("INSERT INTO inspections VALUES (?,?,?,?)", (inspection_id, page_id, query, now+TTL))
    return page_id, inspection_id


def read_slice(url: str, slice_id: str):
    identifier, number = slice_id.rsplit("_s", 1)
    position = int(number)
    retry = "Inspect the page again and use its returned slice_id."
    with connection() as db:
        row = db.execute("""SELECT i.expires, i.query, p.* FROM inspections i
                            LEFT JOIN pages p ON i.page_id=p.id WHERE i.id=?""",
                         (identifier,)).fetchone()
    if row and row["expires"] <= time.time():
        raise PageError(410, "SLICE_EXPIRED", "The inspection expired.", retry)
    sections = json.loads(row["sections"]) if row and row["url"] == url else []
    if not 1 <= position <= len(sections) or number != f"{position:03d}":
        raise PageError(404, "SLICE_NOT_FOUND", "No matching saved section.", retry)
    return row, sections[position-1], sum(s["token_count"] for s in sections)
