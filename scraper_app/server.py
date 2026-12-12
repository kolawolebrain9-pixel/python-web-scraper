"""HTTP server and JSON REST API for ScrapeCraft Web UI."""

from __future__ import annotations

import json
import mimetypes
import re
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from .engine import ScrapeConfig, run_scrape
from .exporters import to_csv, to_json, to_markdown
from .storage import ScraperStore

STATIC_DIR = Path(__file__).parent / "static"


class ScraperHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], store: ScraperStore) -> None:
        self.store = store
        super().__init__(server_address, ScraperRequestHandler)


class ScraperRequestHandler(BaseHTTPRequestHandler):
    server: ScraperHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = HTTPStatus.OK,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        self._send_bytes(
            json.dumps(payload).encode("utf-8"),
            "application/json; charset=utf-8",
            status=status,
        )

    def _send_error_json(self, msg: str, status: int) -> None:
        self._send_json({"error": msg}, status=status)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def _serve_static(self, rel_path: str) -> None:
        clean = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_error_json("Not found", HTTPStatus.NOT_FOUND)
            return
        ctype, _ = mimetypes.guess_type(str(target))
        self._send_bytes(target.read_bytes(), ctype or "application/octet-stream")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        store = self.server.store

        if path == "/api/presets":
            self._send_json({"presets": store.list_presets()})
            return

        if path == "/api/history":
            limit = int(query.get("limit", ["30"])[0])
            self._send_json({"history": store.list_history(limit=limit)})
            return

        m = re.fullmatch(r"/api/history/(\d+)", path)
        if m:
            item = store.get_history_item(int(m.group(1)))
            if not item:
                self._send_error_json("Run not found", HTTPStatus.NOT_FOUND)
                return
            self._send_json(item)
            return

        m = re.fullmatch(r"/api/history/(\d+)/export", path)
        if m:
            item = store.get_history_item(int(m.group(1)))
            if not item:
                self._send_error_json("Run not found", HTTPStatus.NOT_FOUND)
                return
            fmt = query.get("format", ["json"])[0].lower()
            result = item["result"]
            if fmt == "csv":
                self._send_bytes(
                    to_csv(result).encode("utf-8"),
                    "text/csv; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="scrape-{item["id"]}.csv"'
                    },
                )
            elif fmt in ("md", "markdown"):
                self._send_bytes(
                    to_markdown(result).encode("utf-8"),
                    "text/markdown; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="scrape-{item["id"]}.md"'
                    },
                )
            else:
                self._send_bytes(
                    to_json(result).encode("utf-8"),
                    "application/json; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="scrape-{item["id"]}.json"'
                    },
                )
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        store = self.server.store

        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/scrape":
            try:
                config = ScrapeConfig(
                    url=str(body.get("url", "")),
                    item_selector=str(body.get("item_selector", "")),
                    fields=body.get("fields") or {},
                    next_page_selector=str(body.get("next_page_selector", "")),
                    max_pages=int(body.get("max_pages", 1)),
                    delay_seconds=float(body.get("delay_seconds", 0.5)),
                    timeout=float(body.get("timeout", 15.0)),
                    respect_robots=bool(body.get("respect_robots", True)),
                )
                result = run_scrape(config)
                entry = store.record_history(asdict(config), result)
                self._send_json({"run_id": entry["id"], "result": result})
            except PermissionError as exc:
                self._send_error_json(str(exc), HTTPStatus.FORBIDDEN)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except requests.RequestException as exc:
                self._send_error_json(f"HTTP fetch error: {exc}", HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/presets":
            try:
                preset = store.save_preset(body)
                self._send_json(preset, status=HTTPStatus.CREATED)
            except ValueError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        store = self.server.store

        m = re.fullmatch(r"/api/presets/(\d+)", path)
        if m:
            if not store.delete_preset(int(m.group(1))):
                self._send_error_json("Preset not found", HTTPStatus.NOT_FOUND)
                return
            self._send_json({"deleted": True})
            return

        m = re.fullmatch(r"/api/history/(\d+)", path)
        if m:
            if not store.delete_history_item(int(m.group(1))):
                self._send_error_json("Run not found", HTTPStatus.NOT_FOUND)
                return
            self._send_json({"deleted": True})
            return

        self._send_error_json("Endpoint not found", HTTPStatus.NOT_FOUND)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8001,
    db_path: str | Path = "data/scraper.db",
) -> ScraperHTTPServer:
    store = ScraperStore(db_path=db_path)
    return ScraperHTTPServer((host, port), store=store)
