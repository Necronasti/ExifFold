"""Shared data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

KIND_IMAGE = "image"
KIND_VIDEO = "video"

# What to do with each included file.
MODE_COPY = "copy"
MODE_MOVE = "move"
MODE_HARDLINK = "hardlink"
MODES = (MODE_COPY, MODE_MOVE, MODE_HARDLINK)
# Item status recorded in the run log for a successfully placed file.
SUCCESS_STATUS = {
    MODE_COPY: "copied",
    MODE_MOVE: "moved",
    MODE_HARDLINK: "linked",
}
SUCCESS_STATUSES = tuple(SUCCESS_STATUS.values())

# Where a file's date came from.
DATE_EXIF = "exif"
DATE_VIDEO_META = "video_meta"
DATE_FILE_MODIFIED = "file_modified"
DATE_NONE = "none"

# Heuristic "junk / needs review" flags.
FLAG_TINY = "tiny"
FLAG_ALPHA = "alpha"
FLAG_ICON_NAME = "icon_name"
FLAG_SOFTWARE_PATH = "software_path"
FLAG_UNREADABLE = "unreadable"

# User decisions (None = automatic: flagged files are excluded, others included).
DECISION_INCLUDE = "include"
DECISION_SKIP = "skip"


@dataclass
class MediaItem:
    """One image or video found by the scanner."""

    source: Path
    rel_source: str
    kind: str  # KIND_IMAGE | KIND_VIDEO
    size: int
    mtime_ns: int = 0
    width: int | None = None
    height: int | None = None
    date: datetime | None = None
    date_source: str = DATE_NONE
    flags: list[str] = field(default_factory=list)
    decision: str | None = None
    target_rel: str = ""
    target_override: str = ""  # user-chosen target folder (relative to destination)
    live_partner: str = ""  # key of the paired Live Photo file (image <-> MOV)

    @property
    def key(self) -> str:
        return str(self.source)

    @property
    def included(self) -> bool:
        """Whether this item will be copied (unless skipped/flagged by default)."""
        if self.decision == DECISION_INCLUDE:
            return True
        if self.decision == DECISION_SKIP:
            return False
        return not self.flags

    @property
    def is_review(self) -> bool:
        """Flagged by heuristics and still awaiting a decision (excluded by default)."""
        return bool(self.flags) and self.decision is None

    def toggle_decision(self) -> None:
        if self.included:
            self.decision = DECISION_SKIP
        else:
            self.decision = DECISION_INCLUDE


@dataclass
class ScanResult:
    root: str
    items: list[MediaItem] = field(default_factory=list)
    skipped_folders: list[dict] = field(default_factory=list)
    skipped_files: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
