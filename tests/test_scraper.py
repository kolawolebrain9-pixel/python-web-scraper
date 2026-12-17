"""Pytest unit and FastAPI integration tests for HarvestLab (python-web-scraper)."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

import app as cli_app
from scraper_app.api import create_app
from scraper_app.engine import ScrapeConfig, fetch_picker_preview, run_scrape
from scraper_app.exporters import to_csv, to_markdown, to_tsv

CATALOG_PAGE_1 = """<!DOCTYPE html>
<html>
<head>
  <title>Demo Shop — Page 1</title>
  <meta name="description" content="Sample catalog" />
</head>
<body>
  <nav><a href="/">Home</a><a href="/about">About</a><a href="/contact">Contact</a></nav>
  <main>
    <h1>Featured Gear</h1>
    <div class="product-grid" id="catalog">
      <article class="product-card">
        <h3><a href="/item/1">Mechanical Keyboard</a></h3>
        <span class="price">$89.99</span>
        <img src="/img/kb.png" alt="Keyboard" />
      </article>
      <article class="product-card">
        <h3><a href="/item/2">Ergonomic Mouse</a></h3>
        <span class="price">$45.00</span>
        <img src="/img/mouse.png" alt="Mouse" />
      </article>
      <article class="product-card">
        <h3><a href="/item/3">Studio Monitor Stand</a></h3>
        <span class="price">$62.50</span>
        <img src="/img/stand.png" alt="Stand" />
      </article>
    </div>
    <table>
      <thead><tr><th>Spec</th><th>Value</th></tr></thead>
      <tbody><tr><td>Warranty</td><td>2 Years</td></tr></tbody>
    </table>
    <p>Reach us at <a href="mailto:hello@demoshop.test">hello@demoshop.test</a></p>
    <a class="next-page" rel="next" href="/page2">Next</a>
  </main>
</body>
</html>
"""

CATALOG_PAGE_2 = """<!DOCTYPE html>
<html>
<head><title>Demo Shop — Page 2</title></head>
<body>
  <main>
    <div class="product-grid" id="catalog">
      <article class="product-card">
        <h3><a href="/item/4">USB-C Dock</a></h3>
        <span class="price">$119.00</span>
      </article>
    </div>
  </main>
</body>
</html>
"""

ARTICLE_HTML = """<!DOCTYPE html>
<html>
<head><title>Why Local-First Software Matters</title><meta name="author" content="Ada Lovelace" /></head>
<body>
  <header><nav>Menu | Login | Pricing</nav></header>
  <script>alert("xss")</script>
  <article>
    <h1 onclick="evil()">Why Local-First Software Matters</h1>
    <p>Local-first applications keep data fast, private, and resilient even when the network drops. Users own their SQLite files and never lose work to outages.</p>
    <p>By combining modern web interfaces with local execution, tools feel instantaneous while still offering optional cloud sync or exports whenever needed.</p>
  </article>
  <footer>Copyright 2026 Cookie Notice Terms Privacy</footer>
</body>
</html>
"""

ROBOTS_TXT = """User-agent: *
Disallow: /private/
"""


class _MockHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/robots.txt":
            body, ctype = ROBOTS_TXT.encode(), "text/plain"
        elif self.path in ("/", "/page1"):
            body, ctype = CATALOG_PAGE_1.encode(), "text/html"
        elif self.path == "/page2":
            body, ctype = CATALOG_PAGE_2.encode(), "text/html"
        elif self.path == "/article":
            body, ctype = ARTICLE_HTML.encode(), "text/html"
        elif self.path == "/private/secret":
            body, ctype = b"<html><body>Secret</body></html>", "text/html"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def mock_site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield base
    finally:
        server.shutdown()
        server.server_close()
        t.join(timeout=2)


def test_smart_auto_list_detection_and_emails(mock_site: str) -> None:
    res = run_scrape(ScrapeConfig(url=f"{mock_site}/page1", mode="auto"))
    assert res["auto_lists"], "Should auto-detect repeating product cards without CSS selectors"
    items = res["auto_lists"][0]["items"]
    assert len(items) == 3
    assert items[0]["title"] == "Mechanical Keyboard"
    assert items[0]["price"] == "$89.99"
    assert "hello@demoshop.test" in res["emails"]

    tsv = to_tsv(res)
    assert "Mechanical Keyboard\t$89.99" in tsv
    assert "Mechanical Keyboard" in to_csv(res)
    assert "Smart Detected List" in to_markdown(res)


def test_trafilatura_article_and_sanitized_picker(mock_site: str) -> None:
    res = run_scrape(ScrapeConfig(url=f"{mock_site}/article", mode="article"))
    art = res["article"]
    assert art["word_count"] >= 30
    assert "Local-first applications" in art["text"]
    assert "Cookie Notice" not in art["text"]

    picker_html = fetch_picker_preview(f"{mock_site}/article")
    assert 'alert("xss")' not in picker_html
    assert 'onclick="evil()"' not in picker_html
    assert "harvestlab-pick" in picker_html


def test_auto_paginate_and_robots_enforcement(mock_site: str) -> None:
    res = run_scrape(
        ScrapeConfig(
            url=f"{mock_site}/page1",
            mode="custom",
            item_selector="article.product-card",
            fields={"name": "h3 a", "price": ".price", "url": "h3 a@href"},
            auto_paginate=True,
            max_pages=3,
            delay_seconds=0.0,
        )
    )
    assert res["pages_scraped"] == 2
    assert len(res["records"]) == 4
    assert res["records"][3]["name"] == "USB-C Dock"

    with pytest.raises(PermissionError):
        run_scrape(ScrapeConfig(url=f"{mock_site}/private/secret", respect_robots=True))


def test_fastapi_endpoints_and_cli(mock_site: str, tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "scraper.db")
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert "HarvestLab" in client.get("/").text
    assert client.get("/demo").status_code == 200
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/api/capabilities").json()["trafilatura"] is True

    # Scrape via API
    s_res = client.post("/api/scrape", json={"url": f"{mock_site}/page1", "mode": "auto"})
    assert s_res.status_code == 200
    run_id = s_res.json()["run_id"]
    assert len(s_res.json()["result"]["auto_lists"][0]["items"]) == 3

    # Export TSV/CSV/MD
    assert "Mechanical Keyboard" in client.get(f"/api/history/{run_id}/export?format=tsv").text
    assert "Mechanical Keyboard" in client.get(f"/api/history/{run_id}/export?format=csv").text
    assert "# " in client.get(f"/api/history/{run_id}/export?format=md").text

    # Picker endpoint
    pk = client.post("/api/picker-preview", json={"url": f"{mock_site}/article"})
    assert pk.status_code == 200
    assert "harvestlab-pick" in pk.text

    # Save & list preset
    p = client.post("/api/presets", json={"name": "Catalog", "url": f"{mock_site}/page1", "mode": "auto"})
    assert p.status_code == 201
    assert len(client.get("/api/presets").json()["presets"]) == 1

    # CLI test
    out_md = tmp_path / "article.md"
    code = cli_app.main(["--db", str(tmp_path / "cli.db"), "article", f"{mock_site}/article", "-o", str(out_md)])
    assert code == 0
    assert "Local-first" in out_md.read_text(encoding="utf-8")
