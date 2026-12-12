# app/scraper/techniques.py

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

from app.scraper.core import (
    MAX_RESPONSE_BYTES, Retryable, ScrapeError, basic_parse, fetch_aiohttp, fetch_httpx,
    fetch_requests, metadata_from, validate_url, with_retries,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


def _page(**kw):
    base = {"final_url": None, "status_code": None, "content_type": None, "title": None, "text": "",
            "html": None, "raw_html": None, "metadata": {}, "links": [], "images": [],
            "retrieved_by": None, "feed": None}
    base.update(kw)
    return base


def _get(fetcher, url, timeout, retries, allow_feed=False):
    """Fetch through a validated fetcher; retries applied here only (one layer)."""
    return with_retries(lambda: fetcher(url, timeout, allow_feed), retries)


def _squash(text):
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text or "")).strip()


# ── 1-3: HTTP retrieval ──
def _http_tech(name, fetcher):
    def run(url, timeout, retries):
        r = _get(fetcher, url, timeout, retries)
        parsed = basic_parse(r["text"], r["final_url"])
        return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                     title=parsed["title"], text=parsed["text"], html=r["text"], raw_html=r["text"],
                     metadata=parsed["metadata"], links=parsed["links"], images=parsed["images"],
                     retrieved_by=name)
    return run


# ── 4, 7: BeautifulSoup / HTML5Lib ──
def _soup_tech(parser):
    def run(url, timeout, retries):
        from bs4 import BeautifulSoup
        r = _get(fetch_requests, url, timeout, retries)
        soup = BeautifulSoup(r["text"], parser)
        title = soup.title.get_text(strip=True) if soup.title else None
        meta = {}
        for m in soup.find_all("meta"):
            key = (m.get("name") or m.get("property") or "").lower()
            if key and m.get("content"):
                meta.setdefault(key, m["content"])
        links = [urljoin(r["final_url"], a["href"]) for a in soup.find_all("a", href=True)]
        images = [urljoin(r["final_url"], i["src"]) for i in soup.find_all("img", src=True)]
        for t in soup(["script", "style", "noscript", "template"]):
            t.decompose()
        return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                     title=title, text=soup.get_text("\n", strip=True), raw_html=r["text"],
                     metadata=metadata_from(meta), links=list(dict.fromkeys(links)),
                     images=list(dict.fromkeys(images)), retrieved_by="requests")
    return run


# ── 5, 8, 9, 10: article extractors ──
def newspaper_tech(url, timeout, retries):
    from newspaper import Article
    r = _get(fetch_requests, url, timeout, retries)
    art = Article(r["final_url"])
    art.download(input_html=r["text"])
    art.parse()
    if not (art.text or "").strip():
        raise ScrapeError("Newspaper3k could not extract article text from this page.")
    meta = {"description": art.meta_description or None,
            "author": ", ".join(art.authors) or None,
            "published_date": art.publish_date.isoformat() if art.publish_date else None}
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=art.title or None, text=art.text, raw_html=r["text"],
                 metadata={k: v for k, v in meta.items() if v}, images=list(art.images or []),
                 retrieved_by="requests")


def trafilatura_tech(url, timeout, retries):
    import trafilatura
    r = _get(fetch_requests, url, timeout, retries)
    text = trafilatura.extract(r["text"], url=r["final_url"], include_links=True,
                               include_tables=True, output_format="txt")
    if not (text or "").strip():
        raise ScrapeError("Trafilatura could not extract main content from this page.")
    md = trafilatura.extract_metadata(r["text"], default_url=r["final_url"])
    meta = {"description": getattr(md, "description", None), "author": getattr(md, "author", None),
            "published_date": getattr(md, "date", None)} if md else {}
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=getattr(md, "title", None) if md else None, text=text, raw_html=r["text"],
                 metadata={k: v for k, v in meta.items() if v}, retrieved_by="requests")


def readability_tech(url, timeout, retries):
    from readability import Document
    r = _get(fetch_requests, url, timeout, retries)
    doc = Document(r["text"])
    parsed = basic_parse(doc.summary(), r["final_url"])
    if not parsed["text"].strip():
        raise ScrapeError("Readability could not extract readable content from this page.")
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=doc.title() or None, text=parsed["text"], raw_html=r["text"],
                 links=parsed["links"], images=parsed["images"], retrieved_by="requests")


def goose3_tech(url, timeout, retries):
    from goose3 import Goose
    r = _get(fetch_requests, url, timeout, retries)
    with Goose({"http_timeout": timeout, "browser_user_agent": "Mozilla/5.0"}) as g:
        art = g.extract(url=r["final_url"], raw_html=r["text"])
    if not (art.cleaned_text or "").strip():
        raise ScrapeError("Goose3 could not extract article text from this page.")
    pd = art.publish_date
    meta = {"description": art.meta_description or None, "author": ", ".join(art.authors or []) or None,
            "published_date": pd if isinstance(pd, str) else (pd.isoformat() if pd else None)}
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=art.title or None, text=art.cleaned_text, raw_html=r["text"],
                 metadata={k: v for k, v in meta.items() if v}, links=list(art.links or []),
                 images=[art.top_image.src] if getattr(art, "top_image", None) and art.top_image.src else [],
                 retrieved_by="requests")


# ── 6: LXML HTML Cleaner (cleans fetched HTML; retrieval via the safe requests layer) ──
def lxml_tech(url, timeout, retries):
    from lxml import html as lh
    from lxml_html_clean import Cleaner
    r = _get(fetch_requests, url, timeout, retries)
    tree = lh.fromstring(r["body"])
    tree.make_links_absolute(r["final_url"], resolve_base_href=True)
    title = tree.xpath("string(//title)").strip() or None
    links = list(dict.fromkeys(tree.xpath("//a/@href")))
    images = list(dict.fromkeys(tree.xpath("//img/@src")))
    meta = {(m.get("name") or m.get("property") or "").lower(): m.get("content")
            for m in tree.xpath("//meta[@content]")}
    cleaner = Cleaner(scripts=True, javascript=True, style=True, comments=True, forms=True,
                      embedded=True, frames=True, meta=False, page_structure=False)
    cleaned = cleaner.clean_html(tree)
    cleaned_html = lh.tostring(cleaned, encoding="unicode")
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=title, text=_squash(cleaned.text_content()), html=cleaned_html, raw_html=r["text"],
                 metadata=metadata_from(meta), links=links, images=images, retrieved_by="requests")


# ── 11: Feedparser ──
def feedparser_tech(url, timeout, retries):
    import feedparser
    r = _get(fetch_requests, url, timeout, retries, allow_feed=True)
    feed = feedparser.parse(r["body"])
    if not feed.get("version") or (feed.bozo and not feed.entries):
        raise ScrapeError("The URL did not return a valid RSS/Atom feed.")
    entries = [{
        "title": e.get("title"), "link": e.get("link"), "author": e.get("author"),
        "published": e.get("published") or e.get("updated"),
        "summary": basic_parse(e.get("summary") or "", r["final_url"])["text"] or None,
    } for e in feed.entries]
    text = "\n\n".join("\n".join(x for x in (e["title"], e["summary"], e["link"]) if x) for e in entries)
    f = feed.feed
    meta = {"description": f.get("subtitle") or f.get("description"), "author": f.get("author")}
    return _page(final_url=r["final_url"], status_code=r["status_code"], content_type=r["content_type"],
                 title=f.get("title"), text=text, raw_html=r["text"],
                 metadata={k: v for k, v in meta.items() if v},
                 links=[e["link"] for e in entries if e["link"]], retrieved_by="requests",
                 feed={"version": feed.version, "entry_count": len(entries), "entries": entries})


# ── 12: Scrapy (isolated short-lived subprocess, killed on timeout) ──
def scrapy_tech(url, timeout, retries):
    validate_url(url)
    total = timeout * (retries + 1) + 15
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "app.scraper.scrapy_runner", url, str(timeout), str(retries)],
            cwd=str(BACKEND_DIR), capture_output=True, text=True, timeout=total, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise ScrapeError(f"Scrapy crawl exceeded {total}s and was terminated.")
    line = next((l for l in reversed(proc.stdout.splitlines()) if l.startswith("__RESULT__")), None)
    if not line:
        raise ScrapeError(f"Scrapy produced no result. {proc.stderr.strip()[-200:]}")
    res = json.loads(line[len("__RESULT__"):])
    if res.get("error"):
        raise ScrapeError(f"Scrapy: {res['error']}")
    return _page(**res["page"], retrieved_by="scrapy")


# ── 13: Selenium ──
def selenium_tech(url, timeout, retries):
    from selenium import webdriver
    from selenium.common.exceptions import TimeoutException, WebDriverException
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By

    validate_url(url)

    def attempt():
        opts = Options()
        opts.add_argument("--headless=new")
        opts.add_argument("--disable-gpu")
        driver = None
        try:
            driver = webdriver.Chrome(options=opts)
            driver.set_page_load_timeout(timeout)
            driver.set_script_timeout(timeout)
            driver.get(url)
            final = driver.current_url
            validate_url(final)                      # re-check after redirects
            html = driver.page_source or ""
            if len(html.encode("utf-8", "ignore")) > MAX_RESPONSE_BYTES:
                raise ScrapeError("Rendered page exceeds the 5 MB size safeguard.")
            meta = {}
            for m in driver.find_elements(By.CSS_SELECTOR, "meta[content]"):
                key = (m.get_attribute("name") or m.get_attribute("property") or "").lower()
                if key:
                    meta.setdefault(key, m.get_attribute("content"))
            links = [e.get_attribute("href") for e in driver.find_elements(By.TAG_NAME, "a")]
            images = [e.get_attribute("src") for e in driver.find_elements(By.TAG_NAME, "img")]
            return _page(final_url=final, title=driver.title or None,
                         text=driver.find_element(By.TAG_NAME, "body").text, html=html, raw_html=html,
                         metadata=metadata_from(meta), links=list(dict.fromkeys(l for l in links if l)),
                         images=list(dict.fromkeys(i for i in images if i)), retrieved_by="selenium")
        except TimeoutException:
            raise Retryable("page load timed out")
        except WebDriverException as exc:
            msg = (exc.msg or str(exc)).splitlines()[0][:200]
            if any(c in msg for c in ("ERR_CONNECTION", "ERR_TIMED_OUT", "ERR_NETWORK", "ERR_EMPTY_RESPONSE")):
                raise Retryable(msg)
            raise ScrapeError(f"Selenium: {msg}")
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:  # noqa: BLE001
                    pass

    return with_retries(attempt, retries)


# key: (label, function, required import names, pip name)
TECHNIQUES = {
    "requests":        ("Requests",          _http_tech("requests", fetch_requests), ["requests"], "requests"),
    "httpx":           ("HTTPX",             _http_tech("httpx", fetch_httpx), ["httpx"], "httpx"),
    "aiohttp":         ("AIOHTTP",           _http_tech("aiohttp", fetch_aiohttp), ["aiohttp"], "aiohttp"),
    "beautifulsoup":   ("BeautifulSoup",     _soup_tech("html.parser"), ["bs4"], "beautifulsoup4"),
    "newspaper3k":     ("Newspaper3k",       newspaper_tech, ["newspaper"], "newspaper3k"),
    "lxml_html_clean": ("LXML HTML Cleaner", lxml_tech, ["lxml", "lxml_html_clean"], "lxml_html_clean"),
    "html5lib":        ("HTML5Lib",          _soup_tech("html5lib"), ["bs4", "html5lib"], "html5lib"),
    "trafilatura":     ("Trafilatura",       trafilatura_tech, ["trafilatura"], "trafilatura"),
    "readability":     ("Readability",       readability_tech, ["readability"], "readability-lxml"),
    "goose3":          ("Goose3",            goose3_tech, ["goose3"], "goose3"),
    "feedparser":      ("Feedparser",        feedparser_tech, ["feedparser"], "feedparser"),
    "scrapy":          ("Scrapy",            scrapy_tech, ["scrapy"], "scrapy"),
    "selenium":        ("Selenium",          selenium_tech, ["selenium"], "selenium"),
}


def run_technique(key, url, timeout, retries):
    if key not in TECHNIQUES:
        raise ScrapeError(f"Unsupported scraping technique '{key}'.")
    label, fn, modules, pip_name = TECHNIQUES[key]
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if missing:
        raise ScrapeError(f"{label} is unavailable: package '{pip_name}' is not installed (pip install {pip_name}).")
    return fn(url, timeout, retries)