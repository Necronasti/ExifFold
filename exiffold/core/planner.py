"""Turn scanned items into a copy plan (target folders, ordering, counts)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

from .config import Config, NO_DATE_FOLDER, SORT_ORDERS, is_valid_folder_name
from .models import DECISION_SKIP, KIND_IMAGE, KIND_VIDEO, MediaItem

# iPhone Live Photos: an image + a .MOV with the same stem in the same folder.
LIVE_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif"}
LIVE_VIDEO_EXTENSIONS = {".mov"}

_MAX_OVERRIDE_DEPTH = 12
_MAX_OVERRIDE_LENGTH = 240


@dataclass(frozen=True)
class EventRule:
    name: str
    start: date
    end: date

    def matches(self, day: date) -> bool:
        return self.start <= day <= self.end


def parse_events(raw: list[dict] | None) -> list[EventRule]:
    """Compile config event entries; invalid/duplicate entries are ignored."""
    rules: list[EventRule] = []
    seen: set[str] = set()
    for entry in raw or []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        start = entry.get("start")
        end = entry.get("end")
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
        rules.append(EventRule(name, start_date, end_date))
    return rules


def validate_event(name: str, start: str, end: str) -> dict:
    """Validate one user-entered event; returns cleaned dict or raises ValueError."""
    name = (name or "").strip()
    if not is_valid_folder_name(name) or name.casefold() == NO_DATE_FOLDER.casefold():
        raise ValueError("invalid name")
    try:
        start_date = date.fromisoformat((start or "").strip())
        end_date = date.fromisoformat((end or "").strip())
    except ValueError as exc:
        raise ValueError("invalid date") from exc
    if start_date > end_date:
        raise ValueError("start after end")
    return {"name": name, "start": start_date.isoformat(), "end": end_date.isoformat()}


def normalize_target_override(raw: str) -> str:
    """Validate/normalize a relative target folder entered by the user.

    Accepts ``/`` or ``\\`` separators, e.g. ``2024/07/Vacation`` -> ``2024\\07\\Vacation``.
    Raises ValueError for empty, absolute, parent-relative or invalid names.
    """
    if not isinstance(raw, str):
        raise ValueError("empty")
    text = raw.strip().replace("/", "\\").strip("\\")
    if not text:
        raise ValueError("empty")
    parts: list[str] = []
    for part in text.split("\\"):
        part = part.strip()
        if not is_valid_folder_name(part):
            raise ValueError(f"invalid folder name: {part!r}")
        parts.append(part)
    if len(parts) > _MAX_OVERRIDE_DEPTH or len("\\".join(parts)) > _MAX_OVERRIDE_LENGTH:
        raise ValueError("path too long")
    return "\\".join(parts)


def _event_folder(day: date, events: list[EventRule] | None) -> str | None:
    for rule in events or ():
        if rule.matches(day):
            return rule.name
    return None


def date_folder(
    when,
    *,
    day_folders: bool,
    events: list[EventRule] | None = None,
    no_date_folder: str = NO_DATE_FOLDER,
) -> str:
    """Folder for a date: event name if matched, else YYYY\\MM(\\DD), or _no-date."""
    if when is None:
        return no_date_folder
    event_name = _event_folder(when.date() if hasattr(when, "date") else when, events)
    if event_name:
        return event_name
    parts = [f"{when.year:04d}", f"{when.month:02d}"]
    if day_folders:
        parts.append(f"{when.day:02d}")
    return "\\".join(parts)


def compute_target_rel(
    item: MediaItem,
    *,
    day_folders: bool,
    video_folder: str,
    no_date_folder: str = NO_DATE_FOLDER,
    events: list[EventRule] | None = None,
    apply_video_folder: bool = True,
) -> str:
    """Relative target folder for an item, e.g. ``2024\\07``, ``Vacation\\vid``.

    Precedence: explicit per-item override -> event folder (by date) ->
    date folder (YYYY\\MM[\\DD]) or _no-date; videos get the ``vid`` subfolder
    unless ``apply_video_folder`` is False (used for paired Live Photos).
    """
    if item.target_override:
        return item.target_override
    parts = [date_folder(item.date, day_folders=day_folders, events=events, no_date_folder=no_date_folder)]
    if item.kind == KIND_VIDEO and apply_video_folder:
        parts.append(video_folder)
    return "\\".join(parts)


def build_plan(items: list[MediaItem], cfg: Config) -> list[MediaItem]:
    """Return planned items sorted by target folder, then file name."""
    planned = [it for it in items if cfg.include_videos or it.kind != KIND_VIDEO]
    events = parse_events(cfg.events)

    for it in planned:
        it.live_partner = ""
        it.target_rel = compute_target_rel(
            it,
            day_folders=cfg.day_folders,
            video_folder=cfg.video_folder,
            events=events,
        )

    if cfg.pair_live_photos:
        groups: dict[str, dict[str, MediaItem]] = {}
        for it in planned:
            ext = it.source.suffix.lower()
            if it.kind == KIND_IMAGE and ext in LIVE_IMAGE_EXTENSIONS:
                role = "image"
            elif it.kind == KIND_VIDEO and ext in LIVE_VIDEO_EXTENSIONS:
                role = "movie"
            else:
                continue
            base = os.path.dirname(it.rel_source).casefold() + "|" + it.source.stem.casefold()
            groups.setdefault(base, {})[role] = it
        for group in groups.values():
            image = group.get("image")
            movie = group.get("movie")
            if image is None or movie is None:
                continue
            # The pair stays together, anchored on the image's date (no vid/ subfolder).
            pair_target = compute_target_rel(
                image,
                day_folders=cfg.day_folders,
                video_folder=cfg.video_folder,
                events=events,
            )
            if not image.target_override and movie.target_override:
                pair_target = movie.target_override
            image.target_rel = pair_target
            movie.target_rel = pair_target
            image.live_partner = movie.key
            movie.live_partner = image.key

    planned.sort(
        key=lambda it: (
            it.target_rel.casefold(),
            it.source.name.casefold(),
            it.rel_source.casefold(),
        )
    )
    return planned


def summarize(items: list[MediaItem]) -> dict[str, int]:
    """Counts used by the summary line, chips and tree."""
    counts = {
        "total": len(items),
        "included": 0,
        "included_photos": 0,
        "included_videos": 0,
        "review": 0,
        "skipped": 0,
        "nodate": 0,
    }
    for it in items:
        if it.included:
            counts["included"] += 1
            if it.kind == KIND_VIDEO:
                counts["included_videos"] += 1
            else:
                counts["included_photos"] += 1
        elif it.is_review:
            counts["review"] += 1
        else:
            counts["skipped"] += 1
        if it.date is None:
            counts["nodate"] += 1
    return counts


def filter_by_bucket(items: list[MediaItem], bucket: str) -> list[MediaItem]:
    """Filter planned items by a review-grid bucket key."""
    if bucket == "included":
        return [it for it in items if it.included]
    if bucket == "review":
        return [it for it in items if it.is_review]
    if bucket == "nodate":
        return [it for it in items if it.date is None]
    if bucket == "skipped":
        return [it for it in items if it.decision == DECISION_SKIP]
    return list(items)


def _date_number(dt) -> int:
    """Sortable integer for a naive datetime (works for pre-1970 dates on Windows)."""
    return dt.toordinal() * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second


def sort_items(items: list[MediaItem], order: str = "folder_name") -> list[MediaItem]:
    """Return a new, view-only sorted list for the review grid.

    Never changes the plan, target folders or the tree; missing dates always
    sort to the end. Ties fall back to file name and relative source path.
    """

    def tie(it: MediaItem) -> tuple:
        return (it.source.name.casefold(), it.rel_source.casefold())

    def by_date(it: MediaItem, newest_first: bool) -> tuple:
        if it.date is None:
            return (1, 0)
        number = _date_number(it.date)
        return (0, -number if newest_first else number)

    def by_modified(it: MediaItem, newest_first: bool) -> tuple:
        number = int(it.mtime_ns or 0)
        return (0, -number if newest_first else number)

    reverse = False
    if order == "name_asc":
        key = lambda it: tie(it)  # noqa: E731
    elif order == "name_desc":
        key = lambda it: tie(it)  # noqa: E731
        reverse = True
    elif order == "date_asc":
        key = lambda it: (by_date(it, False), *tie(it))  # noqa: E731
    elif order == "date_desc":
        key = lambda it: (by_date(it, True), *tie(it))  # noqa: E731
    elif order == "modified_asc":
        key = lambda it: (by_modified(it, False), *tie(it))  # noqa: E731
    elif order == "modified_desc":
        key = lambda it: (by_modified(it, True), *tie(it))  # noqa: E731
    elif order == "size_asc":
        key = lambda it: (it.size, *tie(it))  # noqa: E731
    elif order == "size_desc":
        key = lambda it: (-it.size, *tie(it))  # noqa: E731
    elif order == "type":
        key = lambda it: (0 if it.kind == KIND_IMAGE else 1, *tie(it))  # noqa: E731
    else:  # "folder_name" (default): target folder, then name
        key = lambda it: (it.target_rel.casefold(), *tie(it))  # noqa: E731
    return sorted(items, key=key, reverse=reverse)
