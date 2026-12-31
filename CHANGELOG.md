# Changelog

All notable changes to **ExifFold Organizer**. Download the latest build from the
[Releases page](https://github.com/Necronasti/ExifFold/releases/latest).

## [1.1.0] - 2026-12-31

### Look & feel
- **Theme setting** (*Settings → General → Theme*): Light (default) / Dark /
  Follow Windows. Dark mode uses a charcoal palette across the main window,
  grid cards, dialogs, menus and title bars; *Follow Windows* tracks the
  Windows app-mode setting while the app is open.
- **Classic push buttons**: raised 3D-style grey buttons in light mode with a
  blue focus highlight; Copy / Move / Hardlink and confirm buttons keep a blue
  accent. Matching beveled dark buttons in the dark theme.
- Fixed bright 1 px corner pixels on text fields in dark mode.
- Main window title bar is dark from startup (before any click) and updates
  immediately on live theme switches; dialogs get dark title bars too.

### Grid & sorting
- **Sort ▾ button** above the grid: Target folder then name (default), Name
  A→Z / Z→A, Date taken oldest/newest, Date modified oldest/newest, Size
  smallest/largest, File type (images first). View-only, remembered in config.
- **Thumbnail size** setting: Very small 72 px, Small 96 px, Medium 128 px
  (recommended, default), Large 176 px, Very large 240 px. Applies live.
- **Fixed Shift+arrow selection**: a separate keyboard cursor now lets
  Shift+arrows grow/shrink the range cell by cell and row by row, including
  Shift+PageUp/PageDown/Home/End.

### Duplicates & image info
- **Find duplicates → Similar photos**: perceptual dHash + 16×16 RGB
  verification catches visually identical photos that were re-compressed or
  resized (different bytes and sizes). Keeps the best (highest resolution /
  largest) copy, Recycle Bin only. *Exact duplicates* mode is unchanged.
- **Image info** redesigned as a Windows-Properties-style Property / Value
  table grouped into File, Image, Camera, GPS and ExifFold sections, with
  formatted exposure time, f-stop, ISO, focal lengths and GPS coordinates.
  `Ctrl+C` copies the selected value; *Copy info* copies the whole table.

### Cache & logs
- **Thumbnail cache and logs** panel (*Settings → General*): shows cache size
  and file count with a **Clear** button (confirmation first), plus automatic
  cleanup limits — cache limit (default 300 MB, least-recently-used entries
  removed first), remove thumbnails unused for 180 days, delete logs older
  than 90 days (0 disables each). Cleanup runs at startup and after saving;
  the newest run log is always kept for Undo.
- Thumbnails are still 240 px JPEGs kept between sessions and rebuilt on
  demand; recently viewed entries are marked as used for LRU pruning.

### Other
- 7 languages updated (397 keys each), README and screenshots refreshed,
  147 unit tests (sorting, similar photos, media info, grid selection,
  themes, cache/log maintenance).

## [1.0.0] - 2026-12-27

First public release.

- Preview-first sorting into `YYYY\MM` (optional day folders) using EXIF
  `DateTimeOriginal` and MP4/MOV creation time, with file-date fallback and a
  `_no-date` bucket; scanning works without a destination folder.
- Copy, Move and Hardlink modes with SHA-256 collision handling (identical
  files skipped, clashes become `name (2).ext`) and *Undo last run*.
- Event folders, Live Photo pairing, per-file target overrides.
- Junk filter with review flags, destination tree with counts, thumbnail grid
  with filters, JSON run logs.
- Right-click source tools: Image info, Check/Uncheck, Copy file paths,
  Copy/Move files to folder, Recycle Bin, opt-in guarded Delete permanently,
  audit logs; Live Photo partners are handled together.
- Duplicate finder (exact files) and phone import (MTP via Windows Shell with
  local staging).
- Help button (Homepage, Contact, Donate, About), permanent-delete safety
  toggle, 7 languages (English, Polski, Deutsch, Español, Français, Русский,
  简体中文), light theme.
