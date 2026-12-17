"""Exporters for JSON, CSV, TSV (Excel/Sheets paste), and Markdown scrape reports."""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def to_json(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False)


def _tabular_rows(result: dict[str, Any]) -> tuple[list[str], list[list[str]]]:
    """Pick the richest structured table from custom records, auto_lists, HTML tables, or links."""
    records = result.get("records") or []
    if records:
        cols: list[str] = []
        for row in records:
            for k in row.keys():
                if k not in cols:
                    cols.append(k)
        return cols, [[str(r.get(c, "")) for c in cols] for r in records]

    auto_lists = result.get("auto_lists") or []
    if auto_lists and auto_lists[0].get("items"):
        items = auto_lists[0]["items"]
        cols = []
        for row in items:
            for k in row.keys():
                if k not in cols:
                    cols.append(k)
        return cols, [[str(r.get(c, "")) for c in cols] for r in items]

    tables = result.get("tables") or []
    if tables:
        table = tables[0]
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = [[str(c) for c in row] for row in (table.get("rows") or [])]
        if not headers and rows:
            headers = [f"col_{i + 1}" for i in range(len(rows[0]))]
        return headers, rows

    links = result.get("links") or []
    if links:
        return ["text", "url", "internal"], [
            [str(l.get("text", "")), str(l.get("url", "")), str(l.get("internal", ""))]
            for l in links
        ]

    meta = result.get("metadata") or {}
    return ["url", "title", "description"], [
        [str(result.get("url", "")), str(meta.get("title", "")), str(meta.get("description", ""))]
    ]


def to_csv(result: dict[str, Any]) -> str:
    cols, rows = _tabular_rows(result)
    buf = io.StringIO()
    writer = csv.writer(buf)
    if cols:
        writer.writerow(cols)
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def to_tsv(result: dict[str, Any]) -> str:
    """Tab-separated values ready to paste straight into Excel or Google Sheets."""
    cols, rows = _tabular_rows(result)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    if cols:
        writer.writerow(cols)
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def to_markdown(result: dict[str, Any]) -> str:
    meta = result.get("metadata") or {}
    article = result.get("article") or {}
    title = article.get("title") or meta.get("title") or result.get("url", "Untitled")

    lines: list[str] = [
        f"# {title}",
        "",
        f"- **Source URL**: {result.get('url', '')}",
        f"- **Mode**: {result.get('mode', 'auto')}",
        f"- **Pages Scraped**: {result.get('pages_scraped', 0)}",
        f"- **Elapsed**: {result.get('total_elapsed_ms', 0)} ms",
    ]
    if article.get("author"):
        lines.append(f"- **Author**: {article['author']}")
    if article.get("date"):
        lines.append(f"- **Published**: {article['date']}")
    if meta.get("description"):
        lines.append(f"- **Description**: {meta['description']}")
    lines.append("")

    if article.get("markdown") or article.get("text"):
        lines.append("## Clean Article")
        lines.append("")
        lines.append(article.get("markdown") or article.get("text") or "")
        lines.append("")

    records = result.get("records") or []
    if records:
        cols = [k for k in records[0].keys() if not k.startswith("_")]
        if cols:
            lines.append(f"## Extracted Records ({len(records)})")
            lines.append("")
            lines.append("| " + " | ".join(cols) + " |")
            lines.append("| " + " | ".join("---" for _ in cols) + " |")
            for row in records[:200]:
                vals = [str(row.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols]
                lines.append("| " + " | ".join(vals) + " |")
            lines.append("")

    auto_lists = result.get("auto_lists") or []
    if not records and auto_lists:
        top = auto_lists[0]
        items = top.get("items") or []
        if items:
            cols = list(items[0].keys())
            lines.append(f"## Smart Detected List ({len(items)} items — `{top.get('selector', '')}`)")
            lines.append("")
            lines.append("| " + " | ".join(cols) + " |")
            lines.append("| " + " | ".join("---" for _ in cols) + " |")
            for row in items[:200]:
                vals = [str(row.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols]
                lines.append("| " + " | ".join(vals) + " |")
            lines.append("")

    links = result.get("links") or []
    if links and not article.get("text"):
        lines.append(f"## Links ({len(links)})")
        lines.append("")
        for l in links[:100]:
            label = l.get("text") or l.get("url")
            lines.append(f"- [{label}]({l['url']})")
        lines.append("")

    return "\n".join(lines)
