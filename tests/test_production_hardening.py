"""Tests for production hardening: config env overrides, HEF auto-detect, log rotation, and loop recovery."""

from __future__ import annotations

import logging
import time

import httpx

from piscan.actions.api_client import PrizeApiClient
from piscan.actions.audio import AudioFeedback
from piscan.ai.hailo_detector import resolve_hef_path
from piscan.ai.mock_detector import MockDetector
from piscan.camera.base import CameraBackend, FramePacket
from piscan.camera.mock_backend import generate_synthetic_qr_frame
from piscan.camera.picam2_backend import Picamera2Backend, create_camera_backend
from piscan.config import AppConfig, CameraConfig, load_config
from piscan.logging_setup import setup_logging
from piscan.pipeline.scanner_service import ScannerPipeline
from piscan.storage.sqlite_store import SQLiteStore


def test_load_config_env_overrides(monkeypatch, tmp_path) -> None:
    cfg_file = tmp_path / "prod.yaml"
    cfg_file.write_text("api:\n  url: 'http://old.local'\n", encoding="utf-8")

    monkeypatch.setenv("PISCAN_CONFIG", str(cfg_file))
    monkeypatch.setenv("PISCAN_API_URL", "https://prod.example.com/claim")
    monkeypatch.setenv("PISCAN_API_TOKEN", "secret-token-123")
    monkeypatch.setenv("PISCAN_API_KEY", "k-999")
    monkeypatch.setenv("PISCAN_DEVICE_ID", "pi5-booth-7")

    cfg = load_config()
    assert cfg.api.url == "https://prod.example.com/claim"
    assert cfg.api.headers["Authorization"] == "Bearer secret-token-123"
    assert cfg.api.headers["X-API-Key"] == "k-999"
    assert cfg.api.device_id == "pi5-booth-7"


def test_resolve_hef_path_falls_back_to_hailo8_filename(tmp_path) -> None:
    hef = tmp_path / "yolov8s_h8.hef"
    hef.write_bytes(b"hef")
    missing = tmp_path / "yolov8s.hef"

    assert resolve_hef_path(str(missing)) == str(hef)
    assert resolve_hef_path(str(tmp_path / "nope.hef")) == str(hef)


def test_setup_logging_creates_rotating_file_without_duplicate_handlers(tmp_path) -> None:
    root = logging.getLogger()
    orig_handlers = list(root.handlers)
    try:
        root.handlers.clear()
        setup_logging(log_dir=tmp_path)
        setup_logging(log_dir=tmp_path)
        assert (tmp_path / "piscan.log").exists()
        assert len(root.handlers) == 2
    finally:
        for h in root.handlers:
            h.close()
        root.handlers = orig_handlers


def test_pipeline_recovers_after_camera_errors(tmp_path) -> None:
    frame = generate_synthetic_qr_frame(payload="RECOVER-OK", size=(800, 600))

    class FlakyCamera(CameraBackend):
        def __init__(self) -> None:
            self.starts = 0
            self.stops = 0
            self.reads = 0

        def start(self) -> None:
            self.starts += 1

        def read_frame(self) -> FramePacket | None:
            self.reads += 1
            if self.starts == 1:
                raise RuntimeError("transient CSI glitch")
            return FramePacket(frame_rgb=frame, timestamp=time.monotonic(), af_state="Focused")

        def stop(self) -> None:
            self.stops += 1

    cfg = AppConfig()
    cfg.camera.fps = 200
    cfg.storage.db_path = str(tmp_path / "recover.db")
    cfg.api.enabled = False
    cfg.actions.beep_enabled = False

    cam = FlakyCamera()
    store = SQLiteStore(cfg.storage.db_path)
    api_client = PrizeApiClient(cfg.api, transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    pipeline = ScannerPipeline(
        config=cfg,
        camera=cam,
        detector=MockDetector(),
        store=store,
        api_client=api_client,
        audio=AudioFeedback(enabled=False),
    )

    pipeline.start()
    try:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if store.get_recent_scans(limit=1):
                break
            time.sleep(0.05)
    finally:
        pipeline.stop()
        api_client.close()
        store.close()

    assert cam.starts >= 2
    assert cam.stops >= 1


def test_picamera2_mode_never_falls_back_to_mock(monkeypatch) -> None:
    monkeypatch.setattr(Picamera2Backend, "is_available", staticmethod(lambda: False))
    try:
        create_camera_backend(CameraConfig(backend="picamera2"), force_mock=False)
        assert False, "Expected RuntimeError when picamera2 is unavailable"
    except RuntimeError as exc:
        assert "picamera2" in str(exc).lower()
