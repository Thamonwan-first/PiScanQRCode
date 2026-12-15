"""Tests for deduplication, SQLite local history, and Wayland KeyboardTyper."""

from __future__ import annotations

import subprocess

from piscan.actions.keyboard import KeyboardTyper, sanitize_typed_text
from piscan.config import KeyboardConfig
from piscan.qr.dedup import ScanDeduplicator
from piscan.storage.sqlite_store import SQLiteStore


def test_deduplicator_cooldown() -> None:
    dedup = ScanDeduplicator(cooldown_seconds=2.5)
    assert dedup.should_accept("WIN-1", now=10.0) is True
    assert dedup.should_accept("WIN-1", now=11.0) is False
    assert dedup.should_accept("WIN-2", now=11.2) is True
    assert dedup.should_accept("WIN-1", now=12.6) is True


def test_sqlite_insert_and_recent_history(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "scans.db")
    r1 = store.insert_scan("STAR-001", "reticle")
    r2 = store.insert_scan("STAR-002", "hailo:cell phone")
    recent = store.get_recent_scans(limit=10)
    assert [r.id for r in recent] == [r2.id, r1.id]
    assert recent[0].payload == "STAR-002"
    store.close()


def test_sanitize_typed_text_strips_newlines() -> None:
    assert sanitize_typed_text("  STAR-123\r\nEXTRA  ") == "STAR-123 EXTRA"


def test_keyboard_typer_wtype_with_enter() -> None:
    calls: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    typer = KeyboardTyper(
        KeyboardConfig(enabled=True, backend="wtype", press_enter=True),
        runner=fake_runner,
        which=lambda name: "/usr/bin/wtype" if name == "wtype" else None,
    )
    assert typer.is_ready is True
    assert typer.type_payload("-STAR-01\n") is True
    assert calls == [
        ["/usr/bin/wtype", "--", "-STAR-01"],
        ["/usr/bin/wtype", "-k", "Return"],
    ]


def test_keyboard_typer_ydotool_without_enter() -> None:
    calls: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    typer = KeyboardTyper(
        KeyboardConfig(enabled=True, backend="auto", press_enter=False),
        runner=fake_runner,
        which=lambda name: "/usr/bin/ydotool" if name == "ydotool" else None,
    )
    assert typer.backend_name == "ydotool"
    assert typer.type_payload("ABC-777") is True
    assert calls == [["/usr/bin/ydotool", "type", "--", "ABC-777"]]
