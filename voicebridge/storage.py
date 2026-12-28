from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import HISTORY_DB


@dataclass
class HistoryEntry:
    id: int
    created_at: str
    raw_text: str
    dict_text: str
    final_text: str
    source_lang: str
    target_lang: str
    preset_id: str
    preset_name: str
    asr_model: str
    llm_model: str
    duration_sec: float


class HistoryStore:
    """Thread-safe SQLite store holding text history & metadata (no audio blobs)."""

    def __init__(self, db_path: Path = HISTORY_DB) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    dict_text TEXT NOT NULL,
                    final_text TEXT NOT NULL,
                    source_lang TEXT NOT NULL,
                    target_lang TEXT NOT NULL,
                    preset_id TEXT NOT NULL,
                    preset_name TEXT NOT NULL,
                    asr_model TEXT NOT NULL,
                    llm_model TEXT NOT NULL,
                    duration_sec REAL NOT NULL DEFAULT 0.0
                )
                """
            )
            conn.commit()

    def add(
        self,
        *,
        raw_text: str,
        dict_text: str,
        final_text: str,
        source_lang: str,
        target_lang: str,
        preset_id: str,
        preset_name: str,
        asr_model: str,
        llm_model: str,
        duration_sec: float = 0.0,
    ) -> HistoryEntry:
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute(
                """
                INSERT INTO history (
                    created_at, raw_text, dict_text, final_text,
                    source_lang, target_lang, preset_id, preset_name,
                    asr_model, llm_model, duration_sec
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    raw_text,
                    dict_text,
                    final_text,
                    source_lang,
                    target_lang,
                    preset_id,
                    preset_name,
                    asr_model,
                    llm_model,
                    float(duration_sec),
                ),
            )
            entry_id = int(cur.lastrowid or 0)
            conn.commit()
        return HistoryEntry(
            id=entry_id,
            created_at=created_at,
            raw_text=raw_text,
            dict_text=dict_text,
            final_text=final_text,
            source_lang=source_lang,
            target_lang=target_lang,
            preset_id=preset_id,
            preset_name=preset_name,
            asr_model=asr_model,
            llm_model=llm_model,
            duration_sec=float(duration_sec),
        )

    def list_entries(self, search: str = "", limit: int = 500) -> list[HistoryEntry]:
        q = search.strip()
        with self._lock, closing(self._connect()) as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT * FROM history
                    WHERE raw_text LIKE ? OR final_text LIKE ? OR preset_name LIKE ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def get(self, entry_id: int) -> HistoryEntry | None:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM history WHERE id = ?", (entry_id,)
            ).fetchone()
        return self._row_to_entry(row) if row else None

    def update_result(
        self,
        entry_id: int,
        *,
        dict_text: str,
        final_text: str,
        preset_id: str,
        preset_name: str,
        target_lang: str,
        llm_model: str,
    ) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                UPDATE history
                SET dict_text = ?, final_text = ?, preset_id = ?, preset_name = ?,
                    target_lang = ?, llm_model = ?
                WHERE id = ?
                """,
                (dict_text, final_text, preset_id, preset_name, target_lang, llm_model, entry_id),
            )
            conn.commit()

    def delete_many(self, ids: list[int]) -> int:
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute(
                f"DELETE FROM history WHERE id IN ({placeholders})", [int(i) for i in ids]
            )
            conn.commit()
            return cur.rowcount

    def clear_all(self) -> int:
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM history")
            conn.commit()
            return cur.rowcount

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> HistoryEntry:
        return HistoryEntry(
            id=int(row["id"]),
            created_at=str(row["created_at"]),
            raw_text=str(row["raw_text"]),
            dict_text=str(row["dict_text"]),
            final_text=str(row["final_text"]),
            source_lang=str(row["source_lang"]),
            target_lang=str(row["target_lang"]),
            preset_id=str(row["preset_id"]),
            preset_name=str(row["preset_name"]),
            asr_model=str(row["asr_model"]),
            llm_model=str(row["llm_model"]),
            duration_sec=float(row["duration_sec"]),
        )
