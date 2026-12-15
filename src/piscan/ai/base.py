"""Base AI detector types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Detection:
    """Detected object ROI in original frame pixel coordinates."""

    label: str
    class_id: int
    confidence: float
    bbox_xyxy: tuple[int, int, int, int]


class ObjectDetector(ABC):
    """Abstract detector interface for Hailo-8 or mock fallback."""

    @abstractmethod
    def start(self) -> None:
        """Load model and allocate NPU resources."""

    @abstractmethod
    def detect(self, frame_rgb: np.ndarray) -> list[Detection]:
        """Run object detection on an RGB uint8 frame."""

    @abstractmethod
    def stop(self) -> None:
        """Release NPU resources."""

    @property
    def is_accelerated(self) -> bool:
        return False

    @property
    def backend_name(self) -> str:
        return self.__class__.__name__
