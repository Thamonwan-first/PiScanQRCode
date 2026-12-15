"""Hailo-8 AI HAT+ (26 TOPS) object/ROI detector via hailo_platform."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from piscan.ai.base import Detection, ObjectDetector
from piscan.ai.mock_detector import MockDetector
from piscan.ai.postprocess import letterbox_image, parse_hailo_nms_detections
from piscan.config import HailoConfig

logger = logging.getLogger(__name__)

_FALLBACK_HEF_NAMES: tuple[str, ...] = (
    "yolov8s.hef",
    "yolov8s_h8.hef",
    "yolov8m.hef",
    "yolov8m_h8.hef",
    "yolov8n.hef",
)


def resolve_hef_path(configured_path: str) -> str | None:
    """Return configured .hef path if present, else probe standard Hailo-8 model filenames."""
    cfg = Path(configured_path)
    if cfg.is_file():
        return str(cfg)

    search_dirs = [cfg.parent, Path("/usr/share/hailo-models")]
    seen_dirs: set[Path] = set()
    for directory in search_dirs:
        if directory in seen_dirs or not directory.is_dir():
            continue
        seen_dirs.add(directory)
        for name in _FALLBACK_HEF_NAMES:
            candidate = directory / name
            if candidate.is_file():
                logger.info("Configured HEF %s missing; auto-selected %s", configured_path, candidate)
                return str(candidate)
    return None


class HailoDetector(ObjectDetector):
    """Hardware-accelerated detector running a compiled .hef on Hailo-8 over PCIe."""

    def __init__(self, config: HailoConfig, hef_path: str | None = None) -> None:
        self._config = config
        self._hef_path = hef_path or config.hef_path
        self._target: Any = None
        self._network_group: Any = None
        self._ng_ctx: Any = None
        self._infer_ctx: Any = None
        self._infer_pipeline: Any = None
        self._input_name: str = ""
        self._input_size: tuple[int, int] = (640, 640)
        self._output_names: list[str] = []
        self._allowed_classes = {c.strip() for c in config.target_classes if c.strip()}

    @staticmethod
    def is_available(hef_path: str) -> bool:
        if not Path(hef_path).exists():
            return False
        if not Path("/dev/hailo0").exists():
            return False
        try:
            import hailo_platform  # noqa: F401
            return True
        except ImportError:
            return False

    def start(self) -> None:
        from hailo_platform import (
            ConfigureParams,
            FormatType,
            HEF,
            HailoStreamInterface,
            InferVStreams,
            InputVStreamParams,
            OutputVStreamParams,
            VDevice,
        )

        hef = HEF(self._hef_path)
        self._target = VDevice()
        configure_params = ConfigureParams.create_from_hef(
            hef=hef,
            interface=HailoStreamInterface.PCIe,
        )
        network_groups = self._target.configure(hef, configure_params)
        self._network_group = network_groups[0]
        ng_params = self._network_group.create_params()

        in_info = hef.get_input_vstream_infos()[0]
        self._input_name = in_info.name
        in_h, in_w = int(in_info.shape[0]), int(in_info.shape[1])
        self._input_size = (in_w, in_h)
        self._output_names = [info.name for info in hef.get_output_vstream_infos()]

        in_params = InputVStreamParams.make_from_network_group(
            self._network_group,
            quantized=True,
            format_type=FormatType.UINT8,
        )
        out_params = OutputVStreamParams.make_from_network_group(
            self._network_group,
            quantized=False,
            format_type=FormatType.FLOAT32,
        )

        self._ng_ctx = self._network_group.activate(ng_params)
        self._ng_ctx.__enter__()
        self._infer_ctx = InferVStreams(self._network_group, in_params, out_params)
        self._infer_pipeline = self._infer_ctx.__enter__()
        logger.info("Hailo-8 initialized (%s, input=%s)", self._hef_path, self._input_size)

    def detect(self, frame_rgb: np.ndarray) -> list[Detection]:
        if self._infer_pipeline is None:
            return []

        padded, meta = letterbox_image(frame_rgb, self._input_size)
        input_batch = np.expand_dims(padded, axis=0)
        results = self._infer_pipeline.infer({self._input_name: input_batch})
        raw_out = results[self._output_names[0]] if self._output_names else next(iter(results.values()))
        return parse_hailo_nms_detections(
            raw_out,
            meta=meta,
            conf_threshold=self._config.confidence_threshold,
            allowed_classes=self._allowed_classes or None,
        )

    def stop(self) -> None:
        if self._infer_ctx is not None:
            try:
                self._infer_ctx.__exit__(None, None, None)
            finally:
                self._infer_ctx = None
                self._infer_pipeline = None
        if self._ng_ctx is not None:
            try:
                self._ng_ctx.__exit__(None, None, None)
            finally:
                self._ng_ctx = None
        if self._target is not None:
            try:
                self._target.release()
            finally:
                self._target = None

    @property
    def is_accelerated(self) -> bool:
        return True

    @property
    def backend_name(self) -> str:
        return "Hailo-8 (26 TOPS)"


def create_detector(config: HailoConfig, force_mock: bool = False) -> ObjectDetector:
    """Create HailoDetector when hardware & .hef exist, otherwise safe MockDetector."""
    if not force_mock and config.enabled:
        resolved_hef = resolve_hef_path(config.hef_path)
        if resolved_hef and HailoDetector.is_available(resolved_hef):
            return HailoDetector(config, hef_path=resolved_hef)

    if config.enabled and not force_mock:
        logger.warning(
            "Hailo-8 unavailable (checked /dev/hailo0, hailo_platform, %s); running CPU/center-reticle mode.",
            config.hef_path,
        )
    return MockDetector()
