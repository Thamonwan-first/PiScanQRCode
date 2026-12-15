"""Tests for 480x800 portrait aspect-fill scaling and Mirror Mode coordinate mapping."""

from __future__ import annotations

from piscan.ui.geometry import (
    compute_aspect_fill_transform,
    map_bbox_xyxy,
    map_point,
    should_flip_display,
)


def test_should_flip_display_accounts_for_hw_mirror() -> None:
    assert should_flip_display(mirror_mode=True, is_hw_mirrored=False) is True
    assert should_flip_display(mirror_mode=False, is_hw_mirrored=False) is False
    assert should_flip_display(mirror_mode=True, is_hw_mirrored=True) is False
    assert should_flip_display(mirror_mode=False, is_hw_mirrored=True) is True


def test_portrait_aspect_fill_and_mirror_mapping() -> None:
    # 1280x720 landscape camera into 480x440 portrait viewport
    tf = compute_aspect_fill_transform(1280, 720, 480, 440, mirror_x=True)
    assert abs(tf.scale - (440 / 720)) < 1e-6

    # Center of frame (640, 360) should always map to center of viewport (240, 220)
    vx, vy = map_point(640, 360, tf)
    assert abs(vx - 240.0) < 1e-4
    assert abs(vy - 220.0) < 1e-4

    # Point on the left side of un-mirrored frame (x=540) moves to right side of mirrored viewport (>240)
    mx, _ = map_point(540, 360, tf)
    assert mx > 240.0

    # Bounding box keeps normalized x1 < x2
    vx1, vy1, vx2, vy2 = map_bbox_xyxy((500, 200, 600, 400), tf)
    assert vx1 < vx2
    assert vy1 < vy2
