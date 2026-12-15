"""Tests for Hailo-8 letterbox preprocessing and YOLOv8 NMS output parsing."""

from __future__ import annotations

import numpy as np

from piscan.ai.postprocess import letterbox_image, parse_hailo_nms_detections


def test_letterbox_preserves_aspect_ratio() -> None:
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    padded, meta = letterbox_image(img, target_size=(640, 640))

    assert padded.shape == (640, 640, 3)
    assert abs(meta.scale - (640 / 1920)) < 1e-6
    assert meta.pad_x == 0
    assert meta.pad_y == 140  # (640 - 360) / 2


def test_parse_hailo_nms_list_and_unletterbox() -> None:
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    _, meta = letterbox_image(img, target_size=(640, 640))

    # Build synthetic Hailo NMS output for 80 classes (batch=1)
    # Class 67 is "cell phone", Class 0 is "person"
    per_class = [np.empty((0, 5), dtype=np.float32) for _ in range(80)]
    # Box covering full unpadded region in 640x640: y in [140/640, 500/640], x in [0, 1]
    per_class[67] = np.array(
        [
            [140 / 640, 0.25, 500 / 640, 0.75, 0.88],
            [0.2, 0.1, 0.4, 0.3, 0.15],  # below threshold
        ],
        dtype=np.float32,
    )
    per_class[0] = np.array([[0.25, 0.1, 0.75, 0.5, 0.95]], dtype=np.float32)

    dets = parse_hailo_nms_detections(
        [per_class],
        meta=meta,
        conf_threshold=0.40,
        allowed_classes={"cell phone", "book"},
    )
    assert len(dets) == 1
    assert dets[0].label == "cell phone"
    assert dets[0].confidence == np.float32(0.88)
    x1, y1, x2, y2 = dets[0].bbox_xyxy
    assert abs(x1 - 480) <= 2
    assert abs(x2 - 1440) <= 2
    assert abs(y1 - 0) <= 2
    assert abs(y2 - 1080) <= 2


def test_parse_single_class_multiple_boxes() -> None:
    img = np.zeros((640, 640, 3), dtype=np.uint8)
    _, meta = letterbox_image(img, target_size=(640, 640))

    # Single-class model with 2 detections in class 0: [array_of_shape_(2, 5)]
    class0 = np.array(
        [
            [0.1, 0.1, 0.4, 0.4, 0.90],
            [0.5, 0.5, 0.9, 0.9, 0.85],
        ],
        dtype=np.float32,
    )
    dets = parse_hailo_nms_detections(
        [class0],
        meta=meta,
        conf_threshold=0.40,
        class_names=("qr_code",),
    )
    assert len(dets) == 2
    assert all(d.class_id == 0 and d.label == "qr_code" for d in dets)
