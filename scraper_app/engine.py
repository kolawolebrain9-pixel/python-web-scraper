"""Core scraping engine: HTTP fetching, robots.txt, CSS extraction, pagination, and auto-extract."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

DEFAULT_USER_AGENT = "ScrapeCraftBot/1.0 (+https://github.com/kolawolebrain9-pixel/python-web-scraper)"


@dataclass
class ScrapeConfig:
    url: str
    item_selector: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    next_page_selector: str = ""
    max_pages: int = 1
    delay_seconds: float = 0.5
    timeout: float = 15.0
    respect_robots: bool = True
    user_agent: str = DEFAULT_USER_AGENT
    headers: dict[str, str] = field(default_factory=dict)


def validate_url(url: str) -> str:
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https:// and include a valid host.")
    return clean


def _check_robots(url: str, user_agent: str, timeout: float = 5.0) -> bool:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        resp = requests.get(
            robots_url,
            headers={"User-Agent": user_agent},
            timeout=min(timeout, 5.0),
        )
        if resp.status_code >= 400:
            return True
        rp.parse(resp.text.splitlines())
        return rp.can_fetch(user_agent, url)
    except requests.RequestException:
        # If robots.txt cannot be reached, allow by default rather than failing hard.
        return True


def _extract_by_rule(root: Any, rule: str, base_url: str) -> str:
    """Extract text or an attribute using `css_selector` or `css_selector@attr`."""
    rule = rule.strip()
    if not rule:
        return ""

    attr: str | None = None
    selector = rule
    if "@" in rule:
        selector, attr = rule.rsplit("@", 1)
        selector = selector.strip()
        attr = attr.strip()

    target = root.select_one(selector) if selector else root
    if target is None:
        return ""

    if attr:
        val = target.get(attr, "")
        if isinstance(val, list):
            val = " ".join(str(v) for v in val)
        val = str(val).strip()
        if attr in ("href", "src", "action", "poster") and val:
            val = urljoin(base_url, val)
        return val

    return " ".join(target.get_text(" ", strip=True).split())


def _extract_auto_data(soup: BeautifulSoup, page_url: str) -> dict[str, Any]:
    parsed_page = urlparse(page_url)

    # Metadata
    title = soup.title.get_text(strip=True) if soup.title else ""
    meta_desc = ""
    og: dict[str, str] = {}
    for meta in soup.find_all("meta"):
        name = (meta.get("name") or "").lower()
        prop = (meta.get("property") or "").lower()
        content = (meta.get("content") or "").strip()
        if name == "description" and content and not meta_desc:
            meta_desc = content
        if prop.startswith("og:") and content:
            og[prop] = content

    canonical_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    canonical = urljoin(page_url, canonical_tag["href"]) if canonical_tag and canonical_tag.get("href") else ""

    # Headings
    headings = [
        {"level": tag.name, "text": " ".join(tag.get_text(" ", strip=True).split())}
        for tag in soup.find_all(["h1", "h2", "h3"])
        if tag.get_text(strip=True)
    ]

    # Links
    seen_links: set[str] = set()
    links: list[dict[str, Any]] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(page_url, a["href"].strip())
        p = urlparse(href)
        if p.scheme not in ("http", "https") or href in seen_links:
            continue
        seen_links.add(href)
        links.append(
            {
                "text": " ".join(a.get_text(" ", strip=True).split()),
                "url": href,
                "internal": p.netloc == parsed_page.netloc,
            }
        )

    # Images
    seen_imgs: set[str] = set()
    images: list[dict[str, str]] = []
    for img in soup.find_all("img", src=True):
        src = urljoin(page_url, img["src"].strip())
        if src in seen_imgs:
            continue
        seen_imgs.add(src)
        images.append(
            {
                "src": src,
                "alt": (img.get("alt") or "").strip(),
            }
        )

    # Tables
    tables: list[dict[str, Any]] = []
    for idx, table in enumerate(soup.find_all("table"), start=1):
        headers = [
            " ".join(th.get_text(" ", strip=True).split())
            for th in table.find_all("th")
        ]
        rows: list[list[str]] = []
        for tr in table.find_all("tr"):
            cells = [
                " ".join(td.get_text(" ", strip=True).split())
                for td in tr.find_all("td")
            ]
            if cells:
                rows.append(cells)
        if headers or rows:
            tables.append({"index": idx, "headers": headers, "rows": rows})

    # Clean readable text
    text_soup = BeautifulSoup(str(soup), "html.parser")
    for tag in text_soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    paragraphs = [
        " ".join(p.get_text(" ", strip=True).split())
        for p in text_soup.find_all("p")
        if p.get_text(strip=True)
    ]
    text_preview = "\n\n".join(paragraphs)[:6000]
    if not text_preview:
        text_preview = " ".join(text_soup.get_text(" ", strip=True).split())[:6000]

    return {
        "metadata": {
            "title": title,
            "description": meta_desc,
            "canonical": canonical,
            "open_graph": og,
        },
        "headings": headings,
        "links": links,
        "images": images,
        "tables": tables,
        "text_preview": text_preview,
    }


def run_scrape(config: ScrapeConfig) -> dict[str, Any]:
    """Execute a single-page or paginated scrape and return structured results."""
    start_url = validate_url(config.url)
    max_pages = max(1, min(int(config.max_pages), 50))
    delay = max(0.0, float(config.delay_seconds))

    session = requests.Session()
    req_headers = {"User-Agent": config.user_agent or DEFAULT_USER_AGENT}
    req_headers.update(config.headers)

    visited: set[str] = set()
    current_url: str | None = start_url
    pages_summary: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    all_links: list[dict[str, Any]] = []
    all_images: list[dict[str, str]] = []
    all_tables: list[dict[str, Any]] = []
    all_headings: list[dict[str, str]] = []
    first_metadata: dict[str, Any] = {}
    first_text_preview = ""
    warnings: list[str] = []

    started = time.perf_counter()

    for page_num in range(1, max_pages + 1):
        if not current_url or current_url in visited:
            break
        visited.add(current_url)

        if config.respect_robots and not _check_robots(
            current_url, req_headers["User-Agent"], timeout=config.timeout
        ):
            msg = f"Blocked by robots.txt: {current_url}"
            if page_num == 1:
                raise PermissionError(msg)
            warnings.append(msg)
            break

        if page_num > 1 and delay > 0:
            time.sleep(delay)

        t0 = time.perf_counter()
        resp = session.get(current_url, headers=req_headers, timeout=config.timeout)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        auto = _extract_auto_data(soup, resp.url)

        if page_num == 1:
            first_metadata = auto["metadata"]
            first_text_preview = auto["text_preview"]

        all_headings.extend(auto["headings"])
        all_links.extend(auto["links"])
        all_images.extend(auto["images"])
        all_tables.extend(auto["tables"])

        # Custom selector extraction
        page_record_count = 0
        if config.fields:
            if config.item_selector.strip():
                containers = soup.select(config.item_selector.strip())
                for item in containers:
                    row: dict[str, Any] = {"_page": page_num, "_source_url": resp.url}
                    for field_name, rule in config.fields.items():
                        row[field_name] = _extract_by_rule(item, rule, resp.url)
                    if any(v for k, v in row.items() if not k.startswith("_")):
                        records.append(row)
                        page_record_count += 1
            else:
                row = {"_page": page_num, "_source_url": resp.url}
                for field_name, rule in config.fields.items():
                    row[field_name] = _extract_by_rule(soup, rule, resp.url)
                records.append(row)
                page_record_count = 1
        elif config.item_selector.strip():
            for item in soup.select(config.item_selector.strip()):
                text = " ".join(item.get_text(" ", strip=True).split())
                if text:
                    records.append({"_page": page_num, "_source_url": resp.url, "text": text})
                    page_record_count += 1

        pages_summary.append(
            {
                "page": page_num,
                "url": resp.url,
                "status_code": resp.status_code,
                "elapsed_ms": elapsed_ms,
                "records_extracted": page_record_count,
                "links_found": len(auto["links"]),
                "images_found": len(auto["images"]),
                "tables_found": len(auto["tables"]),
            }
        )

        # Follow pagination link if configured
        next_url: str | None = None
        if config.next_page_selector.strip() and page_num < max_pages:
            nxt_el = soup.select_one(config.next_page_selector.strip())
            if nxt_el and nxt_el.get("href"):
                candidate = urljoin(resp.url, nxt_el["href"].strip())
                if candidate not in visited:
                    next_url = candidate
        current_url = next_url

    # Deduplicate links & images across pages
    dedup_links = list({l["url"]: l for l in all_links}.values())
    dedup_images = list({i["src"]: i for i in all_images}.values())

    total_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "url": start_url,
        "pages_scraped": len(pages_summary),
        "total_elapsed_ms": total_ms,
        "pages": pages_summary,
        "metadata": first_metadata,
        "records": records,
        "headings": all_headings,
        "links": dedup_links,
        "images": dedup_images,
        "tables": all_tables,
        "text_preview": first_text_preview,
        "warnings": warnings,
    }
