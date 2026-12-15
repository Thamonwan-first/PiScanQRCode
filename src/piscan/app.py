"""CLI & GUI entry point for PiScanQRCode."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time

from piscan.actions.api_client import PrizeApiClient
from piscan.ai.hailo_detector import create_detector
from piscan.camera.picam2_backend import create_camera_backend
from piscan.config import AppConfig, load_config
from piscan.logging_setup import setup_logging
from piscan.pipeline.scanner_service import ScannerPipeline
from piscan.storage.sqlite_store import SQLiteStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PiScanQRCode — Raspberry Pi 5 AI QR Scanner")
    parser.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    parser.add_argument("--mock", action="store_true", help="Force mock camera and mock AI detector")
    parser.add_argument("--windowed", action="store_true", help="Disable fullscreen kiosk mode")
    parser.add_argument("--headless", action="store_true", help="Run without Qt GUI (CLI/service mode)")
    parser.add_argument("--smoke-test", action="store_true", help="Run briefly and exit cleanly")
    return parser.parse_args(argv)


def _run_headless(cfg: AppConfig, pipeline: ScannerPipeline, store: SQLiteStore, smoke_test: bool) -> int:
    pipeline.start()
    try:
        if smoke_test:
            time.sleep(0.8)
            return 0
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        pipeline.stop()
        store.close()


def _configure_wayland_env() -> None:
    """Auto-detect local Wayland compositor socket when launched from an SSH tty."""
    if "QT_QPA_PLATFORM" in os.environ:
        return
    if os.environ.get("WAYLAND_DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "wayland"
        return
    if os.environ.get("DISPLAY"):
        return

    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for sock in ("wayland-0", "wayland-1"):
        if os.path.exists(os.path.join(runtime_dir, sock)):
            os.environ["XDG_RUNTIME_DIR"] = runtime_dir
            os.environ["WAYLAND_DISPLAY"] = sock
            os.environ["QT_QPA_PLATFORM"] = "wayland"
            return


def _run_gui(
    cfg: AppConfig,
    pipeline: ScannerPipeline,
    store: SQLiteStore,
    windowed: bool,
    smoke_test: bool,
) -> int:
    _configure_wayland_env()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from piscan.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow(cfg, pipeline, store, windowed=windowed)
    pipeline.set_callbacks(
        on_frame=window.emit_frame,
        on_scan=window.emit_scan,
        on_record_updated=window.emit_record_updated,
    )

    window.show()
    pipeline.start()

    if smoke_test:
        QTimer.singleShot(800, app.quit)

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    rc = app.exec()
    pipeline.stop()
    store.close()
    return int(rc)


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = parse_args(argv)
    cfg = load_config(args.config)

    store = SQLiteStore(cfg.storage.db_path)
    api_client = PrizeApiClient(cfg.api)
    camera = create_camera_backend(cfg.camera, force_mock=args.mock)
    detector = create_detector(cfg.hailo, force_mock=args.mock)
    pipeline = ScannerPipeline(
        config=cfg,
        camera=camera,
        detector=detector,
        store=store,
        api_client=api_client,
        on_scan=lambda rec: logging.info("Scanned QR [%s]: %s", rec.sync_status, rec.payload),
        on_record_updated=lambda rec: logging.info(
            "API Result [%s] winner=%s prize=%s msg=%s",
            rec.sync_status,
            rec.winner_name,
            rec.prize_name,
            rec.api_message,
        ),
    )

    try:
        if args.headless:
            return _run_headless(cfg, pipeline, store, smoke_test=args.smoke_test)
        return _run_gui(cfg, pipeline, store, windowed=args.windowed, smoke_test=args.smoke_test)
    finally:
        api_client.close()


if __name__ == "__main__":
    raise SystemExit(main())
