from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from exiffold.core.media_info import exif_summary
from exiffold.core.models import KIND_IMAGE, MediaItem
from exiffold.core.source_actions import run_source_action

from .helpers import make_photo


class SourceActionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.src = base / "source"
        self.dest = base / "picked"
        self.logs = base / "logs"
        self.src.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _item(self, rel: str, content: bytes | None = None) -> MediaItem:
        path = self.src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is not None:
            path.write_bytes(content)
        return MediaItem(
            source=path,
            rel_source=rel,
            kind=KIND_IMAGE,
            size=path.stat().st_size if path.exists() else 0,
        )

    def _log(self, result) -> dict:
        self.assertTrue(result.log_path)
        self.assertIn("\\logs\\source-", result.log_path)
        return json.loads(Path(result.log_path).read_text(encoding="utf-8"))

    # ---- copy ------------------------------------------------------------
    def test_copy_to_folder_keeps_source_and_logs(self):
        a = self._item("a/one.jpg", b"ONE")
        b = self._item("b/two.jpg", b"TWO-DATA")
        old = 1_650_000_000.0
        os.utime(a.source, (old, old))
        events = []
        res = run_source_action(
            "copy", [a, b], destination=self.dest, log_dir=self.logs,
            progress=lambda *args: events.append(args),
        )
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.copied, 2)
        self.assertEqual(res.errors, 0)
        self.assertEqual(res.bytes_processed, len(b"ONE") + len(b"TWO-DATA"))
        self.assertEqual(res.destination, str(self.dest))
        self.assertTrue(a.source.exists() and b.source.exists())
        self.assertEqual((self.dest / "one.jpg").read_bytes(), b"ONE")
        self.assertEqual((self.dest / "two.jpg").read_bytes(), b"TWO-DATA")
        self.assertAlmostEqual((self.dest / "one.jpg").stat().st_mtime, old, delta=2)
        self.assertEqual(events[-1][:2], (2, 2))
        log = self._log(res)
        self.assertEqual(log["kind"], "source-action")
        self.assertEqual(log["action"], "copy")
        self.assertEqual(log["summary"]["copied"], 2)
        self.assertEqual([e["status"] for e in log["entries"]], ["copied", "copied"])

        # second copy: identical files are skipped, source untouched
        res2 = run_source_action("copy", [a, b], destination=self.dest, log_dir=self.logs)
        self.assertEqual(res2.copied, 0)
        self.assertEqual(res2.skipped_duplicate, 2)
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["one.jpg", "two.jpg"])

        # different content with the same name gets " (2)"
        c = self._item("c/one.jpg", b"DIFFERENT")
        res3 = run_source_action("copy", [c], destination=self.dest, log_dir=self.logs)
        self.assertEqual(res3.copied, 1)
        self.assertEqual(res3.renamed, 1)
        self.assertEqual((self.dest / "one (2).jpg").read_bytes(), b"DIFFERENT")
        self.assertEqual((self.dest / "one.jpg").read_bytes(), b"ONE")

    # ---- move ------------------------------------------------------------
    def test_move_to_folder_removes_source_and_handles_collisions(self):
        a = self._item("a/one.jpg", b"ONE")
        b = self._item("b/two.jpg", b"TWO")
        self.dest.mkdir(parents=True)
        (self.dest / "one.jpg").write_bytes(b"ONE")  # identical already there
        res = run_source_action("move", [a, b], destination=self.dest, log_dir=self.logs)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.moved, 1)
        self.assertEqual(res.skipped_duplicate, 1)
        self.assertTrue(a.source.exists())  # identical target exists -> source left alone
        self.assertFalse(b.source.exists())
        self.assertEqual((self.dest / "two.jpg").read_bytes(), b"TWO")
        self.assertEqual([str(p) for p in res.removed_sources], [str(b.source)])
        log = self._log(res)
        self.assertEqual(log["action"], "move")
        statuses = {Path(e["source"]).name: e["status"] for e in log["entries"]}
        self.assertEqual(statuses, {"one.jpg": "skipped_duplicate", "two.jpg": "moved"})

        # move with name collision renames
        c = self._item("c/two.jpg", b"TWO-NEW")
        res2 = run_source_action("move", [c], destination=self.dest, log_dir=self.logs)
        self.assertEqual(res2.moved, 1)
        self.assertEqual(res2.renamed, 1)
        self.assertFalse(c.source.exists())
        self.assertEqual((self.dest / "two (2).jpg").read_bytes(), b"TWO-NEW")
        self.assertEqual((self.dest / "two.jpg").read_bytes(), b"TWO")

    # ---- recycle -----------------------------------------------------------
    def test_recycle_moves_to_bin_and_reports_missing(self):
        a = self._item("a/one.jpg", b"ONE")
        gone = self._item("a/missing.jpg", None)  # never created on disk
        with mock.patch("exiffold.core.source_actions.send2trash") as fake_bin:
            res = run_source_action("recycle", [a, gone], log_dir=self.logs)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.recycled, 1)
        self.assertEqual(res.gone, 1)
        self.assertEqual(res.errors, 0)
        fake_bin.assert_called_once_with(str(a.source))
        self.assertEqual(sorted(res.removed_sources), sorted([str(a.source), str(gone.source)]))
        log = self._log(res)
        self.assertEqual(log["action"], "recycle")
        self.assertEqual({e["status"] for e in log["entries"]}, {"recycled", "gone"})

    # ---- permanent delete ----------------------------------------------------
    def test_permanent_delete_unlinks_files(self):
        a = self._item("a/one.jpg", b"ONE")
        b = self._item("a/two.jpg", b"TWO")
        gone = self._item("a/missing.jpg", None)
        res = run_source_action("delete", [a, b, gone], log_dir=self.logs)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.deleted, 2)
        self.assertEqual(res.gone, 1)
        self.assertEqual(res.errors, 0)
        self.assertFalse(a.source.exists())
        self.assertFalse(b.source.exists())
        log = self._log(res)
        self.assertEqual(log["action"], "delete")
        self.assertEqual(log["summary"]["bytes_processed"], len(b"ONE") + len(b"TWO"))

    def test_permanent_delete_continues_after_error(self):
        a = self._item("a/locked.jpg", b"LOCKED")
        b = self._item("a/free.jpg", b"FREE")
        real_unlink = os.unlink

        def fake_unlink(path):
            if str(path) == str(a.source):
                raise PermissionError("locked by test")
            return real_unlink(path)

        with mock.patch("exiffold.core.source_actions.os.unlink", side_effect=fake_unlink):
            res = run_source_action("delete", [a, b], log_dir=self.logs)
        self.assertEqual(res.status, "completed_with_errors")
        self.assertEqual(res.deleted, 1)
        self.assertEqual(res.errors, 1)
        self.assertTrue(a.source.exists())
        self.assertFalse(b.source.exists())
        self.assertIn("locked by test", res.error_messages[0])
        self.assertEqual(res.removed_sources, [str(b.source)])

    # ---- cancel & validation ------------------------------------------------
    def test_cancel_before_action_touches_nothing(self):
        a = self._item("a/one.jpg", b"ONE")
        b = self._item("a/two.jpg", b"TWO")
        event = threading.Event()
        event.set()
        res = run_source_action("delete", [a, b], log_dir=self.logs, cancel_event=event)
        self.assertEqual(res.status, "cancelled")
        self.assertEqual(res.cancelled, 2)
        self.assertEqual(res.deleted, 0)
        self.assertTrue(a.source.exists() and b.source.exists())
        self.assertEqual(self._log(res)["status"], "cancelled")

    def test_cancel_midway_stops_remaining(self):
        a = self._item("a/one.jpg", b"ONE")
        b = self._item("a/two.jpg", b"TWO")
        c = self._item("a/three.jpg", b"THREE")
        event = threading.Event()

        def progress(done, total, name):
            if done == 1:
                event.set()

        res = run_source_action("move", [a, b, c], destination=self.dest, log_dir=self.logs,
                                progress=progress, cancel_event=event)
        self.assertEqual(res.status, "cancelled")
        self.assertEqual(res.moved, 1)
        self.assertEqual(res.cancelled, 2)
        self.assertFalse(a.source.exists())
        self.assertTrue(b.source.exists() and c.source.exists())
        self.assertFalse((self.dest / "two.jpg").exists())
        self.assertEqual(res.removed_sources, [str(a.source)])

    def test_validation(self):
        with self.assertRaises(ValueError):
            run_source_action("nope", [])
        with self.assertRaises(ValueError):
            run_source_action("copy", [], log_dir=self.logs)
        a = self._item("a/one.jpg", b"ONE")
        self.dest.write_text("i am a file", encoding="utf-8")
        with self.assertRaises(NotADirectoryError):
            run_source_action("copy", [a], destination=self.dest, log_dir=self.logs)


class MediaInfoTests(unittest.TestCase):
    def test_exif_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "photo.jpg"
            make_photo(
                p,
                exif_dt="2024:07:15 12:34:56",
                make="Canon",
                model="EOS R6",
            )
            summary = dict(exif_summary(p))
            self.assertEqual(summary.get("Make"), "Canon")
            self.assertEqual(summary.get("Model"), "EOS R6")
            self.assertEqual(summary.get("DateTimeOriginal"), "2024:07:15 12:34:56")

    def test_exif_summary_handles_plain_and_broken_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plain.png"
            make_photo(p, fmt="PNG", size=(64, 64), noisy=False)
            self.assertEqual(exif_summary(p), [])
            q = Path(tmp) / "broken.jpg"
            q.write_bytes(b"not an image")
            self.assertEqual(exif_summary(q), [])


if __name__ == "__main__":
    unittest.main()
