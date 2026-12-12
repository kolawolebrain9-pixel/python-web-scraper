"""Offline unit and integration tests for python-web-scraper."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

import app as cli_app
from scraper_app.engine import ScrapeConfig, run_scrape
from scraper_app.exporters import to_csv, to_markdown
from scraper_app.server import create_server

PAGE_1_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>Demo Store — Page 1</title>
  <meta name="description" content="Sample multi-page catalog" />
</head>
<body>
  <h1>Catalog</h1>
  <p>Welcome to our demo catalog.</p>
  <article class="card">
    <h2><a href="/item/1" title="Mechanical Keyboard">Keyboard</a></h2>
    <span class="price">$89.99</span>
    <img src="/img/kb.png" alt="Keyboard photo" />
  </article>
  <article class="card">
    <h2><a href="/item/2" title="Ergonomic Mouse">Mouse</a></h2>
    <span class="price">$45.00</span>
  </article>
  <table>
    <thead><tr><th>Spec</th><th>Value</th></tr></thead>
    <tbody><tr><td>Warranty</td><td>2 Years</td></tr></tbody>
  </table>
  <a class="next-link" href="/page2">Next</a>
</body>
</html>
"""

PAGE_2_HTML = """<!DOCTYPE html>
<html>
<head><title>Demo Store — Page 2</title></head>
<body>
  <h1>Catalog Page 2</h1>
  <article class="card">
    <h2><a href="/item/3" title="USB-C Hub">Hub</a></h2>
    <span class="price">$29.50</span>
  </article>
</body>
</html>
"""

ROBOTS_TXT = """User-agent: *
Disallow: /private/
"""


class _MockSiteHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/robots.txt":
            body = ROBOTS_TXT.encode("utf-8")
            ctype = "text/plain"
        elif self.path in ("/", "/page1"):
            body = PAGE_1_HTML.encode("utf-8")
            ctype = "text/html"
        elif self.path == "/page2":
            body = PAGE_2_HTML.encode("utf-8")
            ctype = "text/html"
        elif self.path == "/private/secret":
            body = b"<html><body>Secret</body></html>"
            ctype = "text/html"
        else:
            self.send_response(404)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestWebScraper(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mock_server = ThreadingHTTPServer(("127.0.0.1", 0), _MockSiteHandler)
        cls.mock_port = cls.mock_server.server_address[1]
        cls.mock_base = f"http://127.0.0.1:{cls.mock_port}"
        cls.mock_thread = threading.Thread(target=cls.mock_server.serve_forever, daemon=True)
        cls.mock_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.mock_server.shutdown()
        cls.mock_server.server_close()
        cls.mock_thread.join(timeout=2)

    def test_paginated_css_and_auto_extraction(self) -> None:
        cfg = ScrapeConfig(
            url=f"{self.mock_base}/page1",
            item_selector="article.card",
            fields={
                "name": "h2 a@title",
                "price": ".price",
                "url": "h2 a@href",
            },
            next_page_selector="a.next-link",
            max_pages=3,
            delay_seconds=0.0,
        )
        result = run_scrape(cfg)
        self.assertEqual(result["pages_scraped"], 2)
        self.assertEqual(len(result["records"]), 3)
        self.assertEqual(result["records"][0]["name"], "Mechanical Keyboard")
        self.assertEqual(result["records"][0]["price"], "$89.99")
        self.assertEqual(result["records"][0]["url"], f"{self.mock_base}/item/1")
        self.assertEqual(result["records"][2]["name"], "USB-C Hub")
        self.assertEqual(len(result["tables"]), 1)
        self.assertEqual(len(result["images"]), 1)

        csv_out = to_csv(result)
        self.assertIn("Mechanical Keyboard", csv_out)
        md_out = to_markdown(result)
        self.assertIn("## Extracted Records (3)", md_out)

    def test_robots_txt_enforcement(self) -> None:
        blocked_cfg = ScrapeConfig(
            url=f"{self.mock_base}/private/secret",
            respect_robots=True,
        )
        with self.assertRaises(PermissionError):
            run_scrape(blocked_cfg)

        allowed_cfg = ScrapeConfig(
            url=f"{self.mock_base}/private/secret",
            respect_robots=False,
        )
        res = run_scrape(allowed_cfg)
        self.assertEqual(res["pages_scraped"], 1)

    def test_cli_scrape_to_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cli.db"
            out_csv = Path(tmp) / "out.csv"
            exit_code = cli_app.main(
                [
                    "--db",
                    str(db_path),
                    "scrape",
                    f"{self.mock_base}/page1",
                    "--item",
                    "article.card",
                    "--field",
                    "title=h2 a@title",
                    "--field",
                    "price=.price",
                    "--format",
                    "csv",
                    "--output",
                    str(out_csv),
                ]
            )
            self.assertEqual(exit_code, 0)
            content = out_csv.read_text(encoding="utf-8")
            self.assertIn("Ergonomic Mouse", content)

    def test_web_api_and_presets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = create_server("127.0.0.1", 0, db_path=Path(tmp) / "web.db")
            port = server.server_address[1]
            base = f"http://127.0.0.1:{port}"
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                # UI loads
                with urlopen(f"{base}/") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("ScrapeCraft", resp.read().decode("utf-8"))

                # Save preset
                req = Request(
                    f"{base}/api/presets",
                    data=json.dumps({"name": "Demo", "url": f"{self.mock_base}/page1"}).encode(),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req) as resp:
                    self.assertEqual(resp.status, 201)

                # Run scrape via API
                req = Request(
                    f"{base}/api/scrape",
                    data=json.dumps(
                        {
                            "url": f"{self.mock_base}/page1",
                            "item_selector": "article.card",
                            "fields": {"price": ".price"},
                        }
                    ).encode(),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                    run_id = payload["run_id"]
                    self.assertEqual(len(payload["result"]["records"]), 2)

                # Export CSV via API
                with urlopen(f"{base}/api/history/{run_id}/export?format=csv") as resp:
                    csv_data = resp.read().decode("utf-8")
                    self.assertIn("$89.99", csv_data)
            finally:
                server.shutdown()
                server.server_close()
                t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
