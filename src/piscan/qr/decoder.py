"""Multi-stage QR code decoder using zxing-cpp with OpenCV fallback."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Sequence

import cv2
import numpy as np

from piscan.ai.base import Detection
from piscan.config import QRConfig

logger = logging.getLogger(__name__)

try:
    import zxingcpp  # type: ignore[import-not-found]
except ImportError:
    zxingcpp = None


@dataclass(frozen=True)
class QRDecodeResult:
    """Decoded QR code with frame-level polygon coordinates."""

    payload: str
    polygon: tuple[tuple[int, int], ...]
    source_roi: str


def _map_polygon(
    points: Sequence[tuple[float, float]] | np.ndarray,
    ox: int,
    oy: int,
    crop_w: int,
    is_hw_mirrored: bool,
) -> tuple[tuple[int, int], ...]:
    """Map crop-local points back to full-frame coordinates, un-flipping when hw_mirror=True."""
    return tuple(
        (
            ox + (crop_w - int(round(float(pt[0]))) if is_hw_mirrored else int(round(float(pt[0])))),
            oy + int(round(float(pt[1]))),
        )
        for pt in points
    )


def _expand_box(
    bbox: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
    pad_ratio: float,
) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    bw = x2 - x1
    bh = y2 - y1
    px = int(round(bw * pad_ratio))
    py = int(round(bh * pad_ratio))
    return (
        max(0, x1 - px),
        max(0, y1 - py),
        min(frame_w, x2 + px),
        min(frame_h, y2 + py),
    )


def center_reticle_box(frame_w: int, frame_h: int, ratio: float) -> tuple[int, int, int, int]:
    """Compute a centered square/portrait scan ROI box in frame coordinates."""
    side = int(round(min(frame_w, frame_h) * max(0.2, min(1.0, ratio))))
    cx, cy = frame_w // 2, frame_h // 2
    half = side // 2
    return (
        max(0, cx - half),
        max(0, cy - half),
        min(frame_w, cx + half),
        min(frame_h, cy + half),
    )


def _probe_opencv_qr(detector: cv2.QRCodeDetector) -> bool:
    """Return True if OpenCV QRCodeDetector actually decodes QR codes (QUIRC linked)."""
    if not hasattr(cv2, "QRCodeEncoder_create"):
        return False
    try:
        qr = cv2.resize(
            cv2.QRCodeEncoder_create().encode("OK"),
            (160, 160),
            interpolation=cv2.INTER_NEAREST,
        )
        img = cv2.copyMakeBorder(qr, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
        text, _, _ = detector.detectAndDecode(img)
        return text == "OK"
    except Exception:
        return False


class QRDecoder:
    """Decodes QR codes from Hailo-8 ROIs, center reticle, and periodic full-frame scans."""

    def __init__(self, config: QRConfig) -> None:
        self._config = config
        self._cv_detector = cv2.QRCodeDetector()
        self._opencv_ready = config.use_opencv_fallback and _probe_opencv_qr(self._cv_detector)
        if config.use_opencv_fallback and not self._opencv_ready:
            logger.info("OpenCV QRCodeDetector has no QUIRC decoding support; disabling OpenCV fallback.")
        if not (config.use_zxing and zxingcpp is not None) and not self._opencv_ready:
            logger.error("No QR decoding backend available! Install zxing-cpp inside .venv.")
        self._frame_counter = 0

    @property
    def engine_name(self) -> str:
        if self._config.use_zxing and zxingcpp is not None:
            return "zxing-cpp + OpenCV" if self._opencv_ready else "zxing-cpp"
        return "OpenCV QRCodeDetector" if self._opencv_ready else "Unavailable"

    def decode_crop(
        self,
        crop_rgb: np.ndarray,
        origin_xy: tuple[int, int] = (0, 0),
        source_roi: str = "reticle",
        is_hw_mirrored: bool = False,
    ) -> list[QRDecodeResult]:
        """Decode QR codes inside a crop, mapping coordinates back to frame space."""
        if crop_rgb.size == 0:
            return []

        work = cv2.flip(crop_rgb, 1) if is_hw_mirrored else crop_rgb
        crop_w = work.shape[1]
        ox, oy = origin_xy

        results: list[QRDecodeResult] = []
        if self._config.use_zxing and zxingcpp is not None:
            results.extend(self._decode_with_zxing(work, ox, oy, crop_w, source_roi, is_hw_mirrored))

        if not results and self._opencv_ready:
            results.extend(self._decode_with_opencv(work, ox, oy, crop_w, source_roi, is_hw_mirrored))

        return results

    def decode_frame(
        self,
        frame_rgb: np.ndarray,
        detections: Sequence[Detection] = (),
        crop_padding_ratio: float = 0.15,
        is_hw_mirrored: bool = False,
    ) -> list[QRDecodeResult]:
        """Run multi-stage QR decoding across Hailo ROIs, center reticle, and periodic full frame."""
        self._frame_counter += 1
        frame_h, frame_w = frame_rgb.shape[:2]
        seen_payloads: set[str] = set()
        found: list[QRDecodeResult] = []

        candidate_regions: list[tuple[str, tuple[int, int, int, int]]] = []
        for det in detections:
            roi = _expand_box(det.bbox_xyxy, frame_w, frame_h, crop_padding_ratio)
            candidate_regions.append((f"hailo:{det.label}", roi))

        reticle = center_reticle_box(frame_w, frame_h, self._config.center_reticle_ratio)
        candidate_regions.append(("reticle", reticle))

        for source_name, (x1, y1, x2, y2) in candidate_regions:
            crop = frame_rgb[y1:y2, x1:x2]
            for item in self.decode_crop(
                crop,
                origin_xy=(x1, y1),
                source_roi=source_name,
                is_hw_mirrored=is_hw_mirrored,
            ):
                if item.payload not in seen_payloads:
                    seen_payloads.add(item.payload)
                    found.append(item)

        if (
            not found
            and self._config.full_frame_every_n_frames > 0
            and (self._frame_counter % self._config.full_frame_every_n_frames == 0)
        ):
            for item in self.decode_crop(
                frame_rgb,
                origin_xy=(0, 0),
                source_roi="full",
                is_hw_mirrored=is_hw_mirrored,
            ):
                if item.payload not in seen_payloads:
                    seen_payloads.add(item.payload)
                    found.append(item)

        return found

    def _decode_with_zxing(
        self,
        work_rgb: np.ndarray,
        ox: int,
        oy: int,
        crop_w: int,
        source_roi: str,
        is_hw_mirrored: bool,
    ) -> list[QRDecodeResult]:
        decoded: list[QRDecodeResult] = []
        barcodes = zxingcpp.read_barcodes(
            work_rgb,
            formats=zxingcpp.BarcodeFormat.QRCode,
            try_rotate=True,
            try_downscale=True,
        )
        for item in barcodes:
            if not item.text:
                continue
            pos = item.position
            pts = (
                (pos.top_left.x, pos.top_left.y),
                (pos.top_right.x, pos.top_right.y),
                (pos.bottom_right.x, pos.bottom_right.y),
                (pos.bottom_left.x, pos.bottom_left.y),
            )
            decoded.append(
                QRDecodeResult(
                    payload=item.text,
                    polygon=_map_polygon(pts, ox, oy, crop_w, is_hw_mirrored),
                    source_roi=source_roi,
                )
            )
        return decoded

    def _decode_with_opencv(
        self,
        work_rgb: np.ndarray,
        ox: int,
        oy: int,
        crop_w: int,
        source_roi: str,
        is_hw_mirrored: bool,
    ) -> list[QRDecodeResult]:
        gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
        decoded: list[QRDecodeResult] = []

        try:
            ok, texts, points, _ = self._cv_detector.detectAndDecodeMulti(gray)
        except cv2.error:
            ok, texts, points = False, (), None

        if ok and points is not None:
            for text, poly in zip(texts, points):
                if not text:
                    continue
                decoded.append(
                    QRDecodeResult(
                        payload=text,
                        polygon=_map_polygon(poly, ox, oy, crop_w, is_hw_mirrored),
                        source_roi=source_roi,
                    )
                )
            if decoded:
                return decoded

        text, poly, _ = self._cv_detector.detectAndDecode(gray)
        if text:
            mapped_pts: tuple[tuple[int, int], ...] = ()
            if poly is not None and len(poly) > 0:
                pts_arr = poly[0] if poly.ndim == 3 else poly
                mapped_pts = _map_polygon(pts_arr, ox, oy, crop_w, is_hw_mirrored)
            decoded.append(
                QRDecodeResult(
                    payload=text,
                    polygon=mapped_pts,
                    source_roi=source_roi,
                )
            )
        return decoded
