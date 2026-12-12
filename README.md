# Python Web Scraper (ScrapeCraft)

A versatile general-purpose Python web scraper featuring both a **modern Web UI** and a **CLI**, powered by `requests`, `BeautifulSoup`, and SQLite.

## Features

- **Dual Interface**: Point-and-click **Web UI** (`python3 app.py web`) and scriptable **CLI** (`python3 app.py scrape ...`).
- **Auto-Extraction Mode**: Automatically extracts page metadata, Open Graph tags, headings, internal/external links, images, HTML tables, and clean readable text from any URL.
- **Custom CSS Selector Rules**: Define repeating item containers (`--item`) and field rules supporting both text and attributes (`selector@attr`, e.g., `a@href`, `img@src`, `h3 a@title`).
- **Multi-Page Pagination**: Follow next-page links across up to 50 pages with configurable polite delays.
- **Polite Crawling**: Built-in `robots.txt` check (can be toggled), custom User-Agent, and strict HTTP(S) URL validation.
- **Presets & History**: Save reusable scraper presets and browse/re-export past runs stored in SQLite.
- **Multiple Export Formats**: Export to **JSON**, **CSV**, or **Markdown** reports from both the Web UI and CLI.

## Installation

```bash
git clone https://github.com/kolawolebrain9-pixel/python-web-scraper.git
cd python-web-scraper
pip install -r requirements.txt
```

## Usage

### 1. Launch Web UI

```bash
python3 app.py web
# Opens http://127.0.0.1:8001
```

### 2. CLI Scraping

Auto-extract a page as Markdown:

```bash
python3 app.py scrape https://example.com --format md -o report.md
```

Extract structured records across multiple pages into CSV:

```bash
python3 app.py scrape https://books.toscrape.com/ \
  --item "article.product_pod" \
  --field "title=h3 a@title" \
  --field "price=.price_color" \
  --field "link=h3 a@href" \
  --next-page "li.next a" \
  --max-pages 3 \
  --delay 0.5 \
  --format csv \
  -o books.csv
```

View saved scrape history:

```bash
python3 app.py history
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
