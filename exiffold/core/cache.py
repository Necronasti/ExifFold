"""Thumbnail cache and log maintenance helpers.

The thumbnail cache (``<data dir>/thumbs``) keeps one small JPEG per viewed
image and is reused across sessions. It is safe to delete at any time -
entries are regenerated on demand. These helpers report its size, clear it,
and prune old cache entries / logs so leftovers do not grow forever.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Config, logs_dir, thumbs_dir

# Cache entries are "used" by touching their mtime when loaded (throttled in
# ThumbProvider); pruning treats the file mtime as last-use time.
_TOUCH_INTERVAL_SECONDS = 86400

LOG_PREFIXES = ("run-", "source-")


@dataclass
class MaintenanceResult:
    thumbs_removed: int = 0
    thumbs_freed: int = 0
    logs_removed: int = 0
    logs_freed: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.thumbs_removed or self.logs_removed)


def cache_stats(path: str | os.PathLike) -> tuple[int, int]:
    """Return ``(file_count, total_bytes)`` for the regular files in *path*."""
    count = 0
    total = 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        count += 1
                        total += int(st.st_size)
                except OSError:
                    continue
    except OSError:
        pass
    return count, total


def clear_thumb_cache(path: str | os.PathLike) -> tuple[int, int]:
    """Delete every file in the thumbnail cache folder.

    Returns ``(removed_files, freed_bytes)``. Sub-folders (none are created by
    the app) and anything that cannot be removed are left alone.
    """
    removed = 0
    freed = 0
    try:
        with os.scandir(path) as it:
            entries = list(it)
    except OSError:
        return 0, 0
    for entry in entries:
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            size = int(entry.stat(follow_symlinks=False).st_size)
            os.unlink(entry.path)
            removed += 1
            freed += size
        except OSError:
            continue
    return removed, freed


def prune_thumb_cache(
    path: str | os.PathLike,
    *,
    max_bytes: int = 0,
    max_age_days: int = 0,
    now: float | None = None,
) -> tuple[int, int]:
    """Remove cached thumbnails by age and/or least-recently-used order.

    * ``max_age_days > 0``: drop entries whose mtime (last use) is older.
    * ``max_bytes > 0``: if the remaining cache is still larger, drop the
      oldest-used entries until the total fits the limit.
    Returns ``(removed_files, freed_bytes)``.
    """
    now = time.time() if now is None else now
    entries: list[list] = []
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    st = entry.stat(follow_symlinks=False)
                    entries.append([entry.path, int(st.st_size), float(st.st_mtime), False])
                except OSError:
                    continue
    except OSError:
        return 0, 0

    removed = 0
    freed = 0

    def drop(rec) -> None:
        nonlocal removed, freed
        try:
            os.unlink(rec[0])
            removed += 1
            freed += rec[1]
            rec[3] = True
        except OSError:
            pass

    if max_age_days > 0:
        cutoff = now - max_age_days * 86400
        for rec in entries:
            if rec[2] < cutoff:
                drop(rec)

    if max_bytes > 0:
        live = [rec for rec in entries if not rec[3]]
        total = sum(rec[1] for rec in live)
        if total > max_bytes:
            live.sort(key=lambda rec: (rec[2], rec[0]))
            for rec in live:
                if total <= max_bytes:
                    break
                drop(rec)
                total -= rec[1]
    return removed, freed


def prune_logs(
    path: str | os.PathLike,
    *,
    keep_days: int = 0,
    now: float | None = None,
) -> tuple[int, int]:
    """Delete ``run-*.json`` / ``source-*.json`` logs older than *keep_days*.

    The newest run log is always kept so "Undo last run" keeps working even if
    it is older than the retention window. Other files are never touched.
    """
    if keep_days <= 0:
        return 0, 0
    now = time.time() if now is None else now
    cutoff = now - keep_days * 86400
    logs: list[tuple[str, int, float, bool]] = []
    newest_run_path: str | None = None
    newest_run_mtime: float | None = None
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    name = entry.name.lower()
                    if not name.endswith(".json") or not name.startswith(LOG_PREFIXES):
                        continue
                    st = entry.stat(follow_symlinks=False)
                    is_run = name.startswith("run-")
                    logs.append((entry.path, int(st.st_size), float(st.st_mtime), is_run))
                    if is_run and (newest_run_mtime is None or st.st_mtime > newest_run_mtime):
                        newest_run_mtime = float(st.st_mtime)
                        newest_run_path = entry.path
                except OSError:
                    continue
    except OSError:
        return 0, 0

    removed = 0
    freed = 0
    for file_path, size, mtime, _is_run in logs:
        if file_path == newest_run_path or mtime >= cutoff:
            continue
        try:
            os.unlink(file_path)
            removed += 1
            freed += size
        except OSError:
            continue
    return removed, freed


def run_maintenance(
    cfg: Config,
    *,
    thumbs_path: str | os.PathLike | None = None,
    logs_path: str | os.PathLike | None = None,
    now: float | None = None,
) -> MaintenanceResult:
    """Apply the cache/log limits from *cfg* (called at startup / after saving settings)."""
    result = MaintenanceResult()
    try:
        t_path = Path(thumbs_path) if thumbs_path is not None else thumbs_dir()
        r_path = Path(logs_path) if logs_path is not None else logs_dir()
    except OSError:
        return result
    removed, freed = prune_thumb_cache(
        t_path,
        max_bytes=max(0, int(cfg.thumb_cache_limit_mb)) * 1_000_000,
        max_age_days=max(0, int(cfg.thumb_cache_days)),
        now=now,
    )
    result.thumbs_removed, result.thumbs_freed = removed, freed
    removed, freed = prune_logs(r_path, keep_days=max(0, int(cfg.log_keep_days)), now=now)
    result.logs_removed, result.logs_freed = removed, freed
    return result
