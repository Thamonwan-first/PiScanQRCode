"""Idempotently configure labwc (~/.config/labwc/rc.xml) to split screen top/bottom on Wayland."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def _tag(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}" if ns else name


def _make_rule(
    ns: str,
    *,
    direction: str,
    title: str | None = None,
    identifier: str | None = None,
    skip_taskbar: bool = False,
) -> ET.Element:
    attrs: dict[str, str] = {"serverDecoration": "no"}
    if identifier:
        attrs["identifier"] = identifier
    if title:
        attrs["title"] = title
    if skip_taskbar:
        attrs["skipTaskbar"] = "yes"

    rule = ET.Element(_tag(ns, "windowRule"), attrs)
    ET.SubElement(rule, _tag(ns, "action"), {"name": "SnapToEdge", "direction": direction})
    return rule


def apply_split_rules(
    rc_path: Path,
    screen_w: int = 480,
    screen_h: int = 800,
    top_h: int = 400,
) -> bool:
    """Insert or update top/bottom 50-50 SnapToEdge rules in labwc rc.xml.

    Returns True if rc.xml was created or modified.
    """
    _ = (screen_w, screen_h, top_h)  # kept for CLI compatibility with launch_star_check.sh
    rc_path.parent.mkdir(parents=True, exist_ok=True)
    old_text = rc_path.read_text(encoding="utf-8") if rc_path.exists() else ""
    ns = ""
    if old_text.strip():
        backup = rc_path.with_suffix(".xml.bak")
        if not backup.exists():
            shutil.copy2(rc_path, backup)
        tree = ET.parse(rc_path)
        root = tree.getroot()
        if root.tag.startswith("{") and "}" in root.tag:
            ns = root.tag[1 : root.tag.index("}")]
            ET.register_namespace("", ns)
    else:
        ns = "http://openbox.org/3.4/rc"
        ET.register_namespace("", ns)
        root = ET.Element(_tag(ns, "openbox_config"))
        tree = ET.ElementTree(root)

    rules_tag = _tag(ns, "windowRules")
    rule_tag = _tag(ns, "windowRule")
    rules_el = root.find(rules_tag)
    if rules_el is None:
        rules_el = ET.SubElement(root, rules_tag)

    managed_titles = {"*PiScan*"}
    managed_ids = {"python*", "chromium*", "chrome-*", "webapp.slri*"}
    for existing in list(rules_el.findall(rule_tag)):
        if existing.get("title") in managed_titles or existing.get("identifier") in managed_ids:
            rules_el.remove(existing)

    rules_el.append(_make_rule(ns, title="*PiScan*", direction="up", skip_taskbar=True))
    rules_el.append(_make_rule(ns, identifier="python*", direction="up", skip_taskbar=True))
    rules_el.append(_make_rule(ns, identifier="chromium*", direction="down"))
    rules_el.append(_make_rule(ns, identifier="chrome-*", direction="down"))
    rules_el.append(_make_rule(ns, identifier="webapp.slri*", direction="down"))

    ET.indent(tree, space="  ")
    new_text = ET.tostring(root, encoding="unicode", xml_declaration=True)
    if new_text == old_text:
        return False
    rc_path.write_text(new_text, encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure labwc top/bottom split rules")
    parser.add_argument("--rc", type=Path, default=Path.home() / ".config/labwc/rc.xml")
    parser.add_argument("--width", type=int, default=480)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--top-height", type=int, default=400)
    args = parser.parse_args()
    changed = apply_split_rules(args.rc, screen_w=args.width, screen_h=args.height, top_h=args.top_height)
    print("CHANGED" if changed else "UNCHANGED")


if __name__ == "__main__":
    main()
