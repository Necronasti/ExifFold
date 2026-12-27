from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from exiffold.core import phone

_TESTS_DIR = Path(__file__).resolve().parent


class PhoneHelpersTests(unittest.TestCase):
    def test_default_staging_folder(self):
        p = phone.default_staging_folder("2026-12-27_1530")
        self.assertEqual(p.name, "2026-12-27_1530")
        self.assertEqual(p.parent.name, "PhoneInbox")

    def test_safe_component(self):
        self.assertEqual(phone.safe_component("IMG_0001.JPG"), "IMG_0001.JPG")
        self.assertEqual(phone.safe_component("a:b*c?.jpg"), "a_b_c_.jpg")
        self.assertEqual(phone.safe_component("..."), "_")
        self.assertEqual(phone.safe_component(""), "_")


@unittest.skipUnless(phone.HAS_COMTYPES, "comtypes is not installed")
class PhoneShellComTests(unittest.TestCase):
    def setUp(self):
        # Keep the temp folder in a *non-hidden* path so Shell browsing (which
        # hides AppData unless hidden files are enabled) can reach it.
        self._base = Path(tempfile.mkdtemp(prefix="_phone_", dir=_TESTS_DIR))
        self.src = self._base / "PhoneFolder"
        self.src.mkdir()
        (self.src / "DCIM").mkdir()
        (self.src / "a.jpg").write_bytes(b"AAA")
        (self.src / "DCIM" / "b.jpg").write_bytes(b"BBBB")
        (self.src / "DCIM" / "notes.txt").write_text("hello", encoding="utf-8")
        self.staging = self._base / "staging"

    def tearDown(self):
        shutil.rmtree(self._base, ignore_errors=True)

    def _chain_for(self, shell, folder: Path):
        """Build an (index, name) chain from This PC down to a local folder."""
        target = folder.resolve()
        root = None
        for node in phone.list_root_folders(shell):
            try:
                p = Path(node.path)
                if p.drive.casefold() == target.drive.casefold() and len(p.parts) <= 1:
                    root = node
                    break
            except (OSError, ValueError):
                continue
        self.assertIsNotNone(root, f"drive for {target} not found under This PC")
        current = root
        for part in target.parts[1:]:
            kids = phone.list_child_folders(shell, current)
            match = next((k for k in kids if k.name.casefold() == part.casefold()), None)
            self.assertIsNotNone(match, f"{part} not found below {current.name}")
            current = match
        return current.chain

    def test_list_this_pc_and_chain_browsing(self):
        shell = phone.create_shell()
        try:
            nodes = phone.list_root_folders(shell)
            self.assertTrue(nodes)
            self.assertTrue(all(n.is_folder for n in nodes))
            self.assertTrue(all(n.chain for n in nodes))
            # a normal folder can be browsed both by path and via GetFolder chain
            children = phone.list_shell_folders(shell, str(self.src))
            self.assertEqual({n.name for n in children}, {"DCIM"})
            # _chain_for walks This PC -> drive -> ... -> temp -> PhoneFolder
            # with list_child_folders (GetFolder), never reopening MTP paths.
            chain = self._chain_for(shell, self.src)
            self.assertTrue(chain)
            self.assertEqual(chain[-1][1], "PhoneFolder")
            deepest = phone.resolve_chain(shell, chain)
            self.assertEqual(
                {str(deepest.Items().Item(i).Name) for i in range(deepest.Items().Count)},
                {"a.jpg", "DCIM"},
            )
        finally:
            phone.release_shell()

    def test_import_chain_copies_files_and_subfolders(self):
        shell = phone.create_shell()
        try:
            chain = self._chain_for(shell, self.src)
        finally:
            phone.release_shell()
        # Worker thread uses its own COM apartment and replays the chain.
        events = []
        result = phone.import_chain(chain, self.staging, progress=lambda *a: events.append(a))
        self.assertEqual(result.status, "completed", result.error_messages)
        self.assertEqual(result.copied, 3)
        self.assertEqual((self.staging / "a.jpg").read_bytes(), b"AAA")
        self.assertEqual((self.staging / "DCIM" / "b.jpg").read_bytes(), b"BBBB")
        self.assertEqual((self.staging / "DCIM" / "notes.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual(events[-1][0], "done")

    def test_import_copies_files_and_subfolders(self):
        events = []
        result = phone.import_from_shell_folder(
            str(self.src), self.staging, progress=lambda *a: events.append(a)
        )
        self.assertEqual(result.status, "completed", result.error_messages)
        self.assertEqual(result.copied, 3)
        self.assertEqual(result.skipped, 0)
        self.assertEqual(result.errors, 0)
        self.assertEqual(result.bytes_copied, len(b"AAA") + len(b"BBBB") + 5)
        self.assertEqual((self.staging / "a.jpg").read_bytes(), b"AAA")
        self.assertEqual((self.staging / "DCIM" / "b.jpg").read_bytes(), b"BBBB")
        self.assertEqual((self.staging / "DCIM" / "notes.txt").read_text(encoding="utf-8"), "hello")
        self.assertTrue(any(e[0] == "copy" for e in events))
        self.assertEqual(events[-1][0], "done")

        # running again skips already imported files
        result2 = phone.import_from_shell_folder(str(self.src), self.staging)
        self.assertEqual(result2.status, "completed")
        self.assertEqual(result2.copied, 0)
        self.assertEqual(result2.skipped, 3)

    def test_cancel_before_import(self):
        event = threading.Event()
        event.set()
        result = phone.import_from_shell_folder(str(self.src), self.staging, cancel_event=event)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.copied, 0)
        self.assertFalse(self.staging.exists())

    def test_invalid_source_fails_gracefully(self):
        result = phone.import_from_shell_folder(
            r"Z:\definitely\not\a\real\folder", self.staging
        )
        # A missing drive/path either fails to open or produces zero files; never raises.
        self.assertIn(result.status, ("failed", "completed"))
        self.assertFalse(self.staging.exists() and any(self.staging.iterdir()))


if __name__ == "__main__":
    unittest.main()
