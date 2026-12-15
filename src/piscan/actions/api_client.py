"""Configurable Web API client and offline retry worker for prize claim recording."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Any, Callable

import httpx

from piscan.config import ApiConfig
from piscan.storage.sqlite_store import SQLiteStore, ScanRecord

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ApiClaimResult:
    """Normalized outcome of sending a scanned QR code to the Web API."""

    sync_status: str  # "claimed" | "already_claimed" | "invalid" | "pending" | "local_only"
    http_status: int | None = None
    winner_name: str = ""
    prize_name: str = ""
    api_message: str = ""
    should_retry: bool = False


def _extract_nested(data: Any, path: str) -> Any:
    """Support flat keys ('winner_name') or dotted paths ('data.winner.name')."""
    if not isinstance(data, dict) or not path:
        return None
    if path in data:
        return data[path]
    curr: Any = data
    for part in path.split("."):
        if isinstance(curr, dict) and part in curr:
            curr = curr[part]
        else:
            return None
    return curr


class PrizeApiClient:
    """HTTP client sending scanned prize QR codes to a configurable external Web API."""

    def __init__(
        self,
        config: ApiConfig,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._config = config
        self._client = httpx.Client(
            timeout=config.timeout_sec,
            headers=config.headers,
            transport=transport,
        )

    def submit_claim(self, record: ScanRecord) -> ApiClaimResult:
        """Send a single scan record to the configured API endpoint."""
        if not self._config.enabled or not self._config.url.strip():
            return ApiClaimResult(
                sync_status="local_only",
                api_message="บันทึกในเครื่อง (ยังไม่ได้เปิดใช้ API)",
            )

        body: dict[str, Any] = {
            self._config.payload_field: record.payload,
            "device_id": self._config.device_id,
            "scanned_at": record.scanned_at,
            "scan_id": record.id,
        }
        if self._config.extra_fields:
            body.update(self._config.extra_fields)

        method = self._config.method.upper()
        use_form = self._config.body_format.lower() == "form"
        send_kwargs: dict[str, Any] = {"data": body} if use_form else {"json": body}
        try:
            if method == "GET":
                resp = self._client.get(self._config.url, params=body)
            elif method == "PUT":
                resp = self._client.put(self._config.url, **send_kwargs)
            else:
                resp = self._client.post(self._config.url, **send_kwargs)
        except httpx.RequestError as exc:
            logger.warning("API request failed for scan %s: %s", record.id, exc)
            return ApiClaimResult(
                sync_status="pending",
                api_message=f"เชื่อมต่อ API ไม่ได้ (รอส่งซ้ำ): {exc.__class__.__name__}",
                should_retry=True,
            )

        return self._parse_response(resp)

    def _parse_response(self, resp: httpx.Response) -> ApiClaimResult:
        mapping = self._config.response_mapping
        data: dict[str, Any] = {}
        try:
            parsed = resp.json()
            if isinstance(parsed, dict):
                data = parsed
        except ValueError:
            data = {}

        winner_name = str(_extract_nested(data, mapping.winner_name_field) or "")
        prize_name = str(_extract_nested(data, mapping.prize_name_field) or "")
        raw_status = str(_extract_nested(data, mapping.status_field) or "").lower()
        message = str(_extract_nested(data, mapping.message_field) or "")
        success_val = _extract_nested(data, mapping.success_field)

        if 200 <= resp.status_code < 300:
            is_rejected = (
                success_val is False
                or success_val == 0
                or (isinstance(success_val, str) and success_val.strip().lower() in {"false", "0", "no"})
            )
            if is_rejected or raw_status in {"already_claimed", "duplicate", "used"}:
                status = "already_claimed" if raw_status in {"already_claimed", "duplicate", "used"} else "invalid"
                return ApiClaimResult(
                    sync_status=status,
                    http_status=resp.status_code,
                    winner_name=winner_name,
                    prize_name=prize_name,
                    api_message=message or "ไม่สามารถรับรางวัลได้",
                )
            return ApiClaimResult(
                sync_status="claimed",
                http_status=resp.status_code,
                winner_name=winner_name,
                prize_name=prize_name,
                api_message=message or "บันทึกผู้ได้รับรางวัลสำเร็จ",
            )

        if resp.status_code == 409 or raw_status in {"already_claimed", "duplicate", "used"}:
            return ApiClaimResult(
                sync_status="already_claimed",
                http_status=resp.status_code,
                winner_name=winner_name,
                prize_name=prize_name,
                api_message=message or "รหัสนี้รับรางวัลไปแล้ว",
            )

        if 400 <= resp.status_code < 500 and resp.status_code != 429:
            return ApiClaimResult(
                sync_status="invalid",
                http_status=resp.status_code,
                winner_name=winner_name,
                prize_name=prize_name,
                api_message=message or f"รหัสไม่ถูกต้อง (HTTP {resp.status_code})",
            )

        # 5xx or 429 rate-limit -> keep in pending queue for automatic retry
        return ApiClaimResult(
            sync_status="pending",
            http_status=resp.status_code,
            winner_name=winner_name,
            prize_name=prize_name,
            api_message=message or f"เซิร์ฟเวอร์ตอบกลับ HTTP {resp.status_code} (รอส่งซ้ำ)",
            should_retry=True,
        )

    def close(self) -> None:
        self._client.close()


class ApiSyncWorker:
    """Background worker that flushes pending scans when connectivity resumes."""

    def __init__(
        self,
        store: SQLiteStore,
        client: PrizeApiClient,
        config: ApiConfig,
        on_record_updated: Callable[[ScanRecord], None] | None = None,
    ) -> None:
        self._store = store
        self._client = client
        self._config = config
        self._on_record_updated = on_record_updated
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._force_all_pending = False
        self._thread: threading.Thread | None = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="ApiSyncWorker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def trigger_sync_now(self, force_all: bool = False) -> None:
        if force_all:
            self._force_all_pending = True
        self._wake_event.set()

    def sync_pending_once(self, ignore_retry_limit: bool = False) -> int:
        """Attempt to flush pending records once; returns number of newly synced records."""
        if not self._config.enabled:
            return 0

        max_retries = None if ignore_retry_limit else self._config.max_retries
        pending = self._store.get_pending_sync(max_retries=max_retries)
        synced_count = 0
        for rec in pending:
            if self._stop_event.is_set():
                break
            outcome = self._client.submit_claim(rec)
            updated = self._store.update_sync_result(
                rec.id,
                sync_status=outcome.sync_status,
                http_status=outcome.http_status,
                winner_name=outcome.winner_name,
                prize_name=outcome.prize_name,
                api_message=outcome.api_message,
                increment_retry=outcome.should_retry,
            )
            if updated is not None and self._on_record_updated is not None:
                self._on_record_updated(updated)
            if not outcome.should_retry:
                synced_count += 1
        return synced_count

    def _run(self) -> None:
        interval = max(2.0, float(self._config.retry_interval_sec))
        while not self._stop_event.is_set():
            force_all = self._force_all_pending
            self._force_all_pending = False
            try:
                self.sync_pending_once(ignore_retry_limit=force_all)
            except Exception as exc:
                logger.exception("Unexpected error in ApiSyncWorker: %s", exc)
            self._wake_event.wait(timeout=interval)
            self._wake_event.clear()
