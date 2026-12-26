"""Read public HTML, pinning each connection to a checked destination."""

import asyncio
import ipaddress
import socket

import httpx

from app.routes import PageError
from app.services.catalog import PDF_HOSTS

MAX_SIZE = 5_000_000


def blocked():
    return PageError(403, "URL_NOT_ALLOWED", "Use a public HTTP or HTTPS page on its standard port.")


async def destination(url):
    host = url.raw_host.decode("ascii")
    if (url.scheme not in {"https", "http"} or not host or url.port is not None
            or url.userinfo or "%" in host or host.rstrip(".").lower().endswith((".local", "localhost"))):
        raise blocked()
    port = 443 if url.scheme == "https" else 80
    records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    for ip in addresses:
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96")))):
            raise blocked()
    return min(addresses, key=lambda item: item.version)


async def fetch(url, *, benchmark=False, cookie=None):
    origin = httpx.URL(url)
    if cookie and (not benchmark or origin.scheme != "https"
                   or not origin.host.endswith(".sites.hack.produck.dev")):
        raise blocked()
    try:
        large = benchmark and origin.host in PDF_HOSTS and origin.path.lower().endswith(".pdf")
        deadline = 45 if large else 10
        async with asyncio.timeout(deadline):
            current = httpx.URL(url)
            for _ in range(5):
                address = await destination(current)
                host = current.raw_host.decode("ascii")
                headers = {"Host": host if ":" not in host else f"[{host}]",
                           "Accept": "text/html", "Accept-Encoding": "identity"}
                if benchmark:
                    headers.update({"User-Agent": "SliceSearch/1.0 (https://github.com/yugankshi26-blip/agent-search-engine)",
                                    "Accept": "text/html,application/json,text/plain,application/xhtml+xml,*/*;q=0.1"})
                if cookie:
                    if current.host != origin.host or current.scheme != "https":
                        raise blocked()
                    headers["Cookie"] = cookie
                # Recheck each redirect and never pool across destinations.
                async with httpx.AsyncClient(trust_env=False, timeout=deadline) as client:
                    async with client.stream("GET", current.copy_with(host=str(address)),
                                             headers=headers, extensions={"sni_hostname": host}) as r:
                        if r.has_redirect_location:
                            current = current.join(r.headers["location"])
                            continue
                        if r.status_code in (401, 403):
                            message = "Login required." if r.status_code == 401 else "Access denied."
                            raise PageError(403, "ACCESS_DENIED", message, upstream_status=r.status_code)
                        if r.status_code == 404:
                            raise PageError(404, "PAGE_NOT_FOUND", "Page not found.")
                        if r.status_code == 429:
                            raise PageError(429, "RATE_LIMITED", "Page request rate limited.")
                        r.raise_for_status()
                        mime = r.headers.get("content-type", "").split(";")[0].strip().lower()
                        allowed = {"text/html", "application/xhtml+xml"}
                        if benchmark:
                            allowed.update({"application/json", "text/plain", "text/csv"})
                        if benchmark and current.scheme == "https" and host in PDF_HOSTS:
                            allowed.add("application/pdf")
                        if (mime not in allowed
                                or r.headers.get("content-encoding", "identity").lower() != "identity"):
                            raise PageError(415, "UNSUPPORTED_CONTENT_TYPE", "Expected uncompressed HTML.")
                        body = bytearray()
                        async for block in r.aiter_bytes():
                            if len(body) + len(block) > (30_000_000 if mime == "application/pdf" else 15_000_000 if benchmark else MAX_SIZE):
                                raise PageError(413, "PAGE_TOO_LARGE", "Page exceeds size limit.")
                            body.extend(block)
                        if mime == "application/pdf":
                            if not body.startswith(b"%PDF-"):
                                raise PageError(415, "INVALID_PDF", "Invalid PDF document.")
                            return bytes(body)
                        return body.decode(r.encoding or "utf-8", errors="replace")
            raise PageError(502, "UPSTREAM_ERROR", "Too many page redirects.")
    except (TimeoutError, httpx.TimeoutException):
        raise PageError(504, "TIMEOUT", f"Page retrieval exceeded {deadline} seconds.") from None
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, UnicodeError):
        raise PageError(502, "UPSTREAM_ERROR", "Could not retrieve the page.") from None
