"""Standalone duplicate-file report.

Two modes:
* ``exact``   - byte-identical files grouped by size + SHA-256 (all file types).
* ``similar`` - visually identical photos (re-encoded, resized copies): decoded
  images are fingerprinted with a perceptual dHash and verified with a low-res
  pixel comparison; aspect ratio must match closely.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .filters import FilterRules
from .scanner import IMAGE_EXTENSIONS

_HASH_CHUNK = 1024 * 1024
_WIN_ATTR_HIDDEN = 0x2
_WIN_ATTR_SYSTEM = 0x4
_WIN_ATTR_REPARSE_POINT = 0x400

# Image formats Pillow can read for the "similar photos" comparison.
_SIMILAR_EXTENSIONS = set(IMAGE_EXTENSIONS) | {".bmp", ".tif", ".tiff"}

# "Similar photos" thresholds (strict on purpose: recompressed / resized copies).
_SIMILAR_MAX_DHASH = 6  # bits differing out of 64
_SIMILAR_MAX_MAD = 10.0  # mean abs difference of 16x16 RGB fingerprints (0..255)
_SIMILAR_ASPECT_TOL = 0.03  # relative difference of width/height allowed
_FP_SIDE = 16  # RGB fingerprint size used for verification (16x16 = 768 values)

# phase: "walk" | "hash" | "done"; label is a folder/file path
ProgressCb = Callable[[str, int, int, str], None]


@dataclass
class DuplicateGroup:
    sha256: str = ""
    size: int = 0
    files: list[Path] = field(default_factory=list)
    kind: str = "exact"  # "exact" | "similar"
    similarity: int = 0  # max dHash distance in the group (similar mode)
    extra_bytes: int | None = None  # similar mode: bytes of all but the kept file

    @property
    def wasted_bytes(self) -> int:
        if self.extra_bytes is not None:
            return self.extra_bytes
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
    mode: str = "exact"  # "exact" | "similar"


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


# --------------------------------------------------------------------------- exact mode
def _find_exact(
    files: list[tuple[Path, int]],
    report: DuplicateReport,
    cancel_event: threading.Event | None,
    progress: ProgressCb | None,
) -> DuplicateReport:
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
            groups.append(
                DuplicateGroup(sha256=digest, size=size, files=list(paths), kind="exact")
            )
    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size, str(g.files[0]).casefold()))
    report.groups = groups
    report.duplicates = sum(len(g.files) - 1 for g in groups)
    report.wasted_bytes = sum(g.wasted_bytes for g in groups)
    return report


# --------------------------------------------------------------------------- similar photos
@dataclass
class _Fingerprint:
    path: Path
    size: int
    width: int
    height: int  # dimensions as displayed (after EXIF orientation)
    ratio: float  # width / height (>= 1 for landscape)
    dhash: int
    rgb: tuple[int, ...]  # _FP_SIDE x _FP_SIDE RGB values (0..255)
    bucket: int  # coarse aspect bucket


def _fingerprint_image(path: Path, size: int) -> _Fingerprint | None:
    """Decode *path* small and build a perceptual hash + verification vector."""
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0:
                return None
            try:
                orientation = int(opened.getexif().get(274, 1) or 1)
            except Exception:
                orientation = 1
            if orientation in (5, 6, 7, 8):
                width, height = height, width
            try:
                # JPEG only: let the decoder scale down while decoding (fast).
                opened.draft("RGB", (_FP_SIDE * 4, _FP_SIDE * 4))
            except Exception:
                pass
            img = ImageOps.exif_transpose(opened) if orientation != 1 else opened
            if img.mode != "RGB":
                img = img.convert("RGB")
            # dHash 8x8 from a 9x8 grayscale downsample
            small = img.resize((9, 8), Image.Resampling.LANCZOS).convert("L")
            pixels = list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())
            bits = 0
            for y in range(8):
                row = y * 9
                for x in range(8):
                    left = pixels[row + x]
                    right = pixels[row + x + 1]
                    bits = (bits << 1) | (1 if left > right else 0)
            fp_img = img.resize((_FP_SIDE, _FP_SIDE), Image.Resampling.LANCZOS)
            rgb = tuple(fp_img.get_flattened_data() if hasattr(fp_img, "get_flattened_data") else fp_img.getdata())
            # flatten RGB tuples
            if rgb and isinstance(rgb[0], tuple):
                flat: list[int] = []
                for px in rgb:
                    flat.extend(px[:3])
                rgb_t = tuple(flat)
            else:
                rgb_t = tuple(rgb)
            if not rgb_t:
                return None
            ratio = max(width, height) / float(min(width, height))
            return _Fingerprint(
                path=path,
                size=size,
                width=width,
                height=height,
                ratio=ratio,
                dhash=bits,
                rgb=rgb_t,
                bucket=int(round(ratio * 20)),
            )
    except Exception:
        return None


def _looks_same(a: _Fingerprint, b: _Fingerprint) -> bool:
    if abs(a.ratio - b.ratio) > _SIMILAR_ASPECT_TOL * max(a.ratio, b.ratio):
        return False
    if (a.dhash ^ b.dhash).bit_count() > _SIMILAR_MAX_DHASH:
        return False
    # mean absolute difference of the 16x16 RGB fingerprints
    total = 0
    ra, rb = a.rgb, b.rgb
    for i in range(len(ra)):
        total += abs(ra[i] - rb[i])
    mad = total / float(len(ra))
    return mad <= _SIMILAR_MAX_MAD


def _find_similar(
    files: list[tuple[Path, int]],
    report: DuplicateReport,
    cancel_event: threading.Event | None,
    progress: ProgressCb | None,
) -> DuplicateReport:
    images = [(p, s) for p, s in files if p.suffix.lower() in _SIMILAR_EXTENSIONS]
    report.candidate_files = len(images)
    prints: list[_Fingerprint] = []
    for i, (path, size) in enumerate(images):
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            report.groups = []
            return report
        if progress is not None:
            progress("hash", i, len(images), str(path))
        fp = _fingerprint_image(path, size)
        if fp is not None:
            prints.append(fp)
    if progress is not None:
        progress("hash", len(images), len(images), "")
    if cancel_event is not None and cancel_event.is_set():
        report.cancelled = True
        report.groups = []
        return report

    # Union-find over fingerprints; compare only within neighbouring aspect buckets.
    n = len(prints)
    parent = list(range(n))
    members: dict[int, list[int]] = {i: [i] for i in range(n)}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> int:
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        if len(members[ra]) < len(members[rb]):
            ra, rb = rb, ra
        parent[rb] = ra
        members[ra].extend(members.pop(rb))
        return ra

    by_bucket: dict[int, list[int]] = defaultdict(list)
    for i, fp in enumerate(prints):
        if cancel_event is not None and cancel_event.is_set():
            report.cancelled = True
            report.groups = []
            return report
        root = find(i)
        for key in (fp.bucket - 1, fp.bucket, fp.bucket + 1):
            for j in by_bucket.get(key, ()):
                if cancel_event is not None and cancel_event.is_set():
                    report.cancelled = True
                    report.groups = []
                    return report
                rj = find(j)
                if rj == root:
                    continue
                rep_j = prints[members[rj][0]]
                if _looks_same(fp, rep_j):
                    root = union(i, j)
        by_bucket[fp.bucket].append(i)

    groups: list[DuplicateGroup] = []
    for member_ids in members.values():
        if len(member_ids) < 2:
            continue
        fps = [prints[i] for i in member_ids]
        # Best copy first: highest resolution, then largest file, then name.
        fps.sort(key=lambda fp: (-(fp.width * fp.height), -fp.size, str(fp.path).casefold()))
        max_dist = 0
        for i in range(len(fps)):
            for j in range(i + 1, len(fps)):
                dist = (fps[i].dhash ^ fps[j].dhash).bit_count()
                if dist > max_dist:
                    max_dist = dist
        sizes = [fp.size for fp in fps]
        groups.append(
            DuplicateGroup(
                sha256="",
                size=sizes[0],
                files=[fp.path for fp in fps],
                kind="similar",
                similarity=max_dist,
                extra_bytes=sum(sizes[1:]),
            )
        )
    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size, str(g.files[0]).casefold()))
    report.groups = groups
    report.duplicates = sum(len(g.files) - 1 for g in groups)
    report.wasted_bytes = sum(g.wasted_bytes for g in groups)
    return report


def find_duplicates(
    root: str | os.PathLike,
    rules: FilterRules | None = None,
    *,
    mode: str = "exact",
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> DuplicateReport:
    """Scan *root* recursively and group duplicates.

    ``mode="exact"`` (default) groups byte-identical files by size + SHA-256
    (hard exclusions and *rules* apply; zero-byte files are ignored).
    ``mode="similar"`` groups visually identical photos (re-encoded or resized
    copies, same aspect ratio) using a perceptual hash + pixel verification.
    """
    mode = "similar" if mode == "similar" else "exact"
    root_str = os.path.abspath(str(root))
    report = DuplicateReport(root=root_str, mode=mode)
    files = _walk_files(root_str, rules, cancel_event, report.errors, progress)
    if files is None:
        report.cancelled = True
        return report
    report.files_seen = len(files)
    if mode == "similar":
        _find_similar(files, report, cancel_event, progress)
    else:
        _find_exact(files, report, cancel_event, progress)
    if progress is not None:
        progress("done", report.files_seen, report.files_seen, "")
    return report
