from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from exiffold.core.config import Config
from exiffold.core.filters import FilterRules
from exiffold.core.models import (
    DECISION_INCLUDE,
    DECISION_SKIP,
    FLAG_ALPHA,
    FLAG_ICON_NAME,
    FLAG_SOFTWARE_PATH,
    FLAG_TINY,
    FLAG_UNREADABLE,
    KIND_IMAGE,
    KIND_VIDEO,
    MediaItem,
)
from exiffold.core.planner import build_plan, compute_target_rel, filter_by_bucket, summarize
from exiffold.core.scanner import scan_folder

from .helpers import make_mp4, make_photo, mp4_seconds


def ts(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> float:
    return datetime(year, month, day, hour, minute).timestamp()


def expected_local_from_mp4(creation_seconds: int) -> datetime:
    from datetime import timedelta

    from .helpers import MP4_EPOCH

    return (MP4_EPOCH + timedelta(seconds=creation_seconds)).astimezone().replace(tzinfo=None)


@unittest.skipUnless(os.name == "nt", "Windows-only hidden attribute test")
def _set_hidden(path: Path) -> None:
    import ctypes

    FILE_ATTRIBUTE_HIDDEN = 0x2
    ok = ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN)
    if not ok:
        raise OSError("SetFileAttributesW failed")


class FilterRulesTests(unittest.TestCase):
    def test_defaults(self):
        rules = FilterRules(Config())
        self.assertTrue(rules.is_excluded_folder("CACHE"))
        self.assertTrue(rules.is_excluded_folder(".thumbnails"))
        self.assertFalse(rules.is_excluded_folder("Vacation"))
        self.assertTrue(rules.is_excluded_file("Thumbs.db"))
        self.assertTrue(rules.is_excluded_file("thumbs.DB"))
        self.assertTrue(rules.is_excluded_file(".trashed-169999-IMG.jpg"))
        self.assertTrue(rules.is_excluded_file("._IMG_0001.JPG"))
        self.assertFalse(rules.is_excluded_file("IMG_0001.JPG"))
        self.assertTrue(rules.is_icon_like_name("icon_home.png"))
        self.assertTrue(rules.is_icon_like_name("IMG_THUMB.JPG"))
        self.assertTrue(rules.is_icon_like_name("sprite-01.png"))
        self.assertFalse(rules.is_icon_like_name("IMG_0001.JPG"))

    def test_flags_for_image(self):
        rules = FilterRules(Config())
        base = dict(
            name="IMG_0001.JPG",
            size=500_000,
            width=4000,
            height=3000,
            has_alpha=False,
            has_camera=True,
            rel_dir_parts=("trip", "assets"),
            readable=True,
        )
        self.assertEqual(rules.flags_for_image(**base), [])
        # Software-ish folder only matters without camera EXIF.
        self.assertEqual(
            rules.flags_for_image(**{**base, "has_camera": False}), [FLAG_SOFTWARE_PATH]
        )
        # Tiny by dimensions, alpha, icon-like name, unreadable -> all flags.
        flagged = rules.flags_for_image(
            name="icon_x.png",
            size=100,
            width=64,
            height=64,
            has_alpha=True,
            has_camera=False,
            rel_dir_parts=(),
            readable=False,
        )
        self.assertEqual(flagged, [FLAG_TINY, FLAG_ALPHA, FLAG_ICON_NAME, FLAG_UNREADABLE])

    def test_zero_thresholds_disable_tiny(self):
        cfg = Config(min_bytes=0, min_long_edge=0)
        rules = FilterRules(cfg)
        flags = rules.flags_for_image(
            name="a.jpg", size=1, width=1, height=1, has_alpha=False, has_camera=True, rel_dir_parts=()
        )
        self.assertEqual(flags, [])


class ScannerAndPlannerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "source"
        self.root.mkdir()
        self.cfg = Config()

        # 1) camera photo with EXIF date
        make_photo(
            self.root / "trip" / "IMG_0001.jpg",
            size=(800, 600),
            exif_dt="2024:07:15 12:34:56",
            make="Canon",
            model="EOS R6",
        )
        # 2) no EXIF -> fallback to file mtime
        make_photo(self.root / "trip" / "notes" / "fallback.jpg", mtime=ts(2023, 11, 5, 12, 0))
        # 3) no camera EXIF inside a software-ish folder -> flagged software_path
        make_photo(self.root / "trip" / "assets" / "photo.jpg", mtime=ts(2023, 11, 5, 12, 30))
        # 4) transparent icon-like PNG -> alpha + icon_name
        make_photo(
            self.root / "trip" / "icon_home.png",
            mode="RGBA",
            size=(500, 500),
            fmt="PNG",
            mtime=ts(2026, 12, 1, 10, 0),
        )
        # 5) tiny image -> tiny
        make_photo(
            self.root / "trip" / "tiny.png",
            size=(100, 60),
            fmt="PNG",
            mtime=ts(2026, 12, 1, 10, 5),
        )
        # 6) video with mvhd creation time
        self.clip_seconds = mp4_seconds(datetime(2024, 7, 20, 10, 0, 0, tzinfo=timezone.utc))
        make_mp4(self.root / "trip" / "clip.mp4", self.clip_seconds, moov_first=True, mtime=ts(2020, 1, 1))
        # 7) AVI -> fallback to mtime
        avi = self.root / "trip" / "old.avi"
        avi.write_bytes(b"RIFF" + b"\x00" * 20_000)
        os.utime(avi, (ts(2022, 5, 6, 9, 0),) * 2)
        # ignored / hard-skipped
        (self.root / "trip" / "cache").mkdir()
        make_photo(self.root / "trip" / "cache" / "pic.jpg")
        make_photo(self.root / "trip" / ".trashed-123.jpg", mtime=ts(2024, 1, 1))
        (self.root / "trip" / "notes.txt").write_text("ignore me", encoding="utf-8")
        if os.name == "nt":
            make_photo(self.root / "trip" / "hidden.jpg", mtime=ts(2024, 1, 1))
            _set_hidden(self.root / "trip" / "hidden.jpg")

    def tearDown(self):
        self._tmp.cleanup()

    def _scan(self):
        return scan_folder(self.root, FilterRules(self.cfg))

    def test_scan_items_dates_and_flags(self):
        result = self._scan()
        self.assertEqual(result.errors, [])
        self.assertFalse(result.cancelled)
        by_name = {it.source.name: it for it in result.items}
        self.assertEqual(
            set(by_name),
            {"IMG_0001.jpg", "fallback.jpg", "photo.jpg", "icon_home.png", "tiny.png", "clip.mp4", "old.avi"},
        )

        img = by_name["IMG_0001.jpg"]
        self.assertEqual(img.kind, KIND_IMAGE)
        self.assertEqual(img.date, datetime(2024, 7, 15, 12, 34, 56))
        self.assertEqual(img.date_source, "exif")
        self.assertEqual(img.flags, [])
        self.assertEqual((img.width, img.height), (800, 600))

        fb = by_name["fallback.jpg"]
        self.assertEqual(fb.date_source, "file_modified")
        self.assertEqual(fb.date, datetime(2023, 11, 5, 12, 0))
        self.assertEqual(fb.flags, [])

        self.assertEqual(by_name["photo.jpg"].flags, [FLAG_SOFTWARE_PATH])
        self.assertEqual(by_name["icon_home.png"].flags, [FLAG_ALPHA, FLAG_ICON_NAME])
        self.assertEqual(by_name["tiny.png"].flags, [FLAG_TINY])

        clip = by_name["clip.mp4"]
        self.assertEqual(clip.kind, KIND_VIDEO)
        self.assertEqual(clip.date_source, "video_meta")
        self.assertEqual(clip.date, expected_local_from_mp4(self.clip_seconds))
        self.assertEqual(clip.flags, [])

        avi = by_name["old.avi"]
        self.assertEqual(avi.date_source, "file_modified")
        self.assertEqual(avi.date, datetime(2022, 5, 6, 9, 0))

        skipped_folders = {Path(d["path"]).name: d["reason"] for d in result.skipped_folders}
        self.assertEqual(skipped_folders.get("cache"), "excluded_name")
        skipped_files = {Path(d["path"]).name: d["reason"] for d in result.skipped_files}
        self.assertEqual(skipped_files.get(".trashed-123.jpg"), "excluded_pattern")
        if os.name == "nt":
            self.assertEqual(skipped_files.get("hidden.jpg"), "hidden_or_system")

    def test_plan_default_layout(self):
        result = self._scan()
        plan = build_plan(result.items, self.cfg)
        self.assertEqual(len(plan), 7)
        targets = {it.source.name: it.target_rel for it in plan}
        self.assertEqual(targets["IMG_0001.jpg"], r"2024\07")
        self.assertEqual(targets["clip.mp4"], r"2024\07\vid")
        self.assertEqual(targets["fallback.jpg"], r"2023\11")
        self.assertEqual(targets["photo.jpg"], r"2023\11")
        self.assertEqual(targets["old.avi"], r"2022\05\vid")
        self.assertEqual(targets["icon_home.png"], r"2026\12")
        self.assertEqual(targets["tiny.png"], r"2026\12")

        # sorted by target then file name
        keys = [(it.target_rel.casefold(), it.source.name.casefold()) for it in plan]
        self.assertEqual(keys, sorted(keys))

        counts = summarize(plan)
        self.assertEqual(counts["total"], 7)
        self.assertEqual(counts["included"], 4)
        self.assertEqual(counts["included_photos"], 2)
        self.assertEqual(counts["included_videos"], 2)
        self.assertEqual(counts["review"], 3)
        self.assertEqual(counts["skipped"], 0)
        self.assertEqual(counts["nodate"], 0)

        self.assertEqual(len(filter_by_bucket(plan, "included")), 4)
        self.assertEqual(len(filter_by_bucket(plan, "review")), 3)
        self.assertEqual(filter_by_bucket(plan, "skipped"), [])
        self.assertEqual(filter_by_bucket(plan, "all"), plan)

        by_name = {it.source.name: it for it in plan}
        self.assertFalse(by_name["tiny.png"].included)
        self.assertTrue(by_name["tiny.png"].is_review)
        tiny = by_name["tiny.png"]
        tiny.toggle_decision()
        self.assertEqual(tiny.decision, DECISION_INCLUDE)
        self.assertTrue(tiny.included)
        self.assertFalse(tiny.is_review)
        tiny.toggle_decision()
        self.assertEqual(tiny.decision, DECISION_SKIP)
        self.assertFalse(tiny.included)
        self.assertFalse(tiny.is_review)
        counts2 = summarize(plan)
        self.assertEqual((counts2["included"], counts2["review"], counts2["skipped"]), (4, 2, 1))
        self.assertEqual([it.source.name for it in filter_by_bucket(plan, "skipped")], ["tiny.png"])
        tiny.toggle_decision()
        self.assertTrue(tiny.included)

        clean = by_name["IMG_0001.jpg"]
        clean.toggle_decision()
        self.assertEqual(clean.decision, DECISION_SKIP)
        self.assertFalse(clean.included)
        clean.toggle_decision()
        self.assertEqual(clean.decision, DECISION_INCLUDE)
        self.assertTrue(clean.included)

    def test_day_folders_and_custom_video_folder(self):
        result = self._scan()
        cfg = Config(day_folders=True, video_folder="movies")
        plan = build_plan(result.items, cfg)
        targets = {it.source.name: it.target_rel for it in plan}
        self.assertEqual(targets["IMG_0001.jpg"], r"2024\07\15")
        self.assertEqual(targets["clip.mp4"], r"2024\07\20\movies")
        self.assertEqual(targets["old.avi"], r"2022\05\06\movies")
        self.assertEqual(targets["fallback.jpg"], r"2023\11\05")

    def test_exclude_videos(self):
        result = self._scan()
        cfg = Config(include_videos=False)
        plan = build_plan(result.items, cfg)
        names = {it.source.name for it in plan}
        self.assertEqual(names, {"IMG_0001.jpg", "fallback.jpg", "photo.jpg", "icon_home.png", "tiny.png"})

    def test_no_date_targets(self):
        img = MediaItem(source=Path("x.jpg"), rel_source="x.jpg", kind=KIND_IMAGE, size=1, date=None)
        vid = MediaItem(source=Path("x.mp4"), rel_source="x.mp4", kind=KIND_VIDEO, size=1, date=None)
        self.assertEqual(compute_target_rel(img, day_folders=True, video_folder="vid"), "_no-date")
        self.assertEqual(compute_target_rel(vid, day_folders=True, video_folder="vid"), r"_no-date\vid")
        self.assertIn("_no-date", [it.target_rel for it in build_plan([img, vid], Config())])

    def test_scan_cancel(self):
        import threading

        event = threading.Event()
        event.set()
        result = scan_folder(self.root, FilterRules(self.cfg), cancel_event=event)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.items, [])

    def test_progress_callback(self):
        seen = []
        result = scan_folder(
            self.root, FilterRules(self.cfg), progress=lambda count, rel: seen.append((count, rel))
        )
        self.assertEqual(len(result.items), 7)
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], 7)


if __name__ == "__main__":
    unittest.main()
