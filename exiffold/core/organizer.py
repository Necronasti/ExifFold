"""Plan execution (copy / move / hardlink) with collision handling and a JSON run log."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .. import __version__
from .config import Config
from .models import (
    DECISION_SKIP,
    MODE_COPY,
    MODE_HARDLINK,
    MODE_MOVE,
    MODES,
    SUCCESS_STATUS,
    MediaItem,
    ScanResult,
)

PART_SUFFIX = ".exiffold-part"
_HASH_CHUNK = 1024 * 1024


@dataclass
class RunResult:
    mode: str = MODE_COPY
    status: str = "completed"  # completed | completed_with_errors | cancelled | failed
    planned: int = 0
    included: int = 0
    copied: int = 0  # files successfully placed at the destination (copy / move / hardlink)
    copied_renamed: int = 0
    skipped_duplicate: int = 0
    skipped_user: int = 0
    skipped_flagged: int = 0
    cancelled: int = 0
    errors: int = 0
    bytes_copied: int = 0
    duration: float = 0.0
    log_path: str = ""
    error_messages: list[str] = field(default_factory=list)


# done, total, file name, target folder (relative), bytes copied so far
ProgressCb = Callable[[int, int, str, str, int], None]


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_HASH_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def files_identical(a: Path, b: Path) -> bool:
    """Byte-identical check (size first, then SHA-256)."""
    if os.stat(a).st_size != os.stat(b).st_size:
        return False
    return sha256_file(a) == sha256_file(b)


def _copy_with_hash(src: Path, dst_tmp: Path) -> str:
    """Copy *src* to *dst_tmp* in chunks, returning the SHA-256 of the bytes copied."""
    h = hashlib.sha256()
    with open(src, "rb") as fsrc, open(dst_tmp, "wb") as fdst:
        while True:
            chunk = fsrc.read(_HASH_CHUNK)
            if not chunk:
                break
            h.update(chunk)
            fdst.write(chunk)
    shutil.copystat(src, dst_tmp)
    return h.hexdigest()


def _existing_ancestor(path: str | os.PathLike) -> Path:
    p = Path(os.path.abspath(str(path)))
    while not p.exists():
        parent = p.parent
        if parent == p:
            break
        p = parent
    return p


def same_volume(path_a: str | os.PathLike, path_b: str | os.PathLike) -> bool:
    """True if both paths live on the same volume (needed for hardlinks).

    *path_b* may not exist yet; its nearest existing ancestor is used.
    On stat errors, returns True and lets the actual file operation report.
    """
    try:
        return os.stat(path_a).st_dev == os.stat(_existing_ancestor(path_b)).st_dev
    except OSError:
        return True


def is_cross_device_error(exc: OSError) -> bool:
    winerror = getattr(exc, "winerror", None)
    if winerror == 17:  # ERROR_NOT_SAME_DEVICE
        return True
    return getattr(exc, "errno", None) == errno.EXDEV


def _resolve_target(target_dir: Path, src: Path, name: str) -> tuple[Path, str]:
    """Pick a free file name, or detect an identical existing file.

    Returns (path, "new" | "duplicate").
    """
    stem, suffix = os.path.splitext(name)
    candidate_name = name
    counter = 2
    while True:
        candidate = target_dir / candidate_name
        if not candidate.exists():
            return candidate, "new"
        if candidate.is_file():
            try:
                if files_identical(src, candidate):
                    return candidate, "duplicate"
            except OSError:
                pass
        candidate_name = f"{stem} ({counter}){suffix}"
        counter += 1


def _new_log_path(log_dir: Path, started: datetime) -> Path:
    base = f"run-{started:%Y%m%d-%H%M%S}"
    candidate = log_dir / f"{base}.json"
    n = 2
    while candidate.exists():
        candidate = log_dir / f"{base}-{n}.json"
        n += 1
    return candidate


def _options_snapshot(cfg: Config) -> dict:
    data = asdict(cfg)
    for key in ("last_source", "last_destination"):
        data.pop(key, None)
    return data


def execute_plan(
    items: list[MediaItem],
    *,
    source_root: str | os.PathLike,
    destination_root: str | os.PathLike,
    cfg: Config,
    log_dir: str | os.PathLike,
    scan_result: ScanResult | None = None,
    progress: ProgressCb | None = None,
    cancel_event: threading.Event | None = None,
    mode: str | None = None,
) -> RunResult:
    """Place all included items at their target folders and write a JSON log.

    ``mode`` defaults to ``cfg.mode``: ``copy`` (default), ``move`` or ``hardlink``.
    """
    if mode is None:
        mode = getattr(cfg, "mode", MODE_COPY)
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode!r}")
    success_status = SUCCESS_STATUS[mode]

    started_wall = datetime.now()
    started_mono = time.monotonic()
    src_root = os.path.abspath(str(source_root))
    dest_root = Path(os.path.abspath(str(destination_root)))
    log_dir_path = Path(log_dir)
    result = RunResult(mode=mode, planned=len(items))
    result.included = sum(1 for it in items if it.included)

    dest_root.mkdir(parents=True, exist_ok=True)
    log_dir_path.mkdir(parents=True, exist_ok=True)

    entries: list[dict] = []
    folders_created: list[str] = []
    created_set: set[str] = set()
    total = result.included
    done = 0
    bytes_done = 0
    cancel_seen = False

    def _report(item: MediaItem) -> None:
        if progress is None:
            return
        try:
            progress(done, total, item.source.name, item.target_rel, bytes_done)
        except Exception:
            pass

    for item in items:
        entry: dict = {
            "source": str(item.source),
            "relative_source": item.rel_source,
            "kind": item.kind,
            "size": item.size,
            "target_relative": item.target_rel,
            "target": None,
            "renamed": False,
            "date": item.date.isoformat(timespec="seconds") if item.date else None,
            "date_source": item.date_source,
            "flags": list(item.flags),
            "decision": item.decision or "auto",
            "status": "",
            "sha256": None,
            "error": None,
        }
        entries.append(entry)

        if not item.included:
            if item.decision == DECISION_SKIP:
                entry["status"] = "skipped_user"
                result.skipped_user += 1
            else:
                entry["status"] = "skipped_flagged"
                result.skipped_flagged += 1
            continue

        if cancel_seen or (cancel_event is not None and cancel_event.is_set()):
            cancel_seen = True
            entry["status"] = "cancelled"
            result.cancelled += 1
            continue

        tmp: Path | None = None
        try:
            # Create the target folder chain, remembering what we created.
            target_dir = dest_root
            for part in Path(item.target_rel).parts:
                target_dir = target_dir / part
                if not target_dir.exists():
                    target_dir.mkdir(exist_ok=True)
                    rel = str(target_dir.relative_to(dest_root))
                    if rel not in created_set:
                        created_set.add(rel)
                        folders_created.append(rel)

            candidate, kind = _resolve_target(target_dir, item.source, item.source.name)
            if kind == "duplicate":
                entry["status"] = "skipped_duplicate"
                entry["target"] = str(candidate)
                result.skipped_duplicate += 1
            else:
                digest: str | None = None
                if mode == MODE_COPY:
                    tmp = candidate.with_name(candidate.name + PART_SUFFIX)
                    digest = _copy_with_hash(item.source, tmp)
                    os.replace(tmp, candidate)
                    tmp = None
                    result.bytes_copied += item.size
                elif mode == MODE_MOVE:
                    digest = sha256_file(item.source)
                    try:
                        os.replace(item.source, candidate)
                    except OSError as exc:
                        if not is_cross_device_error(exc):
                            raise
                        # Different volume: copy to a temp file, place it, then remove the source.
                        tmp = candidate.with_name(candidate.name + PART_SUFFIX)
                        digest = _copy_with_hash(item.source, tmp)
                        try:
                            os.replace(tmp, candidate)
                            tmp = None
                            os.unlink(item.source)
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
                    result.bytes_copied += item.size
                else:  # hardlink
                    tmp = candidate.with_name(candidate.name + PART_SUFFIX)
                    os.link(item.source, tmp)
                    os.replace(tmp, candidate)
                    tmp = None
                entry["status"] = success_status
                entry["target"] = str(candidate)
                entry["sha256"] = digest
                entry["renamed"] = candidate.name != item.source.name
                result.copied += 1
                if entry["renamed"]:
                    result.copied_renamed += 1
        except Exception as exc:  # noqa: BLE001 - report per-file errors, keep going
            if tmp is not None:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            result.errors += 1
            result.error_messages.append(f"{item.source}: {entry['error']}")
        finally:
            done += 1
            if entry["status"] == success_status and mode != MODE_HARDLINK:
                bytes_done += item.size
            _report(item)

    if cancel_seen:
        result.status = "cancelled"
    elif result.errors:
        result.status = "completed_with_errors"
    else:
        result.status = "completed"
    result.duration = time.monotonic() - started_mono

    finished_wall = datetime.now()
    run_id = f"{started_wall:%Y%m%d-%H%M%S}"
    log = {
        "app": "exiffold",
        "version": __version__,
        "run_id": run_id,
        "mode": mode,
        "started_at": started_wall.isoformat(timespec="seconds"),
        "finished_at": finished_wall.isoformat(timespec="seconds"),
        "duration_seconds": round(result.duration, 3),
        "status": result.status,
        "source": src_root,
        "destination": str(dest_root),
        "options": _options_snapshot(cfg),
        "summary": {
            "mode": mode,
            "planned": result.planned,
            "included": result.included,
            "copied": result.copied,
            "copied_renamed": result.copied_renamed,
            "skipped_duplicate": result.skipped_duplicate,
            "skipped_user": result.skipped_user,
            "skipped_flagged": result.skipped_flagged,
            "cancelled": result.cancelled,
            "errors": result.errors,
            "bytes_copied": result.bytes_copied,
        },
        "folders_created": folders_created,
        "scan_errors": list(scan_result.errors) if scan_result else [],
        "ignored": {
            "folders": list(scan_result.skipped_folders) if scan_result else [],
            "files": list(scan_result.skipped_files) if scan_result else [],
        },
        "items": entries,
    }

    try:
        log_path = _new_log_path(log_dir_path, started_wall)
        tmp_log = log_path.with_name(log_path.name + ".tmp")
        tmp_log.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_log, log_path)
        result.log_path = str(log_path)
    except OSError as exc:
        result.error_messages.append(f"log: {exc}")
        if result.errors == 0:
            result.errors += 1
            result.status = "completed_with_errors"

    return result
