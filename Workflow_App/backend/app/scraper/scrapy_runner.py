# app/scraper/scrapy_runner.py
# python -m app.scraper.scrapy_runner <url> <timeout> <retries>
# Prints one line: __RESULT__{"page": {...}} or {"error": "..."}

import json
import sys

import scrapy
from scrapy.crawler import CrawlerProcess
from scrapy.exceptions import IgnoreRequest

from app.scraper.core import (
    HTML_TYPES, MAX_RESPONSE_BYTES, Retryable, ScrapeError, metadata_from, validate_url,
)

OUT = {}


class SafeMiddleware:
    """Validates every outgoing request, including redirects and robots.txt."""

    def process_request(self, request, spider):
        try:
            validate_url(request.url)
        except (ScrapeError, Retryable) as exc:
            raise IgnoreRequest(str(exc))


class OneShot(scrapy.Spider):
    name = "workflow_one_shot"

    def __init__(self, url, **kw):
        super().__init__(**kw)
        self.start_urls = [url]

    def parse(self, response):
        ctype = (response.headers.get("Content-Type", b"").decode("latin-1").split(";")[0] or "").strip().lower()
        if response.status >= 400:
            OUT["error"] = f"HTTP {response.status}"
            return
        if ctype and ctype not in HTML_TYPES:
            OUT["error"] = f"Unsupported content type: {ctype}."
            return
        text = "\n".join(
            t.strip() for t in response.xpath(
                "//body//text()[not(ancestor::script) and not(ancestor::style) and not(ancestor::noscript)]"
            ).getall() if t.strip()
        )
        meta = {}
        for m in response.xpath("//meta[@content]"):
            key = (m.attrib.get("name") or m.attrib.get("property") or "").lower()
            if key:
                meta.setdefault(key, m.attrib["content"])
        OUT["page"] = {
            "final_url": response.url, "status_code": response.status, "content_type": ctype or None,
            "title": (response.css("title::text").get() or "").strip() or None,
            "text": text, "html": response.text, "raw_html": response.text,
            "metadata": metadata_from(meta),
            "links": list(dict.fromkeys(response.urljoin(h) for h in response.css("a::attr(href)").getall())),
            "images": list(dict.fromkeys(response.urljoin(s) for s in response.css("img::attr(src)").getall())),
        }

    def errback(self, failure):
        OUT["error"] = f"{failure.type.__name__}: {str(failure.value)[:200]}"

    def start_requests(self):
        yield scrapy.Request(self.start_urls[0], callback=self.parse, errback=self.errback)


def main():
    url, timeout, retries = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    process = CrawlerProcess(settings={
        "LOG_ENABLED": False, "TELNETCONSOLE_ENABLED": False,
        "USER_AGENT": "Mozilla/5.0 (compatible; WorkflowScraper/1.0)",
        "ROBOTSTXT_OBEY": True,
        "RETRY_ENABLED": True, "RETRY_TIMES": retries,        # Scrapy's own retry layer (the only one used)
        "DOWNLOAD_TIMEOUT": timeout, "CLOSESPIDER_TIMEOUT": timeout * (retries + 1) + 5,
        "DOWNLOAD_MAXSIZE": MAX_RESPONSE_BYTES, "DOWNLOAD_WARNSIZE": 0,
        "REDIRECT_MAX_TIMES": 5, "HTTPERROR_ALLOW_ALL": True,
        "DOWNLOADER_MIDDLEWARES": {"app.scraper.scrapy_runner.SafeMiddleware": 1},
    })
    process.crawl(OneShot, url=url)
    process.start()
    if "page" not in OUT and "error" not in OUT:
        OUT["error"] = "no response received (blocked by robots.txt, timeout or size limit)."
    print("__RESULT__" + json.dumps(OUT, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()