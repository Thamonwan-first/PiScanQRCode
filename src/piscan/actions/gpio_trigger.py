"""Optional GPIO pulse trigger (LED / relay) for Raspberry Pi 5 via gpiozero."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from piscan.config import ActionsConfig

logger = logging.getLogger(__name__)


class GpioTrigger:
    """Triggers a short pulse on a GPIO output pin when a claim succeeds."""

    def __init__(self, config: ActionsConfig) -> None:
        self._config = config
        self._device: Any = None
        if config.gpio_enabled:
            try:
                from gpiozero import OutputDevice  # type: ignore[import-not-found]
                self._device = OutputDevice(config.gpio_pin_success, active_high=True, initial_value=False)
            except Exception as exc:
                logger.warning("GPIO disabled (unavailable: %s)", exc)

    def pulse_success(self) -> None:
        if self._device is None:
            return
        dur = max(0.05, float(self._config.gpio_pulse_sec))

        def _worker() -> None:
            try:
                self._device.on()
                time.sleep(dur)
                self._device.off()
            except Exception as exc:
                logger.warning("GPIO pulse error: %s", exc)

        threading.Thread(target=_worker, daemon=True).start()

    def close(self) -> None:
        if self._device is not None:
            try:
                self._device.off()
                self._device.close()
            finally:
                self._device = None
