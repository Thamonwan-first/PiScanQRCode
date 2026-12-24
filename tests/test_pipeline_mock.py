"""End-to-end integration test using MockCameraBackend, MockDetector, SQLiteStore, and KeyboardTyper."""

from __future__ import annotations

import subprocess
import threading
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


def test_pipeline_waits_for_popup_close_before_next_scan(tmp_path) -> None:
    popup_closed = threading.Event()
    typed_payloads: list[str] = []

    class FakeCdpTyper:
        def type_payload(self, text: str, press_enter: bool = True, esc_before_type: bool = False) -> bool:
            typed_payloads.append(text)
            return True

        def wait_until_popup_closed(self, cancel_event: threading.Event, poll_interval: float = 0.2) -> bool:
            while not cancel_event.is_set():
                if popup_closed.wait(timeout=0.02):
                    return True
            return False

        def send_escape(self, refocus_input: bool = False) -> bool:
            return True

    cfg = AppConfig()
    cfg.storage.db_path = str(tmp_path / "gate.db")
    cfg.actions.beep_enabled = False
    cfg.web = WebConfig(cdp_port=9222)
    cfg.keyboard = KeyboardConfig(
        enabled=True,
        backend="cdp",
        press_enter=True,
        esc_before_type=False,
        auto_esc_delay_sec=0.0,
        wait_for_popup_close=True,
    )

    frame1 = generate_synthetic_qr_frame(payload="STAR-PERSON-1", size=(1280, 720))
    frame2 = generate_synthetic_qr_frame(payload="STAR-PERSON-2", size=(1280, 720))
    camera = MockCameraBackend(cfg.camera, static_frames=[frame1, frame2, frame2])
    detector = MockDetector(
        static_detections=[Detection(label="cell phone", class_id=67, confidence=0.95, bbox_xyxy=(420, 120, 860, 600))]
    )
    store = SQLiteStore(cfg.storage.db_path)
    typer = KeyboardTyper(cfg.keyboard, web_config=cfg.web, cdp_typer=FakeCdpTyper())  # type: ignore[arg-type]

    pipeline = ScannerPipeline(
        config=cfg,
        camera=camera,
        detector=detector,
        store=store,
        keyboard=typer,
        audio=AudioFeedback(enabled=False),
    )

    camera.start()
    detector.start()
    try:
        snap1 = pipeline.process_single_step()
        assert snap1 is not None
        assert [q.payload for q in snap1.qr_results] == ["STAR-PERSON-1"]
        assert pipeline.is_waiting_for_close is True

        # While popup is still open on the web page, frame2 must not be scanned
        snap_blocked = pipeline.process_single_step()
        assert snap_blocked is not None
        assert snap_blocked.qr_results == ()
        assert snap_blocked.stats is not None
        assert snap_blocked.stats.waiting_for_close is True
        assert store.get_recent_scans(limit=10) and len(store.get_recent_scans(limit=10)) == 1

        # Closing the web popup unlocks the scanner for the next person
        popup_closed.set()
        deadline = time.monotonic() + 2.0
        while pipeline.is_waiting_for_close and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pipeline.is_waiting_for_close is False

        snap2 = pipeline.process_single_step()
        assert snap2 is not None
        assert [q.payload for q in snap2.qr_results] == ["STAR-PERSON-2"]

        deadline = time.monotonic() + 2.0
        while len(typed_payloads) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert typed_payloads == ["STAR-PERSON-1", "STAR-PERSON-2"]
    finally:
        pipeline.stop()
        store.close()
