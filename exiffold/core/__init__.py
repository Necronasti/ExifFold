"""Core (non-GUI) logic for ExifFold Organizer."""

from __future__ import annotations

# Register the HEIC/HEIF opener with Pillow as early as possible so that both
# metadata reading and thumbnail generation can open .heic files.
try:  # pragma: no cover - optional dependency at import time
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pass
