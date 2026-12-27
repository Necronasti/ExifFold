from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from exiffold.core.config import Config
from exiffold.core.duplicates import find_duplicates, format_bytes
from exiffold.core.filters import FilterRules


class DuplicateReportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "root"
        self.root.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, rel: str, content: bytes) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        return p

    def test_groups_identical_files_by_content(self):
        # same content, different names / folders -> one group of 3
        self._write("a.jpg", b"PHOTO-DATA")
        self._write("nested/b.jpg", b"PHOTO-DATA")
        self._write("nested/deep/c copy.jpg", b"PHOTO-DATA")
        # same size, different content -> no group
        self._write("x.bin", b"AAAAAAAAAA")
        self._write("y.bin", b"BBBBBBBBBB")
        # unique file
        self._write("unique.txt", b"only me")
        # zero-byte files are ignored
        self._write("empty1.txt", b"")
        self._write("empty2.txt", b"")

        report = find_duplicates(self.root, None)
        self.assertFalse(report.cancelled)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.files_seen, 6)
        self.assertEqual(report.candidate_files, 5)  # 3 photo files + 2 bin files
        self.assertEqual(len(report.groups), 1)
        group = report.groups[0]
        self.assertEqual(group.size, len(b"PHOTO-DATA"))
        self.assertEqual(len(group.files), 3)
        self.assertEqual({p.name for p in group.files}, {"a.jpg", "b.jpg", "c copy.jpg"})
        self.assertEqual(report.duplicates, 2)
        self.assertEqual(report.wasted_bytes, 2 * len(b"PHOTO-DATA"))

    def test_groups_sorted_by_wasted_space(self):
        self._write("small1", b"x" * 100)
        self._write("small2", b"x" * 100)
        self._write("big1", b"y" * 5000)
        self._write("big2", b"y" * 5000)
        self._write("big3", b"y" * 5000)
        report = find_duplicates(self.root, None)
        self.assertEqual([g.size for g in report.groups], [5000, 100])
        self.assertEqual(report.duplicates, 1 + 2)
        self.assertEqual(report.wasted_bytes, 2 * 5000 + 1 * 100)

    def test_rules_skip_excluded_folders(self):
        self._write("docs/a.txt", b"REPEAT")
        self._write("cache/b.txt", b"REPEAT")  # 'cache' is excluded by default rules
        report_none = find_duplicates(self.root, None)
        self.assertEqual(len(report_none.groups), 1)
        self.assertEqual(len(report_none.groups[0].files), 2)
        report_rules = find_duplicates(self.root, FilterRules(Config()))
        self.assertEqual(report_rules.groups, [])
        self.assertEqual(report_rules.files_seen, 1)

    def test_cancel_before_and_during_hashing(self):
        self._write("1.bin", b"SAME")
        self._write("2.bin", b"SAME")
        event = threading.Event()
        event.set()
        report = find_duplicates(self.root, None, cancel_event=event)
        self.assertTrue(report.cancelled)
        self.assertEqual(report.groups, [])

        event2 = threading.Event()
        phases = []

        def progress(phase, done, total, label):
            phases.append(phase)
            if phase == "hash" and done >= 1:
                event2.set()

        report2 = find_duplicates(self.root, None, cancel_event=event2, progress=progress)
        self.assertTrue(report2.cancelled)
        self.assertEqual(report2.groups, [])
        self.assertIn("hash", phases)

    def test_progress_and_empty_folder(self):
        seen = []
        report = find_duplicates(self.root, None, progress=lambda *a: seen.append(a))
        self.assertEqual(report.groups, [])
        self.assertTrue(any(p[0] == "walk" for p in seen))
        self.assertEqual(seen[-1][0], "done")

    def test_format_bytes(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(999), "999 B")
        self.assertEqual(format_bytes(1000), "1.00 KB")
        self.assertEqual(format_bytes(12345), "12.3 KB")
        self.assertEqual(format_bytes(123456), "123 KB")
        self.assertEqual(format_bytes(1_500_000), "1.50 MB")
        self.assertEqual(format_bytes(2_500_000_000), "2.50 GB")


if __name__ == "__main__":
    unittest.main()
