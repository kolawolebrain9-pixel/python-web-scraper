#!/usr/bin/env python3
"""Unified CLI + Web UI entry point for ScrapeCraft (python-web-scraper)."""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from dataclasses import asdict
from pathlib import Path

from scraper_app.engine import ScrapeConfig, run_scrape
from scraper_app.exporters import to_csv, to_json, to_markdown
from scraper_app.server import create_server
from scraper_app.storage import ScraperStore


def _parse_field_args(raw_fields: list[str] | None) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in raw_fields or []:
        if "=" not in item:
            raise ValueError(f"Invalid --field '{item}'. Expected format: name=css_selector")
        name, selector = item.split("=", 1)
        name = name.strip()
        selector = selector.strip()
        if not name or not selector:
            raise ValueError(f"Invalid --field '{item}'. Both name and selector are required.")
        parsed[name] = selector
    return parsed


def cmd_web(args: argparse.Namespace) -> int:
    server = create_server(host=args.host, port=args.port, db_path=Path(args.db))
    url = f"http://{args.host}:{args.port}"
    print(f"ScrapeCraft Web UI running at {url} (db: {args.db})")
    print("Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
    return 0


def cmd_scrape(args: argparse.Namespace) -> int:
    fields = _parse_field_args(args.field)
    config = ScrapeConfig(
        url=args.url,
        item_selector=args.item or "",
        fields=fields,
        next_page_selector=args.next_page or "",
        max_pages=args.max_pages,
        delay_seconds=args.delay,
        timeout=args.timeout,
        respect_robots=not args.ignore_robots,
    )
    result = run_scrape(config)

    if not args.no_save:
        store = ScraperStore(args.db)
        store.record_history(asdict(config), result)

    fmt = args.format.lower()
    if fmt == "csv":
        rendered = to_csv(result)
    elif fmt in ("md", "markdown"):
        rendered = to_markdown(result)
    else:
        rendered = to_json(result)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(
            f"Saved {fmt.upper()} report to {out_path} "
            f"({result['pages_scraped']} page(s), {len(result['records'])} record(s), "
            f"{len(result['links'])} link(s))"
        )
    else:
        print(rendered)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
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
        description="ScrapeCraft — General-purpose Python Web Scraper (Web UI + CLI)."
    )
    parser.add_argument(
        "--db",
        default="data/scraper.db",
        help="Path to SQLite database for presets & history.",
    )
    sub = parser.add_subparsers(dest="command")

    # web
    p_web = sub.add_parser("web", help="Launch the browser Web UI.")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8001)
    p_web.add_argument("--no-browser", action="store_true")
    p_web.set_defaults(func=cmd_web)

    # scrape
    p_scrape = sub.add_parser("scrape", help="Run a scrape from the command line.")
    p_scrape.add_argument("url", help="Starting URL to scrape.")
    p_scrape.add_argument("--item", help="CSS selector for repeating item containers.")
    p_scrape.add_argument(
        "--field",
        action="append",
        help="Field rule as name=css_selector (or name=selector@attr). Repeatable.",
    )
    p_scrape.add_argument("--next-page", help="CSS selector for the next-page link.")
    p_scrape.add_argument("--max-pages", type=int, default=1, help="Max pages to follow.")
    p_scrape.add_argument("--delay", type=float, default=0.5, help="Delay between pages in seconds.")
    p_scrape.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds.")
    p_scrape.add_argument("--ignore-robots", action="store_true", help="Skip robots.txt check.")
    p_scrape.add_argument(
        "--format",
        choices=["json", "csv", "md"],
        default="json",
        help="Output format (default: json).",
    )
    p_scrape.add_argument("-o", "--output", help="Write output to a file path.")
    p_scrape.add_argument("--no-save", action="store_true", help="Do not save run to SQLite history.")
    p_scrape.set_defaults(func=cmd_scrape)

    # history
    p_hist = sub.add_parser("history", help="List recent scrape runs.")
    p_hist.add_argument("--limit", type=int, default=20)
    p_hist.set_defaults(func=cmd_history)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        # Default to launching Web UI if no subcommand given.
        args = parser.parse_args(["web"])
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
