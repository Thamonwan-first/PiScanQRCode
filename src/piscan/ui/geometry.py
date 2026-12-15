"""Pure geometry helpers for portrait aspect-fill scaling and Mirror Mode coordinate mapping."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ViewportTransform:
    scale: float
    offset_x: float
    offset_y: float
    frame_width: int
    frame_height: int
    mirror_x: bool


def should_flip_display(mirror_mode: bool, is_hw_mirrored: bool) -> bool:
    """Return True if the preview image and overlay coordinates must be flipped horizontally."""
    return bool(mirror_mode) != bool(is_hw_mirrored)


def compute_aspect_fill_transform(
    frame_w: int,
    frame_h: int,
    view_w: int,
    view_h: int,
    mirror_x: bool = True,
) -> ViewportTransform:
    """Compute uniform scale and centering offset to fill a portrait viewport without distortion."""
    if frame_w <= 0 or frame_h <= 0 or view_w <= 0 or view_h <= 0:
        return ViewportTransform(1.0, 0.0, 0.0, max(1, frame_w), max(1, frame_h), mirror_x)

    scale = max(view_w / frame_w, view_h / frame_h)
    scaled_w = frame_w * scale
    scaled_h = frame_h * scale
    offset_x = (view_w - scaled_w) / 2.0
    offset_y = (view_h - scaled_h) / 2.0
    return ViewportTransform(
        scale=scale,
        offset_x=offset_x,
        offset_y=offset_y,
        frame_width=frame_w,
        frame_height=frame_h,
        mirror_x=mirror_x,
    )


def map_point(x: float, y: float, tf: ViewportTransform) -> tuple[float, float]:
    """Map frame pixel (x, y) into viewport pixel coordinates, applying Mirror Mode if enabled."""
    fx = (tf.frame_width - x) if tf.mirror_x else x
    return (fx * tf.scale + tf.offset_x, y * tf.scale + tf.offset_y)


def map_bbox_xyxy(
    bbox: tuple[int, int, int, int],
    tf: ViewportTransform,
) -> tuple[float, float, float, float]:
    """Map (x1, y1, x2, y2) frame box to normalized (vx1, vy1, vx2, vy2) in viewport coordinates."""
    x1, y1, x2, y2 = bbox
    p1x, p1y = map_point(x1, y1, tf)
    p2x, p2y = map_point(x2, y2, tf)
    return (min(p1x, p2x), min(p1y, p2y), max(p1x, p2x), max(p1y, p2y))
