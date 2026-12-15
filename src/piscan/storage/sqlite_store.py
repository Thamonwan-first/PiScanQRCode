"""Thread-safe SQLite storage for winner QR scans and Web API sync queue."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading


@dataclass(frozen=True)
class ScanRecord:
    """Persisted QR scan and API claim status."""

    id: int
    payload: str
    source_roi: str
    scanned_at: str
    sync_status: str  # "pending" | "claimed" | "already_claimed" | "invalid" | "local_only"
    http_status: int | None = None
    winner_name: str = ""
    prize_name: str = ""
    api_message: str = ""
    retry_count: int = 0
    synced_at: str | None = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class SQLiteStore:
    """SQLite persistence with WAL mode and offline API retry queue."""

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
                    scanned_at TEXT NOT NULL,
                    sync_status TEXT NOT NULL DEFAULT 'pending',
                    http_status INTEGER,
                    winner_name TEXT NOT NULL DEFAULT '',
                    prize_name TEXT NOT NULL DEFAULT '',
                    api_message TEXT NOT NULL DEFAULT '',
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    synced_at TEXT
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_scans_sync_status ON scans(sync_status);"
            )
            self._conn.commit()

    def insert_scan(
        self,
        payload: str,
        source_roi: str,
        sync_status: str = "pending",
        scanned_at: str | None = None,
    ) -> ScanRecord:
        ts = scanned_at or utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO scans (payload, source_roi, scanned_at, sync_status)
                VALUES (?, ?, ?, ?)
                """,
                (payload, source_roi, ts, sync_status),
            )
            self._conn.commit()
            row_id = int(cur.lastrowid)
            return self.get_by_id(row_id)  # type: ignore[return-value]

    def get_by_id(self, scan_id: int) -> ScanRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
            return self._row_to_record(row) if row is not None else None

    def update_sync_result(
        self,
        scan_id: int,
        sync_status: str,
        http_status: int | None = None,
        winner_name: str = "",
        prize_name: str = "",
        api_message: str = "",
        increment_retry: bool = False,
    ) -> ScanRecord | None:
        synced_at = utc_now_iso() if sync_status in {"claimed", "already_claimed", "invalid"} else None
        with self._lock:
            self._conn.execute(
                """
                UPDATE scans
                SET sync_status = ?,
                    http_status = ?,
                    winner_name = ?,
                    prize_name = ?,
                    api_message = ?,
                    retry_count = retry_count + ?,
                    synced_at = COALESCE(?, synced_at)
                WHERE id = ?
                """,
                (
                    sync_status,
                    http_status,
                    winner_name,
                    prize_name,
                    api_message,
                    1 if increment_retry else 0,
                    synced_at,
                    scan_id,
                ),
            )
            self._conn.commit()
            return self.get_by_id(scan_id)

    def get_pending_sync(self, max_retries: int | None = 20, limit: int = 50) -> list[ScanRecord]:
        with self._lock:
            if max_retries is None:
                rows = self._conn.execute(
                    """
                    SELECT * FROM scans
                    WHERE sync_status = 'pending'
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM scans
                    WHERE sync_status = 'pending' AND retry_count < ?
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (max_retries, limit),
                ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def count_pending(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM scans WHERE sync_status = 'pending'"
            ).fetchone()
            return int(row["cnt"]) if row is not None else 0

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
            sync_status=str(row["sync_status"]),
            http_status=int(row["http_status"]) if row["http_status"] is not None else None,
            winner_name=str(row["winner_name"]),
            prize_name=str(row["prize_name"]),
            api_message=str(row["api_message"]),
            retry_count=int(row["retry_count"]),
            synced_at=str(row["synced_at"]) if row["synced_at"] is not None else None,
        )
