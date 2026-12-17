#!/usr/bin/env python3
"""Unified CLI + FastAPI Web UI entry point for HarvestLab (python-web-scraper)."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from dataclasses import asdict
from pathlib import Path


def _ensure_venv() -> None:
    try:
        import fastapi  # noqa: F401
        import trafilatura  # noqa: F401
        import uvicorn  # noqa: F401
        return
    except ImportError:
        venv_py = Path(__file__).resolve().parent / ".venv" / "bin" / "python"
        if venv_py.is_file() and Path(sys.executable).resolve() != venv_py.resolve():
            os.execv(str(venv_py), [str(venv_py), *sys.argv])
        print(
            "Missing dependencies. Run:\n"
            "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _parse_field_args(raw_fields: list[str] | None) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in raw_fields or []:
        if "=" not in item:
            raise ValueError(f"Invalid --field '{item}'. Expected format: name=css_selector")
        name, selector = item.split("=", 1)
        name, selector = name.strip(), selector.strip()
        if not name or not selector:
            raise ValueError(f"Invalid --field '{item}'. Both name and selector are required.")
        parsed[name] = selector
    return parsed


def cmd_web(args: argparse.Namespace) -> int:
    import uvicorn
    from scraper_app.api import create_app

    app = create_app(db_path=Path(args.db))
    url = f"http://{args.host}:{args.port}"
    print(f"HarvestLab Web Scraper running at {url} (API docs: {url}/docs, db: {args.db})")
    print("Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_scrape(args: argparse.Namespace) -> int:
    from scraper_app.engine import ScrapeConfig, run_scrape
    from scraper_app.exporters import to_csv, to_json, to_markdown, to_tsv
    from scraper_app.storage import ScraperStore

    fields = _parse_field_args(args.field)
    config = ScrapeConfig(
        url=args.url,
        mode="custom" if (args.item or fields) else "auto",
        item_selector=args.item or "",
        fields=fields,
        next_page_selector=args.next_page or "",
        auto_paginate=args.auto_paginate,
        max_pages=args.max_pages,
        delay_seconds=args.delay,
        timeout=args.timeout,
        respect_robots=not args.ignore_robots,
        render_js=args.js,
    )
    result = run_scrape(config)

    if not args.no_save:
        store = ScraperStore(args.db)
        store.record_history(asdict(config), result)

    fmt = args.format.lower()
    if fmt == "csv":
        rendered = to_csv(result)
    elif fmt == "tsv":
        rendered = to_tsv(result)
    elif fmt in ("md", "markdown"):
        rendered = to_markdown(result)
    else:
        rendered = to_json(result)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(f"Saved {fmt.upper()} report to {out_path} ({result['pages_scraped']} page(s))")
    else:
        print(rendered)
    return 0


def cmd_article(args: argparse.Namespace) -> int:
    from scraper_app.engine import ScrapeConfig, run_scrape

    res = run_scrape(ScrapeConfig(url=args.url, mode="article", render_js=args.js))
    art = res.get("article") or {}
    text = art.get("markdown") or art.get("text") or ""
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"Saved clean article to {args.output} ({art.get('word_count', 0)} words)")
    else:
        print(f"# {art.get('title', args.url)}\n\n{text}")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    from scraper_app.storage import ScraperStore

    store = ScraperStore(args.db)
    runs = store.list_history(limit=args.limit)
    if not runs:
        print("No scrape history recorded yet.")
        return 0
    for r in runs:
        print(
            f"#{r['id']} [{r['created_at']}] {r['url']} — "
            f"{r['pages_scraped']}p, {r['records_count']} records, {r['links_count']} links ({r['elapsed_ms']} ms)"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="HarvestLab — Smart Web Scraper (FastAPI Web Workbench + CLI)."
    )
    parser.add_argument("--db", default="data/scraper.db", help="SQLite database path.")
    sub = parser.add_subparsers(dest="command")

    p_web = sub.add_parser("web", help="Launch the HarvestLab Web Workbench.")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8001)
    p_web.add_argument("--no-browser", action="store_true")
    p_web.set_defaults(func=cmd_web)

    p_scrape = sub.add_parser("scrape", help="Extract structured data from a URL.")
    p_scrape.add_argument("url")
    p_scrape.add_argument("--item", help="CSS selector for repeating item containers.")
    p_scrape.add_argument("--field", action="append", help="Field rule: name=css_selector[@attr].")
    p_scrape.add_argument("--next-page", help="CSS selector for next-page link.")
    p_scrape.add_argument("--auto-paginate", action="store_true")
    p_scrape.add_argument("--max-pages", type=int, default=1)
    p_scrape.add_argument("--delay", type=float, default=0.4)
    p_scrape.add_argument("--timeout", type=float, default=15.0)
    p_scrape.add_argument("--ignore-robots", action="store_true")
    p_scrape.add_argument("--js", action="store_true", help="Render JavaScript via Playwright.")
    p_scrape.add_argument("--format", choices=["json", "csv", "tsv", "md"], default="json")
    p_scrape.add_argument("-o", "--output")
    p_scrape.add_argument("--no-save", action="store_true")
    p_scrape.set_defaults(func=cmd_scrape)

    p_art = sub.add_parser("article", help="Extract a clean Markdown article using Trafilatura.")
    p_art.add_argument("url")
    p_art.add_argument("--js", action="store_true")
    p_art.add_argument("-o", "--output")
    p_art.set_defaults(func=cmd_article)

    p_hist = sub.add_parser("history", help="List recent scrape runs.")
    p_hist.add_argument("--limit", type=int, default=20)
    p_hist.set_defaults(func=cmd_history)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_venv()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        args = parser.parse_args(["web"])
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
