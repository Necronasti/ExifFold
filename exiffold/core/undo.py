"""Undo a previous run using its JSON log.

Rules (all verified against the log, nothing is deleted blindly):
  * copy run      -> delete destination files that are unchanged since the run
  * move run      -> move destination files back to their original source path
  * hardlink run  -> remove the destination link, but only if it still points at
                     the original file (source still exists and shares inode)
Anything modified or occupied since the run is left untouched and reported as
"skipped". Empty folders created by the run are removed afterwards.

The original run log is marked with an ``undo`` block only when the undo
finished without errors; cancelled or errored undos can simply be run again
(already-removed files are then reported as "already gone").
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .models import MODE_COPY, MODE_HARDLINK, MODE_MOVE, MODES
from .organizer import files_identical, is_cross_device_error, sha256_file

STATUS_BY_MODE = {
    MODE_COPY: "copied",
    MODE_MOVE: "moved",
    MODE_HARDLINK: "linked",
}

ProgressCb = Callable[[int, int, str], None]


@dataclass
class UndoResult:
    log_path: str = ""
    mode: str = MODE_COPY
    status: str = "completed"  # completed | completed_with_errors | cancelled
    total: int = 0
    removed: int = 0
    moved_back: int = 0
    already_gone: int = 0
    skipped: int = 0
    errors: int = 0
    cancelled: int = 0
    removed_folders: int = 0
    duration: float = 0.0
    error_messages: list[str] = field(default_factory=list)
    skipped_files: list[dict] = field(default_factory=list)


def _read_log(log_path: str | os.PathLike) -> dict | None:
    try:
        data = json.loads(Path(log_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def log_mode(log: dict) -> str:
    options = log.get("options")
    options = options if isinstance(options, dict) else {}
    mode = options.get("mode") or log.get("mode") or MODE_COPY
    return mode if mode in MODES else MODE_COPY


def undoable_items(log: dict) -> list[dict]:
    """Log items that a successful placement created and that can be undone."""
    if log.get("undo"):
        return []
    expected = STATUS_BY_MODE[log_mode(log)]
    items = log.get("items")
    if not isinstance(items, list):
        return []
    return [
        it
        for it in items
        if isinstance(it, dict)
        and it.get("status") == expected
        and isinstance(it.get("target"), str)
        and isinstance(it.get("source"), str)
    ]


def undo_info(log_path: str | os.PathLike | None) -> tuple[bool, int]:
    """Return (is_undoable, number_of_files)."""
    if not log_path:
        return False, 0
    log = _read_log(log_path)
    if log is None:
        return False, 0
    items = undoable_items(log)
    return bool(items), len(items)


def find_latest_log(log_dir: str | os.PathLike, *, undoable_only: bool = False) -> str | None:
    """Newest run log in *log_dir* (optionally only one that can still be undone)."""
    directory = Path(log_dir)
    if not directory.is_dir():
        return None
    try:
        candidates = sorted(
            directory.glob("run-*.json"),
            key=lambda p: (p.stat().st_mtime_ns, p.name),
            reverse=True,
        )
    except OSError:
        return None
    for path in candidates:
        if not undoable_only:
            return str(path)
        ready, _count = undo_info(path)
        if ready:
            return str(path)
    return None


def _undo_one(entry: dict, mode: str) -> tuple[str, str]:
    """Undo a single log entry. Returns (outcome, detail).

    outcome: already_gone | removed | moved_back | skipped; may raise OSError.
    """
    target = Path(entry["target"])
    source = Path(entry["source"])
    expected_sha = entry.get("sha256")
    expected_size = entry.get("size")

    if not target.exists():
        return "already_gone", ""
    if not target.is_file():
        return "skipped", "target is not a file"

    if mode == MODE_HARDLINK:
        if not source.exists():
            return "skipped", "original no longer exists"
        try:
            ts, ss = os.stat(target), os.stat(source)
        except OSError:
            return "skipped", "cannot compare with the original"
        if (ts.st_dev, ts.st_ino) != (ss.st_dev, ss.st_ino):
            return "skipped", "not a link to the original anymore"
        os.unlink(target)
        return "removed", ""

    # copy / move: make sure the destination file is still what we placed.
    if expected_sha:
        if sha256_file(target) != expected_sha:
            return "skipped", "changed since the run"
    else:
        if expected_size is not None:
            try:
                if target.stat().st_size != int(expected_size):
                    return "skipped", "changed since the run"
            except OSError:
                return "skipped", "cannot read file info"
        if mode == MODE_COPY and source.is_file():
            try:
                if not files_identical(target, source):
                    return "skipped", "changed since the run"
            except OSError:
                return "skipped", "cannot compare with the original"

    if mode == MODE_COPY:
        os.unlink(target)
        return "removed", ""

    # move mode: put the file back where it came from.
    if source.exists():
        return "skipped", "original path is occupied"
    source.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(target, source)
    except OSError as exc:
        if not is_cross_device_error(exc):
            raise
        shutil.move(str(target), str(source))
    return "moved_back", ""


def undo_run(
    log_path: str | os.PathLike,
    *,
    progress: ProgressCb | None = None,
    cancel_event: threading.Event | None = None,
) -> UndoResult:
    """Undo the run recorded in *log_path*. Raises ValueError for unusable logs."""
    started = time.monotonic()
    path = Path(log_path)
    log = _read_log(path)
    if log is None:
        raise ValueError(f"cannot read log: {log_path}")
    if log.get("undo"):
        raise ValueError("this run has already been undone")
    mode = log_mode(log)
    items = undoable_items(log)
    if not items:
        raise ValueError("nothing to undo in this log")

    result = UndoResult(log_path=str(path), mode=mode, total=len(items))
    done = 0
    cancelled = False

    def report(name: str) -> None:
        if progress is None:
            return
        try:
            progress(done, len(items), name)
        except Exception:
            pass

    for entry in items:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            result.cancelled = len(items) - done
            break
        target = Path(entry["target"])
        try:
            outcome, detail = _undo_one(entry, mode)
        except Exception as exc:  # noqa: BLE001 - keep going, report per file
            result.errors += 1
            result.error_messages.append(f"{target}: {type(exc).__name__}: {exc}")
        else:
            if outcome == "removed":
                result.removed += 1
            elif outcome == "moved_back":
                result.moved_back += 1
            elif outcome == "already_gone":
                result.already_gone += 1
            else:  # skipped
                result.skipped += 1
                result.skipped_files.append({"target": str(target), "reason": detail})
        finally:
            done += 1
            report(target.name)

    if not cancelled:
        dest_root_raw = log.get("destination")
        folders = log.get("folders_created")
        if isinstance(dest_root_raw, str) and dest_root_raw and isinstance(folders, list):
            dest_root = Path(dest_root_raw)
            for rel in reversed(folders):
                if not isinstance(rel, str) or not rel:
                    continue
                try:
                    (dest_root / rel).rmdir()
                    result.removed_folders += 1
                except OSError:
                    pass

    result.duration = time.monotonic() - started
    if cancelled:
        result.status = "cancelled"
    elif result.errors:
        result.status = "completed_with_errors"
    else:
        result.status = "completed"

    # Mark the run as undone only when nothing went wrong, so a failed or
    # cancelled undo can simply be retried.
    if result.status == "completed":
        log["undo"] = {
            "undone_at": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "removed": result.removed,
            "moved_back": result.moved_back,
            "already_gone": result.already_gone,
            "skipped": result.skipped,
            "removed_folders": result.removed_folders,
            "skipped_files": result.skipped_files,
        }
        try:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            result.errors += 1
            result.status = "completed_with_errors"
            result.error_messages.append(f"{path}: {exc}")

    return result
