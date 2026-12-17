# HarvestLab — Smart Python Web Scraper

A modern web data-extraction workbench built with **FastAPI**, **Trafilatura**, **BeautifulSoup + lxml**, and a **Swiss Data Lab** web UI—designed for both non-technical users (zero-selector auto-detection and click-to-pick elements) and developers (CSS `@attr` rules, pagination, REST API, and CLI).

## Features

- **Smart Repeating-List Auto-Detection**: Paste any product directory, job board, or listing page and HarvestLab automatically detects repeating cards/items (`title`, `price`, `link`, `image`) with **zero CSS selectors required**.
- **Visual Element Picker**: Click **"Pick Visually"** to inspect a sanitized live snapshot of the page and click any card, headline, or price to generate its CSS rule automatically.
- **Clean Article Reader (Trafilatura)**: Strips navigation, cookie banners, and footers to extract clean Markdown/text with author, date, word count, and reading time.
- **Contact & Signal Discovery**: Automatically extracts emails, social links, HTML tables, links, and images.
- **Multi-Page Pagination & `robots.txt`**: Auto-follows `rel="next"` / `.next` pagination links (or custom selectors) with polite rate-limiting and `robots.txt` compliance, plus optional **Playwright** JS rendering.
- **1-Click Export**: Copy directly as TSV for Excel/Google Sheets, or download CSV, Markdown, and JSON.

## Quick Start

```bash
git clone https://github.com/kolawolebrain9-pixel/python-web-scraper.git
cd python-web-scraper
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py web
```

Opens at `http://127.0.0.1:8001` (Swagger API docs at `http://127.0.0.1:8001/docs`).

### CLI Examples

```bash
.venv/bin/python app.py article https://example.com -o article.md
.venv/bin/python app.py scrape https://books.toscrape.com/ --auto-paginate --max-pages 2 --format csv -o books.csv
```

## Running Tests

```bash
.venv/bin/pytest -v
```
