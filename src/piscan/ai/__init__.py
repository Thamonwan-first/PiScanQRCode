"""AI object/ROI detection modules (Hailo-8 26 TOPS and mock/fallback)."""

from piscan.ai.base import Detection, ObjectDetector
from piscan.ai.hailo_detector import HailoDetector, create_detector, resolve_hef_path
from piscan.ai.mock_detector import MockDetector
from piscan.ai.postprocess import COCO_CLASSES, letterbox_image, parse_hailo_nms_detections

__all__ = [
    "COCO_CLASSES",
    "Detection",
    "HailoDetector",
    "MockDetector",
    "ObjectDetector",
    "create_detector",
    "letterbox_image",
    "parse_hailo_nms_detections",
    "resolve_hef_path",
]
