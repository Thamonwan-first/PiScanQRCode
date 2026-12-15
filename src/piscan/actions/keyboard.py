"""Wayland virtual-keyboard auto-typer (wtype / ydotool) for filling active web inputs."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from typing import Callable

from piscan.config import KeyboardConfig

logger = logging.getLogger(__name__)


def sanitize_typed_text(payload: str) -> str:
    """Collapse newlines so multi-line QR payloads do not trigger premature Enter keys."""
    return payload.replace("\r", "").replace("\n", " ").strip()


class KeyboardTyper:
    """Types decoded QR payloads into the currently focused browser input box."""

    def __init__(
        self,
        config: KeyboardConfig,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._config = config
        self._runner = runner or subprocess.run
        self._which = which
        self._lock = threading.Lock()
        self._backend, self._bin = self._resolve_backend(config.backend)

    def _resolve_backend(self, requested: str) -> tuple[str, str | None]:
        mode = requested.lower().strip()
        if not self._config.enabled or mode == "none":
            return ("none", None)
        if mode == "wtype":
            return ("wtype", self._which("wtype"))
        if mode == "ydotool":
            return ("ydotool", self._which("ydotool"))

        wtype_bin = self._which("wtype")
        if wtype_bin:
            return ("wtype", wtype_bin)
        ydotool_bin = self._which("ydotool")
        if ydotool_bin:
            return ("ydotool", ydotool_bin)
        logger.warning("Keyboard auto-type enabled, but neither 'wtype' nor 'ydotool' was found.")
        return ("none", None)

    @property
    def backend_name(self) -> str:
        return self._backend

    @property
    def is_ready(self) -> bool:
        return self._backend != "none" and self._bin is not None

    def type_payload(self, payload: str) -> bool:
        """Type sanitized QR payload into focused window and optionally press Enter."""
        if not self.is_ready or self._bin is None:
            return False

        text = sanitize_typed_text(payload)
        if not text:
            return False

        with self._lock:
            try:
                if self._backend == "wtype":
                    self._run([self._bin, "--", text])
                    if self._config.press_enter:
                        self._run([self._bin, "-k", "Return"])
                elif self._backend == "ydotool":
                    self._run([self._bin, "type", "--", text])
                    if self._config.press_enter:
                        self._run([self._bin, "key", "28:1", "28:0"])
                return True
            except Exception as exc:
                logger.warning("Keyboard auto-type failed (%s): %s", self._backend, exc)
                return False

    def _run(self, cmd: list[str]) -> None:
        self._runner(
            cmd,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.0,
        )
