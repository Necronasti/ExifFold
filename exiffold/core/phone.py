"""Import media from a phone / portable device via Windows Shell COM.

Windows exposes MTP devices (phones connected with "File Transfer") inside the
Shell namespace under "This PC" (CSIDL 17), not as drive letters.

Implementation notes (verified against a real Android phone):

* The ``FolderItem.Path`` of phone items is a *parsing name* like
  ``::{20D04FE0-...}\\\\?\\usb#vid_...#{...}\\SID-{...}`` which
  ``Shell.Application.NameSpace(path)`` cannot reopen.  Browsing therefore
  keeps live ``FolderItem`` objects and descends via ``item.GetFolder``.
* Nodes carry a *chain* of ``(index, name)`` pairs from This PC.  The worker
  thread replays that chain from a fresh ``Shell.Application`` (its own COM
  apartment) using only ``Items()``/``GetFolder``.
* Copying file-by-file via ``CopyHere`` is very slow on MTP (seconds of
  overhead per file).  Copying the selected folder in *one* ``CopyHere`` call
  is dramatically faster.  We copy the folder into a temporary subfolder of
  the staging folder, watch it for progress, then move the files into place
  locally (skipping files that already exist in staging).
* MTP often reports ``FolderItem.Size == 0``; completion is therefore detected
  by waiting for the expected number of files and a stable tree.

The phone is only read. The staging folder can then be used as the normal
ExifFold source folder.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

try:  # pragma: no cover - availability depends on the environment
    import comtypes
    import comtypes.client

    HAS_COMTYPES = True
except Exception:  # pragma: no cover
    comtypes = None
    HAS_COMTYPES = False

THIS_PC_CSIDL = 17
# FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR | FOF_NOERRORUI
COPY_FLAGS = 0x0004 | 0x0010 | 0x0200 | 0x0400

_INVALID_NAME_CHARS = set('<>:"/\\|?*')

Chain = tuple[tuple[int, str], ...]


class PhoneError(RuntimeError):
    """Raised when a Shell namespace operation fails."""


@dataclass
class ShellNode:
    name: str
    path: str = ""
    is_folder: bool = True
    is_filesystem: bool = False
    chain: Chain = ()
    item: object | None = field(default=None, repr=False, compare=False)


@dataclass
class PhoneCopyResult:
    status: str = "completed"  # completed | completed_with_errors | cancelled | failed
    staging: str = ""
    copied: int = 0
    skipped: int = 0
    errors: int = 0
    bytes_copied: int = 0
    files: list[str] = field(default_factory=list)
    error_messages: list[str] = field(default_factory=list)


@dataclass
class _FileEntry:
    orig_parts: tuple[str, ...]
    safe_parts: tuple[str, ...]
    orig_name: str
    safe_name: str
    item: object = field(repr=False, compare=False)


# phase: "walk" | "bulk" | "copy" | "done"
#   walk: label = folder name; bulk: done = files seen, total = expected files,
#   label = bytes seen (as decimal string); copy: label = file name
ProgressCb = Callable[[str, int, int, str], None]


def shell_available() -> bool:
    return HAS_COMTYPES


def create_shell():
    """Create a Shell.Application COM object for the *calling* thread."""
    if not HAS_COMTYPES:
        raise PhoneError("comtypes is not installed")
    comtypes.CoInitialize()
    try:
        return comtypes.client.CreateObject("Shell.Application")
    except Exception as exc:  # pragma: no cover
        raise PhoneError(f"Shell.Application unavailable: {exc}") from exc


def release_shell() -> None:
    if HAS_COMTYPES:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def _node_path(item) -> str:
    try:
        path = str(item.Path or "")
    except Exception:
        path = ""
    if not path:
        try:
            path = str(item.GetFolder.Self.Path or "")
        except Exception:
            path = ""
    return path


def _item_is_filesystem(item) -> bool:
    try:
        return bool(item.IsFileSystem)
    except Exception:
        return False


def _folder_children(folder, parent_chain: Chain) -> list[ShellNode]:
    """List folder children of a Folder object (folders only)."""
    try:
        items = folder.Items()
        count = int(items.Count)
    except Exception as exc:
        raise PhoneError(str(exc)) from exc
    nodes: list[ShellNode] = []
    for idx in range(count):
        try:
            item = items.Item(idx)
            if not bool(item.IsFolder):
                continue
            name = str(item.Name)
            nodes.append(
                ShellNode(
                    name=name,
                    path=_node_path(item),
                    is_folder=True,
                    is_filesystem=_item_is_filesystem(item),
                    chain=parent_chain + ((idx, name),),
                    item=item,
                )
            )
        except Exception:
            continue
    return nodes


def list_root_folders(shell, *, devices_only: bool = False) -> list[ShellNode]:
    """List the folders shown under This PC (phones, drives, ...).

    With *devices_only* only non-file-system entries (phones, cameras, MTP
    devices, portable players) are returned.
    """
    folder = shell.NameSpace(THIS_PC_CSIDL)
    if folder is None:
        raise PhoneError("cannot open This PC")
    nodes = _folder_children(folder, ())
    if devices_only:
        nodes = [n for n in nodes if not n.is_filesystem]
    return nodes


def list_child_folders(shell, parent: ShellNode) -> list[ShellNode]:
    """List sub-folders of *parent* using the live FolderItem (GetFolder)."""
    item = parent.item
    if item is None:
        if not parent.path:
            raise PhoneError("cannot open folder")
        if not HAS_COMTYPES:
            raise PhoneError("comtypes is not installed")
        folder = shell.NameSpace(parent.path)
        if folder is None:
            raise PhoneError(f"cannot open folder: {parent.name}")
        return _folder_children(folder, parent.chain)
    try:
        folder = item.GetFolder
    except Exception as exc:
        raise PhoneError(str(exc)) from exc
    if folder is None:
        raise PhoneError(f"cannot open folder: {parent.name}")
    return _folder_children(folder, parent.chain)


def list_shell_folders(shell, parse_path: str | None = None) -> list[ShellNode]:
    """Compatibility helper: list folders by a real file-system / parse path."""
    if parse_path is None:
        return list_root_folders(shell)
    folder = shell.NameSpace(parse_path)
    if folder is None:
        raise PhoneError(f"cannot open folder: {parse_path}")
    return _folder_children(folder, ())


def default_staging_folder(now: str | None = None) -> Path:
    """Suggested local staging folder, e.g. C:\\Users\\<you>\\PhoneInbox\\2026-12-27_1530."""
    stamp = now or time.strftime("%Y-%m-%d_%H%M%S")
    return Path.home() / "PhoneInbox" / stamp


def safe_component(name: str) -> str:
    """Make a folder/file name safe for the local staging file system."""
    cleaned = "".join("_" if (ch in _INVALID_NAME_CHARS or ord(ch) < 32) else ch for ch in name)
    cleaned = cleaned.strip().rstrip(".")
    if cleaned in ("", ".", ".."):
        cleaned = "_"
    return cleaned


def resolve_chain(shell, chain: Chain):
    """Replay a node chain from This PC using a fresh Shell.Application.

    Uses only Items()/GetFolder (never NameSpace on MTP parsing paths), so it
    works for phones, portable devices and normal drives alike.
    """
    folder = shell.NameSpace(THIS_PC_CSIDL)
    if folder is None:
        raise PhoneError("cannot open This PC")
    for idx, name in chain:
        try:
            items = folder.Items()
            count = int(items.Count)
        except Exception as exc:
            raise PhoneError(f"cannot read folder {name}: {exc}") from exc
        item = None
        if 0 <= idx < count:
            try:
                candidate = items.Item(idx)
                if bool(candidate.IsFolder) and str(candidate.Name) == name:
                    item = candidate
            except Exception:
                item = None
        if item is None:
            for j in range(count):
                try:
                    candidate = items.Item(j)
                    if bool(candidate.IsFolder) and str(candidate.Name) == name:
                        item = candidate
                        break
                except Exception:
                    continue
        if item is None:
            raise PhoneError(f"folder not found: {name}")
        try:
            folder = item.GetFolder
        except Exception as exc:
            raise PhoneError(f"cannot open folder {name}: {exc}") from exc
        if folder is None:
            raise PhoneError(f"cannot open folder: {name}")
    return folder


def _enumerate_files(
    folder,
    rel_parts: tuple[str, ...],
    out: list[_FileEntry],
    *,
    cancel_event: threading.Event | None,
    progress: ProgressCb | None,
    counter: list[int],
    depth: int = 0,
) -> None:
    """Collect all files below *folder* (recursively)."""
    if cancel_event is not None and cancel_event.is_set():
        return
    if depth > 32:
        return
    try:
        items = folder.Items()
        count = int(items.Count)
    except Exception as exc:
        raise PhoneError(f"cannot read folder: {exc}") from exc
    for i in range(count):
        if cancel_event is not None and cancel_event.is_set():
            return
        try:
            item = items.Item(i)
            name = str(item.Name)
            is_folder = bool(item.IsFolder)
        except Exception:
            continue
        if is_folder:
            counter[0] += 1
            if progress is not None and counter[0] % 10 == 0:
                progress("walk", counter[0], 0, name)
            try:
                sub = item.GetFolder
            except Exception:
                sub = None
            if sub is not None:
                _enumerate_files(
                    sub,
                    rel_parts + (name,),
                    out,
                    cancel_event=cancel_event,
                    progress=progress,
                    counter=counter,
                    depth=depth + 1,
                )
        else:
            safe_parts = tuple(safe_component(p) for p in rel_parts)
            out.append(
                _FileEntry(
                    orig_parts=rel_parts,
                    safe_parts=safe_parts,
                    orig_name=name,
                    safe_name=safe_component(name),
                    item=item,
                )
            )
            counter[0] += 1
            if progress is not None and counter[0] % 25 == 0:
                progress("walk", counter[0], 0, name)


def _tree_stats(root: Path) -> tuple[int, int]:
    """(file count, total bytes) below *root*; tolerant of files vanishing."""
    count = 0
    size = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                try:
                    size += os.path.getsize(os.path.join(dirpath, name))
                    count += 1
                except OSError:
                    pass
    except OSError:
        pass
    return count, size


def _watch_tree(
    root: Path,
    total_files: int,
    progress: ProgressCb | None,
    stop_event: threading.Event,
) -> None:
    """Report progress while a blocking CopyHere fills *root*."""
    last: tuple[int, int] | None = None
    while not stop_event.wait(0.35):
        count, size = _tree_stats(root)
        state = (count, size)
        if state != last:
            last = state
            if progress is not None:
                progress("bulk", count, total_files, str(size))


def _wait_for_tree(
    temp_base: Path,
    expected_files: int,
    *,
    stall_timeout: float = 10.0,
) -> None:
    """After CopyHere returned, wait until the copied tree is complete/stable.

    For MTP, CopyHere blocks until the transfer finishes (or the user cancels
    Windows' own "Copying..." dialog). If it returns with fewer files than
    expected and nothing changes for *stall_timeout*, report it promptly
    instead of waiting for a long timeout.
    """
    last: tuple[int, int] | None = None
    last_change = time.monotonic()
    stable = 0
    while True:
        count, size = _tree_stats(temp_base)
        state = (count, size)
        if state != last:
            last = state
            last_change = time.monotonic()
            stable = 0
        else:
            stable += 1
        if count >= expected_files and stable >= 2:
            return
        if time.monotonic() - last_change > stall_timeout:
            raise TimeoutError(
                f"the copy did not finish ({count} of {expected_files} files, {size} bytes seen). "
                'If you cancelled the Windows "Copying" dialog, click Copy to staging again.'
            )
        time.sleep(0.1)


def _finish(result: PhoneCopyResult, cancel_event: threading.Event | None) -> PhoneCopyResult:
    if result.status == "cancelled" or (cancel_event is not None and cancel_event.is_set()):
        result.status = "cancelled"
    elif result.errors:
        result.status = "completed_with_errors"
    else:
        result.status = "completed"
    return result


def _import_worker(
    resolve: Callable[[object], tuple[object, object]],
    staging_dir: str | os.PathLike,
    *,
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> PhoneCopyResult:
    """Bulk-copy one Shell folder into staging using a single CopyHere call.

    *resolve(shell)* returns ``(folder_object, source_folder_item)`` for the
    selected folder.
    """
    staging = Path(staging_dir)
    if not HAS_COMTYPES:
        return PhoneCopyResult(
            status="failed",
            staging=str(staging),
            errors=1,
            error_messages=["comtypes is not installed"],
        )
    result = PhoneCopyResult(staging=str(staging), status="completed")
    temp_base = staging / f".exiffold-import-{uuid.uuid4().hex[:10]}"
    stop_watch = threading.Event()
    watcher: threading.Thread | None = None
    comtypes.CoInitialize()
    try:
        shell = comtypes.client.CreateObject("Shell.Application")
        folder, source_item = resolve(shell)
        if source_item is None:
            raise PhoneError("cannot access the selected folder")
        source_name = str(source_item.Name)

        entries: list[_FileEntry] = []
        _enumerate_files(
            folder,
            (),
            entries,
            cancel_event=cancel_event,
            progress=progress,
            counter=[0],
        )
        if cancel_event is not None and cancel_event.is_set():
            result.status = "cancelled"
            return result
        if not entries:
            if progress is not None:
                progress("done", 0, 0, "")
            return result

        # Files already present in staging are skipped; if all exist, nothing to do.
        pending = 0
        for e in entries:
            if not (staging.joinpath(*e.safe_parts) / e.safe_name).exists():
                pending += 1
        if pending == 0:
            result.skipped = len(entries)
            if progress is not None:
                progress("done", len(entries), len(entries), "")
            return result

        # One bulk CopyHere of the folder into a temporary staging subfolder.
        staging.mkdir(parents=True, exist_ok=True)
        temp_base.mkdir(parents=True, exist_ok=True)
        temp_ns = shell.NameSpace(str(temp_base))
        if temp_ns is None:
            raise PhoneError(f"cannot open staging folder: {temp_base}")
        total = len(entries)
        if progress is not None:
            progress("bulk", 0, total, "0")
        watcher = threading.Thread(
            target=_watch_tree,
            args=(temp_base, total, progress, stop_watch),
            name="exiffold-phone-watch",
            daemon=True,
        )
        watcher.start()
        try:
            temp_ns.CopyHere(source_item, COPY_FLAGS)
        finally:
            stop_watch.set()
            watcher.join(timeout=2.0)
        _wait_for_tree(temp_base, total)

        if cancel_event is not None and cancel_event.is_set():
            result.status = "cancelled"
            if progress is not None:
                progress("done", 0, total, "")
            return result

        # Locate the folder created by CopyHere (normally temp_base/source_name).
        copied_root = temp_base / safe_component(source_name)
        if not copied_root.is_dir():
            candidates = [p for p in temp_base.iterdir() if p.is_dir()]
            if len(candidates) == 1:
                copied_root = candidates[0]
            else:
                exact = temp_base / source_name
                if exact.is_dir():
                    copied_root = exact
                else:
                    raise PhoneError(f"copied folder not found in {temp_base}")

        # Move files from the temp tree into their final staging locations.
        moved_bytes = 0
        for idx, entry in enumerate(entries):
            final_file = staging.joinpath(*entry.safe_parts) / entry.safe_name
            if final_file.exists():
                result.skipped += 1
                if progress is not None:
                    progress("copy", idx + 1, total, entry.orig_name)
                continue
            temp_file = copied_root.joinpath(*entry.orig_parts) / entry.orig_name
            if not temp_file.is_file():
                alt = copied_root.joinpath(*entry.safe_parts) / entry.safe_name
                if alt.is_file():
                    temp_file = alt
            try:
                if not temp_file.is_file():
                    raise FileNotFoundError(f"not found in temporary copy: {entry.orig_name}")
                final_file.parent.mkdir(parents=True, exist_ok=True)
                size = temp_file.stat().st_size
                os.replace(temp_file, final_file)
                result.copied += 1
                result.bytes_copied += size
                moved_bytes += size
                result.files.append(str(final_file))
            except Exception as exc:  # noqa: BLE001 - keep going with other files
                result.errors += 1
                label = "/".join(entry.safe_parts + (entry.safe_name,))
                result.error_messages.append(f"{label}: {type(exc).__name__}: {exc}")
            finally:
                if progress is not None:
                    progress("copy", idx + 1, total, entry.orig_name)
        result = _finish(result, cancel_event)
        if progress is not None:
            progress("done", len(entries), len(entries), "")
        return result
    except Exception as exc:  # noqa: BLE001
        result.errors += 1
        result.status = "failed"
        result.error_messages.append(f"{type(exc).__name__}: {exc}")
        if progress is not None:
            progress("done", 0, 0, "")
        return result
    finally:
        stop_watch.set()
        if watcher is not None and watcher.is_alive():
            watcher.join(timeout=1.0)
        shutil.rmtree(temp_base, ignore_errors=True)
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def import_chain(
    chain: Chain,
    staging_dir: str | os.PathLike,
    *,
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> PhoneCopyResult:
    """Copy every file below the folder identified by *chain* into *staging_dir*.

    Safe to call from a background thread: creates its own COM apartment and
    replays the chain via Items()/GetFolder (works for MTP phones).
    """
    chain = tuple(chain)
    if not chain:
        return PhoneCopyResult(
            status="failed",
            staging=str(staging_dir),
            errors=1,
            error_messages=["no folder selected"],
        )

    def resolve(shell):
        folder = resolve_chain(shell, chain)
        try:
            item = folder.Self
        except Exception as exc:
            raise PhoneError(f"cannot access the selected folder: {exc}") from exc
        if item is None:
            raise PhoneError("cannot access the selected folder")
        return folder, item

    return _import_worker(resolve, staging_dir, cancel_event=cancel_event, progress=progress)


def import_from_shell_folder(
    source_parse_path: str,
    staging_dir: str | os.PathLike,
    *,
    cancel_event: threading.Event | None = None,
    progress: ProgressCb | None = None,
) -> PhoneCopyResult:
    """Copy every file below a folder given by a file-system / parse path.

    Convenience for local folders and shell paths NameSpace can open; phone
    folders must use :func:`import_chain`.
    """
    if cancel_event is not None and cancel_event.is_set():
        return PhoneCopyResult(status="cancelled", staging=str(staging_dir))

    def resolve(shell):
        folder = shell.NameSpace(source_parse_path)
        if folder is None:
            raise PhoneError(f"cannot open folder: {source_parse_path}")
        item = None
        try:
            item = folder.Self  # Folder3 (e.g. from GetFolder) exposes Self
        except Exception:
            item = None
        if item is None:
            # NameSpace(path) returns a base Folder without Self; resolve via parent.
            norm = os.path.normpath(str(source_parse_path))
            parent, name = os.path.split(norm)
            if parent and name:
                try:
                    parent_folder = shell.NameSpace(parent)
                    if parent_folder is not None:
                        item = parent_folder.ParseName(name)
                except Exception:
                    item = None
        if item is None:
            raise PhoneError(f"cannot access folder: {source_parse_path}")
        return folder, item

    return _import_worker(resolve, staging_dir, cancel_event=cancel_event, progress=progress)
