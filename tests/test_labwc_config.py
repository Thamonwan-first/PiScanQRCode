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


def test_apply_split_rules_preserves_openbox_namespace_and_touch(tmp_path: Path) -> None:
    mod = _load_module()
    rc = tmp_path / "rc.xml"
    rc.write_text(
        '<?xml version="1.0"?>\n'
        '<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
        '  <touch deviceName="10-0038 generic ft5x06 (79)" mapToOutput="DSI-1" mouseEmulation="yes"/>\n'
        '</openbox_config>\n',
        encoding="utf-8",
    )

    changed1 = mod.apply_split_rules(rc)
    changed2 = mod.apply_split_rules(rc)
    assert changed1 is True
    assert changed2 is False

    assert (tmp_path / "rc.xml.bak").exists()
    xml_text = rc.read_text(encoding="utf-8")
    assert "ns0:" not in xml_text
    assert 'xmlns="http://openbox.org/3.4/rc"' in xml_text

    ns = "{http://openbox.org/3.4/rc}"
    root = ET.parse(rc).getroot()
    assert root.find(f"{ns}touch") is not None

    rules = root.findall(f"{ns}windowRules/{ns}windowRule")
    assert len(rules) == 5

    piscan_rule = next(r for r in rules if r.get("title") == "*PiScan*")
    assert piscan_rule.get("serverDecoration") == "yes"
    assert piscan_rule.get("skipTaskbar") is None
    assert piscan_rule.find(f"{ns}action").attrib == {"name": "SnapToEdge", "direction": "up"}

    py_rule = next(r for r in rules if r.get("identifier") == "python*")
    assert py_rule.get("serverDecoration") == "yes"
    assert py_rule.find(f"{ns}action").attrib == {"name": "SnapToEdge", "direction": "up"}

    chrom_rule = next(r for r in rules if r.get("identifier") == "chromium*")
    assert chrom_rule.get("serverDecoration") == "yes"
    assert chrom_rule.find(f"{ns}action").attrib == {"name": "SnapToEdge", "direction": "down"}
