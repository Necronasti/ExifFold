from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path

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
    ScanResult,
)
from exiffold.core.organizer import execute_plan, files_identical, same_volume
from exiffold.core.planner import build_plan


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.src = base / "source"
        self.dest = base / "dest"
        self.logs = base / "logs"
        self.src.mkdir()
        self.cfg = Config()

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

    def _run(self, items, **kwargs):
        planned = build_plan(items, self.cfg)
        return execute_plan(
            planned,
            source_root=self.src,
            destination_root=self.dest,
            cfg=self.cfg,
            log_dir=self.logs,
            **kwargs,
        )

    def test_copy_layout_and_log(self):
        a = self._item("a/IMG_1.jpg", b"AAA")
        b = self._item("b/IMG_2.jpg", b"BBBB")
        vid = self._item("v/clip.mp4", b"VIDEO", kind=KIND_VIDEO, date=datetime(2024, 8, 1, 9, 0))
        undated = self._item("x/undated.jpg", b"UNDATED", date=None)
        flagged = self._item("assets/icon.png", b"ICON", flags=[FLAG_TINY])
        skipped = self._item("a/IMG_skip.jpg", b"SKIP", decision=DECISION_SKIP)
        old_time = datetime(2021, 3, 4, 5, 6, 7).timestamp()
        os.utime(a.source, (old_time, old_time))

        scan_result = ScanResult(
            root=str(self.src),
            skipped_folders=[{"path": str(self.src / "cache"), "reason": "excluded_name"}],
            skipped_files=[{"path": str(self.src / "Thumbs.db"), "reason": "excluded_pattern"}],
        )

        progress_calls = []
        result = self._run(
            [a, b, vid, undated, flagged, skipped],
            scan_result=scan_result,
            progress=lambda *args: progress_calls.append(args),
        )

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.copied, 4)
        self.assertEqual(result.copied_renamed, 0)
        self.assertEqual(result.skipped_duplicate, 0)
        self.assertEqual(result.skipped_flagged, 1)
        self.assertEqual(result.skipped_user, 1)
        self.assertEqual(result.errors, 0)
        self.assertEqual(result.planned, 6)
        self.assertEqual(result.included, 4)
        self.assertEqual(result.bytes_copied, len(b"AAA") + len(b"BBBB") + len(b"VIDEO") + len(b"UNDATED"))

        self.assertEqual((self.dest / "2024" / "07" / "IMG_1.jpg").read_bytes(), b"AAA")
        self.assertEqual((self.dest / "2024" / "07" / "IMG_2.jpg").read_bytes(), b"BBBB")
        self.assertEqual((self.dest / "2024" / "08" / "vid" / "clip.mp4").read_bytes(), b"VIDEO")
        self.assertEqual((self.dest / "_no-date" / "undated.jpg").read_bytes(), b"UNDATED")
        self.assertFalse((self.dest / "2024" / "07" / "icon.png").exists())
        self.assertFalse((self.dest / "2024" / "07" / "IMG_skip.jpg").exists())
        self.assertAlmostEqual((self.dest / "2024" / "07" / "IMG_1.jpg").stat().st_mtime, old_time, delta=2)

        self.assertTrue(result.log_path)
        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["app"], "exiffold")
        self.assertEqual(log["status"], "completed")
        self.assertEqual(log["source"], str(self.src))
        self.assertEqual(log["destination"], str(self.dest))
        self.assertFalse(log["options"]["day_folders"])
        self.assertEqual(log["options"]["video_folder"], "vid")
        self.assertEqual(log["summary"]["copied"], 4)
        self.assertEqual(log["summary"]["skipped_flagged"], 1)
        self.assertEqual(log["summary"]["skipped_user"], 1)
        self.assertEqual(log["summary"]["errors"], 0)
        self.assertEqual(len(log["ignored"]["folders"]), 1)
        self.assertEqual(log["ignored"]["files"][0]["reason"], "excluded_pattern")
        statuses = {Path(e["source"]).name: e["status"] for e in log["items"]}
        self.assertEqual(statuses["icon.png"], "skipped_flagged")
        self.assertEqual(statuses["IMG_skip.jpg"], "skipped_user")
        self.assertEqual(statuses["clip.mp4"], "copied")
        self.assertEqual(statuses["undated.jpg"], "copied")
        entry = next(e for e in log["items"] if e["source"].endswith("clip.mp4"))
        self.assertEqual(entry["target"], str(self.dest / "2024" / "08" / "vid" / "clip.mp4"))
        self.assertEqual(entry["target_relative"], "2024\\08\\vid")
        self.assertEqual(entry["date"], "2024-08-01T09:00:00")
        self.assertEqual(entry["kind"], "video")
        self.assertEqual(len(progress_calls), 4)
        self.assertEqual(progress_calls[-1][0], 4)
        self.assertEqual(progress_calls[-1][1], 4)
        self.assertIn("2024\\07", log["folders_created"])
        self.assertIn("2024\\08\\vid", log["folders_created"])
        self.assertIn("_no-date", log["folders_created"])

    def test_second_run_detects_identical_files(self):
        a = self._item("a/IMG_1.jpg", b"AAA")
        first = self._run([a])
        self.assertEqual(first.copied, 1)
        self.assertEqual(first.status, "completed")

        # Same source item planned again -> target exists with identical content.
        a2 = MediaItem(
            source=a.source, rel_source=a.rel_source, kind=KIND_IMAGE, size=a.size,
            date=a.date, date_source=a.date_source,
        )
        second = self._run([a2])
        self.assertEqual(second.status, "completed")
        self.assertEqual(second.copied, 0)
        self.assertEqual(second.skipped_duplicate, 1)
        self.assertNotEqual(first.log_path, second.log_path)
        log = json.loads(Path(second.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["items"][0]["status"], "skipped_duplicate")
        self.assertEqual(Path(log["items"][0]["target"]).name, "IMG_1.jpg")
        self.assertEqual(sorted(p.name for p in (self.dest / "2024" / "07").iterdir()), ["IMG_1.jpg"])

    def test_collision_rename_for_different_content(self):
        a = self._item("a/photo.jpg", b"ONE")
        first = self._run([a])
        self.assertEqual(first.copied, 1)

        b = self._item("b/photo.jpg", b"TWO-DIFFERENT")
        second = self._run([b])
        self.assertEqual(second.status, "completed")
        self.assertEqual(second.copied, 1)
        self.assertEqual(second.copied_renamed, 1)
        folder = self.dest / "2024" / "07"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["photo (2).jpg", "photo.jpg"])
        self.assertEqual((folder / "photo.jpg").read_bytes(), b"ONE")
        self.assertEqual((folder / "photo (2).jpg").read_bytes(), b"TWO-DIFFERENT")
        log = json.loads(Path(second.log_path).read_text(encoding="utf-8"))
        self.assertTrue(log["items"][0]["renamed"])
        self.assertTrue(log["items"][0]["target"].endswith("photo (2).jpg"))

    def test_same_run_collisions(self):
        one = self._item("d1/same.jpg", b"SAME-CONTENT")
        two = self._item("d2/same.jpg", b"OTHER-CONTENT")
        three = self._item("d3/same.jpg", b"SAME-CONTENT")  # identical to the first copy
        result = self._run([one, two, three])
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.copied, 2)
        self.assertEqual(result.copied_renamed, 1)
        self.assertEqual(result.skipped_duplicate, 1)
        folder = self.dest / "2024" / "07"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["same (2).jpg", "same.jpg"])
        self.assertEqual((folder / "same.jpg").read_bytes(), b"SAME-CONTENT")
        self.assertEqual((folder / "same (2).jpg").read_bytes(), b"OTHER-CONTENT")

    def test_cancel_marks_remaining(self):
        items = [self._item("a/1.jpg", b"1"), self._item("a/2.jpg", b"2")]
        event = threading.Event()
        event.set()
        result = self._run(items, cancel_event=event)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.copied, 0)
        self.assertEqual(result.cancelled, 2)
        self.assertFalse(self.dest.exists() and any(self.dest.rglob("*")))
        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["status"], "cancelled")
        self.assertEqual({e["status"] for e in log["items"]}, {"cancelled"})
        self.assertEqual(log["summary"]["cancelled"], 2)

    def test_error_on_one_item_does_not_stop_others(self):
        good = self._item("x/good.jpg", b"GOOD", date=datetime(2023, 5, 6, 8, 0))
        bad = self._item("y/bad.jpg", b"BAD", date=datetime(2024, 7, 15, 8, 0))
        self.dest.mkdir(parents=True)
        (self.dest / "2024").write_text("blocker file", encoding="utf-8")
        result = self._run([good, bad])
        self.assertEqual(result.status, "completed_with_errors")
        self.assertEqual(result.copied, 1)
        self.assertEqual(result.errors, 1)
        self.assertTrue(result.error_messages)
        self.assertTrue((self.dest / "2023" / "05" / "good.jpg").is_file())
        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        statuses = {Path(e["source"]).name: e for e in log["items"]}
        self.assertEqual(statuses["good.jpg"]["status"], "copied")
        self.assertEqual(statuses["bad.jpg"]["status"], "error")
        self.assertTrue(statuses["bad.jpg"]["error"])
        self.assertEqual(log["status"], "completed_with_errors")

    def test_files_identical(self):
        a = self.src / "a.bin"
        b = self.src / "b.bin"
        c = self.src / "c.bin"
        a.write_bytes(b"12345")
        b.write_bytes(b"12345")
        c.write_bytes(b"1234")
        self.assertTrue(files_identical(a, b))
        self.assertFalse(files_identical(a, c))

    def test_copy_logs_mode_and_sha256(self):
        a = self._item("a/IMG_1.jpg", b"HELLO-COPY")
        result = self._run([a])
        self.assertEqual(result.mode, MODE_COPY)
        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["mode"], "copy")
        self.assertEqual(log["options"]["mode"], "copy")
        self.assertEqual(log["summary"]["mode"], "copy")
        entry = log["items"][0]
        self.assertEqual(entry["status"], "copied")
        self.assertEqual(entry["sha256"], hashlib.sha256(b"HELLO-COPY").hexdigest())

    def test_move_mode_moves_files_out_of_source(self):
        self.cfg.mode = MODE_MOVE
        a = self._item("a/IMG_1.jpg", b"MOVE-ME", date=datetime(2024, 7, 15, 12, 0))
        vid = self._item("v/clip.mp4", b"VIDEO-DATA", kind=KIND_VIDEO, date=datetime(2024, 8, 1, 9, 0))
        flagged = self._item("assets/icon.png", b"ICON", flags=[FLAG_TINY])

        result = self._run([a, vid, flagged])
        self.assertEqual(result.mode, MODE_MOVE)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.copied, 2)
        self.assertEqual(result.skipped_flagged, 1)

        self.assertFalse(a.source.exists())
        self.assertFalse(vid.source.exists())
        self.assertTrue(flagged.source.exists())  # flagged item was not moved
        dest_a = self.dest / "2024" / "07" / "IMG_1.jpg"
        dest_v = self.dest / "2024" / "08" / "vid" / "clip.mp4"
        self.assertEqual(dest_a.read_bytes(), b"MOVE-ME")
        self.assertEqual(dest_v.read_bytes(), b"VIDEO-DATA")

        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["mode"], "move")
        self.assertEqual(log["options"]["mode"], "move")
        by_name = {Path(e["source"]).name: e for e in log["items"]}
        self.assertEqual(by_name["IMG_1.jpg"]["status"], "moved")
        self.assertEqual(by_name["IMG_1.jpg"]["sha256"], hashlib.sha256(b"MOVE-ME").hexdigest())
        self.assertEqual(by_name["clip.mp4"]["status"], "moved")
        self.assertEqual(by_name["icon.png"]["status"], "skipped_flagged")

    def test_move_skips_identical_target_and_keeps_source(self):
        self.cfg.mode = MODE_MOVE
        existing = self.dest / "2024" / "07" / "photo.jpg"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"SAME-BYTES")
        item = self._item("a/photo.jpg", b"SAME-BYTES")
        result = self._run([item])
        self.assertEqual(result.copied, 0)
        self.assertEqual(result.skipped_duplicate, 1)
        self.assertTrue(item.source.exists())
        self.assertEqual(existing.read_bytes(), b"SAME-BYTES")

    def test_move_renames_on_collision(self):
        self.cfg.mode = MODE_MOVE
        existing = self.dest / "2024" / "07" / "photo.jpg"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"OLD")
        item = self._item("a/photo.jpg", b"NEW-CONTENT")
        result = self._run([item])
        self.assertEqual(result.copied, 1)
        self.assertEqual(result.copied_renamed, 1)
        self.assertFalse(item.source.exists())
        self.assertEqual(existing.read_bytes(), b"OLD")
        self.assertEqual((existing.parent / "photo (2).jpg").read_bytes(), b"NEW-CONTENT")

    def test_hardlink_mode_creates_same_inode_links(self):
        self.cfg.mode = MODE_HARDLINK
        a = self._item("a/link_me.jpg", b"LINK-DATA", date=datetime(2024, 7, 15, 12, 0))
        result = self._run([a])
        self.assertEqual(result.mode, MODE_HARDLINK)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.copied, 1)
        self.assertEqual(result.bytes_copied, 0)

        dest = self.dest / "2024" / "07" / "link_me.jpg"
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), b"LINK-DATA")
        self.assertTrue(a.source.exists())
        src_stat, dst_stat = os.stat(a.source), os.stat(dest)
        self.assertEqual(src_stat.st_ino, dst_stat.st_ino)
        self.assertGreaterEqual(src_stat.st_nlink, 2)

        log = json.loads(Path(result.log_path).read_text(encoding="utf-8"))
        self.assertEqual(log["mode"], "hardlink")
        self.assertEqual(log["options"]["mode"], "hardlink")
        entry = log["items"][0]
        self.assertEqual(entry["status"], "linked")
        self.assertIsNone(entry["sha256"])

    def test_same_volume_helper(self):
        a = self.src / "a.txt"
        a.write_text("x", encoding="utf-8")
        self.assertTrue(same_volume(a, self.dest / "does" / "not" / "exist" / "yet"))


if __name__ == "__main__":
    unittest.main()
