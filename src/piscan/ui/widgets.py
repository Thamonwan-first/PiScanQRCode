"""Custom PySide6 portrait camera preview widget with Mirror Mode and overlays."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget
import numpy as np

from piscan.pipeline.scanner_service import PipelineSnapshot
from piscan.ui.geometry import (
    compute_aspect_fill_transform,
    map_bbox_xyxy,
    map_point,
    should_flip_display,
)


class CameraPreviewWidget(QWidget):
    """Renders mirrored live camera frames with Hailo ROIs, QR polygons, and scan reticle."""

    tapped = Signal()

    def __init__(self, center_reticle_ratio: float = 0.65, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reticle_ratio = center_reticle_ratio
        self._mirror_mode = True
        self._show_ai_boxes = True
        self._snapshot: PipelineSnapshot | None = None
        self._qimage: QImage | None = None
        self._flash_color: QColor | None = None

        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)

        self.setMinimumSize(460, 380)

    def set_mirror_mode(self, enabled: bool) -> None:
        self._mirror_mode = enabled
        self.update()

    def set_show_ai_boxes(self, enabled: bool) -> None:
        self._show_ai_boxes = enabled
        self.update()

    def trigger_flash(self, status: str) -> None:
        if status in {"claimed", "local_only"}:
            self._flash_color = QColor("#22c55e")
        elif status == "pending":
            self._flash_color = QColor("#f59e0b")
        else:
            self._flash_color = QColor("#ef4444")
        self._flash_timer.start(750)
        self.update()

    def _clear_flash(self) -> None:
        self._flash_color = None
        self.update()

    def update_snapshot(self, snapshot: PipelineSnapshot) -> None:
        self._snapshot = snapshot
        rgb = np.ascontiguousarray(snapshot.frame_rgb)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        # Store raw un-flipped RGB image so paintEvent controls mirror consistency even when paused
        self._qimage = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.tapped.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#050911"))

        vw, vh = self.width(), self.height()
        if self._qimage is not None and self._snapshot is not None:
            fw, fh = self._qimage.width(), self._qimage.height()
            flip_display = should_flip_display(self._mirror_mode, self._snapshot.is_hw_mirrored)
            tf = compute_aspect_fill_transform(fw, fh, vw, vh, mirror_x=flip_display)
            target_rect = QRectF(tf.offset_x, tf.offset_y, fw * tf.scale, fh * tf.scale)
            if flip_display:
                painter.save()
                painter.translate(vw, 0)
                painter.scale(-1, 1)
                painter.drawImage(target_rect, self._qimage)
                painter.restore()
            else:
                painter.drawImage(target_rect, self._qimage)

            # Draw Hailo-8 ROI detections
            if self._show_ai_boxes:
                ai_pen = QPen(QColor("#06b6d4"), 2)
                painter.setPen(ai_pen)
                painter.setFont(QFont("Sans", 9, QFont.Weight.Bold))
                for det in self._snapshot.detections:
                    vx1, vy1, vx2, vy2 = map_bbox_xyxy(det.bbox_xyxy, tf)
                    painter.drawRect(QRectF(vx1, vy1, vx2 - vx1, vy2 - vy1))
                    painter.drawText(int(vx1) + 4, max(14, int(vy1) - 4), f"{det.label} {det.confidence:.0%}")

            # Draw decoded QR polygon
            qr_pen = QPen(QColor("#22c55e"), 3)
            painter.setPen(qr_pen)
            for qr in self._snapshot.qr_results:
                if len(qr.polygon) >= 3:
                    poly = QPolygonF([QPointF(*map_point(px, py, tf)) for px, py in qr.polygon])
                    painter.drawPolygon(poly)
        else:
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "กำลังเชื่อมต่อกล้อง...")

        self._draw_reticle(painter, vw, vh)

        # Mirror indicator pill
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, 190))
        painter.drawRoundedRect(10, 10, 128, 24, 8, 8)
        painter.setPen(QColor("#67e8f9" if self._mirror_mode else "#cbd5e1"))
        painter.setFont(QFont("Sans", 9, QFont.Weight.Bold))
        painter.drawText(18, 26, "MIRROR ON" if self._mirror_mode else "MIRROR OFF")

        # Flash border on scan outcome
        if self._flash_color is not None:
            flash_pen = QPen(self._flash_color, 6)
            painter.setPen(flash_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(3, 3, vw - 6, vh - 6)

    def _draw_reticle(self, painter: QPainter, vw: int, vh: int) -> None:
        side = int(min(vw, vh) * max(0.35, min(0.85, self._reticle_ratio)))
        left = (vw - side) // 2
        top = (vh - side) // 2
        right = left + side
        bottom = top + side
        corner = max(18, side // 8)

        pen = QPen(QColor(248, 250, 252, 210), 3)
        painter.setPen(pen)
        # Top-left
        painter.drawLine(left, top, left + corner, top)
        painter.drawLine(left, top, left, top + corner)
        # Top-right
        painter.drawLine(right - corner, top, right, top)
        painter.drawLine(right, top, right, top + corner)
        # Bottom-left
        painter.drawLine(left, bottom - corner, left, bottom)
        painter.drawLine(left, bottom, left + corner, bottom)
        # Bottom-right
        painter.drawLine(right - corner, bottom, right, bottom)
        painter.drawLine(right, bottom - corner, right, bottom)
