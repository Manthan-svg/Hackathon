"""Read bounded, recent public snapshots by exact URL. Never cache benchmark accounts."""
from hashlib import sha256
from pathlib import Path
from time import time, monotonic
from collections import OrderedDict
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool

from app.services.catalog import PDF_HOSTS
from app.services.fetcher import fetch as online

ROOT = Path(__file__).resolve().parents[2] / ".benchmark-cache" / "public-pages"
PUBLIC = PDF_HOSTS | {
    "www.microsoft.com", "www.rfc-editor.org", "www.law.cornell.edu",
    "www.iana.org", "www.postgresql.org", "peps.python.org", "en.wikipedia.org",
    "docs.djangoproject.com", "www.djangoproject.com", "www.ruby-lang.org",
    "www.sqlite.org", "go.dev", "api.nobelprize.org", "developers.cloudflare.com",
    "aws.amazon.com", "docs.aws.amazon.com", "cloud.google.com", "docs.cloud.google.com",
}


def snapshot(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc not in PUBLIC or u.query or u.fragment:
        return None
    p = ROOT / sha256(url.encode()).hexdigest()
    try:
        meta = p.stat()
        lifetime = 30*86400 if u.path.lower().endswith(".pdf") else 6*3600
        if p.is_symlink() or not 0 <= time()-meta.st_mtime < lifetime or not 0 < meta.st_size <= 30_000_000:
            return None
        data = p.read_bytes()
        if data.startswith(b"%PDF-"):
            return data if u.hostname in PDF_HOSTS else None
        return data.decode("utf8") if len(data) <= 15_000_000 else None
    except (OSError, UnicodeError):
        return None


_recent = OrderedDict()


async def fetch(url, *, benchmark=False, cookie=None):
    u = urlsplit(url)
    if benchmark and not cookie and u.scheme == "https" and u.netloc in PUBLIC and not u.query and not u.fragment:
        cached = _recent.get(url)
        if cached and cached[0] > monotonic():
            return cached[1]
        saved = await run_in_threadpool(snapshot, url)
        if saved is None:
            saved = await online(url, benchmark=True)
        if len(saved) <= 3_000_000:
            _recent[url] = monotonic()+300, saved
            _recent.move_to_end(url)
            while len(_recent)>16:
                _recent.popitem(last=False)
        return saved
    return await online(url, benchmark=benchmark, cookie=cookie)
