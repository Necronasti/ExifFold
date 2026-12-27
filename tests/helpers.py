"""Shared helpers for building sample media files in tests."""

from __future__ import annotations

import os
import struct
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)


def make_photo(
    path,
    *,
    size=(640, 480),
    mode="RGB",
    exif_dt: str | None = None,
    make: str | None = None,
    model: str | None = None,
    fmt: str = "JPEG",
    mtime: float | None = None,
    noisy: bool = True,
) -> None:
    """Create a reasonably large image (noise makes JPEG/PNG exceed 15 KB)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    channels = len(mode)
    if noisy:
        data = os.urandom(size[0] * size[1] * channels)
        img = Image.frombytes(mode, size, data)
    else:
        img = Image.new(mode, size, (200, 100, 50) if mode == "RGB" else (200, 100, 50, 128))
    exif = Image.Exif()
    if exif_dt is not None:
        exif[36867] = exif_dt
    if make is not None:
        exif[271] = make
    if model is not None:
        exif[272] = model
    save_kwargs = {}
    if len(exif) > 0:
        save_kwargs["exif"] = exif
    img.save(path, fmt, **save_kwargs)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def mp4_seconds(utc_dt: datetime) -> int:
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    return int((utc_dt - MP4_EPOCH).total_seconds())


def _box(box_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def make_mp4(
    path,
    creation_seconds: int,
    *,
    version: int = 0,
    moov_first: bool = False,
    mtime: float | None = None,
) -> None:
    """Write a minimal ISO-BMFF file with moov/mvhd and an mdat box."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2mp41")
    # Keep the sample comfortably above the default "tiny" threshold (15 KB).
    mdat = _box(b"mdat", b"\x00" * 20_000)
    if version == 0:
        payload = bytes([0, 0, 0, 0]) + struct.pack(">IIII", creation_seconds, 0, 1000, 0) + b"\x00" * 80
    else:
        payload = bytes([1, 0, 0, 0]) + struct.pack(">QQIQ", creation_seconds, creation_seconds, 1000, 0) + b"\x00" * 80
    moov = _box(b"moov", _box(b"mvhd", payload))
    data = ftyp + (moov + mdat if moov_first else mdat + moov)
    path.write_bytes(data)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
