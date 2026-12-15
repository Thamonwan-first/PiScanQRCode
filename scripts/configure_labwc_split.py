"""Idempotently configure labwc (~/.config/labwc/rc.xml) to split screen top/bottom on Wayland."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def _make_rule(
    *,
    width: int,
    height: int,
    x: int,
    y: int,
    title: str | None = None,
    identifier: str | None = None,
    skip_taskbar: bool = False,
) -> ET.Element:
    attrs: dict[str, str] = {}
    if identifier:
        attrs["identifier"] = identifier
    if title:
        attrs["title"] = title
    rule = ET.Element("windowRule", attrs)

    decor = ET.SubElement(rule, "serverDecoration")
    decor.text = "no"
    if skip_taskbar:
        skip = ET.SubElement(rule, "skipTaskbar")
        skip.text = "yes"

    ET.SubElement(rule, "action", {"name": "ResizeTo", "width": str(width), "height": str(height)})
    ET.SubElement(rule, "action", {"name": "MoveTo", "x": str(x), "y": str(y)})
    return rule


def apply_split_rules(
    rc_path: Path,
    screen_w: int = 480,
    screen_h: int = 800,
    top_h: int = 400,
) -> None:
    """Insert or update top/bottom split window rules in labwc rc.xml."""
    rc_path.parent.mkdir(parents=True, exist_ok=True)
    if rc_path.exists() and rc_path.read_text(encoding="utf-8").strip():
        backup = rc_path.with_suffix(".xml.bak")
        if not backup.exists():
            shutil.copy2(rc_path, backup)
        tree = ET.parse(rc_path)
        root = tree.getroot()
    else:
        root = ET.Element("labwc_config")
        tree = ET.ElementTree(root)

    rules_el = root.find("windowRules")
    if rules_el is None:
        rules_el = ET.SubElement(root, "windowRules")

    managed_titles = {"*PiScan*"}
    managed_ids = {"chromium*", "chrome-*"}
    for existing in list(rules_el.findall("windowRule")):
        if existing.get("title") in managed_titles or existing.get("identifier") in managed_ids:
            rules_el.remove(existing)

    bottom_h = max(200, screen_h - top_h)
    rules_el.append(
        _make_rule(title="*PiScan*", width=screen_w, height=top_h, x=0, y=0, skip_taskbar=True)
    )
    rules_el.append(
        _make_rule(identifier="chromium*", width=screen_w, height=bottom_h, x=0, y=top_h)
    )
    rules_el.append(
        _make_rule(identifier="chrome-*", width=screen_w, height=bottom_h, x=0, y=top_h)
    )

    ET.indent(tree, space="  ")
    tree.write(rc_path, encoding="utf-8", xml_declaration=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure labwc top/bottom split rules")
    parser.add_argument("--rc", type=Path, default=Path.home() / ".config/labwc/rc.xml")
    parser.add_argument("--width", type=int, default=480)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--top-height", type=int, default=400)
    args = parser.parse_args()
    apply_split_rules(args.rc, screen_w=args.width, screen_h=args.height, top_h=args.top_height)


if __name__ == "__main__":
    main()
