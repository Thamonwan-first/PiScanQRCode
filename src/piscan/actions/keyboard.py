"""Auto-typer for web inputs (Chromium CDP auto-focus + Wayland wtype/ydotool fallback) and auto-Esc timer."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from typing import Callable

from piscan.actions.cdp_typer import CdpPageTyper
from piscan.config import KeyboardConfig, WebConfig

logger = logging.getLogger(__name__)


def sanitize_typed_text(payload: str) -> str:
    """Collapse newlines so multi-line QR payloads do not trigger premature Enter keys."""
    return payload.replace("\r", "").replace("\n", " ").strip()


class KeyboardTyper:
    """Types decoded QR payloads into the web input box and closes popups after auto_esc_delay_sec."""

    def __init__(
        self,
        config: KeyboardConfig,
        web_config: WebConfig | None = None,
        cdp_typer: CdpPageTyper | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._config = config
        self._web = web_config or WebConfig()
        self._cdp = cdp_typer or CdpPageTyper(self._web)
        self._runner = runner or subprocess.run
        self._which = which
        self._lock = threading.Lock()
        self._timer_lock = threading.Lock()
        self._esc_timer: threading.Timer | None = None
        self._closed = False
        self._last_used_cdp = False
        self._os_backend, self._os_bin = self._resolve_os_backend(config.backend)

    def _resolve_os_backend(self, requested: str) -> tuple[str, str | None]:
        mode = requested.lower().strip()
        if not self._config.enabled or mode in {"none", "cdp"}:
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
        return ("none", None)

    @property
    def backend_name(self) -> str:
        if not self._config.enabled or self._config.backend.lower().strip() == "none":
            return "none"
        mode = self._config.backend.lower().strip()
        if mode == "cdp" or (mode == "auto" and self._web.cdp_port > 0):
            if self._os_backend != "none":
                return f"cdp+{self._os_backend}"
            return "cdp"
        return self._os_backend

    @property
    def is_ready(self) -> bool:
        if not self._config.enabled or self._config.backend.lower().strip() == "none":
            return False
        mode = self._config.backend.lower().strip()
        if mode == "cdp":
            return self._web.cdp_port > 0
        if mode == "auto" and self._web.cdp_port > 0:
            return True
        return self._os_backend != "none" and self._os_bin is not None

    def type_payload(self, payload: str) -> bool:
        """Close any open popup (Esc), focus & fill the web input, press Enter, then arm auto-Esc."""
        if not self.is_ready:
            return False

        text = sanitize_typed_text(payload)
        if not text:
            return False

        self._cancel_auto_esc()

        ok = False
        used_cdp = False
        with self._lock:
            mode = self._config.backend.lower().strip()
            if mode in {"auto", "cdp"}:
                ok = self._cdp.type_payload(
                    text,
                    press_enter=self._config.press_enter,
                    esc_before_type=self._config.esc_before_type,
                )
                used_cdp = ok

            if not ok and mode != "cdp" and self._os_backend != "none" and self._os_bin is not None:
                ok = self._type_with_os_backend(text)

            self._last_used_cdp = used_cdp

        if ok and self._config.auto_esc_delay_sec > 0:
            self._schedule_auto_esc()
        return ok

    def wait_until_popup_closed(self, cancel_event: threading.Event, poll_interval: float = 0.2) -> bool:
        """Wait for the Chromium popup to close when the last payload was sent via CDP."""
        if not self._config.wait_for_popup_close or not self._last_used_cdp:
            return False
        return self._cdp.wait_until_popup_closed(cancel_event, poll_interval=poll_interval)

    def send_escape(self) -> bool:
        """Send Escape key to close the active popup without popping up the on-screen keyboard."""
        with self._lock:
            mode = self._config.backend.lower().strip()
            if mode in {"auto", "cdp"} and self._cdp.send_escape(refocus_input=False):
                return True
            if mode != "cdp" and self._os_backend != "none" and self._os_bin is not None:
                return self._send_os_escape()
            return False

    def close(self) -> None:
        self._closed = True
        self._cancel_auto_esc()

    def _schedule_auto_esc(self) -> None:
        delay = float(self._config.auto_esc_delay_sec)
        with self._timer_lock:
            if self._closed:
                return
            if self._esc_timer is not None:
                self._esc_timer.cancel()
            timer = threading.Timer(delay, self._auto_esc_worker)
            timer.daemon = True
            self._esc_timer = timer
            timer.start()

    def _cancel_auto_esc(self) -> None:
        with self._timer_lock:
            if self._esc_timer is not None:
                self._esc_timer.cancel()
                self._esc_timer = None

    def _auto_esc_worker(self) -> None:
        if self._closed:
            return
        self.send_escape()

    def _type_with_os_backend(self, text: str) -> bool:
        if self._os_bin is None:
            return False
        try:
            if self._config.esc_before_type:
                self._send_os_escape()
                time.sleep(0.12)
            if self._os_backend == "wtype":
                self._run([self._os_bin, "--", text])
                if self._config.press_enter:
                    self._run([self._os_bin, "-k", "Return"])
            elif self._os_backend == "ydotool":
                self._run([self._os_bin, "type", "--", text])
                if self._config.press_enter:
                    self._run([self._os_bin, "key", "28:1", "28:0"])
            return True
        except Exception as exc:
            logger.warning("Keyboard auto-type failed (%s): %s", self._os_backend, exc)
            return False

    def _send_os_escape(self) -> bool:
        if self._os_bin is None:
            return False
        try:
            if self._os_backend == "wtype":
                self._run([self._os_bin, "-k", "Escape"])
            elif self._os_backend == "ydotool":
                self._run([self._os_bin, "key", "1:1", "1:0"])
            return True
        except Exception as exc:
            logger.debug("OS Escape failed (%s): %s", self._os_backend, exc)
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
