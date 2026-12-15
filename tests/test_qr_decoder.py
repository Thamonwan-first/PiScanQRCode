"""Tests for QR decoding, Hailo ROI cropping, and Mirror Mode orientation handling."""

from __future__ import annotations

import cv2

from piscan.ai.base import Detection
from piscan.camera.mock_backend import generate_synthetic_qr_frame
from piscan.config import QRConfig
from piscan.qr.decoder import QRDecoder


def test_decode_center_reticle_normal_frame() -> None:
    frame = generate_synthetic_qr_frame(payload="WINNER-888", size=(1280, 720))
    decoder = QRDecoder(QRConfig())
    results = decoder.decode_frame(frame)
    assert len(results) == 1
    assert results[0].payload == "WINNER-888"
    assert results[0].source_roi == "reticle"
    assert len(results[0].polygon) == 4


def test_decode_from_hailo_roi_outside_center() -> None:
    # Put the QR code on the far right edge, outside the center reticle
    frame = generate_synthetic_qr_frame(payload="https://example.com/prize/42", size=(1280, 720), offset=(380, 0))
    decoder = QRDecoder(QRConfig(center_reticle_ratio=0.45, full_frame_every_n_frames=99))

    # Without Hailo ROI, center reticle misses it
    assert decoder.decode_frame(frame) == []

    # With Hailo ROI on the right side, decoder crops and reads it
    det = Detection(label="cell phone", class_id=67, confidence=0.92, bbox_xyxy=(840, 140, 1220, 580))
    results = decoder.decode_frame(frame, detections=[det], crop_padding_ratio=0.15)
    assert len(results) == 1
    assert results[0].payload == "https://example.com/prize/42"
    assert results[0].source_roi == "hailo:cell phone"


def test_hw_mirrored_frame_unflips_and_maps_coordinates() -> None:
    # Place QR code on the left side of the normal frame (center_x = 200)
    frame = generate_synthetic_qr_frame(payload="MIRROR-CHECK-01", size=(800, 600), offset=(-200, 0))
    mirrored = cv2.flip(frame, 1)
    decoder = QRDecoder(QRConfig())

    # When is_hw_mirrored=True, decoder un-flips the crop and maps coordinates back to mirrored frame space (x ~ 600)
    results = decoder.decode_crop(mirrored, is_hw_mirrored=True)
    assert len(results) == 1
    assert results[0].payload == "MIRROR-CHECK-01"
    xs = [pt[0] for pt in results[0].polygon]
    avg_x = sum(xs) / len(xs)
    assert avg_x > 400


def test_opencv_fallback_disabled_when_quirc_missing(monkeypatch) -> None:
    import piscan.qr.decoder as decoder_mod

    monkeypatch.setattr(decoder_mod, "_probe_opencv_qr", lambda det: False)
    dec = QRDecoder(QRConfig(use_zxing=True, use_opencv_fallback=True))
    assert dec._opencv_ready is False
