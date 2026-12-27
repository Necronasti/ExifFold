"""Readable EXIF summary for the Image info dialog."""

from __future__ import annotations

import os

_EXIF_IFD = 0x8769
_GPS_IFD = 0x8825

_TAGS: list[tuple[int, str]] = [
    (271, "Make"),
    (272, "Model"),
    (42036, "LensModel"),
    (36867, "DateTimeOriginal"),
    (36868, "DateTimeDigitized"),
    (306, "DateTime"),
    (36880, "OffsetTimeOriginal"),
    (33434, "ExposureTime"),
    (33437, "FNumber"),
    (34855, "ISOSpeedRatings"),
    (37386, "FocalLength"),
    (37385, "Flash"),
    (274, "Orientation"),
    (305, "Software"),
    (315, "Artist"),
]


def _fmt(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, tuple):
        value = ", ".join(_fmt(v) for v in value)
    try:
        text = str(value)
    except Exception:
        return ""
    return text.replace("\x00", "").strip()


def exif_summary(path: str | os.PathLike) -> list[tuple[str, str]]:
    """Return [(label, value), ...] from EXIF (IFD0 + Exif IFD + GPS presence)."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return []
            values: dict[int, object] = {}
            try:
                for key, value in exif.items():
                    values[int(key)] = value
            except Exception:
                pass
            try:
                sub = exif.get_ifd(_EXIF_IFD)
                if sub:
                    for key, value in sub.items():
                        values.setdefault(int(key), value)
            except Exception:
                pass
            out: list[tuple[str, str]] = []
            for tag, label in _TAGS:
                if tag in values:
                    text = _fmt(values[tag])
                    if text:
                        out.append((label, text))
            try:
                gps = exif.get_ifd(_GPS_IFD)
                if gps:
                    out.append(("GPS", "present"))
            except Exception:
                pass
            return out
    except Exception:
        return []
