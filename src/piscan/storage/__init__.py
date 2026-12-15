"""Local SQLite persistence for scan history and API offline queue."""

from piscan.storage.sqlite_store import ScanRecord, SQLiteStore

__all__ = ["SQLiteStore", "ScanRecord"]
