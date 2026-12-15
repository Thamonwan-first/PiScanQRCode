"""Picamera2 backend for Raspberry Pi Camera Module 3 (Sony IMX708)."""

from __future__ import annotations

import logging
import time
from typing import Any

from piscan.camera.base import CameraBackend, FramePacket, rotate_frame
from piscan.camera.mock_backend import MockCameraBackend
from piscan.config import CameraConfig

logger = logging.getLogger(__name__)

_AF_STATE_NAMES = {
    0: "Idle",
    1: "Scanning",
    2: "Focused",
    3: "Failed",
}


class Picamera2Backend(CameraBackend):
    """Camera Module 3 backend with continuous autofocus and optional hardware flip."""

    def __init__(self, config: CameraConfig) -> None:
        self._config = config
        self._picam2: Any = None
        self._controls_mod: Any = None

    @staticmethod
    def is_available() -> bool:
        try:
            import libcamera  # noqa: F401
            from picamera2 import Picamera2  # noqa: F401
            return True
        except ImportError:
            return False

    def start(self) -> None:
        from libcamera import Transform, controls
        from picamera2 import Picamera2

        self._controls_mod = controls
        self._picam2 = Picamera2()

        transform = Transform(hflip=1) if self._config.hw_mirror else Transform()
        width, height = self._config.sensor_size

        video_cfg = self._picam2.create_video_configuration(
            # In Picamera2/libcamera, "BGR888" outputs true [R, G, B] bytes in memory for Qt & Hailo
            main={"size": (width, height), "format": "BGR888"},
            transform=transform,
            buffer_count=4,
        )
        self._picam2.configure(video_cfg)
        self._picam2.start()

        af_mode_map = {
            "continuous": controls.AfModeEnum.Continuous,
            "auto": controls.AfModeEnum.Auto,
            "manual": controls.AfModeEnum.Manual,
        }
        af_speed_map = {
            "normal": controls.AfSpeedEnum.Normal,
            "fast": controls.AfSpeedEnum.Fast,
        }

        ctrl_dict: dict[str, Any] = {
            "AfMode": af_mode_map.get(self._config.af_mode.lower(), controls.AfModeEnum.Continuous),
            "AfSpeed": af_speed_map.get(self._config.af_speed.lower(), controls.AfSpeedEnum.Fast),
        }
        try:
            self._picam2.set_controls(ctrl_dict)
        except Exception as exc:
            logger.warning("Failed to set IMX708 AF controls: %s", exc)

    def read_frame(self) -> FramePacket | None:
        if self._picam2 is None:
            return None

        request = self._picam2.capture_request()
        try:
            frame = request.make_array("main")
            metadata = request.get_metadata() or {}
        finally:
            request.release()

        frame = rotate_frame(frame, self._config.preview_rotation)
        af_code = metadata.get("AfState")
        af_state = _AF_STATE_NAMES.get(af_code, "Active") if af_code is not None else "Active"
        lens_pos = metadata.get("LensPosition")

        return FramePacket(
            frame_rgb=frame,
            timestamp=time.monotonic(),
            af_state=af_state,
            lens_position=float(lens_pos) if lens_pos is not None else None,
            is_hw_mirrored=self._config.hw_mirror,
        )

    def trigger_autofocus(self) -> bool:
        if self._picam2 is None or self._controls_mod is None:
            return False
        try:
            self._picam2.set_controls({
                "AfMode": self._controls_mod.AfModeEnum.Continuous,
                "AfTrigger": self._controls_mod.AfTriggerEnum.Start,
            })
            return True
        except Exception as exc:
            logger.warning("Autofocus trigger failed: %s", exc)
            return False

    def stop(self) -> None:
        if self._picam2 is not None:
            try:
                self._picam2.stop()
                self._picam2.close()
            finally:
                self._picam2 = None

    @property
    def backend_name(self) -> str:
        return "Picamera2 (IMX708)"


def create_camera_backend(config: CameraConfig, force_mock: bool = False) -> CameraBackend:
    """Select Picamera2 on Raspberry Pi or fall back to MockCameraBackend."""
    mode = "mock" if force_mock else config.backend.lower()
    if mode == "picamera2":
        if not Picamera2Backend.is_available():
            raise RuntimeError("Picamera2 backend requested but picamera2/libcamera is not installed.")
        return Picamera2Backend(config)

    if mode == "auto" and Picamera2Backend.is_available():
        try:
            # Verify at least one camera is enumerated before committing
            from picamera2 import Picamera2
            if Picamera2.global_camera_info():
                return Picamera2Backend(config)
            logger.warning("Picamera2 installed, but no camera detected; using MockCameraBackend.")
        except Exception as exc:
            logger.warning("Picamera2 probe failed (%s); falling back to MockCameraBackend.", exc)

    return MockCameraBackend(config)
