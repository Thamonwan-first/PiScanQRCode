"""Non-blocking audio chime feedback using in-memory WAV tones and aplay."""

from __future__ import annotations

import io
import math
import shutil
import struct
import subprocess
import threading
import wave


def _build_tone_wav(freqs_hz: list[tuple[float, float]], sample_rate: int = 22050) -> bytes:
    """Synthesize a clean multi-note sine wave WAV in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for freq, dur_sec in freqs_hz:
            total_samples = int(sample_rate * dur_sec)
            fade = max(1, int(sample_rate * 0.015))
            for i in range(total_samples):
                env = 1.0
                if i < fade:
                    env = i / fade
                elif i > total_samples - fade:
                    env = (total_samples - i) / fade
                val = int(14000 * env * math.sin(2.0 * math.pi * freq * i / sample_rate))
                frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class AudioFeedback:
    """Plays non-blocking success or error chimes via aplay without creating temp files."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled
        self._aplay = shutil.which("aplay")
        self._success_wav = _build_tone_wav([(880.0, 0.08), (1318.5, 0.14)])
        self._error_wav = _build_tone_wav([(330.0, 0.12), (240.0, 0.18)])

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled

    def play_success(self) -> None:
        self._play_async(self._success_wav)

    def play_error(self) -> None:
        self._play_async(self._error_wav)

    def _play_async(self, wav_bytes: bytes) -> None:
        if not self._enabled or not self._aplay:
            return
        threading.Thread(
            target=lambda: subprocess.run(
                [self._aplay, "-q", "-"],
                input=wav_bytes,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ),
            daemon=True,
        ).start()
