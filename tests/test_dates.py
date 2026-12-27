from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from exiffold.core.dates import (
    decide_image_date,
    decide_video_date,
    has_camera_exif,
    mtime_to_local,
    parse_exif_datetime,
    parse_mp4_creation_time,
    read_exif_taken,
    read_image_info,
)
from exiffold.core.models import DATE_EXIF, DATE_FILE_MODIFIED, DATE_NONE, DATE_VIDEO_META

from .helpers import MP4_EPOCH, make_mp4, make_photo, mp4_seconds


def expected_local_from_mp4(creation_seconds: int) -> datetime:
    utc = MP4_EPOCH + timedelta(seconds=creation_seconds)
    return utc.astimezone().replace(tzinfo=None)


class ExifParsingTests(unittest.TestCase):
    def test_parse_standard(self):
        self.assertEqual(parse_exif_datetime("2024:07:15 12:34:56"), datetime(2024, 7, 15, 12, 34, 56))

    def test_parse_bytes_with_nulls_and_dashes(self):
        self.assertEqual(
            parse_exif_datetime(b"2023-11-05 08:00:01\x00"),
            datetime(2023, 11, 5, 8, 0, 1),
        )

    def test_invalid_dates_rejected(self):
        for value in (
            None,
            "",
            "0000:00:00 00:00:00",
            "2024:13:01 10:00:00",
            "2024:02:30 10:00:00",
            "1899:12:31 23:59:59",
            "garbage",
            12345,
        ):
            self.assertIsNone(parse_exif_datetime(value), value)

    def test_exif_object_roundtrip(self):
        exif = Image.Exif()
        exif[36867] = "2024:07:15 12:34:56"
        exif[271] = "Canon"
        exif[272] = "EOS R6"
        self.assertEqual(read_exif_taken(exif), datetime(2024, 7, 15, 12, 34, 56))
        self.assertTrue(has_camera_exif(exif))

    def test_exif_without_camera(self):
        exif = Image.Exif()
        exif[36867] = "2024:07:15 12:34:56"
        self.assertFalse(has_camera_exif(exif))
        self.assertTrue(has_camera_exif(Image.Exif()) is False)
        empty = Image.Exif()
        empty[271] = "  "
        self.assertFalse(has_camera_exif(empty))


class ImageInfoTests(unittest.TestCase):
    def test_jpeg_with_exif_and_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.jpg"
            make_photo(p, exif_dt="2024:07:15 12:34:56", make="Canon", model="EOS")
            info = read_image_info(p)
            self.assertTrue(info.ok)
            self.assertEqual((info.width, info.height), (640, 480))
            self.assertEqual(info.taken, datetime(2024, 7, 15, 12, 34, 56))
            self.assertTrue(info.has_camera)
            self.assertFalse(info.has_alpha)

    def test_rgba_png_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.png"
            make_photo(p, mode="RGBA", size=(320, 320), fmt="PNG")
            info = read_image_info(p)
            self.assertTrue(info.ok)
            self.assertTrue(info.has_alpha)
            self.assertIsNone(info.taken)
            self.assertFalse(info.has_camera)

    def test_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "broken.jpg"
            p.write_bytes(b"not a jpeg at all")
            info = read_image_info(p)
            self.assertFalse(info.ok)
            self.assertIsNone(info.width)

    def test_heic_metadata_and_thumbnail(self):
        from exiffold.core.thumbs import render_thumbnail

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "IMG_0001.heic"
            img = Image.new("RGB", (640, 480), (10, 120, 200))
            exif = Image.Exif()
            exif[36867] = "2024:05:06 07:08:09"
            exif[271] = "Apple"
            exif[272] = "iPhone 15"
            try:
                img.save(p, format="HEIF", exif=exif)
            except Exception as exc:  # encoder missing in this Pillow-heif build
                self.skipTest(f"HEIF encoding unavailable: {exc}")
            info = read_image_info(p)
            self.assertTrue(info.ok)
            self.assertEqual((info.width, info.height), (640, 480))
            self.assertEqual(info.taken, datetime(2024, 5, 6, 7, 8, 9))
            self.assertTrue(info.has_camera)
            thumb = render_thumbnail(p)
            self.assertEqual(thumb.mode, "RGB")
            self.assertLessEqual(max(thumb.size), 240)
            self.assertEqual(thumb.size, (240, 180))


class VideoMetaTests(unittest.TestCase):
    def test_mvhd_version0_moov_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "clip.mp4"
            seconds = mp4_seconds(datetime(2024, 7, 20, 10, 0, 0, tzinfo=timezone.utc))
            make_mp4(p, seconds, moov_first=True)
            self.assertEqual(parse_mp4_creation_time(p), expected_local_from_mp4(seconds))

    def test_mvhd_version1_moov_after_mdat(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "clip.mov"
            seconds = mp4_seconds(datetime(2022, 1, 3, 23, 30, 0, tzinfo=timezone.utc))
            make_mp4(p, seconds, version=1, moov_first=False)
            self.assertEqual(parse_mp4_creation_time(p), expected_local_from_mp4(seconds))

    def test_missing_or_garbage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "zero.mp4"
            make_mp4(p, 0)
            self.assertIsNone(parse_mp4_creation_time(p))
            q = Path(tmp) / "junk.mp4"
            q.write_bytes(b"\x00" * 10)
            self.assertIsNone(parse_mp4_creation_time(q))
            r = Path(tmp) / "absent.mp4"
            self.assertIsNone(parse_mp4_creation_time(r))

    def test_decide_video_date_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "clip.mp4"
            t = 1_700_000_000.0
            dt = mtime_to_local(t)
            make_mp4(p, 0, mtime=t)  # no usable creation time -> fallback mtime
            date, source = decide_video_date(p, t)
            self.assertEqual(date, dt)
            self.assertEqual(source, DATE_FILE_MODIFIED)

            avi = Path(tmp) / "old.avi"
            avi.write_bytes(b"RIFF")
            date, source = decide_video_date(avi, 1_600_000_000.0)
            self.assertEqual(source, DATE_FILE_MODIFIED)

            date, source = decide_video_date(avi, 0.0)
            self.assertEqual((date, source), (None, DATE_NONE))

    def test_image_date_decision(self):
        taken = datetime(2020, 5, 6, 7, 8, 9)
        self.assertEqual(decide_image_date(taken, 1_700_000_000.0), (taken, DATE_EXIF))
        fallback = mtime_to_local(1_700_000_000.0)
        self.assertEqual(decide_image_date(None, 1_700_000_000.0), (fallback, DATE_FILE_MODIFIED))
        self.assertEqual(decide_image_date(None, 0.0), (None, DATE_NONE))


if __name__ == "__main__":
    unittest.main()
