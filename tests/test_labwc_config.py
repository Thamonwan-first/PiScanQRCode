"""Tests for labwc top/bottom split-screen rc.xml configuration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import xml.etree.ElementTree as ET


def _load_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "configure_labwc_split.py"
    spec = importlib.util.spec_from_file_location("configure_labwc_split", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_apply_split_rules_creates_and_updates_idempotently(tmp_path: Path) -> None:
    mod = _load_module()
    rc = tmp_path / "rc.xml"
    rc.write_text(
        "<labwc_config><keyboard><default /></keyboard></labwc_config>",
        encoding="utf-8",
    )

    mod.apply_split_rules(rc, screen_w=480, screen_h=800, top_h=400)
    mod.apply_split_rules(rc, screen_w=480, screen_h=800, top_h=400)

    assert (tmp_path / "rc.xml.bak").exists()
    root = ET.parse(rc).getroot()
    assert root.find("keyboard") is not None

    rules = root.findall("windowRules/windowRule")
    assert len(rules) == 3

    piscan_rule = next(r for r in rules if r.get("title") == "*PiScan*")
    assert piscan_rule.find("action[@name='ResizeTo']").attrib == {"name": "ResizeTo", "width": "480", "height": "400"}
    assert piscan_rule.find("action[@name='MoveTo']").attrib == {"name": "MoveTo", "x": "0", "y": "0"}

    chrom_rule = next(r for r in rules if r.get("identifier") == "chromium*")
    assert chrom_rule.find("action[@name='ResizeTo']").attrib == {"name": "ResizeTo", "width": "480", "height": "400"}
    assert chrom_rule.find("action[@name='MoveTo']").attrib == {"name": "MoveTo", "x": "0", "y": "400"}
