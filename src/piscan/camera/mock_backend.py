"""Mock camera backend supporting synthetic QR frames, image files, or OpenCV capture."""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

from piscan.camera.base import CameraBackend, FramePacket, rotate_frame
from piscan.config import CameraConfig


def generate_synthetic_qr_frame(
    payload: str = "WINNER-001",
    size: tuple[int, int] = (1280, 720),
    offset: tuple[int, int] = (0, 0),
    phone_frame: bool = True,
) -> np.ndarray:
    """Create a realistic RGB test frame containing a crisp QR code (optionally inside a phone outline)."""
    width, height = size
    canvas = np.full((height, width, 3), 30, dtype=np.uint8)

    # Subtle background gradient
    grad = np.linspace(22, 48, height, dtype=np.uint8)[:, None, None]
    canvas[:, :, :] = grad

    encoder = cv2.QRCodeEncoder_create()
    qr_gray = encoder.encode(payload)
    qr_size = min(width, height) // 3
    qr_resized = cv2.resize(qr_gray, (qr_size, qr_size), interpolation=cv2.INTER_NEAREST)

    pad = 24
    card_size = qr_size + pad * 2
    cx = width // 2 + offset[0]
    cy = height // 2 + offset[1]
    x1 = max(0, cx - card_size // 2)
    y1 = max(0, cy - card_size // 2)
    x2 = min(width, x1 + card_size)
    y2 = min(height, y1 + card_size)

    if phone_frame:
        bezel = 16
        bx1, by1 = max(0, x1 - bezel), max(0, y1 - bezel * 2)
        bx2, by2 = min(width, x2 + bezel), min(height, y2 + bezel * 2)
        cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (18, 22, 28), -1)
        cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (80, 95, 115), 3)

    canvas[y1:y2, x1:x2] = (255, 255, 255)
    qx1 = x1 + pad
    qy1 = y1 + pad
    qx2 = min(x2, qx1 + qr_resized.shape[1])
    qy2 = min(y2, qy1 + qr_resized.shape[0])
    qr_rgb = cv2.cvtColor(qr_resized[: qy2 - qy1, : qx2 - qx1], cv2.COLOR_GRAY2RGB)
    canvas[qy1:qy2, qx1:qx2] = qr_rgb
    return canvas


class MockCameraBackend(CameraBackend):
    """Camera backend for development, automated tests, and headless verification."""

    def __init__(
        self,
        config: CameraConfig,
        static_frames: list[np.ndarray] | None = None,
        synthetic_payload: str = "PRIZE-2026-WINNER-001",
    ) -> None:
        self._config = config
        self._static_frames = static_frames
        self._synthetic_payload = synthetic_payload
        self._cap: cv2.VideoCapture | None = None
        self._image_rgb: np.ndarray | None = None
        self._frame_idx = 0
        self._last_af_trigger = 0.0

    def start(self) -> None:
        if self._static_frames is not None:
            return

        source = self._config.mock_source.strip()
        if source:
            if source.isdigit():
                self._cap = cv2.VideoCapture(int(source))
            elif Path(source).exists():
                ext = Path(source).suffix.lower()
                if ext in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
                    bgr = cv2.imread(source)
                    if bgr is not None:
                        self._image_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                else:
                    self._cap = cv2.VideoCapture(source)

        if self._cap is None and self._image_rgb is None:
            w, h = self._config.sensor_size
            self._image_rgb = generate_synthetic_qr_frame(
                payload=self._synthetic_payload,
                size=(min(w, 1280), min(h, 720)),
            )

    def read_frame(self) -> FramePacket | None:
        frame_rgb: np.ndarray | None = None
        if self._static_frames is not None:
            if not self._static_frames:
                return None
            frame_rgb = self._static_frames[self._frame_idx % len(self._static_frames)].copy()
        elif self._cap is not None and self._cap.isOpened():
            ok, bgr = self._cap.read()
            if not ok:
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, bgr = self._cap.read()
            if ok:
                frame_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        elif self._image_rgb is not None:
            frame_rgb = self._image_rgb.copy()

        if frame_rgb is None:
            return None

        if self._config.hw_mirror:
            frame_rgb = cv2.flip(frame_rgb, 1)

        frame_rgb = rotate_frame(frame_rgb, self._config.preview_rotation)
        self._frame_idx += 1

        now = time.monotonic()
        af_state = "Scanning" if (now - self._last_af_trigger) < 0.6 else "Focused"
        return FramePacket(
            frame_rgb=frame_rgb,
            timestamp=now,
            af_state=af_state,
            lens_position=2.4,
            is_hw_mirrored=self._config.hw_mirror,
        )

    def trigger_autofocus(self) -> bool:
        self._last_af_trigger = time.monotonic()
        return True

    def stop(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    @property
    def backend_name(self) -> str:
        return "MockCamera"
