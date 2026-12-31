from __future__ import annotations

import json
import os
import re
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from exiffold.core.config import (
    DEFAULT_EXCLUDED_FOLDERS,
    DEFAULT_LOG_KEEP_DAYS,
    DEFAULT_THUMB_CACHE_DAYS,
    DEFAULT_THUMB_CACHE_LIMIT_MB,
    Config,
    data_dir,
    is_valid_folder_name,
    locales_dir,
    portable_data_dir,
)
from exiffold.core.i18n import I18n
from exiffold.core.models import DATE_NONE, DATE_EXIF, DATE_FILE_MODIFIED, DATE_VIDEO_META


def fields_of(text: str) -> set[str]:
    out = set()
    for _literal, field, _spec, _conv in string.Formatter().parse(text):
        if field:
            out.add(field.split(".")[0].split("[")[0])
    return out


class I18nTests(unittest.TestCase):
    def setUp(self):
        self.i18n = I18n(locales_dir(), "en")
        self.catalogs = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in locales_dir().glob("*.json")
        }

    def test_available_languages(self):
        self.assertEqual(
            self.i18n.available, ["en", "pl", "de", "es", "fr", "ru", "zh"]
        )
        self.assertEqual(
            [self.i18n.language_name(code) for code in self.i18n.available],
            ["English", "Polski", "Deutsch", "Español", "Français", "Русский", "简体中文"],
        )

    def test_locale_key_and_placeholder_parity(self):
        en = self.catalogs["en"]
        for code, catalog in self.catalogs.items():
            self.assertEqual(set(catalog), set(en), f"key mismatch in {code}.json")
            for key, value in en.items():
                self.assertEqual(
                    fields_of(value), fields_of(catalog[key]), f"placeholders differ for {key} in {code}.json"
                )

    def test_all_used_literal_keys_exist(self):
        en = self.catalogs["en"]
        required = [
            "app.title",
            "grid.scanning",
            "grid.empty_no_scan",
            "grid.empty_none",
            "grid.video",
            "grid.no_preview",
            "badge.file_date",
            "badge.no_date",
            "badge.review",
            "badge.flagged",
            "badge.not_copied",
            "badge.video",
            "button.copy_zero",
            "button.copy_one",
            "button.copy_count",
            "detail.none",
            "detail.hint",
            "detail.selected_many",
            "detail.item",
            "summary.idle",
            "summary.empty",
            "summary.template",
            "summary.videos_ignored",
            "tree.auto_skipped",
            "tree.all_folders",
            "status.cancelling",
            "status.log",
            "status.copy_failed",
            "copy.problems_details",
            "details.more",
            "duration.sec",
            "duration.min_sec",
        ]
        for key in required:
            self.assertIn(key, en)
        for bucket in ("all", "included", "review", "nodate", "skipped"):
            self.assertIn(f"chip.{bucket}", en)
        for flag in ("tiny", "alpha", "icon_name", "software_path", "unreadable"):
            self.assertIn(f"flag.{flag}", en)
        for src in (DATE_EXIF, DATE_VIDEO_META, DATE_FILE_MODIFIED, DATE_NONE):
            self.assertIn(f"date_source.{src}", en)
        for mode in ("copy", "move", "hardlink"):
            self.assertIn(f"mode.{mode}", en)
        for prefix in ("copy", "move", "link"):
            for suffix in ("zero", "one", "count"):
                self.assertIn(f"button.{prefix}_{suffix}", en)
            for suffix in ("done", "cancelled"):
                self.assertIn(f"status.{prefix}_{suffix}", en)
            for suffix in ("done_title", "cancelled_title", "problems_title", "result_body"):
                self.assertIn(f"{prefix}.{suffix}", en)
        for key in (
            "button.undo",
            "confirm.move_title",
            "confirm.move_body",
            "error.hardlink_cross_volume",
            "undo.confirm_title",
            "undo.confirm_body",
            "undo.done_title",
            "undo.cancelled_title",
            "undo.problems_title",
            "undo.result_body",
            "undo.cancelled_body",
            "undo.skipped_details",
            "status.undoing",
            "status.undo_done",
            "status.undo_cancelled",
            "status.undo_failed",
        ):
            self.assertIn(key, en)

    def test_all_literal_source_keys_exist(self):
        en = self.catalogs["en"]
        pattern = re.compile(
            r"""["']((?:app|language|label|button|option|panel|tree|chip|legend|grid|badge|flag|date_source|detail|summary|status|error|dialog|scan|copy|move|link|details|duration|confirm|recycle|menu|settings|undo|run|dup|phone|tools|retarget|mode|source|info|about|sort|thumb|theme)\.[a-z0-9_.]+)["']"""
        )
        keys: set[str] = set()
        root = Path(__file__).resolve().parent.parent / "exiffold"
        for path in root.rglob("*.py"):
            keys.update(m.group(1) for m in pattern.finditer(path.read_text(encoding="utf-8")))
        self.assertGreater(len(keys), 80)
        missing = sorted(k for k in keys if k not in en)
        self.assertEqual(missing, [])

    def test_formatting_fallback_and_missing(self):
        self.assertEqual(self.i18n.t("app.title"), "ExifFold Organizer")
        self.assertEqual(self.i18n.t("tree.all_folders", count=5), "All folders (5)")
        self.assertEqual(self.i18n.t("does.not.exist"), "does.not.exist")
        self.i18n.set_language("xx")
        self.assertEqual(self.i18n.language, "en")
        self.i18n.set_language("pl")
        self.assertEqual(self.i18n.t("tree.all_folders", count=2), "Wszystkie foldery (2)")
        self.assertEqual(self.i18n.language_name("pl"), "Polski")

    def test_unicode_text_is_intact(self):
        en = self.catalogs["en"]
        pl = self.catalogs["pl"]
        self.assertEqual(en["button.browse"], "Browse…")
        self.assertIn("·", en["legend.badges"])
        self.assertIn("→", en["detail.item"])
        self.assertEqual(pl["button.browse"], "Przeglądaj…")
        self.assertIn("źródłowy", pl["label.source"])
        self.assertIn("łącz/wyłącz", pl["detail.hint"])
        for catalog in self.catalogs.values():
            for key, value in catalog.items():
                self.assertNotIn("\ufffd", value, key)

    def test_missing_key_falls_back_to_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp)
            (loc / "en.json").write_text(json.dumps({"a": "A", "b": "B"}), encoding="utf-8")
            (loc / "pl.json").write_text(json.dumps({"language.name": "Test", "a": "PL-A"}), encoding="utf-8")
            i18n = I18n(loc, "pl")
            self.assertEqual(i18n.t("a"), "PL-A")
            self.assertEqual(i18n.t("b"), "B")
            self.assertEqual(i18n.t("c"), "c")


class ConfigTests(unittest.TestCase):
    def test_roundtrip_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = Config(
                language="pl",
                include_videos=False,
                day_folders=True,
                pair_live_photos=False,
                allow_permanent_delete=True,
                theme="dark",
                thumb_size=176,
                sort_order="size_desc",
                thumb_cache_limit_mb=120,
                thumb_cache_days=30,
                log_keep_days=45,
                mode="hardlink",
                video_folder="movies",
                events=[
                    {"name": "Vacation", "start": "2024-07-01", "end": "2024-07-14"},
                    {"name": "Trip", "start": "2024-08-01", "end": "2024-08-10"},
                ],
                min_bytes=25000,
                min_long_edge=150,
                excluded_folders=["Cache", "custom"],
                excluded_file_patterns=["x*"],
                icon_name_patterns=["i*"],
                software_folders=["src"],
                last_source=r"D:\Pictures",
                last_destination=r"E:\Sorted",
            )
            cfg.save(path)
            loaded = Config.load(path)
            self.assertEqual(loaded, cfg)
            self.assertIsNot(loaded.excluded_folders, cfg.excluded_folders)

    def test_invalid_values_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "language": 5,
                        "include_videos": "yes",
                        "day_folders": True,
                        "mode": "delete",
                        "pair_live_photos": "no",
                        "allow_permanent_delete": "yes",
                        "theme": "neon",
                        "thumb_size": 999,
                        "sort_order": "random",
                        "thumb_cache_limit_mb": -5,
                        "thumb_cache_days": 12,
                        "log_keep_days": "lots",
                        "video_folder": "bad/name",
                        "events": [
                            {"name": "Ok", "start": "2024-07-01", "end": "2024-07-14"},
                            {"name": "Bad/Name", "start": "2024-07-01", "end": "2024-07-14"},
                            {"name": "Backwards", "start": "2024-02-02", "end": "2024-02-01"},
                            {"name": "_no-date", "start": "2024-01-01", "end": "2024-01-02"},
                            "nope",
                        ],
                        "min_bytes": -10,
                        "min_long_edge": True,
                        "excluded_folders": "not a list",
                        "excluded_file_patterns": ["ok*", 5, "ok*", "  ", "dup*"],
                    }
                ),
                encoding="utf-8",
            )
            cfg = Config.load(path)
            self.assertEqual(cfg.language, "en")
            self.assertTrue(cfg.include_videos)
            self.assertTrue(cfg.day_folders)
            self.assertEqual(cfg.mode, "copy")
            self.assertTrue(cfg.pair_live_photos)
            self.assertFalse(cfg.allow_permanent_delete)
            self.assertEqual(cfg.theme, "light")
            self.assertEqual(cfg.thumb_size, 128)
            self.assertEqual(cfg.sort_order, "folder_name")
            self.assertEqual(cfg.thumb_cache_limit_mb, 0)  # negative -> 0 (unlimited)
            self.assertEqual(cfg.thumb_cache_days, 12)
            self.assertEqual(cfg.log_keep_days, DEFAULT_LOG_KEEP_DAYS)
            self.assertEqual(cfg.events, [{"name": "Ok", "start": "2024-07-01", "end": "2024-07-14"}])
            self.assertEqual(cfg.video_folder, "vid")
            self.assertEqual(cfg.min_bytes, 0)
            self.assertEqual(cfg.min_long_edge, 300)
            self.assertEqual(cfg.excluded_folders, DEFAULT_EXCLUDED_FOLDERS)
            self.assertEqual(cfg.excluded_file_patterns, ["ok*", "dup*"])

    def test_cache_defaults(self):
        cfg = Config()
        self.assertEqual(cfg.thumb_cache_limit_mb, DEFAULT_THUMB_CACHE_LIMIT_MB)
        self.assertEqual(cfg.thumb_cache_days, DEFAULT_THUMB_CACHE_DAYS)
        self.assertEqual(cfg.log_keep_days, DEFAULT_LOG_KEEP_DAYS)
        self.assertEqual((cfg.thumb_cache_limit_mb, cfg.thumb_cache_days, cfg.log_keep_days), (300, 180, 90))

    def test_corrupt_or_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            self.assertEqual(Config.load(path), Config())
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(Config.load(path), Config())
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(Config.load(path), Config())

    def test_valid_folder_name(self):
        for good in ("vid", "Filmy", "video clips", "a.b", "_no-date"):
            self.assertTrue(is_valid_folder_name(good), good)
        for bad in ("", " ", " vid", "vid ", "a/b", "a\\b", "a:b", "a*b", "a?b", 'a"b', "a<b", "a>b", "a|b", "..", ".", "x.", "a" * 81):
            self.assertFalse(is_valid_folder_name(bad), repr(bad))


class DataDirTests(unittest.TestCase):
    def test_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom-data"
            with mock.patch.dict(os.environ, {"EXIFFOLD_DATA_DIR": str(target)}, clear=False):
                self.assertEqual(data_dir(), target)
                self.assertTrue(target.is_dir())

    def test_legacy_folder_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "photosort"
            (legacy / "logs").mkdir(parents=True)
            (legacy / "config.json").write_text("{}", encoding="utf-8")
            (legacy / "logs" / "run-1.json").write_text("{}", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k != "EXIFFOLD_DATA_DIR"}
            env["LOCALAPPDATA"] = tmp
            with mock.patch.dict(os.environ, env, clear=True):
                result = data_dir()
            self.assertEqual(result, Path(tmp) / "ExifFold")
            self.assertTrue((result / "config.json").is_file())
            self.assertTrue((result / "logs" / "run-1.json").is_file())
            self.assertFalse(legacy.exists())

    def test_existing_new_folder_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "photosort"
            legacy.mkdir()
            (legacy / "old.txt").write_text("old", encoding="utf-8")
            current = Path(tmp) / "ExifFold"
            current.mkdir()
            (current / "new.txt").write_text("new", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k != "EXIFFOLD_DATA_DIR"}
            env["LOCALAPPDATA"] = tmp
            with mock.patch.dict(os.environ, env, clear=True):
                result = data_dir()
            self.assertEqual(result, current)
            self.assertTrue((current / "new.txt").is_file())
            self.assertFalse((current / "old.txt").exists())
            self.assertTrue((legacy / "old.txt").is_file())

    def test_portable_marker_uses_folder_beside_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            (app_dir / "portable.txt").write_text("portable", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k not in ("EXIFFOLD_DATA_DIR", "EXIFFOLD_PORTABLE")}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch(
                "exiffold.core.config._app_base_dir", return_value=app_dir
            ):
                expected = app_dir / "ExifFoldData"
                self.assertEqual(portable_data_dir(), expected)
                self.assertEqual(data_dir(), expected)
                self.assertTrue(expected.is_dir())
            # nothing was created in LOCALAPPDATA
            self.assertFalse((Path(tmp) / "ExifFold").exists())

    def test_no_portable_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(portable_data_dir(tmp))

    def test_env_override_beats_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            app_dir.mkdir()
            (app_dir / "portable.txt").write_text("", encoding="utf-8")
            custom = Path(tmp) / "custom"
            env = dict(os.environ)
            env["EXIFFOLD_DATA_DIR"] = str(custom)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch(
                "exiffold.core.config._app_base_dir", return_value=app_dir
            ):
                self.assertEqual(data_dir(), custom)
            self.assertFalse((app_dir / "ExifFoldData").exists())


if __name__ == "__main__":
    unittest.main()
