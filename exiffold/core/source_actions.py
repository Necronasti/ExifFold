"""Explicit actions on source originals: copy/move to a folder, Recycle Bin, permanent delete.

These are separate from the organize run (copy/move/hardlink into the dated
destination tree). They only run when the user picks them from the source
context menu, never as a side effect of a run.

Every batch writes an audit log to ``<log_dir>/source-YYYYMMDD-HHMMSS.json``.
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

from send2trash import send2trash

from .. import __version__
from .models import MediaItem
from .organizer import PART_SUFFIX, _resolve_target, is_cross_device_error

SOURCE_ACTIONS = ("copy", "move", "recycle", "delete")
REMOVING_ACTIONS = ("move", "recycle", "delete")

# done, total, file name
ProgressCb = Callable[[int, int, str], None]


@dataclass
class SourceActionResult:
    action: str = ""
    status: str = "completed"  # completed | completed_with_errors | cancelled | failed
    total: int = 0
    done: int = 0
    copied: int = 0
    moved: int = 0
    recycled: int = 0
    deleted: int = 0
    skipped_duplicate: int = 0
    renamed: int = 0
    gone: int = 0
    errors: int = 0
    cancelled: int = 0
    bytes_processed: int = 0
    destination: str = ""
    entries: list[dict] = field(default_factory=list)
    error_messages: list[str] = field(default_factory=list)
    removed_sources: list[str] = field(default_factory=list)
    log_path: str = ""
    duration: float = 0.0


def _new_log_path(log_dir: Path, started: datetime) -> Path:
    base = f"source-{started:%Y%m%d-%H%M%S}"
    candidate = log_dir / f"{base}.json"
    n = 2
    while candidate.exists():
        candidate = log_dir / f"{base}-{n}.json"
        n += 1
    return candidate


def _move_file(src: Path, candidate: Path) -> None:
    """Move *src* to *candidate* (atomic rename on the same volume)."""
    try:
        os.replace(src, candidate)
        return
    except OSError as exc:
        if not is_cross_device_error(exc):
            raise
    tmp = candidate.with_name(candidate.name + PART_SUFFIX)
    try:
        shutil.copy2(src, tmp)
        try:
            os.replace(tmp, candidate)
            tmp = None
            os.unlink(src)
        except Exception:
            if tmp is not None and tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            if candidate.exists():
                try:
                    candidate.unlink()
                except OSError:
                    pass
            raise
    finally:
        if tmp is not None and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def run_source_action(
    action: str,
    items: list[MediaItem],
    *,
    destination: str | os.PathLike | None = None,
    log_dir: str | os.PathLike | None = None,
    progress: ProgressCb | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceActionResult:
    """Run *action* on the source files of *items* and write an audit log."""
    if action not in SOURCE_ACTIONS:
        raise ValueError(f"unknown source action: {action!r}")
    started_wall = datetime.now()
    started_mono = time.monotonic()
    result = SourceActionResult(action=action, total=len(items))
    dest_root: Path | None = None
    if action in ("copy", "move"):
        if not destination:
            raise ValueError("destination required")
        dest_root = Path(os.path.abspath(str(destination)))
        if dest_root.exists() and not dest_root.is_dir():
            raise NotADirectoryError(str(dest_root))
        dest_root.mkdir(parents=True, exist_ok=True)
        result.destination = str(dest_root)

    cancel_seen = False
    for item in items:
        src = item.source
        name = src.name
        entry: dict = {
            "source": str(src),
            "name": name,
            "size": item.size,
            "status": "",
            "target": None,
            "renamed": False,
            "error": None,
        }
        result.entries.append(entry)

        if cancel_seen or (cancel_event is not None and cancel_event.is_set()):
            cancel_seen = True
            entry["status"] = "cancelled"
            result.cancelled += 1
            result.done += 1
            if progress is not None:
                try:
                    progress(result.done, result.total, name)
                except Exception:
                    pass
            continue

        tmp: Path | None = None
        try:
            if not src.is_file():
                entry["status"] = "gone"
                result.gone += 1
                if action in REMOVING_ACTIONS:
                    result.removed_sources.append(str(src))
            elif action == "copy":
                assert dest_root is not None
                candidate, kind = _resolve_target(dest_root, src, name)
                if kind == "duplicate":
                    entry["status"] = "skipped_duplicate"
                    entry["target"] = str(candidate)
                    result.skipped_duplicate += 1
                else:
                    tmp = candidate.with_name(candidate.name + PART_SUFFIX)
                    shutil.copy2(src, tmp)
                    os.replace(tmp, candidate)
                    tmp = None
                    entry["status"] = "copied"
                    entry["target"] = str(candidate)
                    entry["renamed"] = candidate.name != name
                    result.copied += 1
                    result.bytes_processed += item.size
                    if entry["renamed"]:
                        result.renamed += 1
            elif action == "move":
                assert dest_root is not None
                candidate, kind = _resolve_target(dest_root, src, name)
                if kind == "duplicate":
                    entry["status"] = "skipped_duplicate"
                    entry["target"] = str(candidate)
                    result.skipped_duplicate += 1
                else:
                    _move_file(src, candidate)
                    entry["status"] = "moved"
                    entry["target"] = str(candidate)
                    entry["renamed"] = candidate.name != name
                    result.moved += 1
                    result.bytes_processed += item.size
                    result.removed_sources.append(str(src))
                    if entry["renamed"]:
                        result.renamed += 1
            elif action == "recycle":
                send2trash(str(src))
                entry["status"] = "recycled"
                result.recycled += 1
                result.bytes_processed += item.size
                result.removed_sources.append(str(src))
            else:  # delete
                os.unlink(src)
                entry["status"] = "deleted"
                result.deleted += 1
                result.bytes_processed += item.size
                result.removed_sources.append(str(src))
        except Exception as exc:  # noqa: BLE001 - report per file, keep going
            if tmp is not None:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            result.errors += 1
            result.error_messages.append(f"{src}: {entry['error']}")
        finally:
            result.done += 1
            if progress is not None:
                try:
                    progress(result.done, result.total, name)
                except Exception:
                    pass

    if cancel_seen:
        result.status = "cancelled"
    elif result.errors:
        result.status = "completed_with_errors"
    else:
        result.status = "completed"
    result.duration = time.monotonic() - started_mono

    # ---- audit log
    log_payload = {
        "app": "exiffold",
        "version": __version__,
        "kind": "source-action",
        "action": action,
        "started_at": started_wall.isoformat(timespec="seconds"),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "duration_seconds": round(result.duration, 3),
        "status": result.status,
        "destination": result.destination,
        "summary": {
            "total": result.total,
            "copied": result.copied,
            "moved": result.moved,
            "recycled": result.recycled,
            "deleted": result.deleted,
            "skipped_duplicate": result.skipped_duplicate,
            "renamed": result.renamed,
            "gone": result.gone,
            "cancelled": result.cancelled,
            "errors": result.errors,
            "bytes_processed": result.bytes_processed,
        },
        "entries": result.entries,
    }
    if log_dir is not None:
        try:
            log_root = Path(log_dir)
            log_root.mkdir(parents=True, exist_ok=True)
            log_path = _new_log_path(log_root, started_wall)
            tmp_log = log_path.with_name(log_path.name + ".tmp")
            tmp_log.write_text(json.dumps(log_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_log, log_path)
            result.log_path = str(log_path)
        except OSError as exc:
            result.error_messages.append(f"log: {exc}")
            if result.errors == 0:
                result.errors += 1
                result.status = "completed_with_errors"
    return result
