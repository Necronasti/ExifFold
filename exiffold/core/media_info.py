"""Readable image / EXIF metadata for the Image info dialog."""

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

_ORIENTATION = {
    1: "Horizontal (normal)",
    2: "Mirror horizontal",
    3: "Rotate 180",
    4: "Mirror vertical",
    5: "Mirror horizontal and rotate 270 CW",
    6: "Rotate 90 CW",
    7: "Mirror horizontal and rotate 90 CW",
    8: "Rotate 270 CW",
}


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


def _exif_values(exif) -> dict[int, object]:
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
                values[int(key)] = value
    except Exception:
        pass
    return values


def exif_summary(path: str | os.PathLike) -> list[tuple[str, str]]:
    """Return [(label, value), ...] from EXIF (IFD0 + Exif IFD + GPS presence)."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return []
            values = _exif_values(exif)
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


# --------------------------------------------------------------------------- structured properties
def _num(value) -> float | None:
    """Best-effort float from EXIF rational / tuple values."""
    if value is None:
        return None
    if isinstance(value, (tuple, list)):
        if len(value) == 2 and not isinstance(value[0], (tuple, list)):
            # a (numerator, denominator) pair written by some encoders
            try:
                denominator = float(value[1])
                if denominator != 0:
                    return float(value[0]) / denominator
            except (TypeError, ValueError, ZeroDivisionError):
                pass
        value = value[0] if value else None
    try:
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _g(value: float) -> str:
    """Compact number: 2.8, 24, 0.5 (no trailing zeros)."""
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.4g}"


def _format_exif_datetime(raw) -> str:
    text = _fmt(raw)
    if not text:
        return ""
    for sep in (" ", "T"):
        if sep in text:
            date_part, _, time_part = text.partition(sep)
            date_part = date_part.replace(":", "-")
            time_part = time_part.split("+")[0].split("Z")[0].strip()
            if time_part.count(":") >= 2:
                # keep at most seconds
                bits = time_part.split(":")
                time_part = ":".join(bits[:3])
            return f"{date_part} {time_part}".strip()
    return text


def _format_exposure(value) -> str:
    seconds = _num(value)
    if seconds is None or seconds <= 0:
        return _fmt(value)
    if seconds < 1:
        denom = int(round(1.0 / seconds))
        if denom > 1:
            return f"1/{denom} s"
    return f"{_g(seconds)} s"


def _format_flash(value) -> str:
    if isinstance(value, (tuple, list)):
        value = value[0] if value else None
    try:
        code = int(value)
    except (TypeError, ValueError):
        return _fmt(value)
    return "Fired" if (code & 0x1) else "Did not fire"


def _format_iso(value) -> str:
    if isinstance(value, (tuple, list)):
        parts = [_fmt(v) for v in value if _fmt(v)]
        return ", ".join(parts)
    return _fmt(value)


def _rationals_to_degrees(value) -> float | None:
    if not isinstance(value, (tuple, list)) or len(value) < 3:
        return None
    deg, minutes, seconds = (_num(x) for x in value[:3])
    if deg is None or minutes is None or seconds is None:
        return None
    return deg + minutes / 60.0 + seconds / 3600.0


def _gps_properties(exif) -> list[tuple[str, str]]:
    try:
        gps = exif.get_ifd(_GPS_IFD)
    except Exception:
        return []
    if not gps:
        return []
    out: list[tuple[str, str]] = []
    try:
        lat = _rationals_to_degrees(gps.get(2))
        lat_ref = _fmt(gps.get(1))
        if lat is not None:
            hemi = "N" if lat_ref.upper().startswith("N") else ("S" if lat_ref.upper().startswith("S") else "")
            out.append(("gps_latitude", f"{lat:.5f}° {hemi}".strip()))
        lon = _rationals_to_degrees(gps.get(4))
        lon_ref = _fmt(gps.get(3))
        if lon is not None:
            hemi = "E" if lon_ref.upper().startswith("E") else ("W" if lon_ref.upper().startswith("W") else "")
            out.append(("gps_longitude", f"{lon:.5f}° {hemi}".strip()))
        alt = _num(gps.get(6))
        if alt is not None:
            below = _num(gps.get(5)) == 1
            if below:
                alt = -alt
            out.append(("gps_altitude", f"{_g(round(alt, 1))} m"))
    except Exception:
        pass
    return out


def _exif_properties(exif) -> list[tuple[str, str]]:
    values = _exif_values(exif)
    out: list[tuple[str, str]] = []

    def add(field: str, text: str) -> None:
        text = (text or "").strip()
        if text:
            out.append((field, text))

    make = _fmt(values.get(271))
    model = _fmt(values.get(272))
    add("camera_make", make)
    add("camera_model", model)
    lens = _fmt(values.get(42036)) or _fmt(values.get(42035))
    add("lens", lens)
    add("date_taken", _format_exif_datetime(values.get(36867)))
    add("date_digitized", _format_exif_datetime(values.get(36868)))

    if 33434 in values:
        add("exposure_time", _format_exposure(values.get(33434)))
    if 33437 in values:
        fnum = _num(values.get(33437))
        add("fstop", f"f/{_g(fnum)}" if fnum is not None else _fmt(values.get(33437)))
    if 34855 in values:
        add("iso", _format_iso(values.get(34855)))
    if 37380 in values:
        ev = _num(values.get(37380))
        if ev is not None:
            text = f"{ev:+.2f}".rstrip("0").rstrip(".")
            if text in ("+0", "-0"):
                text = "0"
            add("exposure_bias", text + " EV")
    if 37386 in values:
        focal = _num(values.get(37386))
        add("focal_length", f"{_g(focal)} mm" if focal is not None else _fmt(values.get(37386)))
    if 41989 in values:
        focal35 = _num(values.get(41989))
        if focal35:
            add("focal_35mm", f"{_g(focal35)} mm")
    if 37385 in values:
        add("flash", _format_flash(values.get(37385)))
    if 274 in values:
        try:
            add("orientation", _ORIENTATION.get(int(values.get(274)), _fmt(values.get(274))))
        except (TypeError, ValueError):
            add("orientation", _fmt(values.get(274)))
    if 40961 in values:
        try:
            cs = int(values.get(40961))
            add("color_space", {1: "sRGB", 65535: "Uncalibrated"}.get(cs, str(cs)))
        except (TypeError, ValueError):
            add("color_space", _fmt(values.get(40961)))
    add("software", _fmt(values.get(305)))
    add("artist", _fmt(values.get(315)))
    return out


def _bits_per_pixel(im) -> int:
    mode = im.mode
    if mode in ("I;16", "I;16B", "I;16L", "I"):
        return 16
    if mode == "F":
        return 32
    if mode == "1":
        return 1
    try:
        channels = len(im.getbands())
    except Exception:
        channels = 3
    return 8 * max(1, channels)


def image_properties(path: str | os.PathLike) -> list[tuple[str, str]]:
    """Basic image properties (Pillow): dimensions, megapixels, format, bit depth."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            width, height = im.size
            fmt = (im.format or "").upper()
            mode = im.mode or ""
            out: list[tuple[str, str]] = [
                ("dimensions", f"{width} × {height}"),
                ("width", f"{width} px"),
                ("height", f"{height} px"),
            ]
            if width > 0 and height > 0:
                mp = (width * height) / 1_000_000.0
                out.append(("megapixels", f"{mp:.1f} MP" if mp >= 1 else f"{mp:.2f} MP"))
                import math

                g = math.gcd(width, height)
                out.append(("aspect", f"{width // g}:{height // g}"))
            if fmt:
                out.append(("format", fmt))
            if mode:
                out.append(("color_mode", mode))
                out.append(("bit_depth", f"{_bits_per_pixel(im)}-bit"))
            dpi = im.info.get("dpi")
            if isinstance(dpi, (tuple, list)) and dpi:
                try:
                    dx = round(float(dpi[0]))
                    dy = round(float(dpi[1])) if len(dpi) > 1 else dx
                    if dx > 0 and dy > 0:
                        text = f"{dx} dpi" if dx == dy else f"{dx} × {dy} dpi"
                        out.append(("dpi", text))
                except (TypeError, ValueError):
                    pass
            return out
    except Exception:
        return []


def camera_properties(path: str | os.PathLike) -> list[tuple[str, str]]:
    """EXIF camera properties with stable field ids (see ``info.*`` locale keys)."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return []
            return _exif_properties(exif)
    except Exception:
        return []


def gps_properties(path: str | os.PathLike) -> list[tuple[str, str]]:
    """GPS position as friendly strings (empty when the file has no GPS tags)."""
    try:
        from PIL import Image

        with Image.open(path) as im:
            exif = im.getexif()
            if not exif:
                return []
            return _gps_properties(exif)
    except Exception:
        return []
