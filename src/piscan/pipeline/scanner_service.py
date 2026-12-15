"""Threaded scanner pipeline independent of Qt so it runs in both GUI and headless tests."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
import time
from typing import Callable

import numpy as np

from piscan.actions.api_client import ApiSyncWorker, PrizeApiClient
from piscan.actions.audio import AudioFeedback
from piscan.actions.gpio_trigger import GpioTrigger
from piscan.ai.base import Detection, ObjectDetector
from piscan.camera.base import CameraBackend
from piscan.config import AppConfig
from piscan.qr.decoder import QRDecodeResult, QRDecoder
from piscan.qr.dedup import ScanDeduplicator
from piscan.storage.sqlite_store import SQLiteStore, ScanRecord

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineStats:
    fps: float
    infer_ms: float
    af_state: str
    camera_backend: str
    ai_backend: str
    ai_accelerated: bool
    qr_engine: str
    pending_sync_count: int


@dataclass(frozen=True)
class PipelineSnapshot:
    frame_rgb: np.ndarray
    detections: tuple[Detection, ...] = ()
    qr_results: tuple[QRDecodeResult, ...] = ()
    stats: PipelineStats | None = None
    is_hw_mirrored: bool = False


class ScannerPipeline:
    """Coordinates Camera -> Hailo-8 ROI -> QR Decoder -> SQLite + Web API sync."""

    def __init__(
        self,
        config: AppConfig,
        camera: CameraBackend,
        detector: ObjectDetector,
        store: SQLiteStore,
        api_client: PrizeApiClient,
        audio: AudioFeedback | None = None,
        gpio: GpioTrigger | None = None,
        on_frame: Callable[[PipelineSnapshot], None] | None = None,
        on_scan: Callable[[ScanRecord], None] | None = None,
        on_record_updated: Callable[[ScanRecord], None] | None = None,
    ) -> None:
        self._config = config
        self._camera = camera
        self._detector = detector
        self._store = store
        self._api_client = api_client
        self._audio = audio or AudioFeedback(enabled=config.actions.beep_enabled)
        self._gpio = gpio or GpioTrigger(config.actions)
        self._decoder = QRDecoder(config.qr)
        self._dedup = ScanDeduplicator(config.qr.cooldown_seconds)
        self._sync_worker = ApiSyncWorker(
            store=store,
            client=api_client,
            config=config.api,
            on_record_updated=self._handle_record_update,
        )

        self._on_frame = on_frame
        self._on_scan = on_scan
        self._on_record_updated = on_record_updated

        self._stop_event = threading.Event()
        self._paused = False
        self._thread: threading.Thread | None = None
        self._last_detections: list[Detection] = []
        self._last_infer_ms = 0.0
        self._frame_idx = 0
        self._pending_sync_count = store.count_pending()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._camera.start()
        self._detector.start()
        self._sync_worker.start()
        self._thread = threading.Thread(target=self._loop, name="ScannerPipeline", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._sync_worker.stop()
        self._detector.stop()
        self._camera.stop()
        self._gpio.close()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def set_callbacks(
        self,
        on_frame: Callable[[PipelineSnapshot], None] | None = None,
        on_scan: Callable[[ScanRecord], None] | None = None,
        on_record_updated: Callable[[ScanRecord], None] | None = None,
    ) -> None:
        """Register UI or observer callbacks before starting the pipeline."""
        self._on_frame = on_frame
        self._on_scan = on_scan
        self._on_record_updated = on_record_updated

    @property
    def is_paused(self) -> bool:
        return self._paused

    def trigger_autofocus(self) -> bool:
        return self._camera.trigger_autofocus()

    def trigger_sync_now(self) -> None:
        if not self._sync_worker.is_running():
            self._sync_worker.start()
        self._sync_worker.trigger_sync_now(force_all=True)

    def process_single_step(self, fps_override: float | None = None) -> PipelineSnapshot | None:
        """Execute one capture -> detect -> decode iteration (useful for deterministic tests)."""
        pkt = self._camera.read_frame()
        if pkt is None:
            return None

        self._frame_idx += 1
        detections: list[Detection] = self._last_detections
        qr_results: list[QRDecodeResult] = []

        if not self._paused:
            infer_interval = max(1, int(self._config.hailo.infer_every_n_frames))
            if self._frame_idx % infer_interval == 1 or infer_interval == 1:
                t0 = time.perf_counter()
                try:
                    detections = self._detector.detect(pkt.frame_rgb)
                    self._last_infer_ms = (time.perf_counter() - t0) * 1000.0
                    self._last_detections = detections
                except Exception as exc:
                    logger.warning("AI detector error on frame %d: %s", self._frame_idx, exc)
                    detections = []

            qr_results = self._decoder.decode_frame(
                pkt.frame_rgb,
                detections=detections,
                crop_padding_ratio=self._config.hailo.crop_padding_ratio,
                is_hw_mirrored=pkt.is_hw_mirrored,
            )

            for qr in qr_results:
                if self._dedup.should_accept(qr.payload):
                    self._handle_new_qr(qr)

        stats = PipelineStats(
            fps=fps_override if fps_override is not None else float(self._config.camera.fps),
            infer_ms=self._last_infer_ms,
            af_state=pkt.af_state,
            camera_backend=self._camera.backend_name,
            ai_backend=self._detector.backend_name,
            ai_accelerated=self._detector.is_accelerated,
            qr_engine=self._decoder.engine_name,
            pending_sync_count=self._pending_sync_count,
        )
        snapshot = PipelineSnapshot(
            frame_rgb=pkt.frame_rgb,
            detections=tuple(detections),
            qr_results=tuple(qr_results),
            stats=stats,
            is_hw_mirrored=pkt.is_hw_mirrored,
        )
        if self._on_frame is not None:
            self._on_frame(snapshot)
        return snapshot

    def _handle_new_qr(self, qr: QRDecodeResult) -> None:
        initial_status = "pending" if self._config.api.enabled else "local_only"
        record = self._store.insert_scan(
            payload=qr.payload,
            source_roi=qr.source_roi,
            sync_status=initial_status,
        )
        if initial_status == "pending":
            self._pending_sync_count += 1
        if self._on_scan is not None:
            self._on_scan(record)

        if not self._config.api.enabled:
            self._audio.play_success()
            self._gpio.pulse_success()
            return

        if not self._sync_worker.is_running():
            self._sync_worker.start()
        self._sync_worker.trigger_sync_now(force_all=False)

    def _handle_record_update(self, record: ScanRecord) -> None:
        self._pending_sync_count = self._store.count_pending()
        if record.sync_status in {"claimed", "local_only"}:
            self._audio.play_success()
            self._gpio.pulse_success()
        elif record.sync_status in {"already_claimed", "invalid"}:
            self._audio.play_error()

        if self._on_record_updated is not None:
            self._on_record_updated(record)

    def _restart_camera(self) -> None:
        logger.warning("Attempting camera recovery restart...")
        try:
            self._camera.stop()
        except Exception as exc:
            logger.warning("Camera stop during recovery failed: %s", exc)
        self._stop_event.wait(timeout=0.5)
        if self._stop_event.is_set():
            return
        try:
            self._camera.start()
            logger.info("Camera recovery restart succeeded.")
        except Exception as exc:
            logger.error("Camera recovery start failed: %s", exc)

    def _loop(self) -> None:
        target_dt = 1.0 / max(1, int(self._config.camera.fps))
        fps_ema = float(self._config.camera.fps)
        prev_t = time.monotonic() - target_dt
        consecutive_errors = 0

        while not self._stop_event.is_set():
            loop_start = time.monotonic()
            now = time.monotonic()
            dt = max(1e-4, now - prev_t)
            prev_t = now
            fps_ema = 0.85 * fps_ema + 0.15 * (1.0 / dt)

            try:
                snap = self.process_single_step(fps_override=fps_ema)
                if snap is None:
                    consecutive_errors += 1
                    if consecutive_errors == 1 or consecutive_errors % 15 == 0:
                        logger.warning("Camera returned empty frame (%d consecutive)", consecutive_errors)
                else:
                    consecutive_errors = 0
            except Exception as exc:
                consecutive_errors += 1
                if consecutive_errors == 1 or consecutive_errors % 10 == 0:
                    logger.exception("Scanner loop error (%d consecutive): %s", consecutive_errors, exc)
                self._stop_event.wait(timeout=0.2)

            if consecutive_errors >= 15 and not self._stop_event.is_set():
                consecutive_errors = 0
                self._restart_camera()

            elapsed = time.monotonic() - loop_start
            sleep_for = target_dt - elapsed
            if sleep_for > 0:
                self._stop_event.wait(timeout=sleep_for)
