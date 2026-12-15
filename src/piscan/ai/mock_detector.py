"""Mock / CPU-only no-op detector."""

from __future__ import annotations

import numpy as np

from piscan.ai.base import Detection, ObjectDetector


class MockDetector(ObjectDetector):
    """Returns optional predefined ROIs (or empty list so center-reticle handles QR decoding)."""

    def __init__(self, static_detections: list[Detection] | None = None) -> None:
        self._static_detections = static_detections or []

    def start(self) -> None:
        return None

    def detect(self, frame_rgb: np.ndarray) -> list[Detection]:
        return list(self._static_detections)

    def stop(self) -> None:
        return None

    @property
    def is_accelerated(self) -> bool:
        return False

    @property
    def backend_name(self) -> str:
        return "CPU Center-Reticle"
