from __future__ import annotations

import unittest
from datetime import date, datetime
from pathlib import Path

from exiffold.core.config import Config, _clean_events
from exiffold.core.models import (
    DATE_EXIF,
    DATE_NONE,
    DATE_VIDEO_META,
    KIND_IMAGE,
    KIND_VIDEO,
    MediaItem,
)
from exiffold.core.planner import (
    EventRule,
    build_plan,
    compute_target_rel,
    normalize_target_override,
    parse_events,
    validate_event,
)

VACATION = {"name": "Vacation", "start": "2024-07-01", "end": "2024-07-14"}


def make_item(rel: str, *, kind: str = KIND_IMAGE, when: datetime | None = datetime(2024, 7, 10, 12, 0),
              date_source: str = DATE_EXIF) -> MediaItem:
    return MediaItem(
        source=Path("D:/src") / rel,
        rel_source=rel.replace("/", "\\"),
        kind=kind,
        size=1000,
        date=when,
        date_source=date_source if when is not None else DATE_NONE,
    )


class EventRuleTests(unittest.TestCase):
    def test_parse_events_skips_invalid(self):
        raw = [
            VACATION,
            {"name": "Bad Name/with slash", "start": "2024-01-01", "end": "2024-01-02"},
            {"name": "_no-date", "start": "2024-01-01", "end": "2024-01-02"},
            {"name": "Backwards", "start": "2024-02-02", "end": "2024-02-01"},
            {"name": "BadDate", "start": "2024-13-01", "end": "2024-13-02"},
            {"name": "vacation", "start": "2024-08-01", "end": "2024-08-02"},  # duplicate name
            "not a dict",
        ]
        rules = parse_events(raw)
        self.assertEqual(rules, [EventRule("Vacation", date(2024, 7, 1), date(2024, 7, 14))])

    def test_clean_events_and_validate_event(self):
        cleaned = _clean_events([VACATION, {"name": "X/Y", "start": "2024-01-01", "end": "2024-01-02"}])
        self.assertEqual(cleaned, [VACATION])
        self.assertEqual(
            validate_event("  Trip  ", "2024-07-01", "2024-07-14"),
            {"name": "Trip", "start": "2024-07-01", "end": "2024-07-14"},
        )
        for args in (("", "2024-01-01", "2024-01-02"), ("Trip", "2024-02-02", "2024-01-01"), ("Trip", "x", "2024-01-01"), ("_no-date", "2024-01-01", "2024-01-02")):
            with self.assertRaises(ValueError):
                validate_event(*args)

    def test_event_folder_targets(self):
        events = parse_events([VACATION, {"name": "Later", "start": "2024-07-10", "end": "2024-07-20"}])
        img = make_item("a.jpg", when=datetime(2024, 7, 10, 8, 0))
        # first matching event wins (Vacation listed before Later)
        self.assertEqual(
            compute_target_rel(img, day_folders=True, video_folder="vid", events=events), "Vacation"
        )
        vid = make_item("a.mp4", kind=KIND_VIDEO, when=datetime(2024, 7, 14, 23, 59), date_source=DATE_VIDEO_META)
        self.assertEqual(
            compute_target_rel(vid, day_folders=True, video_folder="vid", events=events), "Vacation\\vid"
        )
        # boundaries inclusive; outside -> normal date folder (with day folders honoured)
        self.assertEqual(
            compute_target_rel(make_item("s.jpg", when=datetime(2024, 7, 1, 0, 0)), day_folders=False, video_folder="vid", events=events),
            "Vacation",
        )
        self.assertEqual(
            compute_target_rel(make_item("e.jpg", when=datetime(2024, 7, 14, 23, 59)), day_folders=False, video_folder="vid", events=events),
            "Vacation",
        )
        self.assertEqual(
            compute_target_rel(make_item("x.jpg", when=datetime(2024, 6, 30, 23, 59)), day_folders=True, video_folder="vid", events=events),
            "2024\\06\\30",
        )
        # undated never matches an event
        undated = make_item("u.jpg", when=None)
        self.assertEqual(compute_target_rel(undated, day_folders=True, video_folder="vid", events=events), "_no-date")
        undated_vid = make_item("u.mp4", kind=KIND_VIDEO, when=None)
        self.assertEqual(
            compute_target_rel(undated_vid, day_folders=True, video_folder="vid", events=events), "_no-date\\vid"
        )

    def test_event_video_folder_disabled(self):
        img = make_item("a.jpg", when=datetime(2024, 7, 2, 8, 0))
        events = parse_events([VACATION])
        self.assertEqual(
            compute_target_rel(img, day_folders=False, video_folder="vid", events=events, apply_video_folder=False),
            "Vacation",
        )


class TargetOverrideTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_target_override(" 2024/07/Vacation "), "2024\\07\\Vacation")
        self.assertEqual(normalize_target_override("\\2024\\07\\"), "2024\\07")
        self.assertEqual(normalize_target_override("Favorites"), "Favorites")

    def test_normalize_rejects_bad(self):
        for bad in ("", "   ", "/", "\\", "..", "../x", "a/../b", "C:/abs", "a//b", "a*b", "a?b", "a<b", "a|b", "a" * 81):
            with self.assertRaises(ValueError, msg=repr(bad)):
                normalize_target_override(bad)

    def test_override_wins_over_dates_events_and_video_folder(self):
        img = make_item("a.jpg", when=datetime(2024, 7, 10, 12, 0))
        img.target_override = "Favorites\\Best"
        events = parse_events([VACATION])
        self.assertEqual(compute_target_rel(img, day_folders=True, video_folder="vid", events=events), "Favorites\\Best")
        vid = make_item("a.mp4", kind=KIND_VIDEO, when=datetime(2024, 7, 10, 12, 0))
        vid.target_override = "Favorites"
        self.assertEqual(compute_target_rel(vid, day_folders=True, video_folder="vid", events=events), "Favorites")

    def test_build_plan_uses_override(self):
        cfg = Config(day_folders=True)
        a = make_item("a.jpg", when=datetime(2024, 7, 10, 12, 0))
        b = make_item("b.jpg", when=datetime(2024, 7, 10, 12, 0))
        a.target_override = "Manual\\Set"
        plan = build_plan([a, b], cfg)
        targets = {it.source.name: it.target_rel for it in plan}
        self.assertEqual(targets, {"a.jpg": "Manual\\Set", "b.jpg": "2024\\07\\10"})


class LivePhotoTests(unittest.TestCase):
    def test_pair_is_kept_together(self):
        cfg = Config()
        img = make_item("trip/IMG_0001.HEIC", when=datetime(2024, 7, 15, 12, 0))
        mov = make_item("trip/IMG_0001.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0), date_source=DATE_VIDEO_META)
        plan = build_plan([img, mov], cfg)
        by_name = {it.source.name: it for it in plan}
        self.assertEqual(by_name["IMG_0001.HEIC"].target_rel, "2024\\07")
        self.assertEqual(by_name["IMG_0001.MOV"].target_rel, "2024\\07")  # no vid/ subfolder
        self.assertEqual(by_name["IMG_0001.HEIC"].live_partner, by_name["IMG_0001.MOV"].key)
        self.assertEqual(by_name["IMG_0001.MOV"].live_partner, by_name["IMG_0001.HEIC"].key)
        # adjacent in the plan (same target, same stem)
        self.assertEqual([it.source.name for it in plan], ["IMG_0001.HEIC", "IMG_0001.MOV"])

    def test_pair_disabled(self):
        cfg = Config(pair_live_photos=False)
        img = make_item("trip/IMG_0001.HEIC", when=datetime(2024, 7, 15, 12, 0))
        mov = make_item("trip/IMG_0001.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0))
        by_name = {it.source.name: it for it in build_plan([img, mov], cfg)}
        self.assertEqual(by_name["IMG_0001.HEIC"].target_rel, "2024\\07")
        self.assertEqual(by_name["IMG_0001.MOV"].target_rel, "2024\\07\\vid")
        self.assertEqual(by_name["IMG_0001.MOV"].live_partner, "")

    def test_pair_requires_same_folder_and_mov_extension(self):
        cfg = Config()
        img = make_item("a/IMG_0001.HEIC", when=datetime(2024, 7, 15, 12, 0))
        mov_other = make_item("b/IMG_0001.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0))
        jpg = make_item("a/IMG_0002.JPG", when=datetime(2024, 7, 15, 12, 0))
        mp4 = make_item("a/IMG_0002.MP4", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0))
        by_name = {it.source.name: it for it in build_plan([img, mov_other, jpg, mp4], cfg)}
        self.assertEqual(by_name["IMG_0001.HEIC"].live_partner, "")
        self.assertEqual(by_name["IMG_0001.MOV"].live_partner, "")
        self.assertEqual(by_name["IMG_0001.MOV"].target_rel, "2024\\07\\vid")
        self.assertEqual(by_name["IMG_0002.JPG"].live_partner, "")
        self.assertEqual(by_name["IMG_0002.MP4"].target_rel, "2024\\07\\vid")

    def test_case_insensitive_pair_with_day_folders(self):
        cfg = Config(day_folders=True)
        img = make_item("trip/img_0003.jpg", when=datetime(2024, 7, 15, 9, 0))
        mov = make_item("trip/IMG_0003.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 16, 9, 0))
        by_name = {it.source.name: it for it in build_plan([img, mov], cfg)}
        self.assertEqual(by_name["img_0003.jpg"].target_rel, "2024\\07\\15")
        self.assertEqual(by_name["IMG_0003.MOV"].target_rel, "2024\\07\\15")
        self.assertTrue(by_name["IMG_0003.MOV"].live_partner)

    def test_pair_undated_goes_to_no_date_without_vid(self):
        cfg = Config()
        img = make_item("IMG_0004.HEIC", when=None)
        mov = make_item("IMG_0004.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0))
        by_name = {it.source.name: it for it in build_plan([img, mov], cfg)}
        self.assertEqual(by_name["IMG_0004.HEIC"].target_rel, "_no-date")
        self.assertEqual(by_name["IMG_0004.MOV"].target_rel, "_no-date")
        self.assertTrue(by_name["IMG_0004.MOV"].live_partner)

    def test_pair_with_event_and_override(self):
        img = make_item("trip/IMG_0005.HEIC", when=datetime(2024, 7, 5, 12, 0))
        mov = make_item("trip/IMG_0005.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 5, 12, 0))
        cfg = Config(events=[VACATION])
        by_name = {it.source.name: it for it in build_plan([img, mov], cfg)}
        self.assertEqual(by_name["IMG_0005.HEIC"].target_rel, "Vacation")
        self.assertEqual(by_name["IMG_0005.MOV"].target_rel, "Vacation")

        # video override pulls the pair; image override wins if both are present
        img2 = make_item("trip/IMG_0006.HEIC", when=datetime(2024, 7, 5, 12, 0))
        mov2 = make_item("trip/IMG_0006.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 5, 12, 0))
        mov2.target_override = "Manual"
        by_name = {it.source.name: it for it in build_plan([img2, mov2], cfg)}
        self.assertEqual(by_name["IMG_0006.HEIC"].target_rel, "Manual")
        self.assertEqual(by_name["IMG_0006.MOV"].target_rel, "Manual")

        img3 = make_item("trip/IMG_0007.HEIC", when=datetime(2024, 7, 5, 12, 0))
        mov3 = make_item("trip/IMG_0007.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 5, 12, 0))
        img3.target_override = "Manual2"
        mov3.target_override = "Other"
        by_name = {it.source.name: it for it in build_plan([img3, mov3], cfg)}
        self.assertEqual(by_name["IMG_0007.HEIC"].target_rel, "Manual2")
        self.assertEqual(by_name["IMG_0007.MOV"].target_rel, "Manual2")

    def test_pair_ignored_when_videos_excluded(self):
        cfg = Config(include_videos=False)
        img = make_item("trip/IMG_0008.HEIC", when=datetime(2024, 7, 15, 12, 0))
        mov = make_item("trip/IMG_0008.MOV", kind=KIND_VIDEO, when=datetime(2024, 7, 15, 12, 0))
        plan = build_plan([img, mov], cfg)
        self.assertEqual([it.source.name for it in plan], ["IMG_0008.HEIC"])
        self.assertEqual(plan[0].target_rel, "2024\\07")
        self.assertEqual(plan[0].live_partner, "")


if __name__ == "__main__":
    unittest.main()
