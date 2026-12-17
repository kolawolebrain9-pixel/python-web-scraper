"""SQLite persistence for scraper presets (recipes) and scrape history."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class ScraperStore:
    """Stores saved scraper presets and past scrape run results in SQLite."""

    def __init__(self, db_path: str | Path = "data/scraper.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    url TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'auto',
                    item_selector TEXT NOT NULL DEFAULT '',
                    fields_json TEXT NOT NULL DEFAULT '{}',
                    next_page_selector TEXT NOT NULL DEFAULT '',
                    max_pages INTEGER NOT NULL DEFAULT 1,
                    delay_seconds REAL NOT NULL DEFAULT 0.4,
                    respect_robots INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    pages_scraped INTEGER NOT NULL DEFAULT 1,
                    records_count INTEGER NOT NULL DEFAULT 0,
                    links_count INTEGER NOT NULL DEFAULT 0,
                    tables_count INTEGER NOT NULL DEFAULT 0,
                    elapsed_ms REAL NOT NULL DEFAULT 0,
                    config_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(presets)").fetchall()}
            if "mode" not in cols:
                conn.execute("ALTER TABLE presets ADD COLUMN mode TEXT NOT NULL DEFAULT 'auto'")

    # ── Presets ─────────────────────────────────────────────────────────────

    def list_presets(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM presets ORDER BY id DESC").fetchall()
            return [self._serialize_preset(r) for r in rows]

    def get_preset(self, preset_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM presets WHERE id = ?", (preset_id,)).fetchone()
            return self._serialize_preset(row) if row else None

    def save_preset(self, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name", "")).strip()
        url = str(data.get("url", "")).strip()
        if not name or not url:
            raise ValueError("Preset name and URL are required.")
        fields = data.get("fields") or {}
        if not isinstance(fields, dict):
            raise ValueError("Fields must be a JSON object mapping field names to CSS selectors.")

        now = _now_iso()
        with self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO presets (
                        name, url, mode, item_selector, fields_json, next_page_selector,
                        max_pages, delay_seconds, respect_robots, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        name,
                        url,
                        str(data.get("mode", "auto")),
                        str(data.get("item_selector", "")).strip(),
                        json.dumps(fields),
                        str(data.get("next_page_selector", "")).strip(),
                        max(1, int(data.get("max_pages", 1))),
                        max(0.0, float(data.get("delay_seconds", 0.4))),
                        1 if data.get("respect_robots", True) else 0,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Preset '{name}' already exists.") from exc
            preset_id = cur.lastrowid
        preset = self.get_preset(preset_id)
        assert preset is not None
        return preset

    def delete_preset(self, preset_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0

    def _serialize_preset(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "url": row["url"],
            "mode": row["mode"],
            "item_selector": row["item_selector"],
            "fields": json.loads(row["fields_json"]),
            "next_page_selector": row["next_page_selector"],
            "max_pages": row["max_pages"],
            "delay_seconds": row["delay_seconds"],
            "respect_robots": bool(row["respect_robots"]),
            "created_at": row["created_at"],
        }

    # ── History ─────────────────────────────────────────────────────────────

    def record_history(
        self, config_dict: dict[str, Any], result: dict[str, Any]
    ) -> dict[str, Any]:
        now = _now_iso()
        title = (result.get("article") or {}).get("title") or (result.get("metadata") or {}).get("title", "")
        rec_count = len(result.get("records") or [])
        if rec_count == 0 and (result.get("auto_lists") or []):
            rec_count = len(result["auto_lists"][0].get("items") or [])

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO history (
                    url, title, pages_scraped, records_count, links_count,
                    tables_count, elapsed_ms, config_json, result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.get("url", ""),
                    title,
                    int(result.get("pages_scraped", 0)),
                    rec_count,
                    len(result.get("links") or []),
                    len(result.get("tables") or []),
                    float(result.get("total_elapsed_ms", 0)),
                    json.dumps(config_dict),
                    json.dumps(result),
                    now,
                ),
            )
            return {
                "id": cur.lastrowid,
                "url": result.get("url", ""),
                "title": title,
                "pages_scraped": int(result.get("pages_scraped", 0)),
                "records_count": rec_count,
                "links_count": len(result.get("links") or []),
                "tables_count": len(result.get("tables") or []),
                "elapsed_ms": float(result.get("total_elapsed_ms", 0)),
                "created_at": now,
            }

    def list_history(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, url, title, pages_scraped, records_count,
                       links_count, tables_count, elapsed_ms, created_at
                FROM history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_history_item(self, run_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "url": row["url"],
                "title": row["title"],
                "created_at": row["created_at"],
                "config": json.loads(row["config_json"]),
                "result": json.loads(row["result_json"]),
            }

    def delete_history_item(self, run_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM history WHERE id = ?", (run_id,))
            return cur.rowcount > 0
