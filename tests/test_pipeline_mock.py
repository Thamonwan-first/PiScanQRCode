"""End-to-end integration test using MockCameraBackend, MockDetector, SQLiteStore, and Mock API."""

from __future__ import annotations

import time

import httpx

from piscan.actions.api_client import PrizeApiClient
from piscan.actions.audio import AudioFeedback
from piscan.ai.base import Detection
from piscan.ai.mock_detector import MockDetector
from piscan.camera.mock_backend import MockCameraBackend, generate_synthetic_qr_frame
from piscan.config import AppConfig
from piscan.pipeline.scanner_service import ScannerPipeline
from piscan.storage.sqlite_store import SQLiteStore


def test_end_to_end_pipeline_mock(tmp_path) -> None:
    cfg = AppConfig()
    cfg.storage.db_path = str(tmp_path / "e2e.db")
    cfg.api.url = "https://api.test/claim"
    cfg.actions.beep_enabled = False

    frame = generate_synthetic_qr_frame(payload="PRIZE-E2E-777", size=(1280, 720))
    camera = MockCameraBackend(cfg.camera, static_frames=[frame])
    detector = MockDetector(
        static_detections=[Detection(label="cell phone", class_id=67, confidence=0.95, bbox_xyxy=(420, 120, 860, 600))]
    )
    store = SQLiteStore(cfg.storage.db_path)

    def api_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": True,
                "status": "claimed",
                "winner_name": "คุณสมศรี",
                "prize_name": "รางวัลที่ 1",
                "message": "OK",
            },
        )

    api_client = PrizeApiClient(cfg.api, transport=httpx.MockTransport(api_handler))
    audio = AudioFeedback(enabled=False)

    updated_events = []
    pipeline = ScannerPipeline(
        config=cfg,
        camera=camera,
        detector=detector,
        store=store,
        api_client=api_client,
        audio=audio,
        on_record_updated=lambda rec: updated_events.append(rec),
    )

    camera.start()
    detector.start()
    snap = pipeline.process_single_step()
    assert snap is not None
    assert len(snap.qr_results) == 1
    assert snap.qr_results[0].payload == "PRIZE-E2E-777"

    # Wait briefly for async API claim thread to finish updating SQLite
    deadline = time.monotonic() + 2.0
    while not updated_events and time.monotonic() < deadline:
        time.sleep(0.02)

    assert len(updated_events) == 1
    rec = store.get_recent_scans(limit=1)[0]
    assert rec.payload == "PRIZE-E2E-777"
    assert rec.sync_status == "claimed"
    assert rec.winner_name == "คุณสมศรี"
    assert rec.prize_name == "รางวัลที่ 1"

    pipeline.stop()
    api_client.close()
    store.close()
