"""Core extraction engine: smart list detection, Trafilatura article reader, CSS rules, pagination & visual picker."""

from __future__ import annotations

import importlib.util
import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
import trafilatura
from bs4 import BeautifulSoup, Tag

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 HarvestLab/2.0"
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PRICE_RE = re.compile(r"(?:[$€£₦¥₹]|USD|EUR|GBP|NGN)\s*\d[\d,.]*(?:\.\d{1,2})?", re.IGNORECASE)
SOCIAL_DOMAINS = (
    "github.com", "twitter.com", "x.com", "linkedin.com", "instagram.com",
    "youtube.com", "facebook.com", "tiktok.com", "discord.gg",
)
AUTO_NEXT_SELECTORS = (
    'link[rel="next"]',
    'a[rel="next"]',
    "li.next a",
    ".pagination .next a",
    "a.next-page",
    "a.next",
)


@dataclass
class ScrapeConfig:
    url: str
    mode: str = "auto"  # auto | article | custom
    item_selector: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    next_page_selector: str = ""
    auto_paginate: bool = False
    max_pages: int = 1
    delay_seconds: float = 0.4
    timeout: float = 15.0
    respect_robots: bool = True
    render_js: bool = False
    user_agent: str = DEFAULT_USER_AGENT
    headers: dict[str, str] = field(default_factory=dict)


def playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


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
        return True


def _fetch_html(
    session: requests.Session,
    url: str,
    headers: dict[str, str],
    timeout: float,
    render_js: bool,
) -> tuple[str, str, int, float]:
    t0 = time.perf_counter()
    if render_js:
        if not playwright_available():
            raise RuntimeError(
                "JS rendering requires Playwright. Install it with: pip install playwright && playwright install chromium"
            )
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=headers.get("User-Agent", DEFAULT_USER_AGENT))
            resp = page.goto(url, wait_until="networkidle", timeout=int(timeout * 1000))
            html_text = page.content()
            final_url = page.url
            status = resp.status if resp else 200
            browser.close()
        return html_text, final_url, status, round((time.perf_counter() - t0) * 1000, 1)

    resp = session.get(url, headers=headers, timeout=timeout)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    resp.raise_for_status()
    return resp.text, resp.url, resp.status_code, elapsed_ms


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


def _element_signature(el: Tag) -> str:
    classes = sorted(c for c in (el.get("class") or []) if not c.startswith(("active", "selected", "first", "last")))
    cls_part = ".".join(classes[:3])
    return f"{el.name}.{cls_part}" if cls_part else el.name


def discover_repeating_lists(soup: BeautifulSoup, page_url: str, max_lists: int = 4) -> list[dict[str, Any]]:
    """Automatically detect repeating card/article/row lists on a page with zero CSS configuration."""
    candidates: list[tuple[float, str, list[Tag]]] = []
    seen_sigs: set[str] = set()

    for parent in soup.find_all(["main", "section", "div", "ul", "ol", "tbody"]):
        # Skip nav/header/footer containers so we don't surface menu bars as product lists
        if parent.find_parent(["nav", "header", "footer"]):
            continue
        p_classes = " ".join(parent.get("class") or []).lower()
        if any(skip in p_classes for skip in ("nav", "menu", "breadcrumb", "footer", "header")):
            continue

        direct_tags = [c for c in parent.children if isinstance(c, Tag) and c.name not in ("script", "style", "br", "hr")]
        if len(direct_tags) < 3:
            continue

        sig_counts = Counter(_element_signature(t) for t in direct_tags)
        top_sig, count = sig_counts.most_common(1)[0]
        if count < 3:
            continue

        # Build a clean CSS selector for this repeating group
        p_id = parent.get("id")
        if p_id:
            group_sel = f"#{p_id} > {top_sig}"
        elif parent.get("class"):
            group_sel = f"{parent.name}.{'.'.join(parent.get('class')[:2])} > {top_sig}"
        else:
            group_sel = top_sig

        if group_sel in seen_sigs:
            continue

        group_els = [t for t in direct_tags if _element_signature(t) == top_sig]
        rich_count = sum(1 for el in group_els if len(el.get_text(" ", strip=True)) >= 8)
        if rich_count < 3:
            continue

        # Score by richness (links, headings, images, prices, text length)
        has_links = sum(1 for el in group_els if el.find("a", href=True))
        has_imgs = sum(1 for el in group_els if el.find("img", src=True))
        has_headings = sum(1 for el in group_els if el.find(["h1", "h2", "h3", "h4"]))
        avg_len = sum(len(el.get_text(" ", strip=True)) for el in group_els) / len(group_els)
        if avg_len < 10 or avg_len > 1500:
            continue

        score = count * 2.0 + has_links * 1.5 + has_headings * 2.0 + has_imgs * 1.2
        seen_sigs.add(group_sel)
        candidates.append((score, group_sel, group_els))

    candidates.sort(key=lambda x: x[0], reverse=True)

    discovered: list[dict[str, Any]] = []
    for _score, selector, els in candidates[:max_lists]:
        items: list[dict[str, Any]] = []
        for el in els[:100]:
            h_el = el.find(["h1", "h2", "h3", "h4"])
            a_el = el.find("a", href=True)
            img_el = el.find("img", src=True)

            title = ""
            if h_el:
                title = " ".join(h_el.get_text(" ", strip=True).split())
                if not title and a_el and a_el.get("title"):
                    title = str(a_el["title"]).strip()
            if not title and a_el:
                title = (a_el.get("title") or " ".join(a_el.get_text(" ", strip=True).split())).strip()
            if not title:
                title = " ".join(el.get_text(" ", strip=True).split())[:120]

            full_text = " ".join(el.get_text(" ", strip=True).split())
            price_m = PRICE_RE.search(full_text)
            price = price_m.group(0) if price_m else ""
            link = urljoin(page_url, a_el["href"].strip()) if a_el and a_el.get("href") else ""
            image = urljoin(page_url, img_el["src"].strip()) if img_el and img_el.get("src") else ""

            row: dict[str, Any] = {"title": title}
            if price:
                row["price"] = price
            if link:
                row["link"] = link
            if image:
                row["image"] = image
            if not price and len(full_text) > len(title) + 8:
                row["summary"] = full_text[:220]
            items.append(row)

        if items:
            discovered.append(
                {
                    "selector": selector,
                    "count": len(items),
                    "items": items,
                }
            )
    return discovered


def extract_clean_article(html_text: str, page_url: str, soup: BeautifulSoup) -> dict[str, Any]:
    """Use Trafilatura for noise-free article extraction with clean metadata fallback."""
    bare = trafilatura.bare_extraction(html_text, url=page_url, include_links=True, with_metadata=True)
    md_text = trafilatura.extract(
        html_text,
        url=page_url,
        output_format="markdown",
        include_links=True,
        include_tables=True,
    ) or ""

    plain_text = ""
    title = ""
    author = ""
    date = ""
    sitename = ""

    if bare:
        if isinstance(bare, dict):
            plain_text = bare.get("text") or ""
            title = bare.get("title") or ""
            author = bare.get("author") or ""
            date = bare.get("date") or ""
            sitename = bare.get("sitename") or ""
        else:
            plain_text = getattr(bare, "text", "") or ""
            title = getattr(bare, "title", "") or ""
            author = getattr(bare, "author", "") or ""
            date = getattr(bare, "date", "") or ""
            sitename = getattr(bare, "sitename", "") or ""

    if not plain_text:
        clean_soup = BeautifulSoup(html_text, "html.parser")
        for tag in clean_soup(["script", "style", "noscript", "svg", "nav", "footer"]):
            tag.decompose()
        paras = [
            " ".join(p.get_text(" ", strip=True).split())
            for p in clean_soup.find_all("p")
            if len(p.get_text(strip=True)) > 20
        ]
        plain_text = "\n\n".join(paras)
        if not md_text:
            md_text = plain_text

    if not title and soup.title:
        title = soup.title.get_text(strip=True)

    words = len(plain_text.split())
    return {
        "title": title,
        "author": author,
        "date": date,
        "sitename": sitename,
        "word_count": words,
        "reading_minutes": max(1, round(words / 220)) if words else 0,
        "text": plain_text[:15000],
        "markdown": md_text[:18000],
    }


def _extract_auto_data(soup: BeautifulSoup, page_url: str) -> dict[str, Any]:
    parsed_page = urlparse(page_url)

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
    canonical = (
        urljoin(page_url, canonical_tag["href"])
        if canonical_tag and canonical_tag.get("href")
        else ""
    )

    headings = [
        {"level": tag.name, "text": " ".join(tag.get_text(" ", strip=True).split())}
        for tag in soup.find_all(["h1", "h2", "h3"])
        if tag.get_text(strip=True)
    ]

    seen_links: set[str] = set()
    links: list[dict[str, Any]] = []
    emails: set[str] = set()
    social_links: list[dict[str, str]] = []

    for a in soup.find_all("a", href=True):
        raw_href = a["href"].strip()
        if raw_href.lower().startswith("mailto:"):
            addr = raw_href[7:].split("?", 1)[0].strip()
            if addr:
                emails.add(addr.lower())
            continue
        href = urljoin(page_url, raw_href)
        p = urlparse(href)
        if p.scheme not in ("http", "https") or href in seen_links:
            continue
        seen_links.add(href)
        link_text = " ".join(a.get_text(" ", strip=True).split())
        links.append(
            {
                "text": link_text,
                "url": href,
                "internal": p.netloc == parsed_page.netloc,
            }
        )
        host = p.netloc.lower()
        if any(dom in host for dom in SOCIAL_DOMAINS):
            social_links.append({"platform": host.replace("www.", ""), "url": href})

    for match in EMAIL_RE.findall(soup.get_text(" ")):
        emails.add(match.lower())

    seen_imgs: set[str] = set()
    images: list[dict[str, str]] = []
    for img in soup.find_all("img", src=True):
        src = urljoin(page_url, img["src"].strip())
        if src in seen_imgs:
            continue
        seen_imgs.add(src)
        images.append({"src": src, "alt": (img.get("alt") or "").strip()})

    tables: list[dict[str, Any]] = []
    for idx, table in enumerate(soup.find_all("table"), start=1):
        headers = [" ".join(th.get_text(" ", strip=True).split()) for th in table.find_all("th")]
        rows: list[list[str]] = []
        for tr in table.find_all("tr"):
            cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
            if cells:
                rows.append(cells)
        if headers or rows:
            tables.append({"index": idx, "headers": headers, "rows": rows})

    json_ld: list[dict[str, Any]] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            parsed = json.loads(script.string or "")
            if isinstance(parsed, dict):
                json_ld.append(parsed)
            elif isinstance(parsed, list):
                json_ld.extend(x for x in parsed if isinstance(x, dict))
        except json.JSONDecodeError:
            pass

    return {
        "metadata": {
            "title": title,
            "description": meta_desc,
            "canonical": canonical,
            "open_graph": og,
        },
        "headings": headings,
        "links": links,
        "emails": sorted(emails),
        "social_links": social_links,
        "images": images,
        "tables": tables,
        "json_ld_count": len(json_ld),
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
    auto_lists: list[dict[str, Any]] = []
    all_links: list[dict[str, Any]] = []
    all_images: list[dict[str, str]] = []
    all_tables: list[dict[str, Any]] = []
    all_headings: list[dict[str, str]] = []
    all_emails: set[str] = set()
    all_socials: list[dict[str, str]] = []
    first_metadata: dict[str, Any] = {}
    first_article: dict[str, Any] = {}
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

        html_text, final_url, status_code, elapsed_ms = _fetch_html(
            session, current_url, req_headers, config.timeout, config.render_js
        )

        soup = BeautifulSoup(html_text, "html.parser")
        auto = _extract_auto_data(soup, final_url)

        if page_num == 1:
            first_metadata = auto["metadata"]
            first_article = extract_clean_article(html_text, final_url, soup)

        all_headings.extend(auto["headings"])
        all_links.extend(auto["links"])
        all_images.extend(auto["images"])
        all_tables.extend(auto["tables"])
        all_emails.update(auto["emails"])
        all_socials.extend(auto["social_links"])

        page_lists = discover_repeating_lists(soup, final_url)
        if page_num == 1:
            auto_lists = page_lists
        elif page_lists and auto_lists:
            # Merge items from matching selector across subsequent pages
            for lst in page_lists:
                if lst["selector"] == auto_lists[0]["selector"]:
                    auto_lists[0]["items"].extend(lst["items"])
                    auto_lists[0]["count"] = len(auto_lists[0]["items"])
                    break

        # Custom selector extraction
        page_record_count = 0
        if config.fields:
            if config.item_selector.strip():
                containers = soup.select(config.item_selector.strip())
                for item in containers:
                    row: dict[str, Any] = {"_page": page_num, "_source_url": final_url}
                    for field_name, rule in config.fields.items():
                        row[field_name] = _extract_by_rule(item, rule, final_url)
                    if any(v for k, v in row.items() if not k.startswith("_")):
                        records.append(row)
                        page_record_count += 1
            else:
                row = {"_page": page_num, "_source_url": final_url}
                for field_name, rule in config.fields.items():
                    row[field_name] = _extract_by_rule(soup, rule, final_url)
                records.append(row)
                page_record_count = 1
        elif config.item_selector.strip():
            for item in soup.select(config.item_selector.strip()):
                text = " ".join(item.get_text(" ", strip=True).split())
                if text:
                    records.append({"_page": page_num, "_source_url": final_url, "text": text})
                    page_record_count += 1

        pages_summary.append(
            {
                "page": page_num,
                "url": final_url,
                "status_code": status_code,
                "elapsed_ms": elapsed_ms,
                "records_extracted": page_record_count,
                "links_found": len(auto["links"]),
                "images_found": len(auto["images"]),
                "tables_found": len(auto["tables"]),
            }
        )

        # Follow pagination link
        next_url: str | None = None
        if page_num < max_pages:
            selectors_to_try = (
                [config.next_page_selector.strip()]
                if config.next_page_selector.strip()
                else (list(AUTO_NEXT_SELECTORS) if config.auto_paginate else [])
            )
            for nxt_sel in selectors_to_try:
                nxt_el = soup.select_one(nxt_sel)
                if nxt_el and nxt_el.get("href"):
                    candidate = urljoin(final_url, nxt_el["href"].strip())
                    if candidate not in visited:
                        next_url = candidate
                        break
        current_url = next_url

    dedup_links = list({l["url"]: l for l in all_links}.values())
    dedup_images = list({i["src"]: i for i in all_images}.values())
    dedup_socials = list({s["url"]: s for s in all_socials}.values())

    total_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "url": start_url,
        "mode": config.mode,
        "pages_scraped": len(pages_summary),
        "total_elapsed_ms": total_ms,
        "pages": pages_summary,
        "metadata": first_metadata,
        "article": first_article,
        "auto_lists": auto_lists,
        "records": records,
        "headings": all_headings,
        "links": dedup_links,
        "emails": sorted(all_emails),
        "social_links": dedup_socials,
        "images": dedup_images,
        "tables": all_tables,
        "text_preview": first_article.get("text", ""),
        "warnings": warnings,
    }


PICKER_HELPER_JS = """
<style id="harvestlab-picker-css">
  .hl-hover-outline { outline: 2px solid #0F766E !important; outline-offset: 2px !important; cursor: crosshair !important; background: rgba(15,118,110,0.08) !important; }
</style>
<script>
(() => {
  let prev = null;
  function cssPath(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'body') {
      let part = cur.tagName.toLowerCase();
      const cls = Array.from(cur.classList).filter(c => !c.startsWith('hl-')).slice(0, 2);
      if (cls.length) part += '.' + cls.map(c => CSS.escape(c)).join('.');
      parts.unshift(part);
      if (parts.length >= 3 || cur.id) break;
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  }
  function findRepeatingContainer(el) {
    let cur = el;
    while (cur && cur.parentElement && cur.tagName.toLowerCase() !== 'body') {
      const parent = cur.parentElement;
      const sig = cur.tagName + '.' + Array.from(cur.classList).filter(c => !c.startsWith('hl-')).slice(0,2).join('.');
      const siblings = Array.from(parent.children).filter(ch => {
        const s2 = ch.tagName + '.' + Array.from(ch.classList).filter(c => !c.startsWith('hl-')).slice(0,2).join('.');
        return s2 === sig;
      });
      if (siblings.length >= 3) {
        return { container: cssPath(cur), item: cur, count: siblings.length };
      }
      cur = parent;
    }
    return null;
  }
  document.addEventListener('mouseover', (e) => {
    if (prev) prev.classList.remove('hl-hover-outline');
    prev = e.target;
    if (prev && prev.classList) prev.classList.add('hl-hover-outline');
  }, true);
  document.addEventListener('click', (e) => {
    e.preventDefault();
    e.stopPropagation();
    const el = e.target;
    const selector = cssPath(el);
    const rep = findRepeatingContainer(el);
    const attrHint = el.tagName === 'A' ? selector + '@href' : (el.tagName === 'IMG' ? selector + '@src' : selector);
    window.parent.postMessage({
      type: 'harvestlab-pick',
      selector: attrHint,
      rawSelector: selector,
      containerSelector: rep ? rep.container : '',
      containerCount: rep ? rep.count : 0,
      sampleText: (el.innerText || el.getAttribute('alt') || '').trim().slice(0, 100)
    }, '*');
  }, true);
})();
</script>
"""


def fetch_picker_preview(url: str, timeout: float = 15.0) -> str:
    """Fetch and sanitize a webpage so users can click elements in an iframe to generate CSS selectors."""
    clean_url = validate_url(url)
    resp = requests.get(clean_url, headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=timeout)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    # Strip all third-party scripts and inline event handlers for safe sandboxing
    for tag in soup.find_all(["script", "noscript"]):
        tag.decompose()
    for tag in soup.find_all(True):
        for attr in list(tag.attrs.keys()):
            if attr.lower().startswith("on"):
                del tag.attrs[attr]
        if tag.name in ("img", "link") and tag.get("src"):
            tag["src"] = urljoin(resp.url, tag["src"])
        if tag.name == "link" and tag.get("href"):
            tag["href"] = urljoin(resp.url, tag["href"])

    head = soup.head or soup.new_tag("head")
    if not soup.head and soup.html:
        soup.html.insert(0, head)
    base_tag = soup.new_tag("base", href=resp.url)
    head.insert(0, base_tag)

    helper_soup = BeautifulSoup(PICKER_HELPER_JS, "html.parser")
    body = soup.body or soup
    body.append(helper_soup)
    return str(soup)
