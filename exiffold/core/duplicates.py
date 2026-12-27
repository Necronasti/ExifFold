"""Standalone duplicate-file report: group identical files by size + SHA-256."""

from __future__ import annotations

import hashlib
import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .filters import FilterRules

_HASH_CHUNK = 1024 * 1024
_WIN_ATTR_HIDDEN = 0x2
_WIN_ATTR_SYSTEM = 0x4
_WIN_ATTR_REPARSE_POINT = 0x400

# phase: "walk" | "hash" | "done"; label is a folder/file path
ProgressCb = Callable[[str, int, int, str], None]


@dataclass
class DuplicateGroup:
    sha256: str
    size: int
    files: list[Path] = field(default_factory=list)

    @property
    def wasted_bytes(self) -> int:
        return self.size * max(0, len(self.files) - 1)


@dataclass
class DuplicateReport:
    root: str
    groups: list[DuplicateGroup] = field(default_factory=list)
    files_seen: int = 0
    candidate_files: int = 0
    duplicates: int = 0
    wasted_bytes: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False


def format_bytes(n: int) -> str:
    """Human readable size with decimal units (B, KB, MB, GB, TB)."""
    n = int(n)
    if n < 1000:
        return f"{n} B"
    value = float(n)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1000.0
        if value < 1000.0 or unit == "TB":
            if value >= 100.0:
                return f"{value:,.0f} {unit}"
            if value >= 10.0:
                return f"{value:.1f} {unit}"
            return f"{value:.2f} {unit}"
    return f"{n} B"


def _walk_files(
    root: str,
    rules: FilterRules | None,
    cancel_event: threading.Event | None,
    errors: list[str],
    progress: ProgressCb | None,
) -> list[tuple[Path, int]] | None:
    """Yield (path, size) for non-empty, non-hidden regular files; None if cancelled."""
    found: list[tuple[Path, int]] = []
    stack = [root]
    folders_seen = 0
    if progress is not None:
        progress("walk", 0, 0, root)
    while stack:
        folder = stack.pop()
        if cancel_event is not None and cancel_event.is_set():
            return None
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name.casefold())
        except OSError as exc:
            errors.append(f"{folder}: {exc}")
            continue
        folders_seen += 1
        if progress is not None and folders_seen % 20 == 0:
            progress("walk", folders_seen, 0, folder)
        subdirs: list[str] = []
        for entry in entries:
            if cancel_event is not None and cancel_event.is_set():
                return None
            try:
                st = entry.stat(follow_symlinks=False)
                attrs = int(getattr(st, "st_file_attributes", 0))
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError as exc:
                errors.append(f"{entry.path}: {exc}")
                continue
            if is_dir:
                if attrs & _WIN_ATTR_REPARSE_POINT or attrs & (_WIN_ATTR_HIDDEN | _WIN_ATTR_SYSTEM):
                    continue
                if rules is not None and rules.is_excluded_folder(entry.name):
                    continue
                subdirs.append(entry.path)
                continue
            if attrs & _WIN_ATTR_REPARSE_POINT or attrs & (_WIN_ATTR_HIDDEN | _WIN_ATTR_SYSTEM):
                continue
            if rules is not None and rules.is_excluded_file(entry.name):
                continue
            size = int(st.st_size)
            if size <= 0:
                continue
            found.append((Path(entry.path), size))
        stack.extend(reversed(subdirs))
    return found


def _hash_file(path: Path, cancel_event: threading.Event | None) -> str | None:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return None
            chunk = f.read(_HASH_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def find_duplicates(
    root: str | os.PathLike,
    rules: FilterRules | None = None,
    *,
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> DuplicateReport:
    """Scan *root* recursively and group files with identical content.

    Optimisation: only files sharing the same size are hashed. Hard exclusions
    (hidden/system entries, junctions and, if *rules* is given, its excluded
    folder/file patterns) are applied; zero-byte files are ignored.
    """
    root_str = os.path.abspath(str(root))
    report = DuplicateReport(root=root_str)
    files = _walk_files(root_str, rules, cancel_event, report.errors, progress)
    if files is None:
        report.cancelled = True
        return report
    report.files_seen = len(files)

    by_size: dict[int, list[Path]] = defaultdict(list)
    for path, size in files:
        by_size[size].append(path)
    candidates: list[tuple[int, Path]] = []
    for size, paths in by_size.items():
        if len(paths) >= 2:
            for p in paths:
                candidates.append((size, p))
    report.candidate_files = len(candidates)

    buckets: dict[tuple[int, str], list[Path]] = defaultdict(list)
    for i, (size, path) in enumerate(candidates):
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            report.groups = []
            return report
        if progress is not None:
            progress("hash", i, len(candidates), str(path))
        try:
            digest = _hash_file(path, cancel_event)
        except OSError as exc:
            report.errors.append(f"{path}: {exc}")
            continue
        if digest is None:
            report.cancelled = True
            report.groups = []
            return report
        buckets[(size, digest)].append(path)
    if progress is not None:
        progress("hash", len(candidates), len(candidates), "")

    groups: list[DuplicateGroup] = []
    for (size, digest), paths in buckets.items():
        if len(paths) >= 2:
            groups.append(DuplicateGroup(sha256=digest, size=size, files=list(paths)))
    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size, str(g.files[0]).casefold()))
    report.groups = groups
    report.duplicates = sum(len(g.files) - 1 for g in groups)
    report.wasted_bytes = sum(g.wasted_bytes for g in groups)
    if progress is not None:
        progress("done", report.files_seen, report.files_seen, "")
    return report
