"""Hard exclusions and heuristic flags for junk / software images."""

from __future__ import annotations

from fnmatch import fnmatchcase

from .config import Config
from .models import (
    FLAG_ALPHA,
    FLAG_ICON_NAME,
    FLAG_SOFTWARE_PATH,
    FLAG_TINY,
    FLAG_UNREADABLE,
)


class FilterRules:
    """Compiled view of the filter-related config values."""

    def __init__(self, cfg: Config):
        self.excluded_folders = {n.strip().casefold() for n in cfg.excluded_folders if n.strip()}
        self.excluded_file_patterns = [
            p.strip().casefold() for p in cfg.excluded_file_patterns if p.strip()
        ]
        self.icon_name_patterns = [
            p.strip().casefold() for p in cfg.icon_name_patterns if p.strip()
        ]
        self.software_folders = {n.strip().casefold() for n in cfg.software_folders if n.strip()}
        self.min_bytes = max(0, int(cfg.min_bytes))
        self.min_long_edge = max(0, int(cfg.min_long_edge))

    def is_excluded_folder(self, name: str) -> bool:
        return name.casefold() in self.excluded_folders

    def is_excluded_file(self, name: str) -> bool:
        lowered = name.casefold()
        return any(fnmatchcase(lowered, pat) for pat in self.excluded_file_patterns)

    def is_icon_like_name(self, name: str) -> bool:
        lowered = name.casefold()
        return any(fnmatchcase(lowered, pat) for pat in self.icon_name_patterns)

    def is_software_folder_path(self, rel_dir_parts: list[str] | tuple[str, ...]) -> bool:
        return any(part.casefold() in self.software_folders for part in rel_dir_parts)

    def flags_for_image(
        self,
        *,
        name: str,
        size: int,
        width: int | None,
        height: int | None,
        has_alpha: bool,
        has_camera: bool,
        rel_dir_parts: list[str] | tuple[str, ...],
        readable: bool = True,
    ) -> list[str]:
        flags: list[str] = []
        tiny_by_size = self.min_bytes > 0 and size < self.min_bytes
        tiny_by_dims = (
            self.min_long_edge > 0
            and width is not None
            and height is not None
            and max(width, height) < self.min_long_edge
        )
        if tiny_by_size or tiny_by_dims:
            flags.append(FLAG_TINY)
        if has_alpha:
            flags.append(FLAG_ALPHA)
        if self.is_icon_like_name(name):
            flags.append(FLAG_ICON_NAME)
        if not has_camera and self.is_software_folder_path(rel_dir_parts):
            flags.append(FLAG_SOFTWARE_PATH)
        if not readable:
            flags.append(FLAG_UNREADABLE)
        return flags

    def flags_for_video(self, *, size: int) -> list[str]:
        flags: list[str] = []
        if self.min_bytes > 0 and size < self.min_bytes:
            flags.append(FLAG_TINY)
        return flags
