"""Tests for v1.1 features: sorting, similar-photo finder, media info, grid keys, themes."""

from __future__ import annotations

import os
import tempfile
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from exiffold.core import i18n as i18n_mod
from exiffold.core.cache import (
    cache_stats,
    clear_thumb_cache,
    prune_logs,
    prune_thumb_cache,
    run_maintenance,
)
from exiffold.core.config import Config
from exiffold.core.duplicates import find_duplicates, format_bytes
from exiffold.core.media_info import (
    camera_properties,
    exif_summary,
    gps_properties,
    image_properties,
)
from exiffold.core.models import (
    DATE_EXIF,
    KIND_IMAGE,
    KIND_VIDEO,
    MediaItem,
)
from exiffold.core.planner import build_plan, sort_items
from tests.helpers import make_photo


def _item(name: str, *, date=None, size=100, mtime_ns=0, kind=KIND_IMAGE, target=r"2024\07", rel=None):
    return MediaItem(
        source=Path(r"C:\src") / name,
        rel_source=rel if rel is not None else name,
        kind=kind,
        size=size,
        mtime_ns=mtime_ns,
        date=date,
        date_source=DATE_EXIF if date else "none",
        target_rel=target,
    )


class SortItemsTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            _item("b.jpg", date=datetime(2024, 7, 2, 10, 0), size=300, mtime_ns=300, target=r"2024\07"),
            _item("a.jpg", date=datetime(2024, 7, 1, 10, 0), size=100, mtime_ns=200, target=r"2024\08"),
            _item("c.jpg", date=None, size=200, mtime_ns=100, target=r"2024\07", kind=KIND_VIDEO),
            _item("d.jpg", date=datetime(2024, 7, 3, 10, 0), size=200, mtime_ns=400, target=r"2024\07"),
        ]

    def names(self, order):
        return [it.source.name for it in sort_items(self.items, order)]

    def test_folder_then_name_default(self):
        self.assertEqual(
            self.names("folder_name"), ["b.jpg", "c.jpg", "d.jpg", "a.jpg"]
        )
        self.assertEqual(self.names("unknown-order"), self.names("folder_name"))

    def test_name_orders(self):
        self.assertEqual(self.names("name_asc"), ["a.jpg", "b.jpg", "c.jpg", "d.jpg"])
        self.assertEqual(self.names("name_desc"), ["d.jpg", "c.jpg", "b.jpg", "a.jpg"])

    def test_date_orders_put_missing_last(self):
        self.assertEqual(self.names("date_asc"), ["a.jpg", "b.jpg", "d.jpg", "c.jpg"])
        self.assertEqual(self.names("date_desc"), ["d.jpg", "b.jpg", "a.jpg", "c.jpg"])

    def test_modified_orders(self):
        self.assertEqual(self.names("modified_asc"), ["c.jpg", "a.jpg", "b.jpg", "d.jpg"])
        self.assertEqual(self.names("modified_desc"), ["d.jpg", "b.jpg", "a.jpg", "c.jpg"])

    def test_size_orders(self):
        self.assertEqual(self.names("size_asc"), ["a.jpg", "c.jpg", "d.jpg", "b.jpg"])
        self.assertEqual(self.names("size_desc"), ["b.jpg", "c.jpg", "d.jpg", "a.jpg"])

    def test_type_order_images_first(self):
        self.assertEqual(self.names("type"), ["a.jpg", "b.jpg", "d.jpg", "c.jpg"])

    def test_does_not_mutate_input_and_keeps_plan(self):
        before = [it.source.name for it in self.items]
        ordered = sort_items(self.items, "name_desc")
        self.assertEqual([it.source.name for it in self.items], before)
        self.assertEqual(len(ordered), len(self.items))

    def test_old_dates_sort_on_windows(self):
        old = [
            _item("old.jpg", date=datetime(1969, 12, 31, 23, 0)),
            _item("new.jpg", date=datetime(2024, 1, 1, 0, 0)),
        ]
        self.assertEqual([it.source.name for it in sort_items(old, "date_asc")], ["old.jpg", "new.jpg"])
        self.assertEqual([it.source.name for it in sort_items(old, "date_desc")], ["new.jpg", "old.jpg"])


def _scene(path: Path, kind: int, size=(400, 300), quality=90, exif_dt="2024:07:15 12:34:56"):
    w, h = size
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        if kind == 0:
            col = (int(255 * (1 - t)), int(140 * (1 - t) + 40 * t), int(60 + 90 * t))
        elif kind == 1:
            col = (int(20 + 200 * abs((y % 80) / 40.0 - 1)), 60, int(200 * t))
        else:
            col = (int(40 + 180 * t), int(180 * abs((y % 50) / 25.0 - 1)), 90)
        d.line([(0, y), (w, y)], fill=col)
    exif = Image.Exif()
    exif[36867] = exif_dt
    exif[271] = "TestCam"
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=quality, exif=exif)


class SimilarPhotosTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _scene(self.root / "a.jpg", 0, quality=95)
        # same photo re-compressed (smaller file, different bytes)
        with Image.open(self.root / "a.jpg") as im:
            im.save(self.root / "a_recompressed.jpg", "JPEG", quality=40)
        # same photo resized (same aspect ratio)
        with Image.open(self.root / "a.jpg") as im:
            im.resize((200, 150), Image.Resampling.LANCZOS).save(self.root / "a_small.jpg", "JPEG", quality=85)
        # unrelated photo, same dimensions/aspect
        _scene(self.root / "b.jpg", 1, quality=90)
        _scene(self.root / "c.jpg", 2, quality=90)

    def tearDown(self):
        self.tmp.cleanup()

    def group_sets(self, report):
        return [sorted(p.name for p in g.files) for g in report.groups]

    def test_exact_mode_does_not_match_recompressed(self):
        report = find_duplicates(self.root, mode="exact")
        self.assertEqual(report.mode, "exact")
        self.assertEqual(report.files_seen, 5)
        self.assertEqual(report.groups, [])
        self.assertEqual(report.duplicates, 0)

    def test_similar_mode_groups_recompressed_and_resized(self):
        report = find_duplicates(self.root, mode="similar")
        self.assertEqual(report.mode, "similar")
        self.assertEqual(report.files_seen, 5)
        self.assertEqual(report.candidate_files, 5)
        self.assertEqual(len(report.groups), 1)
        group = report.groups[0]
        self.assertEqual(group.kind, "similar")
        self.assertEqual(sorted(p.name for p in group.files), ["a.jpg", "a_recompressed.jpg", "a_small.jpg"])
        # best (highest resolution, then largest file) copy first = kept
        self.assertEqual(group.files[0].name, "a.jpg")
        self.assertEqual(group.size, (self.root / "a.jpg").stat().st_size)
        others = sum((self.root / n).stat().st_size for n in ("a_recompressed.jpg", "a_small.jpg"))
        self.assertEqual(group.wasted_bytes, others)
        self.assertEqual(group.extra_bytes, others)
        self.assertEqual(report.duplicates, 2)
        self.assertEqual(report.wasted_bytes, others)
        self.assertLessEqual(group.similarity, 6)

    def test_different_photos_not_grouped(self):
        report = find_duplicates(self.root, mode="similar")
        names = {p.name for g in report.groups for p in g.files}
        self.assertNotIn("b.jpg", names)
        self.assertNotIn("c.jpg", names)

    def test_exact_duplicate_also_found_in_similar_mode(self):
        (self.root / "b_copy.jpg").write_bytes((self.root / "b.jpg").read_bytes())
        report = find_duplicates(self.root, mode="similar")
        sets = self.group_sets(report)
        self.assertIn(["b.jpg", "b_copy.jpg"], sets)
        self.assertEqual(len(report.groups), 2)

    def test_similar_mode_ignores_non_images(self):
        (self.root / "notes.txt").write_text("hello", encoding="utf-8")
        (self.root / "notes2.txt").write_text("hello", encoding="utf-8")
        report = find_duplicates(self.root, mode="similar")
        flat = [p.name for g in report.groups for p in g.files]
        self.assertNotIn("notes.txt", flat)
        self.assertEqual(report.files_seen, 7)

    def test_similar_mode_progress_and_cancel(self):
        seen = []
        find_duplicates(self.root, mode="similar", progress=lambda *a: seen.append(a[0]))
        self.assertIn("walk", seen)
        self.assertIn("hash", seen)
        self.assertEqual(seen[-1], "done")
        import threading

        cancel = threading.Event()
        cancel.set()
        report = find_duplicates(self.root, mode="similar", cancel_event=cancel)
        self.assertTrue(report.cancelled)
        self.assertEqual(report.groups, [])


class MediaInfoV11Tests(unittest.TestCase):
    def test_image_properties(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "photo.jpg"
            make_photo(p, size=(800, 600), exif_dt="2024:07:15 12:34:56", make="Canon", model="EOS R6")
            props = dict(image_properties(p))
            self.assertEqual(props["dimensions"], "800 × 600")
            self.assertEqual(props["width"], "800 px")
            self.assertEqual(props["height"], "600 px")
            self.assertEqual(props["aspect"], "4:3")
            self.assertEqual(props["format"], "JPEG")
            self.assertEqual(props["color_mode"], "RGB")
            self.assertEqual(props["bit_depth"], "24-bit")
            self.assertEqual(props["megapixels"], "0.48 MP")
            self.assertEqual(image_properties(p)[0][0], "dimensions")

    def test_image_properties_plain_png_and_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plain.png"
            make_photo(p, size=(64, 64), fmt="PNG", noisy=False)
            props = dict(image_properties(p))
            self.assertEqual(props["format"], "PNG")
            self.assertEqual(props["dimensions"], "64 × 64")
            bad = Path(tmp) / "bad.jpg"
            bad.write_bytes(b"nope")
            self.assertEqual(image_properties(bad), [])

    def test_camera_properties_basic(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "photo.jpg"
            exif = Image.Exif()
            exif[36867] = "2024:07:15 12:34:56"
            exif[271] = "Canon"
            exif[272] = "EOS R6"
            exif[42036] = "RF 24-70mm"
            exif[33434] = (1, 250)
            exif[33437] = (28, 10)
            exif[34855] = 200
            exif[37386] = (50, 1)
            exif[37385] = 1
            img = Image.new("RGB", (64, 48), (120, 140, 160))
            img.save(p, "JPEG", exif=exif, quality=80)
            props = dict(camera_properties(p))
            self.assertEqual(props["camera_make"], "Canon")
            self.assertEqual(props["camera_model"], "EOS R6")
            self.assertEqual(props["lens"], "RF 24-70mm")
            self.assertEqual(props["date_taken"], "2024-07-15 12:34:56")
            self.assertEqual(props["exposure_time"], "1/250 s")
            self.assertEqual(props["fstop"], "f/2.8")
            self.assertEqual(props["iso"], "200")
            self.assertEqual(props["focal_length"], "50 mm")
            self.assertEqual(props["flash"], "Fired")
            # old helper still returns the raw EXIF-style summary
            summary = dict(exif_summary(p))
            self.assertEqual(summary["Make"], "Canon")
            self.assertEqual(summary["DateTimeOriginal"], "2024:07:15 12:34:56")

    def test_camera_and_gps_empty_for_plain_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plain.png"
            make_photo(p, size=(64, 64), fmt="PNG", noisy=False)
            self.assertEqual(camera_properties(p), [])
            self.assertEqual(gps_properties(p), [])
            self.assertEqual(camera_properties(Path(tmp) / "missing.jpg"), [])

    def test_exif_format_helpers(self):
        from exiffold.core import media_info as mi

        self.assertEqual(mi._format_exposure(0.004), "1/250 s")
        self.assertEqual(mi._format_exposure(2.5), "2.5 s")
        self.assertEqual(mi._format_flash(0), "Did not fire")
        self.assertEqual(mi._format_flash(1), "Fired")
        self.assertEqual(mi._format_exif_datetime("2024:07:15 12:34:56"), "2024-07-15 12:34:56")
        self.assertEqual(mi._format_iso((100, 200)), "100, 200")
        self.assertAlmostEqual(mi._rationals_to_degrees(((52, 1), (13, 1), (48, 1))), 52 + 13 / 60 + 48 / 3600)


class GridKeyboardTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        from exiffold.core.i18n import I18n
        from exiffold.core.config import locales_dir
        from exiffold.ui.grid import PhotoGrid
        from exiffold.ui.theme import set_theme, setup_theme

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk not available: {exc}")
        self.root.withdraw()
        set_theme("light")
        setup_theme(self.root)
        self.grid = PhotoGrid(
            self.root,
            scale=1.0,
            i18n=I18n(locales_dir(), "en"),
            open_cb=lambda _it: None,
            context_cb=lambda _x, _y: None,
            toggle_cb=lambda _k: None,
            select_cb=lambda: None,
        )
        self.items = [
            MediaItem(
                source=Path(rf"C:\src\img_{i:02d}.jpg"),
                rel_source=f"img_{i:02d}.jpg",
                kind=KIND_IMAGE,
                size=1000 + i,
                target_rel=r"2024\07",
            )
            for i in range(23)
        ]
        self.grid.set_items(self.items, keep_selection=False)
        # the hidden canvas is 1 px wide; force a 5-column layout
        self.grid._cols = 5
        self.grid._rows = 5
        self.grid.selected = {self.items[0].key}
        self.grid.anchor = 0
        self.grid.cursor = 0

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def press(self, delta, shift=False):
        event = types.SimpleNamespace(state=0x0001 if shift else 0)
        self.grid._on_nav_key(delta, event)

    def selected_indices(self):
        idx = {it.key: i for i, it in enumerate(self.items)}
        return sorted(idx[k] for k in self.grid.selected)

    def test_shift_right_extends_across_rows(self):
        self.press("right", shift=True)
        self.assertEqual(self.selected_indices(), [0, 1])
        for _ in range(5):
            self.press("right", shift=True)
        # moved past the first row (5 columns) into the next row
        self.assertEqual(self.grid.cursor, 6)
        self.assertEqual(self.selected_indices(), list(range(0, 7)))

    def test_shift_down_keeps_growing_row_by_row(self):
        self.press("down", shift=True)
        self.assertEqual(self.grid.cursor, 5)
        self.assertEqual(self.selected_indices(), list(range(0, 6)))
        self.press("down", shift=True)
        self.assertEqual(self.grid.cursor, 10)
        self.assertEqual(self.selected_indices(), list(range(0, 11)))
        self.press("down", shift=True)
        self.assertEqual(self.grid.cursor, 15)
        self.assertEqual(len(self.selected_indices()), 16)

    def test_shift_left_and_up_shrink_the_range(self):
        for _ in range(3):
            self.press("down", shift=True)
        self.press("up", shift=True)
        self.assertEqual(self.grid.cursor, 10)
        self.assertEqual(self.selected_indices(), list(range(0, 11)))
        self.press("left", shift=True)
        self.assertEqual(self.grid.cursor, 9)
        self.assertEqual(self.selected_indices(), list(range(0, 10)))
        # crossing back past the anchor flips the range
        for _ in range(12):
            self.press("left", shift=True)
        self.assertEqual(self.grid.cursor, 0)
        self.assertEqual(self.selected_indices(), [0])

    def test_shift_up_flips_past_anchor(self):
        self.grid.selected = {self.items[0].key}
        self.grid.anchor = 0
        self.grid.cursor = 0
        self.press("down", shift=True)  # cursor 5, anchor 0
        self.grid.cursor = 0
        self.grid.anchor = 0
        self.press("up", shift=True)  # clamped to 0 (no row above)
        self.assertEqual(self.grid.cursor, 0)
        # start in row 2, extend up twice, then down past the anchor
        self.grid.anchor = 12
        self.grid.cursor = 12
        self.grid.selected = {self.items[12].key}
        self.press("up", shift=True)
        self.assertEqual(self.grid.cursor, 7)
        self.assertEqual(self.selected_indices(), list(range(7, 13)))
        self.press("down", shift=True)
        self.assertEqual(self.grid.cursor, 12)
        self.assertEqual(self.selected_indices(), [12])
        self.press("down", shift=True)
        self.assertEqual(self.grid.cursor, 17)
        self.assertEqual(self.selected_indices(), list(range(12, 18)))

    def test_plain_arrow_moves_cursor_and_single_selection(self):
        self.press("right", shift=True)
        self.press("right", shift=True)
        self.assertEqual(self.selected_indices(), [0, 1, 2])
        self.press("right")  # no shift: collapse to the new cursor only
        self.assertEqual(self.grid.cursor, 3)
        self.assertEqual(self.grid.anchor, 3)
        self.assertEqual(self.selected_indices(), [3])

    def test_page_and_home_end_with_shift(self):
        self.press("end", shift=True)
        self.assertEqual(self.selected_indices(), list(range(0, len(self.items))))
        self.press("home", shift=True)
        self.assertEqual(self.selected_indices(), [0])

    def test_cursor_follows_item_when_list_is_reordered(self):
        self.press("right", shift=True)
        self.press("right", shift=True)
        cursor_key = self.items[self.grid.cursor].key  # img_02
        anchor_key = self.items[self.grid.anchor].key  # img_00
        self.grid.set_items(list(reversed(self.items)), keep_selection=True)
        new_items = self.grid.items
        self.assertEqual(new_items[self.grid.cursor].key, cursor_key)
        self.assertEqual(new_items[self.grid.anchor].key, anchor_key)
        self.assertEqual(
            set(self.grid.get_selected_keys()), {anchor_key, self.items[1].key, cursor_key}
        )

    def test_thumb_size_changes_layout_and_clamps(self):
        self.grid.set_thumb_size(240)
        self.assertEqual(self.grid._thumb, 240)
        self.assertEqual(self.grid._cell_w, 240 + 28)
        self.assertGreater(self.grid._cell_h, 240)
        self.grid.set_thumb_size(72)
        self.assertEqual(self.grid._thumb, 72)
        self.grid.set_thumb_size(5)
        self.assertGreaterEqual(self.grid._thumb, 32)
        self.grid.set_thumb_size(9999)
        self.assertLessEqual(self.grid._thumb, 512)
        # items and selection survive a size change
        self.assertEqual(len(self.grid.items), len(self.items))


class CacheMaintenanceTests(unittest.TestCase):
    NOW = 1_700_000_000.0

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.thumbs = self.root / "thumbs"
        self.logs = self.root / "logs"
        self.thumbs.mkdir()
        self.logs.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _thumb(self, name: str, size: int, age_days: float = 0.0, mtime: float | None = None) -> Path:
        p = self.thumbs / name
        p.write_bytes(b"x" * size)
        t = (self.NOW - age_days * 86400) if mtime is None else mtime
        os.utime(p, (t, t))
        return p

    def _log(self, name: str, age_days: float, data: bytes = b"{}") -> Path:
        p = self.logs / name
        p.write_bytes(data)
        t = self.NOW - age_days * 86400
        os.utime(p, (t, t))
        return p

    def test_stats_and_clear(self):
        self._thumb("a.jpg", 120)
        self._thumb("b.jpg", 80)
        self.assertEqual(cache_stats(self.thumbs), (2, 200))
        (self.thumbs / "keepdir").mkdir()
        self.assertEqual(clear_thumb_cache(self.thumbs), (2, 200))
        self.assertEqual(cache_stats(self.thumbs), (0, 0))
        self.assertTrue((self.thumbs / "keepdir").is_dir())  # only files are removed
        self.assertEqual(clear_thumb_cache(self.thumbs), (0, 0))
        self.assertEqual(cache_stats(self.root / "missing"), (0, 0))
        self.assertEqual(clear_thumb_cache(self.root / "missing"), (0, 0))

    def test_prune_by_age(self):
        old = self._thumb("old.jpg", 100, age_days=200)
        fresh = self._thumb("fresh.jpg", 100, age_days=10)
        self.assertEqual(prune_thumb_cache(self.thumbs, max_age_days=180, now=self.NOW), (1, 100))
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())

    def test_prune_by_size_drops_least_recently_used(self):
        oldest = self._thumb("1.jpg", 400, age_days=30)
        mid = self._thumb("2.jpg", 400, age_days=20)
        newest = self._thumb("3.jpg", 400, age_days=1)
        # 1200 bytes total, limit 900 -> drops only the oldest (800 left)
        self.assertEqual(prune_thumb_cache(self.thumbs, max_bytes=900, now=self.NOW), (1, 400))
        self.assertFalse(oldest.exists())
        self.assertTrue(mid.exists() and newest.exists())
        # limit 500 -> drops mid (400 left)
        self.assertEqual(prune_thumb_cache(self.thumbs, max_bytes=500, now=self.NOW), (1, 400))
        self.assertFalse(mid.exists())
        self.assertTrue(newest.exists())
        # 0 = unlimited
        self.assertEqual(prune_thumb_cache(self.thumbs, max_bytes=0, now=self.NOW), (0, 0))
        self.assertTrue(newest.exists())

    def test_prune_logs_keeps_newest_run_and_ignores_other_files(self):
        old_run = self._log("run-20200101-000000.json", 400)
        # even if the newest run log is older than the retention window it is kept for Undo
        newest_run = self._log("run-20230101-000000.json", 200)
        old_src = self._log("source-20200101-000000.json", 500)
        fresh_src = self._log("source-20231201-000000.json", 5)
        other = self._log("notes.json", 500)
        cfg_like = self._log("config.json", 500)
        self.assertEqual(prune_logs(self.logs, keep_days=90, now=self.NOW), (2, 4))
        self.assertFalse(old_run.exists())
        self.assertFalse(old_src.exists())
        self.assertTrue(newest_run.exists())
        self.assertTrue(fresh_src.exists() and other.exists() and cfg_like.exists())
        # 0 = keep all
        self.assertEqual(prune_logs(self.logs, keep_days=0, now=self.NOW), (0, 0))

    def test_prune_logs_with_two_runs(self):
        old_run = self._log("run-1.json", 400)
        fresh_run = self._log("run-2.json", 1)
        removed, _freed = prune_logs(self.logs, keep_days=90, now=self.NOW)
        self.assertEqual(removed, 1)
        self.assertFalse(old_run.exists())
        self.assertTrue(fresh_run.exists())

    def test_run_maintenance_applies_config_limits(self):
        old_thumb = self._thumb("old.jpg", 100, age_days=200)
        big_thumb = self._thumb("big.jpg", 2_000_000, age_days=1)
        fresh = self._thumb("fresh.jpg", 100, age_days=1, mtime=self.NOW - 3600)
        old_log = self._log("run-20200101-000000.json", 400)
        fresh_log = self._log("run-20231201-000000.json", 1)
        cfg = Config(thumb_cache_limit_mb=1, thumb_cache_days=180, log_keep_days=90)
        res = run_maintenance(cfg, thumbs_path=self.thumbs, logs_path=self.logs, now=self.NOW)
        self.assertEqual(res.thumbs_removed, 2)  # old by age + big by size limit
        self.assertEqual(res.thumbs_freed, 2_000_100)
        self.assertTrue(fresh.exists())
        self.assertFalse(old_thumb.exists())
        self.assertFalse(big_thumb.exists())
        self.assertEqual(res.logs_removed, 1)
        self.assertFalse(old_log.exists())
        self.assertTrue(fresh_log.exists())
        self.assertTrue(res.changed)

    def test_run_maintenance_zero_disables(self):
        old_thumb = self._thumb("old.jpg", 100, age_days=5000)
        big_thumb = self._thumb("big.jpg", 2_000_000, age_days=5000)
        old_log = self._log("source-old.json", 5000)
        cfg = Config(thumb_cache_limit_mb=0, thumb_cache_days=0, log_keep_days=0)
        res = run_maintenance(cfg, thumbs_path=self.thumbs, logs_path=self.logs, now=self.NOW)
        self.assertFalse(res.changed)
        self.assertTrue(old_thumb.exists() and big_thumb.exists() and old_log.exists())

    def test_thumb_provider_marks_cache_entry_as_used(self):
        from exiffold.core.thumbs import ThumbProvider, render_thumbnail, thumb_cache_name

        img_path = self.root / "photo.jpg"
        make_photo(img_path, exif_dt="2024:07:15 12:34:56", make="Canon", model="EOS")
        item = MediaItem(
            source=img_path,
            rel_source="photo.jpg",
            kind=KIND_IMAGE,
            size=img_path.stat().st_size,
            mtime_ns=img_path.stat().st_mtime_ns,
        )
        name = thumb_cache_name(item)
        cache_file = self.thumbs / name
        render_thumbnail(img_path).save(cache_file, "JPEG", quality=85)
        old = time.time() - 10 * 86400
        os.utime(cache_file, (old, old))
        provider = ThumbProvider(self.thumbs, on_ready=lambda *_a: None)
        try:
            image = provider._load_or_render(str(img_path), name)
            self.assertEqual(image.mode, "RGB")
            self.assertGreater(cache_file.stat().st_mtime, time.time() - 120)
        finally:
            provider.shutdown()


class ThemeTests(unittest.TestCase):
    def tearDown(self):
        from exiffold.ui.theme import set_theme

        set_theme("light")

    def test_palettes_share_keys_and_apply_in_place(self):
        from exiffold.ui import theme

        self.assertEqual(set(theme.LIGHT), set(theme.DARK))
        colors_id = id(theme.COLORS)
        self.assertEqual(theme.set_theme("light"), "light")
        self.assertEqual(theme.COLORS["bg"], theme.LIGHT["bg"])
        self.assertEqual(theme.set_theme("dark"), "dark")
        self.assertEqual(id(theme.COLORS), colors_id)  # mutated in place
        self.assertTrue(theme.is_dark())
        self.assertEqual(theme.COLORS["bg"], theme.DARK["bg"])
        self.assertEqual(theme.set_theme("bogus"), "light")
        self.assertFalse(theme.is_dark())

    def test_system_theme_resolution(self):
        from exiffold.ui import theme

        with mock.patch.object(theme, "system_prefers_dark", return_value=True):
            self.assertEqual(theme.resolve_theme("system"), "dark")
            self.assertEqual(theme.set_theme("system"), "dark")
            self.assertEqual(theme.COLORS["bg"], theme.DARK["bg"])
        with mock.patch.object(theme, "system_prefers_dark", return_value=False):
            self.assertEqual(theme.resolve_theme("system"), "light")
            self.assertEqual(theme.set_theme("system"), "light")
            self.assertEqual(theme.COLORS["bg"], theme.LIGHT["bg"])
        self.assertEqual(theme.resolve_theme("light"), "light")
        self.assertEqual(theme.resolve_theme("dark"), "dark")


if __name__ == "__main__":
    unittest.main()
