"""FastAPI REST API and static workbench server for HarvestLab."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from .engine import ScrapeConfig, fetch_picker_preview, playwright_available, run_scrape
from .exporters import to_csv, to_json, to_markdown, to_tsv
from .schemas import PickerRequest, PresetCreate, ScrapeRequest
from .storage import ScraperStore

STATIC_DIR = Path(__file__).parent / "static"


DEMO_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Nordic Audio — Studio Catalog &amp; Guide</title><meta name="description" content="Sample studio audio catalog and guide." /></head>
<body>
  <main style="font-family:system-ui,sans-serif;max-width:860px;margin:32px auto;padding:0 16px;">
    <h1>Nordic Audio — Studio Gear</h1>
    <div id="gear" class="catalog-grid" style="display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:20px 0;">
      <article class="gear-card" style="border:1px solid #ddd;padding:14px;border-radius:8px;">
        <h3><a href="https://example.com/mic-1">Condenser Studio Mic</a></h3>
        <span class="price">$149.00</span>
      </article>
      <article class="gear-card" style="border:1px solid #ddd;padding:14px;border-radius:8px;">
        <h3><a href="https://example.com/iface-2">USB-C Audio Interface</a></h3>
        <span class="price">$199.00</span>
      </article>
      <article class="gear-card" style="border:1px solid #ddd;padding:14px;border-radius:8px;">
        <h3><a href="https://example.com/mon-3">Nearfield Reference Monitors</a></h3>
        <span class="price">$349.00</span>
      </article>
    </div>
    <article>
      <h2>Why Room Acoustics Beat Expensive Microphones</h2>
      <p>Before upgrading your condenser microphone, treating early reflections in your room delivers the single largest improvement in vocal clarity and mix translation.</p>
      <p>Simple broadband panels behind the desk and at first-reflection points eliminate comb filtering and muddy low-mids immediately.</p>
    </article>
    <p>Sales contact: <a href="mailto:sales@nordicaudio.test">sales@nordicaudio.test</a></p>
  </main>
</body>
</html>"""


def create_app(db_path: str | Path = "data/scraper.db") -> FastAPI:
    app = FastAPI(
        title="HarvestLab — Python Web Scraper API",
        version="2.0.0",
        description="Smart repeating-list detection, Trafilatura article reader, visual CSS picker, pagination, and multi-format export.",
    )
    store = ScraperStore(db_path=db_path)
    app.state.store = store

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/capabilities")
    def capabilities() -> dict[str, Any]:
        return {
            "playwright": playwright_available(),
            "trafilatura": True,
            "smart_lists": True,
        }

    @app.post("/api/scrape")
    def scrape(payload: ScrapeRequest) -> dict[str, Any]:
        cfg = ScrapeConfig(
            url=payload.url,
            mode=payload.mode,
            item_selector=payload.item_selector,
            fields=payload.fields,
            next_page_selector=payload.next_page_selector,
            auto_paginate=payload.auto_paginate,
            max_pages=payload.max_pages,
            delay_seconds=payload.delay_seconds,
            timeout=payload.timeout,
            respect_robots=payload.respect_robots,
            render_js=payload.render_js,
            headers=payload.headers,
        )
        try:
            result = run_scrape(cfg)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail=f"HTTP fetch error: {exc}") from exc

        entry = store.record_history(asdict(cfg), result)
        return {"run_id": entry["id"], "result": result}

    @app.post("/api/picker-preview")
    def picker_preview(payload: PickerRequest) -> HTMLResponse:
        try:
            html_doc = fetch_picker_preview(payload.url, timeout=payload.timeout)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail=f"Could not fetch preview: {exc}") from exc
        return HTMLResponse(content=html_doc)

    @app.get("/api/presets")
    def list_presets() -> dict[str, Any]:
        return {"presets": store.list_presets()}

    @app.post("/api/presets", status_code=201)
    def save_preset(payload: PresetCreate) -> dict[str, Any]:
        try:
            return store.save_preset(payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/presets/{preset_id}")
    def delete_preset(preset_id: int) -> dict[str, bool]:
        if not store.delete_preset(preset_id):
            raise HTTPException(status_code=404, detail="Preset not found")
        return {"deleted": True}

    @app.get("/api/history")
    def list_history(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
        return {"history": store.list_history(limit=limit)}

    @app.get("/api/history/{run_id}")
    def get_history_item(run_id: int) -> dict[str, Any]:
        item = store.get_history_item(run_id)
        if not item:
            raise HTTPException(status_code=404, detail="Run not found")
        return item

    @app.delete("/api/history/{run_id}")
    def delete_history_item(run_id: int) -> dict[str, bool]:
        if not store.delete_history_item(run_id):
            raise HTTPException(status_code=404, detail="Run not found")
        return {"deleted": True}

    @app.get("/api/history/{run_id}/export")
    def export_history_item(run_id: int, format: str = Query(default="json")) -> Response:
        item = store.get_history_item(run_id)
        if not item:
            raise HTTPException(status_code=404, detail="Run not found")
        fmt = format.lower()
        result = item["result"]
        if fmt == "csv":
            return Response(
                content=to_csv(result),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="harvest-{run_id}.csv"'},
            )
        if fmt == "tsv":
            return Response(
                content=to_tsv(result),
                media_type="text/tab-separated-values; charset=utf-8",
            )
        if fmt in ("md", "markdown"):
            return Response(
                content=to_markdown(result),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="harvest-{run_id}.md"'},
            )
        return Response(
            content=to_json(result),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="harvest-{run_id}.json"'},
        )

    @app.get("/demo")
    def demo_page() -> HTMLResponse:
        return HTMLResponse(content=DEMO_HTML)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app
