"""Recursive folder scanner producing MediaItem objects."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable

from .dates import decide_image_date, decide_video_date, read_image_info
from .filters import FilterRules
from .models import (
    KIND_IMAGE,
    KIND_VIDEO,
    MediaItem,
    ScanResult,
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".heic", ".heif"}
VIDEO_EXTENSIONS = {
    ".mp4",
    ".m4v",
    ".mov",
    ".3gp",
    ".avi",
    ".mkv",
    ".webm",
    ".wmv",
    ".mts",
    ".m2ts",
    ".mpg",
    ".mpeg",
}

_WIN_ATTR_HIDDEN = 0x2
_WIN_ATTR_SYSTEM = 0x4
_WIN_ATTR_REPARSE_POINT = 0x400

ProgressCb = Callable[[int, str], None]


def kind_for_extension(ext: str) -> str | None:
    ext = ext.lower()
    if ext in IMAGE_EXTENSIONS:
        return KIND_IMAGE
    if ext in VIDEO_EXTENSIONS:
        return KIND_VIDEO
    return None


def _is_hidden_or_system(attrs: int) -> bool:
    return bool(attrs & (_WIN_ATTR_HIDDEN | _WIN_ATTR_SYSTEM))


def scan_folder(
    root: str | os.PathLike,
    rules: FilterRules,
    *,
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> ScanResult:
    """Scan *root* recursively for supported images and videos.

    - Skips hidden/system entries, junctions/reparse points and configured
      folder / file name patterns (recorded in the result for the log).
    - Reads image metadata and video creation time (when cheaply available).
    - Never raises for a single unreadable file/folder; collects errors.
    """
    root_str = os.path.abspath(str(root))
    result = ScanResult(root=root_str)
    count = 0
    last_report = 0.0
    stack: list[str] = [root_str]

    while stack:
        folder = stack.pop()
        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            return result
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except OSError as exc:
            result.errors.append(f"{folder}: {exc}")
            continue

        subdirs: list[str] = []
        for entry in entries:
            if cancel_event is not None and cancel_event.is_set():
                result.cancelled = True
                return result
            try:
                st = entry.stat(follow_symlinks=False)
                attrs = int(getattr(st, "st_file_attributes", 0))
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError as exc:
                result.errors.append(f"{entry.path}: {exc}")
                continue

            path = entry.path
            name = entry.name

            if is_dir:
                if attrs & _WIN_ATTR_REPARSE_POINT:
                    result.skipped_folders.append({"path": path, "reason": "reparse_point"})
                    continue
                if _is_hidden_or_system(attrs):
                    result.skipped_folders.append({"path": path, "reason": "hidden_or_system"})
                    continue
                if rules.is_excluded_folder(name):
                    result.skipped_folders.append({"path": path, "reason": "excluded_name"})
                    continue
                subdirs.append(path)
                continue

            kind = kind_for_extension(os.path.splitext(name)[1])
            if kind is None:
                continue

            if attrs & _WIN_ATTR_REPARSE_POINT:
                result.skipped_files.append({"path": path, "reason": "reparse_point"})
                continue
            if _is_hidden_or_system(attrs):
                result.skipped_files.append({"path": path, "reason": "hidden_or_system"})
                continue
            if rules.is_excluded_file(name):
                result.skipped_files.append({"path": path, "reason": "excluded_pattern"})
                continue

            rel = os.path.relpath(path, root_str)
            rel_parts = Path(rel).parts
            size = int(st.st_size)
            mtime = float(st.st_mtime)
            mtime_ns = int(st.st_mtime_ns)

            if kind == KIND_IMAGE:
                info = read_image_info(path)
                date, date_source = decide_image_date(info.taken, mtime)
                flags = rules.flags_for_image(
                    name=name,
                    size=size,
                    width=info.width,
                    height=info.height,
                    has_alpha=info.has_alpha,
                    has_camera=info.has_camera,
                    rel_dir_parts=rel_parts[:-1],
                    readable=info.ok,
                )
                item = MediaItem(
                    source=Path(path),
                    rel_source=rel,
                    kind=kind,
                    size=size,
                    mtime_ns=mtime_ns,
                    width=info.width,
                    height=info.height,
                    date=date,
                    date_source=date_source,
                    flags=flags,
                )
            else:
                date, date_source = decide_video_date(path, mtime)
                flags = rules.flags_for_video(size=size)
                item = MediaItem(
                    source=Path(path),
                    rel_source=rel,
                    kind=kind,
                    size=size,
                    mtime_ns=mtime_ns,
                    date=date,
                    date_source=date_source,
                    flags=flags,
                )
            result.items.append(item)

            count += 1
            if progress is not None:
                now = time.monotonic()
                if now - last_report >= 0.08:
                    last_report = now
                    progress(count, rel)

        stack.extend(reversed(subdirs))

    if progress is not None:
        progress(count, "")
    return result
