"""End-to-end integration test using MockCameraBackend, MockDetector, SQLiteStore, and KeyboardTyper."""

from __future__ import annotations

import subprocess
import time

from piscan.actions.audio import AudioFeedback
from piscan.actions.keyboard import KeyboardTyper
from piscan.ai.base import Detection
from piscan.ai.mock_detector import MockDetector
from piscan.camera.mock_backend import MockCameraBackend, generate_synthetic_qr_frame
from piscan.config import AppConfig, KeyboardConfig, WebConfig
from piscan.pipeline.scanner_service import ScannerPipeline
from piscan.storage.sqlite_store import SQLiteStore


def test_end_to_end_pipeline_mock(tmp_path) -> None:
    cfg = AppConfig()
    cfg.storage.db_path = str(tmp_path / "e2e.db")
    cfg.actions.beep_enabled = False
    cfg.web = WebConfig(cdp_port=0)
    cfg.keyboard = KeyboardConfig(
        enabled=True,
        backend="wtype",
        press_enter=True,
        esc_before_type=True,
        auto_esc_delay_sec=0.0,
    )

    frame = generate_synthetic_qr_frame(payload="STAR-CHECK-777", size=(1280, 720))
    camera = MockCameraBackend(cfg.camera, static_frames=[frame])
    detector = MockDetector(
        static_detections=[Detection(label="cell phone", class_id=67, confidence=0.95, bbox_xyxy=(420, 120, 860, 600))]
    )
    store = SQLiteStore(cfg.storage.db_path)

    typed_cmds: list[list[str]] = []
    typer = KeyboardTyper(
        cfg.keyboard,
        web_config=cfg.web,
        runner=lambda cmd, **kw: typed_cmds.append(cmd) or subprocess.CompletedProcess(cmd, 0),
        which=lambda name: "/usr/bin/wtype" if name == "wtype" else None,
    )
    audio = AudioFeedback(enabled=False)

    pipeline = ScannerPipeline(
        config=cfg,
        camera=camera,
        detector=detector,
        store=store,
        keyboard=typer,
        audio=audio,
    )

    camera.start()
    detector.start()
    snap = pipeline.process_single_step()
    assert snap is not None
    assert len(snap.qr_results) == 1
    assert snap.qr_results[0].payload == "STAR-CHECK-777"

    deadline = time.monotonic() + 2.0
    while len(typed_cmds) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)

    assert typed_cmds == [
        ["/usr/bin/wtype", "-k", "Escape"],
        ["/usr/bin/wtype", "--", "STAR-CHECK-777"],
        ["/usr/bin/wtype", "-k", "Return"],
    ]
    recent = store.get_recent_scans(limit=1)
    assert len(recent) == 1
    assert recent[0].payload == "STAR-CHECK-777"

    pipeline.stop()
    store.close()
