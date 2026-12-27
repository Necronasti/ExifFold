"""Date extraction from image metadata, video metadata and file mtime."""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import DATE_EXIF, DATE_FILE_MODIFIED, DATE_NONE, DATE_VIDEO_META

# EXIF tag ids
TAG_DATETIME_ORIGINAL = 36867
TAG_MAKE = 271
TAG_MODEL = 272
EXIF_IFD_POINTER = 0x8769

# ISO base media formats whose "moov/mvhd" box carries a creation time.
ISO_BMFF_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".3gp"}

_MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
_EXIF_RE = re.compile(
    r"^\s*(\d{4})[:\-/](\d{1,2})[:\-/](\d{1,2})[ T](\d{1,2}):(\d{1,2}):(\d{1,2})"
)

MIN_YEAR = 1900
MAX_YEAR = 2100
MIN_MTIME_YEAR = 1980  # FAT epoch; earlier timestamps are almost always bogus


def is_valid_date(dt: datetime | None, min_year: int = MIN_YEAR) -> bool:
    return dt is not None and min_year <= dt.year <= MAX_YEAR


def parse_exif_datetime(value) -> datetime | None:
    """Parse an EXIF date string like ``2024:07:15 12:34:56``."""
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("ascii", errors="ignore")
    if not isinstance(value, str):
        return None
    match = _EXIF_RE.match(value.replace("\x00", ""))
    if not match:
        return None
    year, month, day, hour, minute, second = (int(g) for g in match.groups())
    try:
        dt = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    return dt if is_valid_date(dt) else None


def read_exif_taken(exif) -> datetime | None:
    """Return DateTimeOriginal from a Pillow Exif object (IFD0 or Exif IFD)."""
    if exif is None:
        return None
    candidates: list = []
    try:
        candidates.append(exif.get(TAG_DATETIME_ORIGINAL))
    except Exception:
        pass
    try:
        ifd = exif.get_ifd(EXIF_IFD_POINTER)
        if ifd:
            candidates.append(ifd.get(TAG_DATETIME_ORIGINAL))
    except Exception:
        pass
    for value in candidates:
        dt = parse_exif_datetime(value)
        if dt is not None:
            return dt
    return None


def has_camera_exif(exif) -> bool:
    """True if Make or Model is present - a decent hint of a real camera photo."""
    if exif is None:
        return False
    try:
        make = exif.get(TAG_MAKE)
        model = exif.get(TAG_MODEL)
    except Exception:
        return False
    for value in (make, model):
        if isinstance(value, bytes):
            value = value.decode("ascii", errors="ignore")
        if isinstance(value, str) and value.replace("\x00", "").strip():
            return True
    return False


def mtime_to_local(mtime: float) -> datetime | None:
    """Convert a POSIX timestamp to naive local time; None if bogus."""
    try:
        dt = datetime.fromtimestamp(mtime)
    except (OSError, OverflowError, ValueError):
        return None
    return dt if is_valid_date(dt, min_year=MIN_MTIME_YEAR) else None


@dataclass
class ImageInfo:
    ok: bool = False
    width: int | None = None
    height: int | None = None
    has_alpha: bool = False
    taken: datetime | None = None
    has_camera: bool = False


def read_image_info(path: str | os.PathLike) -> ImageInfo:
    """Read dimensions / alpha / EXIF date from an image. Never raises."""
    from PIL import Image

    try:
        with Image.open(path) as im:
            width, height = im.size
            try:
                exif = im.getexif()
            except Exception:
                exif = None
            taken = read_exif_taken(exif)
            has_camera = has_camera_exif(exif)
            bands = im.getbands()
            has_alpha = "A" in bands or im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
            return ImageInfo(
                ok=True,
                width=int(width),
                height=int(height),
                has_alpha=bool(has_alpha),
                taken=taken,
                has_camera=has_camera,
            )
    except Exception:
        return ImageInfo(ok=False)


def _iter_boxes(f, start: int, end: int):
    """Yield (type, payload_start, box_end) for ISO-BMFF boxes in a range."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        header = f.read(8)
        if len(header) < 8:
            return
        size, box_type = struct.unpack(">I4s", header)
        header_len = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            (size,) = struct.unpack(">Q", ext)
            header_len = 16
        elif size == 0:
            size = end - pos
        if size < header_len:
            return
        box_end = pos + size
        if box_end > end:
            # Truncated file: clamp the box to the known range and stop after it.
            box_end = end
        yield box_type, pos + header_len, box_end
        pos = box_end


def parse_mp4_creation_time(path: str | os.PathLike) -> datetime | None:
    """Read the mvhd creation time from an MP4/MOV/M4V/3GP file, as local time."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            moov = None
            for box_type, payload_start, box_end in _iter_boxes(f, 0, file_size):
                if box_type == b"moov":
                    moov = (payload_start, min(box_end, file_size))
                    break
            if moov is None:
                return None
            mvhd = None
            for box_type, payload_start, box_end in _iter_boxes(f, moov[0], moov[1]):
                if box_type == b"mvhd":
                    mvhd = (payload_start, box_end)
                    break
            if mvhd is None:
                return None
            f.seek(mvhd[0])
            data = f.read(max(0, min(16, mvhd[1] - mvhd[0])))
        if len(data) < 8:
            return None
        version = data[0]
        if version == 1:
            if len(data) < 12:
                return None
            creation = struct.unpack(">Q", data[4:12])[0]
        else:
            creation = struct.unpack(">I", data[4:8])[0]
        if creation <= 0:
            return None
        utc_dt = _MP4_EPOCH + timedelta(seconds=creation)
        if not is_valid_date(utc_dt, min_year=1970):
            return None
        return utc_dt.astimezone().replace(tzinfo=None)
    except Exception:
        return None


def decide_image_date(taken: datetime | None, mtime: float | None) -> tuple[datetime | None, str]:
    """Return (date, source) for an image."""
    if is_valid_date(taken):
        return taken, DATE_EXIF
    dt = mtime_to_local(mtime) if mtime is not None else None
    if dt is not None:
        return dt, DATE_FILE_MODIFIED
    return None, DATE_NONE


def decide_video_date(path: str | os.PathLike, mtime: float | None) -> tuple[datetime | None, str]:
    """Return (date, source) for a video."""
    if Path(path).suffix.lower() in ISO_BMFF_VIDEO_EXTENSIONS:
        dt = parse_mp4_creation_time(path)
        if dt is not None:
            return dt, DATE_VIDEO_META
    dt = mtime_to_local(mtime) if mtime is not None else None
    if dt is not None:
        return dt, DATE_FILE_MODIFIED
    return None, DATE_NONE
