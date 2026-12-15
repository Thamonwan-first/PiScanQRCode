"""Local scan history persistence in SQLite."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading


@dataclass(frozen=True)
class ScanRecord:
    """Single persisted QR scan event."""

    id: int
    payload: str
    source_roi: str
    scanned_at: str


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class SQLiteStore:
    """Thread-safe SQLite scan log with WAL mode."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload TEXT NOT NULL,
                    source_roi TEXT NOT NULL,
                    scanned_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def insert_scan(
        self,
        payload: str,
        source_roi: str,
        scanned_at: str | None = None,
    ) -> ScanRecord:
        ts = scanned_at or utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO scans (payload, source_roi, scanned_at)
                VALUES (?, ?, ?)
                """,
                (payload, source_roi, ts),
            )
            self._conn.commit()
            row_id = int(cur.lastrowid)
            row = self._conn.execute("SELECT * FROM scans WHERE id = ?", (row_id,)).fetchone()
            assert row is not None
            return self._row_to_record(row)

    def get_recent_scans(self, limit: int = 25) -> list[ScanRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM scans ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ScanRecord:
        return ScanRecord(
            id=int(row["id"]),
            payload=str(row["payload"]),
            source_roi=str(row["source_roi"]),
            scanned_at=str(row["scanned_at"]),
        )
