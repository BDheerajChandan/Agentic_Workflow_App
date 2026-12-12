# app/scraper/core.py
# Shared safety, fetching, retry, parsing and saving helpers for the Web Scraper node.

import asyncio
import ipaddress
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

MAX_URL = 2048
MAX_RESPONSE_BYTES = 5 * 1024 * 1024       # response-size safeguard (not the text limit)
MAX_REDIRECTS = 5
USER_AGENT = "Mozilla/5.0 (compatible; WorkflowScraper/1.0)"
HTML_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml", "application/rdf+xml")


class ScrapeError(Exception):
    """Permanent failure (never retried)."""


class Retryable(Exception):
    """Temporary failure (retried up to `retries` times)."""


# ───────────────────────── URL safety (SSRF) ─────────────────────────

def _blocked_ip(ip):
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified)


def validate_url(url):
    u = str(url or "").strip()
    if not u:
        raise ScrapeError("URL is required.")
    if len(u) > MAX_URL or re.search(r"\s", u):
        raise ScrapeError("URL is malformed (whitespace or longer than 2048 characters).")
    try:
        p = urlsplit(u)
        host, port = p.hostname, p.port
    except ValueError:
        raise ScrapeError("URL is malformed.")
    if p.scheme.lower() not in ("http", "https"):
        raise ScrapeError("Only http:// and https:// URLs are supported.")
    if not host:
        raise ScrapeError("URL has no host.")
    if p.username or p.password:
        raise ScrapeError("URLs with embedded credentials are not allowed.")
    try:
        infos = socket.getaddrinfo(host, port or (443 if p.scheme.lower() == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise Retryable(f"DNS lookup failed for '{host}'.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if _blocked_ip(ip):
            raise ScrapeError("Blocked destination: private, loopback, link-local and internal addresses are not allowed.")
    return u


# ───────────────────────── retries ─────────────────────────

def with_retries(fn, retries):
    """Run fn up to retries+1 times (retries = extra attempts after the first). Only Retryable is retried."""
    delay = 1
    for attempt in range(retries + 1):
        try:
            return fn()
        except Retryable as exc:
            if attempt == retries:
                raise ScrapeError(f"{exc} (after {retries + 1} attempt(s))")
            time.sleep(delay)
            delay = min(delay * 2, 8)


def _check_status(status):
    if status in (408, 425, 429) or status >= 500:
        raise Retryable(f"HTTP {status}")
    if status >= 400:
        raise ScrapeError(f"HTTP {status}")


def _check_type(ctype, allow_feed=False):
    base = (ctype or "").split(";")[0].strip().lower()
    if not base:
        return base
    ok = HTML_TYPES + (FEED_TYPES if allow_feed else ())
    if base in ok or (allow_feed and base.endswith("+xml")):
        return base
    raise ScrapeError(f"Unsupported content type: {base}.")


def _decode(body, ctype_header, declared=None):
    m = re.search(r"charset=([\w-]+)", ctype_header or "", re.I)
    for enc in (declared, m.group(1) if m else None, "utf-8"):
        if enc:
            try:
                return body.decode(enc)
            except (LookupError, UnicodeDecodeError):
                continue
    return body.decode("utf-8", errors="replace")


# ───────────────────────── fetchers (manual, validated redirects) ─────────────────────────
# Each returns {"final_url", "status_code", "content_type", "body": bytes, "text": str}.

def _result(final_url, status, ctype, body, allow_feed, encoding=None):
    return {
        "final_url": final_url, "status_code": status,
        "content_type": _check_type(ctype, allow_feed), "body": body,
        "text": _decode(body, ctype, encoding),
    }


def fetch_requests(url, timeout, allow_feed=False):
    import requests
    cur = validate_url(url)
    with requests.Session() as s:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                r = s.get(cur, timeout=(min(10, timeout), timeout), allow_redirects=False,
                          stream=True, headers={"User-Agent": USER_AGENT})
            except (requests.Timeout, requests.ConnectionError) as exc:
                raise Retryable(f"{type(exc).__name__}")
            except requests.RequestException as exc:
                raise ScrapeError(f"{type(exc).__name__}: {str(exc)[:150]}")
            with r:
                if r.is_redirect and r.headers.get("Location"):
                    cur = validate_url(urljoin(cur, r.headers["Location"]))
                    continue
                _check_status(r.status_code)
                buf = bytearray()
                for chunk in r.iter_content(65536):
                    buf += chunk
                    if len(buf) > MAX_RESPONSE_BYTES:
                        raise ScrapeError("Response exceeds the 5 MB size safeguard.")
                return _result(cur, r.status_code, r.headers.get("Content-Type"), bytes(buf),
                               allow_feed, r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else None)
    raise ScrapeError("Too many redirects.")


def fetch_httpx(url, timeout, allow_feed=False):
    import httpx
    cur = validate_url(url)
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=min(10, timeout)),
                      follow_redirects=False, headers={"User-Agent": USER_AGENT}) as c:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                with c.stream("GET", cur) as r:
                    if r.is_redirect and r.headers.get("location"):
                        cur = validate_url(urljoin(cur, r.headers["location"]))
                        continue
                    _check_status(r.status_code)
                    buf = bytearray()
                    for chunk in r.iter_bytes(65536):
                        buf += chunk
                        if len(buf) > MAX_RESPONSE_BYTES:
                            raise ScrapeError("Response exceeds the 5 MB size safeguard.")
                    return _result(cur, r.status_code, r.headers.get("content-type"), bytes(buf), allow_feed)
            except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as exc:
                raise Retryable(type(exc).__name__)
            except httpx.HTTPError as exc:
                raise ScrapeError(f"{type(exc).__name__}: {str(exc)[:150]}")
    raise ScrapeError("Too many redirects.")


def fetch_aiohttp(url, timeout, allow_feed=False):
    import aiohttp
    first = validate_url(url)

    async def run():
        cur = first
        t = aiohttp.ClientTimeout(total=timeout, connect=min(10, timeout))
        async with aiohttp.ClientSession(timeout=t, headers={"User-Agent": USER_AGENT}) as s:
            for _ in range(MAX_REDIRECTS + 1):
                async with s.get(cur, allow_redirects=False) as r:
                    if r.status in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                        cur = await asyncio.to_thread(validate_url, urljoin(cur, r.headers["Location"]))
                        continue
                    _check_status(r.status)
                    buf = bytearray()
                    async for chunk in r.content.iter_chunked(65536):
                        buf += chunk
                        if len(buf) > MAX_RESPONSE_BYTES:
                            raise ScrapeError("Response exceeds the 5 MB size safeguard.")
                    return _result(cur, r.status, r.headers.get("Content-Type"), bytes(buf), allow_feed, r.charset)
            raise ScrapeError("Too many redirects.")

    def in_thread():  # own event loop; never touches the engine's loop
        try:
            return asyncio.run(run())
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as exc:
            raise Retryable(type(exc).__name__)
        except aiohttp.ClientError as exc:
            raise ScrapeError(f"{type(exc).__name__}: {str(exc)[:150]}")

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(in_thread).result()


# ───────────────────────── stdlib HTML parsing (Requests/HTTPX/AIOHTTP) ─────────────────────────

class _Basic(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "head"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.depth_skip, self.in_title = base, 0, False
        self.title, self.parts, self.links, self.images, self.meta = "", [], [], [], {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag in self.SKIP and tag != "head":
            self.depth_skip += 1
        if tag == "a" and a.get("href"):
            self.links.append(urljoin(self.base, a["href"]))
        elif tag == "img" and a.get("src"):
            self.images.append(urljoin(self.base, a["src"]))
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"])

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP and tag != "head" and self.depth_skip:
            self.depth_skip -= 1

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.depth_skip and data.strip():
            self.parts.append(data.strip())


def basic_parse(html, base_url):
    p = _Basic(base_url)
    p.feed(html)
    return {
        "title": p.title.strip() or None, "text": "\n".join(p.parts),
        "links": list(dict.fromkeys(p.links)), "images": list(dict.fromkeys(p.images)),
        "metadata": metadata_from(p.meta),
    }


def metadata_from(meta):
    """meta: lower-cased name/property -> content. Only returns values that exist."""
    pick = lambda *k: next((meta[x] for x in k if meta.get(x)), None)
    out = {
        "description": pick("description", "og:description"),
        "author": pick("author", "article:author"),
        "published_date": pick("article:published_time", "date", "pubdate"),
        "keywords": pick("keywords"),
    }
    return {k: v for k, v in out.items() if v}


# ───────────────────────── truncation + saving ─────────────────────────

def apply_text_limit(text, max_chars):
    text = text or ""
    original = len(text)
    cut = text[:max_chars]
    return {"text": cut, "character_count": len(cut), "original_character_count": original,
            "max_characters": max_chars, "truncated": original > max_chars}


def save_result(out, raw_html, full_text):
    """Save UNTRUNCATED content into the existing download root. Returns saved_file dict."""
    from app.aqi.exporter import _open_unique, _part, resolve_dir
    try:
        host = urlsplit(out["final_url"] or out["url"]).hostname or "unknown"
        folder = resolve_dir("")
        base = f"web_scraper_{_part(host)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        fh, path = _open_unique(folder, base, "txt")
        try:
            with fh:
                fh.write(f"URL: {out['url']}\nFinal URL: {out['final_url']}\n"
                         f"Technique: {out['technique']}\nStatus Code: {out['status_code']}\n"
                         f"Title: {out['title']}\n\n{'=' * 60}\nEXTRACTED TEXT (full)\n{'=' * 60}\n{full_text or ''}\n")
                if raw_html:
                    fh.write(f"\n{'=' * 60}\nSOURCE HTML\n{'=' * 60}\n{raw_html}\n")
        except Exception:
            try:
                path.unlink()
            except OSError:
                pass
            raise
        return {"saved": True, "filename": path.name, "path": f"download/{path.name}", "error": None}
    except Exception as exc:  # noqa: BLE001
        return {"saved": False, "filename": None, "path": None, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}