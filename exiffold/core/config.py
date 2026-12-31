"""Application configuration and data locations."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field, fields, replace
from datetime import date
from pathlib import Path

APP_DIR_NAME = "ExifFold"
LEGACY_APP_DIR_NAME = "photosort"
NO_DATE_FOLDER = "_no-date"
DEFAULT_MIN_BYTES = 15_000
DEFAULT_MIN_LONG_EDGE = 300
# Automatic cleanup defaults (0 disables the respective limit).
DEFAULT_THUMB_CACHE_LIMIT_MB = 300  # keep thumbnail cache under this (LRU)
DEFAULT_THUMB_CACHE_DAYS = 180  # forget thumbnails unused for this many days
DEFAULT_LOG_KEEP_DAYS = 90  # delete run/source logs older than this

DEFAULT_EXCLUDED_FOLDERS: list[str] = [
    "$RECYCLE.BIN",
    "System Volume Information",
    "AppData",
    "Windows",
    "Program Files",
    "Program Files (x86)",
    "ProgramData",
    "node_modules",
    ".git",
    ".svn",
    ".hg",
    ".thumbnails",
    "@eaDir",
    "__MACOSX",
    ".trash",
    ".trashes",
    "cache",
    "cache2",
    "icons",
    "themes",
    "thumbs",
    "thumbnails",
]

DEFAULT_EXCLUDED_FILE_PATTERNS: list[str] = [
    "Thumbs.db",
    "desktop.ini",
    ".DS_Store",
    "._*",
    ".trashed-*",
    ".pending-*",
    "~$*",
]

DEFAULT_ICON_NAME_PATTERNS: list[str] = [
    "thumb*",
    "*_thumb.*",
    "*-thumb.*",
    "sprite*",
    "favicon*",
    "icon-*",
    "icon_*",
    "logo*",
    "banner*",
    "placeholder*",
    "avatar*",
]

DEFAULT_SOFTWARE_FOLDERS: list[str] = [
    "assets",
    "resources",
    "res",
    "static",
    "dist",
    "build",
    "site-packages",
    "lib",
    "share",
    "www",
    "htdocs",
]

# Folder names that are persisted as options must be safe single path segments.
INVALID_FOLDER_CHARS = set('<>:"/\\|?*')

# UI options validated on load.
THEME_MODES = ("light", "dark", "system")
THUMB_SIZES = (72, 96, 128, 176, 240)
DEFAULT_THUMB_SIZE = 128
SORT_ORDERS = (
    "folder_name",
    "name_asc",
    "name_desc",
    "date_asc",
    "date_desc",
    "modified_asc",
    "modified_desc",
    "size_asc",
    "size_desc",
    "type",
)
DEFAULT_SORT_ORDER = "folder_name"


def _migrate_legacy_data_dir(base: Path, local_appdata: str) -> None:
    """Move data from the old working-title folder (``photosort``) once, if present."""
    if base.exists():
        return
    legacy = Path(local_appdata) / LEGACY_APP_DIR_NAME
    if not legacy.is_dir():
        return
    try:
        legacy.rename(base)
    except OSError:
        try:
            shutil.copytree(legacy, base)
        except OSError:
            pass


def _app_base_dir() -> Path:
    """Folder next to the running exe (frozen) or the project root (source run)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def portable_data_dir(base_dir: str | os.PathLike | None = None) -> Path | None:
    """Portable mode: if a ``portable.txt`` marker sits next to the exe, store
    config/logs/thumbnails in ``ExifFoldData`` beside it instead of LOCALAPPDATA.

    ``EXIFFOLD_PORTABLE=1`` forces portable mode even without the marker.
    Returns the data directory or None when not in portable mode.
    """
    base = Path(base_dir) if base_dir is not None else _app_base_dir()
    forced = os.environ.get("EXIFFOLD_PORTABLE", "").strip().lower() in ("1", "true", "yes")
    if forced or (base / "portable.txt").is_file():
        return base / f"{APP_DIR_NAME}Data"
    return None


def data_dir() -> Path:
    """Writable data directory (config, logs, thumbnail cache).

    Order: EXIFFOLD_DATA_DIR override -> portable folder next to the exe
    (portable.zip ships a ``portable.txt`` marker) -> %LOCALAPPDATA%\\ExifFold.
    """
    override = os.environ.get("EXIFFOLD_DATA_DIR")
    if override:
        base = Path(override)
    else:
        portable = portable_data_dir()
        if portable is not None:
            base = portable
        else:
            local = os.environ.get("LOCALAPPDATA")
            if local:
                base = Path(local) / APP_DIR_NAME
                _migrate_legacy_data_dir(base, local)
            else:
                base = Path.home() / f".{APP_DIR_NAME}"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return data_dir() / "config.json"


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def thumbs_dir() -> Path:
    p = data_dir() / "thumbs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def locales_dir() -> Path:
    """Directory containing locale JSON files (works frozen with PyInstaller too)."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidate = Path(bundle) / "exiffold" / "locales"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent / "locales"


def assets_dir() -> Path:
    """Directory with bundled assets such as the application icon."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidate = Path(bundle) / "assets"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent.parent / "assets"


def icon_ico_path() -> Path:
    return assets_dir() / "icons" / "exiffold.ico"


def icon_png_path() -> Path:
    return assets_dir() / "icons" / "exiffold-256.png"


def is_valid_folder_name(name: str) -> bool:
    """True if *name* is a safe single folder name (not a path, not reserved)."""
    if not name or name != name.strip():
        return False
    if name in (".", ".."):
        return False
    if len(name) > 80:
        return False
    if name.endswith(".") or name.endswith(" "):
        return False
    if any(ch in INVALID_FOLDER_CHARS or ord(ch) < 32 for ch in name):
        return False
    return True


def _clean_list(value) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("expected a list")
    out: list[str] = []
    for entry in value:
        if isinstance(entry, str):
            s = entry.strip()
            if s and s not in out:
                out.append(s)
    return out


def _clean_events(value) -> list[dict]:
    """Validate event rules: [{"name": str, "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}]."""
    if not isinstance(value, list):
        raise ValueError("expected a list")
    out: list[dict] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            continue
        name, start, end = entry.get("name"), entry.get("start"), entry.get("end")
        if not all(isinstance(x, str) for x in (name, start, end)):
            continue
        name = name.strip()
        if not is_valid_folder_name(name) or name.casefold() == NO_DATE_FOLDER.casefold():
            continue
        try:
            start_date = date.fromisoformat(start)
            end_date = date.fromisoformat(end)
        except ValueError:
            continue
        if start_date > end_date:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": name, "start": start_date.isoformat(), "end": end_date.isoformat()})
    return out


@dataclass
class Config:
    language: str = "en"
    include_videos: bool = True
    day_folders: bool = False
    pair_live_photos: bool = True
    allow_permanent_delete: bool = False
    theme: str = "light"  # light | dark | system (follow Windows)
    thumb_size: int = DEFAULT_THUMB_SIZE  # grid thumbnail box in pixels
    sort_order: str = DEFAULT_SORT_ORDER
    thumb_cache_limit_mb: int = DEFAULT_THUMB_CACHE_LIMIT_MB  # 0 = unlimited
    thumb_cache_days: int = DEFAULT_THUMB_CACHE_DAYS  # remove unused after; 0 = never
    log_keep_days: int = DEFAULT_LOG_KEEP_DAYS  # delete logs older than; 0 = keep all
    mode: str = "copy"  # copy | move | hardlink
    video_folder: str = "vid"
    events: list[dict] = field(default_factory=list)  # [{"name","start","end"}]
    min_bytes: int = DEFAULT_MIN_BYTES
    min_long_edge: int = DEFAULT_MIN_LONG_EDGE
    excluded_folders: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDED_FOLDERS))
    excluded_file_patterns: list[str] = field(
        default_factory=lambda: list(DEFAULT_EXCLUDED_FILE_PATTERNS)
    )
    icon_name_patterns: list[str] = field(default_factory=lambda: list(DEFAULT_ICON_NAME_PATTERNS))
    software_folders: list[str] = field(default_factory=lambda: list(DEFAULT_SOFTWARE_FOLDERS))
    last_source: str = ""
    last_destination: str = ""

    def copy(self) -> "Config":
        return replace(
            self,
            events=[dict(e) for e in self.events],
            excluded_folders=list(self.excluded_folders),
            excluded_file_patterns=list(self.excluded_file_patterns),
            icon_name_patterns=list(self.icon_name_patterns),
            software_folders=list(self.software_folders),
        )

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        """Load config; unknown/invalid entries fall back to defaults."""
        cfg = cls()
        target = Path(path) if path else config_path()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cfg
        if not isinstance(raw, dict):
            return cfg
        for f in fields(cls):
            if f.name not in raw:
                continue
            value = raw[f.name]
            default = getattr(cfg, f.name)
            try:
                if f.name == "events":
                    setattr(cfg, "events", _clean_events(value))
                elif isinstance(default, bool):
                    if isinstance(value, bool):
                        setattr(cfg, f.name, value)
                elif isinstance(default, int):
                    if isinstance(value, int) and not isinstance(value, bool):
                        setattr(cfg, f.name, value)
                elif isinstance(default, list):
                    setattr(cfg, f.name, _clean_list(value))
                elif isinstance(default, str):
                    if isinstance(value, str):
                        setattr(cfg, f.name, value)
            except ValueError:
                pass
        if cfg.mode not in ("copy", "move", "hardlink"):
            cfg.mode = "copy"
        if not is_valid_folder_name(cfg.video_folder):
            cfg.video_folder = "vid"
        if cfg.theme not in THEME_MODES:
            cfg.theme = "light"
        if isinstance(cfg.thumb_size, bool) or cfg.thumb_size not in THUMB_SIZES:
            cfg.thumb_size = DEFAULT_THUMB_SIZE
        if cfg.sort_order not in SORT_ORDERS:
            cfg.sort_order = DEFAULT_SORT_ORDER
        for _name in (
            "min_bytes",
            "min_long_edge",
            "thumb_cache_limit_mb",
            "thumb_cache_days",
            "log_keep_days",
        ):
            if getattr(cfg, _name) < 0:
                setattr(cfg, _name, 0)
        return cfg

    def save(self, path: Path | None = None) -> None:
        target = Path(path) if path else config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)
