"""Post-scan actions: CDP/Wayland keyboard auto-type, audio chimes, and GPIO trigger."""

from piscan.actions.audio import AudioFeedback
from piscan.actions.cdp_typer import CdpPageTyper
from piscan.actions.gpio_trigger import GpioTrigger
from piscan.actions.keyboard import KeyboardTyper

__all__ = [
    "AudioFeedback",
    "CdpPageTyper",
    "GpioTrigger",
    "KeyboardTyper",
]
