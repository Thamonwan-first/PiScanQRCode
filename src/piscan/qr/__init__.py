"""QR code decoding and cooldown deduplication."""

from piscan.qr.decoder import QRDecodeResult, QRDecoder
from piscan.qr.dedup import ScanDeduplicator

__all__ = [
    "QRDecodeResult",
    "QRDecoder",
    "ScanDeduplicator",
]
