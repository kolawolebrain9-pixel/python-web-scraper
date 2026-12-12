"""Exporters for JSON, CSV, and Markdown scrape reports."""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def to_json(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False)


def to_csv(result: dict[str, Any]) -> str:
    """Export records if present; otherwise fall back to first table, links, or headings."""
    buf = io.StringIO()

    records = result.get("records") or []
    if records:
        fieldnames: list[str] = []
        for row in records:
            for k in row.keys():
                if k not in fieldnames:
                    fieldnames.append(k)
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for row in records:
            writer.writerow({k: row.get(k, "") for k in fieldnames})
        return buf.getvalue()

    tables = result.get("tables") or []
    if tables:
        table = tables[0]
        writer = csv.writer(buf)
        if table.get("headers"):
            writer.writerow(table["headers"])
        for row in table.get("rows", []):
            writer.writerow(row)
        return buf.getvalue()

    links = result.get("links") or []
    if links:
        writer = csv.DictWriter(buf, fieldnames=["text", "url", "internal"])
        writer.writeheader()
        for link in links:
            writer.writerow(link)
        return buf.getvalue()

    writer = csv.writer(buf)
    writer.writerow(["url", "title", "description"])
    meta = result.get("metadata") or {}
    writer.writerow([result.get("url", ""), meta.get("title", ""), meta.get("description", "")])
    return buf.getvalue()


def to_markdown(result: dict[str, Any]) -> str:
    meta = result.get("metadata") or {}
    lines: list[str] = [
        f"# Scrape Report: {meta.get('title') or result.get('url', 'Untitled')}",
        "",
        f"- **Source URL**: {result.get('url', '')}",
        f"- **Pages Scraped**: {result.get('pages_scraped', 0)}",
        f"- **Elapsed**: {result.get('total_elapsed_ms', 0)} ms",
    ]
    if meta.get("description"):
        lines.append(f"- **Description**: {meta['description']}")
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

    headings = result.get("headings") or []
    if headings:
        lines.append(f"## Headings ({len(headings)})")
        lines.append("")
        for h in headings[:50]:
            lines.append(f"- **{h['level'].upper()}**: {h['text']}")
        lines.append("")

    links = result.get("links") or []
    if links:
        lines.append(f"## Links ({len(links)})")
        lines.append("")
        for l in links[:100]:
            label = l["text"] or l["url"]
            lines.append(f"- [{label}]({l['url']})")
        lines.append("")

    if result.get("text_preview"):
        lines.append("## Text Preview")
        lines.append("")
        lines.append(result["text_preview"])
        lines.append("")

    return "\n".join(lines)
