"""Base camera abstractions and shared frame helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class FramePacket:
    """Single captured frame with camera metadata."""

    frame_rgb: np.ndarray
    timestamp: float
    af_state: str = "Unknown"
    lens_position: float | None = None
    is_hw_mirrored: bool = False


def rotate_frame(frame: np.ndarray, rotation_deg: int) -> np.ndarray:
    """Rotate frame by 0, 90, 180, or 270 degrees clockwise."""
    rot = rotation_deg % 360
    if rot == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rot == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if rot == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


class CameraBackend(ABC):
    """Abstract camera source."""

    @abstractmethod
    def start(self) -> None:
        """Initialize and start streaming."""

    @abstractmethod
    def read_frame(self) -> FramePacket | None:
        """Return the latest RGB frame packet."""

    @abstractmethod
    def stop(self) -> None:
        """Stop streaming and release hardware resources."""

    def trigger_autofocus(self) -> bool:
        """Trigger autofocus cycle if supported by the camera."""
        return False

    @property
    def backend_name(self) -> str:
        return self.__class__.__name__
