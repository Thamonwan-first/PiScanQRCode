"""Preprocessing and Hailo-8 YOLOv8 NMS postprocessing utilities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from piscan.ai.base import Detection

COCO_CLASSES: tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)


@dataclass(frozen=True)
class LetterboxMeta:
    """Parameters needed to map network coordinates back to original frame."""

    scale: float
    pad_x: int
    pad_y: int
    orig_width: int
    orig_height: int
    input_width: int
    input_height: int


def letterbox_image(
    frame_rgb: np.ndarray,
    target_size: tuple[int, int] = (640, 640),
    pad_color: tuple[int, int, int] = (114, 114, 114),
) -> tuple[np.ndarray, LetterboxMeta]:
    """Resize RGB image preserving aspect ratio and pad to target_size (width, height)."""
    orig_h, orig_w = frame_rgb.shape[:2]
    target_w, target_h = target_size

    scale = min(target_w / orig_w, target_h / orig_h)
    new_w = max(1, int(round(orig_w * scale)))
    new_h = max(1, int(round(orig_h * scale)))

    resized = cv2.resize(frame_rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    pad_x = (target_w - new_w) // 2
    pad_y = (target_h - new_h) // 2

    canvas = np.full((target_h, target_w, 3), pad_color, dtype=np.uint8)
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized

    meta = LetterboxMeta(
        scale=scale,
        pad_x=pad_x,
        pad_y=pad_y,
        orig_width=orig_w,
        orig_height=orig_h,
        input_width=target_w,
        input_height=target_h,
    )
    return canvas, meta


def _unletterbox_box(
    ymin: float,
    xmin: float,
    ymax: float,
    xmax: float,
    meta: LetterboxMeta,
) -> tuple[int, int, int, int] | None:
    """Convert normalized [0..1] letterbox coords (ymin, xmin, ymax, xmax) to original xyxy pixels."""
    x1 = (xmin * meta.input_width - meta.pad_x) / meta.scale
    y1 = (ymin * meta.input_height - meta.pad_y) / meta.scale
    x2 = (xmax * meta.input_width - meta.pad_x) / meta.scale
    y2 = (ymax * meta.input_height - meta.pad_y) / meta.scale

    ix1 = max(0, min(meta.orig_width - 1, int(round(x1))))
    iy1 = max(0, min(meta.orig_height - 1, int(round(y1))))
    ix2 = max(0, min(meta.orig_width, int(round(x2))))
    iy2 = max(0, min(meta.orig_height, int(round(y2))))

    if ix2 <= ix1 + 2 or iy2 <= iy1 + 2:
        return None
    return (ix1, iy1, ix2, iy2)


def parse_hailo_nms_detections(
    raw_output: Any,
    meta: LetterboxMeta,
    conf_threshold: float = 0.40,
    allowed_classes: set[str] | None = None,
    class_names: tuple[str, ...] = COCO_CLASSES,
) -> list[Detection]:
    """Parse Hailo NMS output tensors into Detection objects in original pixel coordinates.

    Supports both HailoRT output structures:
    - List of per-class arrays for batch 0: ``output[0][class_id] -> shape (N, 5)``
      with columns ``[ymin, xmin, ymax, xmax, score]``.
    - Dense padded array of shape ``(num_classes, 5, max_boxes)`` or ``(1, num_classes, 5, max_boxes)``.
    """
    if raw_output is None:
        return []

    per_class = raw_output
    if isinstance(raw_output, np.ndarray) and raw_output.ndim == 4 and raw_output.shape[0] == 1:
        per_class = raw_output[0]
    elif isinstance(raw_output, (list, tuple)) and len(raw_output) == 1 and isinstance(raw_output[0], (list, tuple, np.ndarray)):
        # Unwrap batch=1 when HailoRT returns [batch_0_classes], keeping 2D (N, 5) single-class outputs intact
        first = raw_output[0]
        if isinstance(first, (list, tuple)) or (isinstance(first, np.ndarray) and first.ndim >= 3):
            per_class = first

    detections: list[Detection] = []
    for class_id, class_boxes in enumerate(per_class):
        arr = np.asarray(class_boxes, dtype=np.float32)
        if arr.size == 0:
            continue

        # Normalize shape to (N, 5)
        if arr.ndim == 2 and arr.shape[0] == 5 and arr.shape[1] != 5:
            arr = arr.T
        elif arr.ndim == 1 and arr.shape[0] == 5:
            arr = arr.reshape(1, 5)
        elif arr.ndim != 2 or arr.shape[1] < 5:
            continue

        label = class_names[class_id] if class_id < len(class_names) else f"class_{class_id}"
        if allowed_classes and label not in allowed_classes:
            continue

        for row in arr:
            ymin, xmin, ymax, xmax, score = float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4])
            if score < conf_threshold:
                continue
            bbox = _unletterbox_box(ymin, xmin, ymax, xmax, meta)
            if bbox is None:
                continue
            detections.append(
                Detection(
                    label=label,
                    class_id=class_id,
                    confidence=score,
                    bbox_xyxy=bbox,
                )
            )

    detections.sort(key=lambda d: d.confidence, reverse=True)
    return detections
