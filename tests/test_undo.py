from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from exiffold.core.config import Config
from exiffold.core.models import (
    DECISION_SKIP,
    FLAG_TINY,
    KIND_IMAGE,
    KIND_VIDEO,
    MODE_COPY,
    MODE_HARDLINK,
    MODE_MOVE,
    MediaItem,
)
from exiffold.core.organizer import execute_plan
from exiffold.core.planner import build_plan
from exiffold.core.undo import find_latest_log, undo_info, undo_run


class UndoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.src = base / "source"
        self.dest = base / "dest"
        self.logs = base / "logs"
        self.src.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _item(
        self,
        rel: str,
        content: bytes,
        *,
        kind: str = KIND_IMAGE,
        date: datetime | None = datetime(2024, 7, 15, 12, 0),
        flags: list[str] | None = None,
        decision: str | None = None,
    ) -> MediaItem:
        path = self.src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return MediaItem(
            source=path,
            rel_source=rel,
            kind=kind,
            size=len(content),
            date=date,
            date_source="exif" if date else "none",
            flags=list(flags or []),
            decision=decision,
        )

    def _run(self, items, mode: str = MODE_COPY):
        cfg = Config(mode=mode)
        planned = build_plan(items, cfg)
        return execute_plan(
            planned,
            source_root=self.src,
            destination_root=self.dest,
            cfg=cfg,
            log_dir=self.logs,
        )

    def _log(self, result) -> dict:
        return json.loads(Path(result.log_path).read_text(encoding="utf-8"))

    # ---- copy mode --------------------------------------------------------
    def test_undo_copy_removes_files_and_created_folders(self):
        a = self._item("a/IMG_1.jpg", b"AAA")
        b = self._item("b/IMG_2.jpg", b"BBBB")
        vid = self._item("v/clip.mp4", b"VIDEO", kind=KIND_VIDEO, date=datetime(2024, 8, 1, 9, 0))
        flagged = self._item("assets/icon.png", b"ICON", flags=[FLAG_TINY])
        skipped = self._item("a/skip.jpg", b"SKIP", decision=DECISION_SKIP)
        run = self._run([a, b, vid, flagged, skipped])
        self.assertEqual(run.copied, 3)
        log = self._log(run)

        ready, count = undo_info(run.log_path)
        self.assertTrue(ready)
        self.assertEqual(count, 3)

        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.mode, MODE_COPY)
        self.assertEqual(res.total, 3)
        self.assertEqual(res.removed, 3)
        self.assertEqual(res.moved_back, 0)
        self.assertEqual(res.already_gone, 0)
        self.assertEqual(res.skipped, 0)
        self.assertEqual(res.errors, 0)
        self.assertEqual(res.removed_folders, len(log["folders_created"]))
        self.assertGreater(res.removed_folders, 0)

        # destination is empty again and all source files are untouched
        self.assertEqual([p for p in self.dest.rglob("*") if p.is_file()], [])
        for item in (a, b, vid, flagged, skipped):
            self.assertTrue(item.source.exists())
        # log is marked as undone
        after = self._log(run)
        self.assertIn("undo", after)
        self.assertEqual(after["undo"]["removed"], 3)
        self.assertEqual(after["undo"]["mode"], "copy")
        self.assertEqual(undo_info(run.log_path), (False, 0))
        with self.assertRaises(ValueError):
            undo_run(run.log_path)

    def test_undo_copy_skips_changed_file(self):
        a = self._item("a/IMG_1.jpg", b"ORIGINAL")
        b = self._item("b/IMG_2.jpg", b"SECOND")
        run = self._run([a, b])
        changed = self.dest / "2024" / "07" / "IMG_1.jpg"
        changed.write_bytes(b"MODIFIED-BY-USER")
        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.removed, 1)
        self.assertEqual(res.skipped, 1)
        self.assertTrue(changed.is_file())
        self.assertEqual(changed.read_bytes(), b"MODIFIED-BY-USER")
        self.assertFalse((self.dest / "2024" / "07" / "IMG_2.jpg").exists())
        self.assertTrue(a.source.exists())
        after = self._log(run)
        self.assertEqual(after["undo"]["skipped"], 1)
        self.assertEqual(after["undo"]["skipped_files"][0]["reason"], "changed since the run")
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_undo_copy_leaves_preexisting_duplicates_alone(self):
        existing = self.dest / "2024" / "07" / "dup.jpg"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"DUPLICATE")
        dup_item = self._item("a/dup.jpg", b"DUPLICATE")
        new_item = self._item("a/new.jpg", b"NEW")
        run = self._run([dup_item, new_item])
        self.assertEqual(run.copied, 1)
        self.assertEqual(run.skipped_duplicate, 1)

        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.removed, 1)
        self.assertEqual(res.skipped, 0)
        self.assertTrue(existing.is_file())
        self.assertEqual(existing.read_bytes(), b"DUPLICATE")
        self.assertFalse((self.dest / "2024" / "07" / "new.jpg").exists())
        # the folder still holds the pre-existing duplicate, so it must stay
        self.assertTrue((self.dest / "2024" / "07").is_dir())

    def test_undo_copy_old_log_without_sha256(self):
        a = self._item("a/IMG_1.jpg", b"AAAA")
        run = self._run([a])
        log = self._log(run)
        del log["items"][0]["sha256"]
        Path(run.log_path).write_text(json.dumps(log), encoding="utf-8")
        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.removed, 1)
        self.assertFalse((self.dest / "2024" / "07" / "IMG_1.jpg").exists())

        # same but the recorded size no longer matches -> left untouched
        b = self._item("b/IMG_2.jpg", b"BBBBBB")
        run2 = self._run([b])
        log2 = self._log(run2)
        del log2["items"][0]["sha256"]
        log2["items"][0]["size"] = 999
        Path(run2.log_path).write_text(json.dumps(log2), encoding="utf-8")
        res2 = undo_run(run2.log_path)
        self.assertEqual(res2.skipped, 1)
        self.assertEqual(res2.removed, 0)
        self.assertTrue((self.dest / "2024" / "07" / "IMG_2.jpg").is_file())

    # ---- move mode --------------------------------------------------------
    def test_undo_move_moves_files_back(self):
        a = self._item("trip/IMG_1.jpg", b"MOVE-ONE")
        vid = self._item("trip/clip.mp4", b"MOVE-VIDEO", kind=KIND_VIDEO, date=datetime(2024, 8, 1))
        run = self._run([a, vid], mode=MODE_MOVE)
        self.assertEqual(run.copied, 2)
        self.assertFalse(a.source.exists())
        self.assertFalse(vid.source.exists())

        ready, count = undo_info(run.log_path)
        self.assertTrue(ready)
        self.assertEqual(count, 2)

        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.mode, MODE_MOVE)
        self.assertEqual(res.moved_back, 2)
        self.assertEqual(res.removed, 0)
        self.assertEqual(res.errors, 0)
        # files are back at their original paths with the same content
        self.assertEqual(a.source.read_bytes(), b"MOVE-ONE")
        self.assertEqual(vid.source.read_bytes(), b"MOVE-VIDEO")
        self.assertEqual([p for p in self.dest.rglob("*") if p.is_file()], [])
        self.assertFalse((self.dest / "2024").exists())
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_undo_move_skips_when_original_path_occupied(self):
        a = self._item("trip/IMG_1.jpg", b"ORIGINAL-DATA")
        run = self._run([a], mode=MODE_MOVE)
        self.assertFalse(a.source.exists())
        a.source.parent.mkdir(parents=True, exist_ok=True)
        a.source.write_bytes(b"SOMETHING-NEW")

        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.moved_back, 0)
        self.assertEqual(res.skipped, 1)
        self.assertEqual(res.skipped_files[0]["reason"], "original path is occupied")
        # source blocker untouched, destination copy still there
        self.assertEqual(a.source.read_bytes(), b"SOMETHING-NEW")
        self.assertEqual((self.dest / "2024" / "07" / "IMG_1.jpg").read_bytes(), b"ORIGINAL-DATA")
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_undo_move_skips_modified_destination_file(self):
        a = self._item("trip/IMG_1.jpg", b"ORIGINAL-DATA")
        run = self._run([a], mode=MODE_MOVE)
        target = self.dest / "2024" / "07" / "IMG_1.jpg"
        target.write_bytes(b"CHANGED-AFTER-MOVE")
        res = undo_run(run.log_path)
        self.assertEqual(res.skipped, 1)
        self.assertEqual(res.moved_back, 0)
        self.assertEqual(target.read_bytes(), b"CHANGED-AFTER-MOVE")

    # ---- hardlink mode ----------------------------------------------------
    def test_undo_hardlink_removes_link_but_keeps_source(self):
        a = self._item("a/link.jpg", b"LINKED-DATA")
        run = self._run([a], mode=MODE_HARDLINK)
        self.assertEqual(run.copied, 1)
        target = self.dest / "2024" / "07" / "link.jpg"
        self.assertTrue(target.exists())
        self.assertEqual(os.stat(target).st_ino, os.stat(a.source).st_ino)

        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.mode, MODE_HARDLINK)
        self.assertEqual(res.removed, 1)
        self.assertEqual(res.errors, 0)
        self.assertFalse(target.exists())
        self.assertTrue(a.source.exists())
        self.assertEqual(a.source.read_bytes(), b"LINKED-DATA")
        self.assertFalse((self.dest / "2024").exists())
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_undo_hardlink_keeps_target_if_original_is_gone(self):
        a = self._item("a/link.jpg", b"LINKED-DATA")
        run = self._run([a], mode=MODE_HARDLINK)
        target = self.dest / "2024" / "07" / "link.jpg"
        a.source.unlink()  # user removed the original: target is now the last copy
        res = undo_run(run.log_path)
        self.assertEqual(res.skipped, 1)
        self.assertEqual(res.removed, 0)
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), b"LINKED-DATA")
        self.assertEqual(res.skipped_files[0]["reason"], "original no longer exists")

    def test_undo_hardlink_keeps_replaced_target(self):
        a = self._item("a/link.jpg", b"LINKED-DATA")
        run = self._run([a], mode=MODE_HARDLINK)
        target = self.dest / "2024" / "07" / "link.jpg"
        target.unlink()
        target.write_bytes(b"BRAND-NEW-FILE")  # no longer linked to source
        res = undo_run(run.log_path)
        self.assertEqual(res.skipped, 1)
        self.assertEqual(target.read_bytes(), b"BRAND-NEW-FILE")
        self.assertTrue(a.source.exists())

    # ---- cancellation / errors / log discovery ----------------------------
    def test_cancelled_undo_leaves_log_retryable(self):
        a = self._item("a/1.jpg", b"ONE")
        b = self._item("a/2.jpg", b"TWO")
        run = self._run([a, b], mode=MODE_MOVE)
        event = threading.Event()
        event.set()
        res = undo_run(run.log_path, cancel_event=event)
        self.assertEqual(res.status, "cancelled")
        self.assertEqual(res.cancelled, 2)
        self.assertEqual(res.moved_back, 0)
        self.assertEqual(undo_info(run.log_path), (True, 2))
        # retry without cancellation completes the undo
        res2 = undo_run(run.log_path)
        self.assertEqual(res2.status, "completed")
        self.assertEqual(res2.moved_back, 2)
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_undo_error_keeps_log_retryable(self):
        a = self._item("a/1.jpg", b"ONE")
        run = self._run([a])
        with mock.patch("exiffold.core.undo.os.unlink", side_effect=PermissionError("locked")):
            res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed_with_errors")
        self.assertEqual(res.errors, 1)
        self.assertEqual(res.removed, 0)
        self.assertTrue((self.dest / "2024" / "07" / "1.jpg").is_file())
        self.assertEqual(undo_info(run.log_path), (True, 1))
        res2 = undo_run(run.log_path)
        self.assertEqual(res2.status, "completed")
        self.assertEqual(res2.removed, 1)

    def test_already_gone_counts_and_marks_log(self):
        a = self._item("a/1.jpg", b"ONE")
        run = self._run([a])
        (self.dest / "2024" / "07" / "1.jpg").unlink()
        res = undo_run(run.log_path)
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.already_gone, 1)
        self.assertEqual(res.removed, 0)
        self.assertEqual(undo_info(run.log_path), (False, 0))

    def test_find_latest_log(self):
        a = self._item("a/1.jpg", b"ONE")
        run1 = self._run([a])
        b = self._item("b/2.jpg", b"TWO")
        run2 = self._run([b])
        # make the ordering deterministic even when both runs finish in the same second
        os.utime(run1.log_path, (1_700_000_000, 1_700_000_000))
        os.utime(run2.log_path, (1_700_000_100, 1_700_000_100))
        self.assertEqual(find_latest_log(self.logs), run2.log_path)
        self.assertEqual(find_latest_log(self.logs, undoable_only=True), run2.log_path)
        undo_run(run2.log_path)
        self.assertEqual(find_latest_log(self.logs, undoable_only=True), run1.log_path)
        undo_run(run1.log_path)
        self.assertIsNone(find_latest_log(self.logs, undoable_only=True))
        # undo_run rewrote run1's log most recently, so it is the newest file now
        self.assertEqual(find_latest_log(self.logs), run1.log_path)
        self.assertIsNone(find_latest_log(self.logs / "missing"))


if __name__ == "__main__":
    unittest.main()
