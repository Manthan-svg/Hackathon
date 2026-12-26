"""Read public HTML, pinning each connection to a checked destination."""

import asyncio
import ipaddress
import socket

import httpx

from app.routes import PageError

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


async def fetch(url):
    try:
        async with asyncio.timeout(10):
            current = httpx.URL(url)
            for _ in range(5):
                address = await destination(current)
                host = current.raw_host.decode("ascii")
                headers = {"Host": host if ":" not in host else f"[{host}]",
                           "Accept": "text/html", "Accept-Encoding": "identity"}
                # No proxy, cookies or pooled connections across redirect destinations.
                async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
                    async with client.stream("GET", current.copy_with(host=str(address)),
                                             headers=headers, extensions={"sni_hostname": host}) as r:
                        if r.has_redirect_location:
                            current = current.join(r.headers["location"])
                            continue
                        if r.status_code in (401, 403):
                            raise PageError(403, "ACCESS_DENIED", "This page requires access.")
                        if r.status_code == 404:
                            raise PageError(404, "PAGE_NOT_FOUND", "Page not found.")
                        if r.status_code == 429:
                            raise PageError(429, "RATE_LIMITED", "Page request rate limited.")
                        r.raise_for_status()
                        mime = r.headers.get("content-type", "").split(";")[0].strip().lower()
                        if (mime not in {"text/html", "application/xhtml+xml"}
                                or r.headers.get("content-encoding", "identity").lower() != "identity"):
                            raise PageError(415, "UNSUPPORTED_CONTENT_TYPE", "Expected uncompressed HTML.")
                        body = bytearray()
                        async for block in r.aiter_bytes():
                            if len(body) + len(block) > MAX_SIZE:
                                raise PageError(413, "PAGE_TOO_LARGE", "HTML exceeds 5 MB.")
                            body.extend(block)
                        return body.decode(r.encoding or "utf-8", errors="replace")
            raise PageError(502, "UPSTREAM_ERROR", "Too many page redirects.")
    except (TimeoutError, httpx.TimeoutException):
        raise PageError(504, "TIMEOUT", "Page retrieval exceeded 10 seconds.") from None
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, UnicodeError):
        raise PageError(502, "UPSTREAM_ERROR", "Could not retrieve the page.") from None
