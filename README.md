<div align="center">

<img src="assets/icons/exiffold-256.png" width="120" alt="ExifFold Organizer icon">

# ExifFold Organizer

**Sort messy photo and video folders into tidy `YYYY\MM\` folders by the date the picture was actually taken — with a full preview before anything is touched.**

[![Download](https://img.shields.io/badge/Download-v1.1.0-1a73e8?style=flat-square)](https://github.com/Necronasti/ExifFold/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-6e7781?style=flat-square)](#requirements)
[![Languages](https://img.shields.io/badge/Languages-7-8250df?style=flat-square)](#languages)

[Download](#download) · [Screenshots](#screenshots) · [Features](#what-it-does) · [How to use](#how-to-use) · [Build from source](#run-from-source)

</div>

![ExifFold Organizer main window](docs/screenshots/main.png)

ExifFold Organizer is a small, focused Windows tool that copies, moves or
hardlinks photos and videos from a messy folder into tidy `YYYY\MM\` folders,
based on the date the picture was actually taken. Inspired by the old
*Photos2Folders* utility: pick a source folder, preview exactly what will go
where, then copy, move, hardlink — or clean up the source without leaving the
app. Nothing else.

## Download

Get the latest build from the [**Releases page**](https://github.com/Necronasti/ExifFold/releases/latest):

| File | Best for | Notes |
|---|---|---|
| `ExifFold-1.1.0-Setup.exe` | **Most people** | Per-user installer, no admin prompt: Start Menu shortcut, optional desktop shortcut, uninstaller. |
| `ExifFold-1.1.0-portable.zip` | USB stick / trying it out | Unzip anywhere and run `ExifFold.exe`. Settings, logs and thumbnails stay in `ExifFoldData\` next to it. |
| `ExifFold.exe` | A single file | Same app as a standalone exe. Stores data in `%LOCALAPPDATA%\ExifFold\`. |

No Python or other software is needed. The exe is not code-signed yet, so
Windows SmartScreen may show a *"Windows protected your PC"* prompt the first
time — click *More info → Run anyway*.

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.

## Screenshots

| Light theme (default) | Dark theme (Settings -> General -> Theme) |
|---|---|
| ![Main window — light theme](docs/screenshots/main.png) | ![Main window — dark theme](docs/screenshots/dark.png) |

| Right-click a photo: info, copy/move, target override, source cleanup | Settings: language, theme, thumbnail size, Live Photo pairing, permanent delete (off by default) |
|---|---|
| ![Right-click menu](docs/screenshots/context-menu.png) | ![Settings dialog](docs/screenshots/settings.png) |

The **Sort ▾** button sits at the right end of the badge line above the grid;
**Find duplicates** has an *Exact duplicates* / *Similar photos* mode selector
(see *What it does* and *How to use* below).

## What it does

- Scans a source folder recursively for **JPG/JPEG/JFIF, PNG, WebP, HEIC/HEIF**
  and (optionally) **videos** (MP4, MOV, M4V, 3GP, AVI, MKV, WebM, WMV, MTS,
  M2TS, MPG, MPEG).
- Reads the date the photo was taken from **EXIF `DateTimeOriginal`**.
  - No EXIF date -> falls back to the **file modification date** and marks the
    item with a blue **file date** badge.
  - No usable date at all -> goes to **`_no-date\`** and gets a **no date** badge.
  - Videos: MP4/MOV/M4V/3GP creation time from the `mvhd` box (pure Python, no
    ffmpeg); other containers fall back to the file date.
- Layout: **`YYYY\MM\`** (e.g. `2024\07\`) with optional **day folders**
  (`YYYY\MM\DD\`).
- Videos are included by default and go to **`YYYY\MM\vid\`** (configurable
  folder name; `_no-date\vid\` when undated). Uncheck *Include videos* to skip
  them. With day folders enabled: `YYYY\MM\DD\vid\`.
- **Three modes** (combobox *Mode* on the main screen):
  - **Copy** (default) - source files are never modified.
  - **Move** - files are placed at the destination and removed from the source
    (asks for confirmation first). Same-volume moves are an atomic rename;
    cross-volume moves copy, verify and then delete the source.
  - **Hardlink** - creates hardlinks at the destination, sharing the data with
    the original (no extra disk space). Only works when source and destination
    are on the same volume; rejected upfront otherwise.
- **Undo last run** - reverses the last successful placement using its JSON
  log: copy -> removes the created destination files; move -> moves them back
  to their original paths; hardlink -> removes the destination link only.
  Files changed since the run (SHA-256 for copy/move, inode identity for
  hardlinks) or whose original path is occupied are left untouched and
  reported. Empty folders created by the run are removed. Available for the
  latest run, also after a restart.
- **Event folders** (Settings -> Events): name + inclusive date range
  (`YYYY-MM-DD`). Files dated inside a range go to a folder named after the
  event (`Vacation\`, videos `Vacation\vid\`) instead of `YYYY\MM`; the first
  matching event wins; day folders and `_no-date` are not affected.
- **Live Photo pairing** (on by default, Settings -> General): an image
  (JPG/HEIC) and a MOV with the same name in the same folder stay together in
  the image's dated/event folder instead of the MOV going to `vid\`. Paired
  items get a green **live photo** badge.
- **Preview re-targeting**: right-click selected files in the grid ->
  *Change target folder...* to override their destination folder for this
  scan (any valid relative path, e.g. `Vacation` or `2024\07\Favorites`);
  *Use automatic folder* clears the override.
- **Duplicate finder** (Tools -> Find duplicates...) with two modes:
  - **Exact duplicates**: scans any folder (all file types, zero-byte files
    ignored, configured exclusions respected), groups byte-identical files by
    size + SHA-256, shows groups sorted by wasted space, and can move the extra
    copies to the Recycle Bin while keeping the first file of each group.
  - **Similar photos**: finds visually identical photos even when they were
    re-compressed or resized (different bytes and file sizes, e.g. `name.jpg`
    plus `name_2.jpg`). Uses a perceptual dHash (64-bit) plus a 16×16 RGB
    pixel comparison with a strict threshold and matching aspect ratio; the
    best (highest resolution / largest) copy is kept and the extra copies can
    be moved to the Recycle Bin after review.
- **Light / Dark / Follow Windows theme** (Settings -> General -> Theme;
  default Light). Dark mode uses a charcoal palette across the main window,
  cards, dialogs and title bars; *Follow Windows* tracks the Windows app-mode
  setting while the app is open.
- **Thumbnail size** (Settings -> General): Very small (72 px), Small (96 px),
  Medium — Recommended (128 px, default), Large (176 px), Very large (240 px).
  Applied live without rescanning; the grid re-flows and reuses the thumbnail
  cache.
- **Thumbnail cache and logs** (Settings -> General -> *Thumbnail cache and
  logs*): thumbnails are cached as 240 px JPEGs in the data folder and reused
  across sessions. The panel shows the current cache size and file count with
  a **Clear** button, and lets you set automatic cleanup: cache limit
  (default **300 MB**, least-recently-used entries removed first), remove
  thumbnails unused for **180 days**, delete logs older than **90 days**
  (`0` disables each limit). Cleanup runs at startup and right after saving
  settings. The newest run log is always kept so *Undo last run* still works.
- **Sort button** above the grid (right end of the badge line): Target folder
  then name (default), Name A→Z / Z→A, Date taken oldest/newest, Date modified
  oldest/newest, Size smallest/largest, File type (images first). View-only:
  the plan, target folders, tree and logs are unchanged; the choice is saved
  in `config.json`.
- **Windows-style Image info**: right-click a file -> *Image info...* opens a
  grouped Property / Value table (File, Image, Camera, GPS, ExifFold) with
  dimensions, megapixels, aspect ratio, bit depth, resolution, camera /
  exposure / lens details, formatted EXIF dates and GPS coordinates when
  present; *Copy info* copies everything, `Ctrl+C` copies the selected value.
- **Phone import** (Tools -> Import from phone...): browses This PC /
  connected MTP phones through the Windows Shell, copies files (with
  sub-folders) into a local staging folder, then offers to use that staging
  folder as the source. The phone is only read.
- **Collision handling:** on a name clash the destination file is compared by
  SHA-256; identical files are skipped as duplicates, different files are
  placed as `name (2).ext`, `name (3).ext`, ...
- **Junk filter with a review step**:
  - Hard-skipped: hidden/system entries, junctions, and configured folder /
    file patterns (caches, `.thumbnails`, `node_modules`, `Thumbs.db`,
    `.trashed-*`, ...).
  - Heuristically flagged for review (not copied unless you include them):
    `tiny` (below a size/dimension threshold), `alpha` (transparent images),
    `icon-like name` (`thumb*`, `icon_*`, `logo*`, ...), `software folder`
    (no camera EXIF inside a folder like `assets`, `resources`, `dist`, ...),
    `unreadable`.
- **Destination preview** tree with per-folder counts (only files that will be
  copied).
- **Review grid** with lazy thumbnails:
  - Click to select, `Ctrl+click` toggle, `Shift+click` range, `Ctrl+A` all;
    arrow keys / PageUp / PageDown / Home / End move the cursor and
    `Shift+arrow` extends the selection cell by cell, row by row (Shift+click
    works too).
  - `Del`, `Backspace` or `Space` toggles *copy / do not copy* for the selected
    items. The original file is not touched.
  - Right-click: **Open**, **Image info...** (grouped File / Image / Camera /
    GPS / ExifFold table; copyable), **Show in source folder**,
    **Check** / **Uncheck** (include/exclude from copy), **Check all shown** /
    **Uncheck all shown**, **Copy file path(s)** (clipboard), **Copy files to
    folder...**, **Move files to folder...**, **Change target folder...**,
    **Use automatic folder**, and the **Source cleanup** submenu:
    **Move to Recycle Bin...** and - only when enabled in Settings -
    **Delete permanently...**.
  - Filter chips: All / To copy / Review / No date / Skipped. Clicking folders
    in the left tree narrows the grid.
- **Source file actions** (explicit, separate from the organize run):
  - *Copy files to folder...* / *Move files to folder...*: pick a folder
    outside the source; same collision rules as the run (identical file ->
    skipped; name clash -> ` (2)`). Moving removes the files from the source
    and from the current plan.
  - *Move to Recycle Bin...*: recoverable Windows Recycle Bin delete.
  - *Delete permanently...*: **off by default**. Enable *Settings -> General ->
    Enable permanent delete in the source right-click menu* first. Then the
    item lives in *Source cleanup*, never on a keyboard shortcut, and requires
    typing a confirmation word (localized, e.g. `DELETE` / `USUN` / `删除`)
    before the red button unlocks.
  - Deleting/moving one half of a paired Live Photo automatically includes
    its partner (shown in the confirmation).
  - Every source action writes an audit log
    `logs\source-YYYYMMDD-HHMMSS.json` (action, entries, results, errors).
- **JSON run log** for every run (mode, summary, per-file statuses and SHA-256
  hashes, options, created folders, scan errors, auto-skipped entries, and an
  `undo` block once undone).
- Cancel button while scanning, copying, undoing or a source action; closing
  mid-run asks first.
- **Languages:** English (default), Polski, Deutsch, Español, Français,
  Русский, 简体中文. More can be added by dropping a JSON file into
  `exiffold/locales/`. Switch in *Settings*; missing keys fall back to English.
- **Help button** (localized, in the options row next to Tools / Settings /
  Scan - there is no menu bar): *Homepage* ->
  `https://github.com/Necronasti/ExifFold`, *Contact* ->
  `https://github.com/Necronasti/ExifFold/issues`, *Donate* ->
  `https://github.com/sponsors/Necronasti`, *About* -> dialog with version,
  description, © 2026 Necronasti, `exiffold@riseup.net` and
  `https://github.com/Necronasti/ExifFold` (email and link are clickable).

## Requirements

- Windows 10 (built and tested on Windows with Python 3.15 / Tk 9.0)
- Python 3.10+ with Tkinter (bundled with python.org installers)
- Dependencies in `requirements.txt`:

  ```powershell
  pip install -r requirements.txt
  ```

  - `Pillow` - image reading / thumbnails
  - `pillow-heif` - HEIC/HEIF support
  - `send2trash` - "Move to Recycle Bin..."
  - `comtypes` - Windows Shell COM for *Import from phone...*

  Building the `.exe` / installer additionally needs `pip install -r
  requirements-build.txt` (PyInstaller) and optionally Inno Setup 7 or 6.

## Run from source

```powershell
pip install -r requirements.txt
python -m exiffold
```

or double-click **`run.bat`** (uses `pythonw` so no console window stays open).

## How to use

1. **Source folder** - e.g. `D:\Download` (or a staging folder copied from your
   phone; see *Phones* below).
2. **Destination folder** - optional for scanning/previewing (leave it empty to
   just inspect what the source contains and where files would go). Required
   before copying/moving; must not be the source folder or inside it. The
   summary shows *Set a destination folder to copy* and the Copy button stays
   disabled until a destination is entered.
3. Options: *Include videos*, *Day folders*, **Mode** (Copy / Move / Hardlink).
4. **Scan** - reads metadata and builds the preview. Nothing is written yet.
5. Review:
   - Left tree: where files will go and how many will be copied there.
   - Chips: All / To copy / Review / No date / Skipped.
   - Grid: thumbnails with badges. `file date` = no EXIF date; `no date` =
     will go to `_no-date`; `review: ...` = flagged, not copied by default;
     `not copied` = skipped by you; `flagged: ...` = flagged but included;
     `live photo` = paired image/MOV kept together; `video` = video.
   - `Del` / `Space` toggles copy for selected items; `Shift+click` or
     `Shift+arrows` select ranges; right-click for more, including *Change
     target folder...* / *Use automatic folder* to override the destination
     folder for the selected files in this scan.
   - **Sort ▾** (right end of the badge line) re-orders the grid view without
     touching the plan; your choice is remembered.
   - Select a single item to see its full path, target folder, date source and
     flags in the line above the action bar.
6. **Copy N files / Move N files / Hardlink N files** - the primary button
   follows the selected mode. Progress and cancel are shown in the action bar.
   A summary dialog and the log path follow. After a successful run the button
   stays disabled until you change something or scan again. *Move* asks for
   confirmation first; *Hardlink* refuses a destination on another drive.
7. **Undo last run** reverses the last run (see above); **Open log** opens its
   JSON log. Undo is enabled only when the last log still has undoable files
   (also after restarting the app). Files changed since the run are left
   untouched; the dialog and the log's `undo` block list them.
8. **Tools** (top right): *Find duplicates...* opens the duplicate report
   dialog; *Import from phone...* opens the phone/This PC import dialog (see
   *Phones* below).

### Dates and folders - quick reference

| Item | Condition | Target |
|---|---|---|
| Image | EXIF `DateTimeOriginal` | `YYYY\MM\` (badge none) |
| Image | no EXIF, file date available | `YYYY\MM\` (blue `file date` badge) |
| Image | no usable date | `_no-date\` (purple `no date` badge) |
| Video | MP4/MOV/M4V/3GP creation time | `YYYY\MM\vid\` |
| Video | other container / no metadata | `YYYY\MM\vid\` (blue `file date` badge) |
| Video | no usable date | `_no-date\vid\` |

Day folders insert `DD\` before an optional `vid\`.

Exceptions and extras:

- **Event folders** replace the date part: a file dated inside
  `2024-07-01..2024-07-14` with event *Vacation* goes to `Vacation\` (videos
  without a paired Live Photo go to `Vacation\vid\`). Events ignore day
  folders; `_no-date\` is never matched; first matching event wins.
- **Live Photo pairing** (default on) keeps an image and a same-named `.MOV`
  from the same source folder in the image's folder (no `vid\` subfolder).
- **Preview overrides** (Change target folder...) replace the computed folder
  for the selected files; they persist across option toggles until reset.

## Settings

**General** tab: language, **Theme** (*Light* / *Dark* / *Follow Windows*;
default Light), **Thumbnail size** (Very small 72 px, Small 96 px, Medium —
Recommended 128 px, Large 176 px, Very large 240 px), default state of
*Include videos* / *Day folders*, *Keep Live Photo pairs together*, the opt-in
*Enable permanent delete in the source right-click menu* toggle, and the video
subfolder name. (The two checkboxes on the main screen remain the per-run
switches; changing them there also updates the defaults.) Theme, thumbnail
size and permanent delete apply immediately without a rescan; the other
layout/filter changes re-scan automatically.

The **Thumbnail cache and logs** box below those options shows the thumbnail
cache size / file count with a *Clear* button (confirmation first; source
photos are never touched, thumbnails are rebuilt when needed) and three
automatic cleanup values: cache limit in MB, remove thumbnails unused for N
days, delete logs older than N days (`0` = no limit / never). Defaults:
300 MB, 180 days, 90 days. Cleanup runs at startup and after saving changed
values; it never deletes the newest run log (Undo stays available) and never
touches `config.json` or any other file in the logs folder.

**Events** tab: list of named date ranges (folder name, start `YYYY-MM-DD`,
end `YYYY-MM-DD`), with *Add event* and *Remove selected*. Names must be valid
single folder names and unique (case-insensitive); start must not be after
end. Files whose date falls inside a range go to the event folder as described
above.

**Filtering** tab:

- Thresholds for the `tiny` flag (file size in KB, longest side in px).
- Lists (one entry per line, wildcards `*` `?` allowed for file patterns,
  matching is case-insensitive):
  - *Folders skipped completely* - folder name anywhere in the scan tree.
  - *File names skipped* - hard-skipped media files.
  - *File names flagged as icon/thumbnail-like*.
  - *Folders flagged as software folders* - only when the image also has no
    camera EXIF (Make/Model).
- *Restore defaults* resets thresholds and lists.

Saving settings that change filtering or layout rules re-scans automatically
if a scan is already loaded. Hidden/system files, folders and junctions are
always skipped regardless of the lists.

## Where data is stored

Everything is local; nothing leaves the PC.

- Installed build: `%LOCALAPPDATA%\ExifFold\`
  - `config.json`, `logs\run-YYYYMMDD-HHMMSS.json`,
    `logs\source-YYYYMMDD-HHMMSS.json` (source-action audit logs),
    `thumbs\*.jpg`
- Portable build (`portable.txt` next to `ExifFold.exe`): `ExifFoldData\`
  next to the exe holds the same `config.json`, `logs\` and `thumbs\`.
- Environment overrides: `EXIFFOLD_DATA_DIR` points to a custom data folder
  (wins over everything); `EXIFFOLD_PORTABLE=1` forces portable mode even
  without the marker (handy for source runs).
- **Thumbnail cache:** one small JPEG (max 240 px, quality 85) per viewed
  image, named by a hash of source path + size + modification time. It is
  kept between sessions (nothing is deleted on close) and is filled lazily
  only for cards actually scrolled into view. Editing/moving/deleting sources
  leaves old entries behind, so the limits in *Settings -> General* trim it
  at startup (size cap / unused-for days; entries are touched on use so the
  oldest-used ones go first). You can always delete the `thumbs\` folder
  manually while the app is closed - it is rebuilt on demand. Logs are pruned
  the same way (newest run log kept for Undo). Uninstalling keeps
  `%LOCALAPPDATA%\ExifFold\`; delete it to remove settings, logs and cache.

Upgrading from the working-title build: if an old `%LOCALAPPDATA%\photosort`
folder exists and `%LOCALAPPDATA%\ExifFold` does not, it is moved to the new
location automatically on first start (config, logs and thumbnail cache).

### Log format (short)

```json
{
  "app": "exiffold", "version": "1.1.0", "mode": "copy", "status": "completed",
  "started_at": "...", "finished_at": "...", "duration_seconds": 1.23,
  "source": "D:\\Download", "destination": "E:\\Photos",
  "options": { "mode": "copy", "include_videos": true, "day_folders": false,
               "video_folder": "vid", "...": "..." },
  "summary": { "mode": "copy", "planned": 10, "included": 8, "copied": 7,
               "copied_renamed": 1, "skipped_duplicate": 0, "skipped_user": 1,
               "skipped_flagged": 1, "cancelled": 0, "errors": 0,
               "bytes_copied": 123456 },
  "folders_created": ["2024", "2024\\07", "2024\\07\\vid"],
  "scan_errors": [],
  "ignored": { "folders": [ { "path": "...", "reason": "excluded_name" } ], "files": [] },
  "items": [
    { "source": "D:\\Download\\IMG_0001.jpg", "kind": "image", "size": 123456,
      "target_relative": "2024\\07", "target": "E:\\Photos\\2024\\07\\IMG_0001.jpg",
      "renamed": false, "date": "2024-07-15T12:34:56", "date_source": "exif",
      "flags": [], "decision": "auto", "status": "copied",
      "sha256": "9f86d0...", "error": null }
  ],
  "undo": {
    "undone_at": "2026-12-27T15:00:00", "mode": "copy", "removed": 7,
    "moved_back": 0, "already_gone": 0, "skipped": 0, "removed_folders": 3,
    "skipped_files": []
  }
}
```

Item placement statuses: `copied` (copy), `moved` (move), `linked` (hardlink).
Other item statuses: `skipped_duplicate`, `skipped_user`, `skipped_flagged`,
`cancelled`, `error`. Run statuses: `completed`, `completed_with_errors`,
`cancelled`. `copied`/`moved` entries carry a `sha256`; `linked` entries have
`sha256: null` (identity is checked via inode at undo time).

Undo details:

- The original log is marked with an `undo` block only when undo finishes
  without errors. A cancelled or errored undo leaves the log unmarked so it can
  simply be retried (already-removed files then count as "already gone").
- Undo only touches files placed by that run. Pre-existing identical files that
  were skipped as duplicates are never removed. Logs written before hash
  logging (no `sha256`) are still undoable using size checks and, when the
  source still exists, a source-vs-target comparison.
- Hardlink undo removes the destination link only if the original still exists
  and shares its inode; if the original is gone, the left-behind link is kept
  so data is never lost.

## Phones

Windows exposes MTP phones (USB, *File Transfer*) under *This PC* without a
drive letter. **Tools -> Import from phone...** browses that Shell namespace
through `Shell.Application` COM (`comtypes`):

1. Connect the phone with USB and choose *File Transfer* (Android) / *Trust*
   (iPhone). The dialog lists phones/portable devices from *This PC* (local
   drives are intentionally hidden here); expand the device -> storage ->
   `DCIM` -> `Camera`, etc. With no device connected the dialog says so.
2. Pick a staging folder (default `C:\Users\<you>\PhoneInbox\<timestamp>`).
   *Copy to staging* copies every file below the selected folder, preserving
   sub-folders; files that already exist in staging are skipped (kept as they
   are). The phone is only read and never modified.
3. When the copy finishes, *Use as source and close* makes the staging folder
   the Source; then click Scan. All normal rules (EXIF dates, video metadata,
   events, Live Photo pairing, filters) apply to the staged files.
4. Clear the staging folder once you have verified the destination.

How it works / notes:

- MTP folder *parsing paths* cannot be reopened with `NameSpace(path)`, so
  the dialog keeps live Shell `FolderItem` objects and navigates with
  `item.GetFolder`. Nodes carry an index/name chain; the background worker
  replays that chain from its own `Shell.Application` COM apartment.
- The copy is one bulk Shell folder copy (`CopyHere` on the folder item) into
  a hidden temp folder inside staging, followed by fast local moves into
  place. This is much faster on MTP than copying file-by-file. A watcher
  reports files/bytes seen during the transfer (MTP often reports file sizes
  as 0; completion is detected by the expected file count and a stable tree).
- Selecting a device or a whole storage (e.g. *Internal shared storage*)
  asks for confirmation, because it may copy the entire phone. Prefer a
  concrete folder such as `DCIM\Camera`.
- For longer transfers Windows may show its own **Copying...** window (from
  the MTP transfer engine) next to the app's progress line; the app's Cancel
  takes effect after the current folder copy finishes, closing mid-copy asks
  first, and cancelling discards the temporary copy. If you cancel in
  Windows' own Copying window instead, the transfer stops, the temporary
  copy is removed and the app reports that the copy did not finish — simply
  click *Copy to staging* again.
- This is a plain file copy through Windows Explorer's phone transport: photo
  EXIF and video creation time are preserved. Items without metadata fall back
  to the staging file date (blue `file date` badge).
- MTP behaviour can vary by phone/driver. If a device cannot be opened, copy
  the files to a local folder with File Explorer and use that as Source.

## Packaging: exe, portable and installer

The app runs from source, but release builds need no Python installation:

| Artifact | What it is | Where data is stored |
|---|---|---|
| `dist\ExifFold.exe` | Single-file windowed exe built with **PyInstaller** (Python runtime + dependencies + locales + icon bundled inside, ~27 MB) | `%LOCALAPPDATA%\ExifFold\` |
| `dist\ExifFold-<ver>-portable.zip` | The same exe plus `portable.txt` marker and a short README; unzip anywhere and run | `ExifFoldData\` next to the exe (fully portable, delete to reset) |
| `dist\ExifFold-<ver>-Setup.exe` | **Installer** built with Inno Setup (per-user, no admin prompt): installs to `%LOCALAPPDATA%\Programs\ExifFold`, Start Menu shortcut, optional Desktop shortcut, uninstaller | `%LOCALAPPDATA%\ExifFold\` (kept on uninstall) |

What "PyInstaller single-exe build" means: PyInstaller packs the Python
interpreter, the standard library pieces used, Pillow/pillow-heif/send2trash/
comtypes and our package into one executable. You just double-click
`ExifFold.exe`; nothing else has to be installed. First start takes a moment
while it unpacks itself into a temporary folder, and the exe is unsigned
(Windows SmartScreen may show a warning until it is signed).

Rebuild everything from the project root:

```powershell
pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# If Inno Setup is not in a standard location:
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -InnoSetupCompiler "C:\path\to\ISCC.exe"
```

Artifacts land in `dist\`. PyInstaller config: `packaging\exiffold.spec`
(entry `packaging\launcher.py`); installer script: `packaging\installer.iss`.
The icon `assets\icons\exiffold.ico` is embedded in the exe, installer and
window/taskbar.

## Languages

`exiffold/locales/en.json` is the reference catalog. Included translations:
`pl.json` (Polski), `de.json` (Deutsch), `es.json` (Español), `fr.json`
(Français), `ru.json` (Русский), `zh.json` (简体中文) - listed in that order
(English, Polish, then the others). To add another language, copy `en.json`,
translate the values (keep keys and `{placeholders}` unchanged), name the file
with the language code, set `language.name`, and restart the app - it appears
in *Settings -> Language* automatically. Missing keys fall back to English.
The test suite checks key and placeholder parity across every catalog.

## Icon

The icon is a white folder with an integrated clock showing **21:37:13** on a
blue rounded-square tile (concept 1a). It is applied to the Tk window, dialogs
and taskbar (the process sets `SetCurrentProcessExplicitAppUserModelID` to
`ExifFold.Organizer` so Windows groups it under its own icon).

- `assets/icons/exiffold.ico` - multi-size Windows icon (16, 20, 24, 32, 40,
  48, 64, 128, 256 px); used by the app and ready for a future `.exe`
- `assets/icons/exiffold.png` - 1024 px RGBA master
- `assets/icons/exiffold-256.png` - 256 px PNG
- `assets/icons/concepts/` - design sheets (`contact_sheet.png`,
  `small_zoom.png`, `1a_213713_preview.png`) and alternate concepts (1b, 2a, 2b)
- `assets/icons/generate_concepts.py` - Pillow source for all concepts
- `assets/icons/build_icon.py` - rebuilds the final icon assets

```powershell
python assets/icons/build_icon.py   # regenerate exiffold.ico / PNGs
```

## Development

```powershell
python -m unittest discover -s tests -t .   # core test suite
```

Project layout:

```
ExifFold/
  exiffold/
    __init__.py          version, app name, taskbar AppUserModelID
    __main__.py          entry point, DPI awareness, taskbar identity, icon
    core/
      config.py          Config dataclass, data folders, portable mode, defaults
      models.py          MediaItem, flags, decisions, modes
      dates.py           EXIF dates, mtime fallback, MP4 mvhd parser
      filters.py         hard exclusions + heuristic flags
      scanner.py         folder walk + metadata collection
      planner.py         target layout (dates, events, Live Photo pairs,
                         overrides), sorting, counts, buckets
      organizer.py       copy / move / hardlink run, collisions, JSON log
      undo.py            undo the last run from its JSON log
      source_actions.py  copy/move/recycle/permanent-delete source files + audit log
      media_info.py      EXIF summary for the Image info dialog
      duplicates.py      standalone duplicate report (size + SHA-256)
      phone.py           Shell COM phone/This PC browsing + staging copy
      thumbs.py          background thumbnail worker + disk cache
      i18n.py            JSON translation catalog
    ui/
      theme.py           colours, fonts, ttk styles, flat buttons
      app.py             main window + controller
      grid.py            virtualised thumbnail grid widget
      settings.py        modal settings dialog (General / Events / Filtering)
      duplicates.py      duplicate finder dialog
      phone.py           phone import dialog
    locales/             en, pl, de, es, fr, ru, zh
  tests/                 unittest suite (synthetic media/HEIC/MP4, COM, undo,
                         source actions, translations, sorting, similar
                         photos, media info, grid keyboard selection, themes)
  assets/
    icons/               exiffold.ico, exiffold.png, exiffold-256.png
      concepts/          design sheets + alternate concepts
      generate_concepts.py
      build_icon.py
  packaging/
    exiffold.spec        PyInstaller one-file build recipe
    launcher.py          frozen app entry point
    version_info.txt     Windows file version resource
    installer.iss        Inno Setup per-user installer script
    PORTABLE_README.txt  readme shipped inside the portable zip
    build.ps1            builds exe + portable zip + installer
  docs/screenshots/      README screenshots
  run.bat
  requirements.txt       runtime dependencies
  requirements-build.txt runtime + PyInstaller
  LICENSE                MIT License
  dist/                  built artifacts (git-ignored)
```

Design notes:

- The UI runs on the Tk main thread; scanning, copying, undoing and thumbnails
  run in background threads and communicate through queues. Tk widgets are only
  touched from the main thread.
- Copy and cross-volume move write to `name.ext.exiffold-part` and atomically
  rename on success, so interrupted operations do not leave plausible-looking
  partial files. Same-volume moves are a single atomic rename; hardlinks are
  created under the temp name and renamed into place.
- File timestamps are preserved (`copystat`). Every placement records its
  SHA-256 (computed while streaming for copies) and the log's `folders_created`
  list, which is what makes Undo safe.
- Phone import uses its own COM apartment in the worker thread; browsing uses
  a separate `Shell.Application` on the Tk thread. Files are enumerated first
  and then placed one by one with `CopyHere`, waiting for each file to appear
  and reach its expected size (no progress dialog from Explorer).
- Duplicate search and phone copy never block the UI: both run in worker
  threads and report progress through queues.

## Ideas for later (not implemented)

- Code-sign the exe/installer to avoid SmartScreen warnings
- Multi-step undo history (currently the latest run only)
- Custom filename templates while organizing
- Video thumbnails (optional ffmpeg) and RAW camera formats
- Real-device test matrix for MTP import across phone vendors

## License

ExifFold Organizer is free software released under the [MIT License](LICENSE).
© 2026 Necronasti
