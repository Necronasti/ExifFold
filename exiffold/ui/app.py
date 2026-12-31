"""Main application window and controller."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import traceback
import webbrowser
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import APP_NAME, __version__
from ..core.cache import run_maintenance
from ..core.config import (
    Config,
    icon_ico_path,
    icon_png_path,
    locales_dir,
    logs_dir,
    thumbs_dir,
)
from ..core.duplicates import format_bytes
from ..core.filters import FilterRules
from ..core.i18n import I18n
from ..core.media_info import camera_properties, gps_properties, image_properties
from ..core.models import (
    DATE_FILE_MODIFIED,
    DECISION_INCLUDE,
    DECISION_SKIP,
    KIND_IMAGE,
    KIND_VIDEO,
    MODE_COPY,
    MODE_HARDLINK,
    MODE_MOVE,
    MODES,
    MediaItem,
    ScanResult,
)
from ..core.organizer import RunResult, execute_plan, same_volume
from ..core.planner import (
    build_plan,
    filter_by_bucket,
    normalize_target_override,
    sort_items,
    summarize,
)
from ..core.scanner import scan_folder
from ..core.source_actions import SourceActionResult, run_source_action
from ..core.thumbs import ThumbProvider
from ..core.undo import UndoResult, find_latest_log, undo_info, undo_run
from .duplicates import DuplicatesDialog
from .grid import PhotoGrid
from .phone import PhoneDialog
from .settings import SettingsDialog
from .theme import (
    COLORS,
    active_theme,
    apply_titlebar_theme,
    configure_styles,
    font,
    make_flat_button,
    resolve_theme,
    restyle_buttons,
    set_flat_enabled,
    set_theme,
    setup_theme,
    themed_menu,
)

# Help menu / About links (the repository will be published at this address).
HELP_HOMEPAGE_URL = "https://github.com/Necronasti/ExifFold"
HELP_CONTACT_URL = "https://github.com/Necronasti/ExifFold/issues"
HELP_DONATE_URL = "https://github.com/sponsors/Necronasti"
ABOUT_EMAIL = "exiffold@riseup.net"
ABOUT_URL = "https://github.com/Necronasti/ExifFold"

# Sort menu entries (config value, locale key); separators follow the listed ones.
_SORT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("folder_name", "sort.folder_name"),
    ("name_asc", "sort.name_asc"),
    ("name_desc", "sort.name_desc"),
    ("date_asc", "sort.date_asc"),
    ("date_desc", "sort.date_desc"),
    ("modified_asc", "sort.modified_asc"),
    ("modified_desc", "sort.modified_desc"),
    ("size_asc", "sort.size_asc"),
    ("size_desc", "sort.size_desc"),
    ("type", "sort.type"),
)
_SORT_SEPARATORS_AFTER = {"folder_name", "name_desc", "date_desc", "modified_desc", "size_desc"}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = Config.load()
        # Trim old thumbnail cache entries / logs according to the saved limits.
        try:
            run_maintenance(self.cfg)
        except Exception:
            pass
        self.i18n = I18n(locales_dir(), self.cfg.language)
        self.cfg.language = self.i18n.language
        # Resolve the theme before building any widget so tk/ttk styles match.
        set_theme(self.cfg.theme)
        self.scale = setup_theme(root)

        # ---- state
        self.scan_result: ScanResult | None = None
        self.scan_items: list[MediaItem] = []
        self.items: list[MediaItem] = []  # planned items (videos possibly filtered out)
        self.scanned = False
        self.bucket = "all"
        self.folder_prefix = ""
        self.busy: str | None = None  # None | "scan" | "copy" | "undo"
        self.cancel_event: threading.Event | None = None
        self.scan_thread: threading.Thread | None = None
        self.copy_thread: threading.Thread | None = None
        self.undo_thread: threading.Thread | None = None
        self.source_thread: threading.Thread | None = None
        self._source_action_running: str | None = None
        self.run_done = False
        self._closing = False
        self._setting_vars = False
        self._building_tree = False
        self._setting_mode = False
        self._queue: queue.Queue = queue.Queue()
        self._text_bindings: list[tuple[tk.Misc, str, str]] = []
        self.chip_buttons: list[tk.Button] = []
        self._tree_iid_to_prefix: dict[str, str] = {}
        self._tree_prefix_to_iid: dict[str, str] = {}
        self._icon_photo = None
        self._mode_codes = list(MODES)

        # ---- last run log (also picked up across restarts)
        self.last_log_path: str | None = None
        self.undo_ready = False
        self.undo_count = 0
        try:
            log_dir = logs_dir()
            self.last_log_path = find_latest_log(log_dir, undoable_only=True) or find_latest_log(log_dir)
        except OSError:
            self.last_log_path = None
        self._refresh_undo_state()

        # ---- tk variables
        self.source_var = tk.StringVar(master=root, value=self.cfg.last_source)
        self.dest_var = tk.StringVar(master=root, value=self.cfg.last_destination)
        self.include_videos_var = tk.BooleanVar(master=root, value=self.cfg.include_videos)
        self.day_folders_var = tk.BooleanVar(master=root, value=self.cfg.day_folders)
        self.mode_var = tk.StringVar(master=root, value="")
        self.sort_var = tk.StringVar(master=root, value=self.cfg.sort_order)

        self._init_window()
        self._build_ui()
        self.grid.set_thumb_size(self.cfg.thumb_size)

        self.thumbs = ThumbProvider(thumbs_dir(), on_ready=self._on_thumb_ready)
        self.grid.thumb_provider = self.thumbs
        self.grid.set_badge_resolver(self._badge_for)

        self.source_var.trace_add("write", self._on_source_trace)
        self.dest_var.trace_add("write", self._on_dest_trace)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._apply_language()
        self._replan(reset_filters=True)
        apply_titlebar_theme(self.root)
        self.root.bind("<Map>", self._on_root_map, add="+")
        self.root.after(0, self._refresh_titlebar)
        self.root.after(40, self._poll)
        self.root.after(140, self._init_sash)
        self.root.after(3000, self._poll_system_theme)

    # ------------------------------------------------------------------ setup
    def _t(self, key: str, **kwargs) -> str:
        return self.i18n.t(key, **kwargs)

    def _init_window(self) -> None:
        root = self.root
        root.title(self._t("app.title"))
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = min(int(1260 * self.scale), max(900, sw - 60))
        h = min(int(800 * self.scale), max(620, sh - 90))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 12)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(min(int(1060 * self.scale), max(860, sw - 40)), min(int(660 * self.scale), max(560, sh - 60)))
        self._apply_window_icon()

    def _apply_window_icon(self) -> None:
        """Set the window/taskbar icon from the bundled .ico (PNG fallback)."""
        try:
            ico = icon_ico_path()
            if ico.is_file():
                # -default also applies to dialogs created later (e.g. Settings).
                self.root.iconbitmap(default=str(ico))
                return
            png = icon_png_path()
            if png.is_file():
                self._icon_photo = tk.PhotoImage(master=self.root, file=str(png))
                self.root.iconphoto(True, self._icon_photo)
        except tk.TclError:
            pass

    def _open_help_menu(self) -> None:
        if self.busy:
            return
        menu = themed_menu(self.root)
        menu.add_command(
            label=self._t("menu.help_home"),
            command=lambda: self._open_url(HELP_HOMEPAGE_URL),
        )
        menu.add_command(
            label=self._t("menu.help_contact"),
            command=lambda: self._open_url(HELP_CONTACT_URL),
        )
        menu.add_command(
            label=self._t("menu.help_donate"),
            command=lambda: self._open_url(HELP_DONATE_URL),
        )
        menu.add_separator()
        menu.add_command(label=self._t("menu.help_about"), command=self._show_about)
        x = self.help_btn.winfo_rootx()
        y = self.help_btn.winfo_rooty() + self.help_btn.winfo_height() + 2
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _open_url(self, url: str) -> None:
        try:
            webbrowser.open(url, new=2)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(self._t("error.title"), str(exc), parent=self.root)

    def _show_about(self) -> None:
        if self.busy:
            return
        t = self._t
        dlg = tk.Toplevel(self.root)
        dlg.title(t("about.title"))
        dlg.configure(bg=COLORS["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        apply_titlebar_theme(dlg)
        top = tk.Frame(dlg, bg=COLORS["panel"])
        top.pack(fill="both", expand=True, padx=18, pady=16)

        icon = tk.Canvas(top, width=40, height=40, bg=COLORS["panel"], highlightthickness=0)
        icon.grid(row=0, column=0, sticky="n", padx=(0, 14))
        icon.create_oval(2, 2, 38, 38, fill="#1a73e8", outline="")
        icon.create_text(20, 19, text="i", fill="#ffffff", font=font(20, "bold"), anchor="center")

        text_col = tk.Frame(top, bg=COLORS["panel"])
        text_col.grid(row=0, column=1, sticky="nw")
        tk.Label(
            text_col,
            text=f"ExifFold Organizer {__version__}",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=font(10, "bold"),
            anchor="w",
            justify="left",
        ).pack(anchor="w")
        tk.Label(
            text_col,
            text=t("about.description"),
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=font(10),
            anchor="w",
            justify="left",
            wraplength=430,
        ).pack(anchor="w", pady=(8, 0))
        tk.Label(
            text_col,
            text=t("about.copyright"),
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=font(10),
            anchor="w",
            justify="left",
        ).pack(anchor="w", pady=(14, 0))

        link_font = font(10, "underline")
        email_lbl = tk.Label(
            text_col,
            text=ABOUT_EMAIL,
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=link_font,
            cursor="hand2",
            anchor="w",
        )
        email_lbl.pack(anchor="w")
        email_lbl.bind("<Button-1>", lambda _e: self._open_url("mailto:" + ABOUT_EMAIL))
        url_lbl = tk.Label(
            text_col,
            text=ABOUT_URL,
            bg=COLORS["panel"],
            fg=COLORS["accent"],
            font=link_font,
            cursor="hand2",
            anchor="w",
        )
        url_lbl.pack(anchor="w")
        url_lbl.bind("<Button-1>", lambda _e: self._open_url(ABOUT_URL))

        bottom = tk.Frame(dlg, bg=COLORS["bg"])
        bottom.pack(fill="x")
        ok_btn = make_flat_button(bottom, t("button.ok"), dlg.destroy, "primary")
        ok_btn.pack(side="right", padx=12, pady=10)
        dlg.bind("<Return>", lambda _e: dlg.destroy())
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)

        dlg.update_idletasks()
        w, h = max(470, dlg.winfo_reqwidth()), dlg.winfo_reqheight()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 2)
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        try:
            dlg.grab_set()
        except tk.TclError:
            pass
        ok_btn.focus_set()

    def _bind_text(self, widget: tk.Misc, key: str, option: str = "text") -> None:
        self._text_bindings.append((widget, option, key))
        widget.configure(**{option: self._t(key)})

    def _flat_btn(self, parent: tk.Misc, key: str, command, kind: str = "secondary") -> tk.Button:
        btn = make_flat_button(parent, "", command, kind)
        self._bind_text(btn, key)
        return btn

    def _build_ui(self) -> None:
        c = COLORS
        main = ttk.Frame(self.root, padding=(14, 12))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)

        # ---- source / destination rows
        self.source_entry, self.browse_source_btn = self._path_row(
            main, 0, "label.source", self.source_var, self._browse_source, "button.browse"
        )
        self.dest_entry, self.browse_dest_btn = self._path_row(
            main, 1, "label.destination", self.dest_var, self._browse_dest, "button.browse"
        )

        # ---- options row
        opts = ttk.Frame(main)
        opts.grid(row=2, column=0, sticky="ew", pady=(6, 10))
        self.chk_videos = ttk.Checkbutton(
            opts, variable=self.include_videos_var, command=self._on_option_change
        )
        self._bind_text(self.chk_videos, "option.include_videos")
        self.chk_videos.pack(side="left")
        self.chk_days = ttk.Checkbutton(
            opts, variable=self.day_folders_var, command=self._on_option_change
        )
        self._bind_text(self.chk_days, "option.day_folders")
        self.chk_days.pack(side="left", padx=(14, 0))
        self.mode_label = ttk.Label(opts, style="Muted.TLabel")
        self._bind_text(self.mode_label, "option.mode")
        self.mode_label.pack(side="left", padx=(16, 4))
        self.mode_combo = ttk.Combobox(
            opts,
            state="readonly",
            width=11,
            font=font(10),
            textvariable=self.mode_var,
            takefocus=True,
        )
        self.mode_combo.pack(side="left")
        self.mode_combo.bind("<<ComboboxSelected>>", self._on_mode_selected)
        self.layout_label = ttk.Label(opts, style="Muted.TLabel")
        self.layout_label.pack(side="left", padx=(16, 0))

        self.scan_btn = self._flat_btn(opts, "button.scan", self._start_scan, "secondary")
        self.scan_btn.pack(side="right")
        self.settings_btn = self._flat_btn(opts, "button.settings", self._open_settings, "secondary")
        self.settings_btn.pack(side="right", padx=(0, 8))
        self.tools_btn = self._flat_btn(opts, "tools.button", self._open_tools_menu, "secondary")
        self.tools_btn.pack(side="right", padx=(0, 8))
        self.help_btn = self._flat_btn(opts, "menu.help", self._open_help_menu, "secondary")
        self.help_btn.pack(side="right", padx=(0, 8))

        # ---- body: left tree + right review grid
        self.paned = ttk.Panedwindow(main, orient="horizontal")
        self.paned.grid(row=3, column=0, sticky="nsew")

        left = ttk.Frame(self.paned, width=int(292 * self.scale))
        left.pack_propagate(False)
        self.paned.add(left, weight=0)

        panel_title = ttk.Label(left, style="Strong.TLabel")
        self._bind_text(panel_title, "panel.destination")
        panel_title.pack(anchor="w", pady=(0, 6))

        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse")
        self.tree_scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.tree_scroll.set)
        self.tree_scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<MouseWheel>", self._on_tree_wheel)

        self.tree_skip_label = ttk.Label(left, style="Hint.TLabel", wraplength=int(262 * self.scale), justify="left")
        self.tree_skip_label.pack(anchor="w", pady=(6, 0))

        self.right = ttk.Frame(self.paned, padding=(10, 0, 0, 0))
        self.paned.add(self.right, weight=1)
        self.right.columnconfigure(0, weight=1)
        self.right.rowconfigure(2, weight=1)

        self.chips_frame = ttk.Frame(self.right)
        self.chips_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.legend_row = ttk.Frame(self.right)
        self.legend_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.legend_row.columnconfigure(0, weight=1)
        self.legend_label = ttk.Label(self.legend_row, style="Hint.TLabel", width=1, anchor="w")
        self._bind_text(self.legend_label, "legend.badges")
        self.legend_label.grid(row=0, column=0, sticky="ew")
        self.sort_btn = self._flat_btn(self.legend_row, "sort.button", self._open_sort_menu, "secondary")
        self.sort_btn.grid(row=0, column=1, sticky="ne", padx=(10, 0))
        self.right.bind("<Configure>", self._on_right_configure)

        grid_wrap = ttk.Frame(self.right)
        grid_wrap.grid(row=2, column=0, sticky="nsew")
        grid_wrap.columnconfigure(0, weight=1)
        grid_wrap.rowconfigure(0, weight=1)
        self.grid = PhotoGrid(
            grid_wrap,
            scale=self.scale,
            i18n=self.i18n,
            open_cb=self._open_item,
            context_cb=self._open_context_menu,
            toggle_cb=self._on_toggle,
            select_cb=self._on_grid_select,
        )
        self.grid.grid(row=0, column=0, sticky="nsew")
        self.grid_scroll = ttk.Scrollbar(grid_wrap, orient="vertical", command=self.grid.yview)
        self.grid_scroll.grid(row=0, column=1, sticky="ns")
        self.grid.attach_scrollbar(self.grid_scroll)

        # ---- detail line
        self.detail_label = ttk.Label(main, style="Hint.TLabel", width=1, anchor="w")
        self.detail_label.grid(row=4, column=0, sticky="ew", pady=(10, 6))

        # ---- action bar
        bar = ttk.Frame(main)
        bar.grid(row=5, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self.summary_label = ttk.Label(bar, style="Strong.TLabel", width=1, anchor="w")
        self.summary_label.grid(row=0, column=0, sticky="ew")

        self.progress = ttk.Progressbar(bar, mode="determinate", length=int(190 * self.scale))
        self.progress.grid(row=0, column=1, padx=(12, 4), sticky="ew")
        self.progress.grid_remove()

        self.cancel_btn = self._flat_btn(bar, "button.cancel", self._cancel_operation, "secondary")
        self.cancel_btn.grid(row=0, column=2, padx=(4, 0))
        self.cancel_btn.grid_remove()

        self.undo_btn = self._flat_btn(bar, "button.undo", self._start_undo, "secondary")
        self.undo_btn.grid(row=0, column=3, padx=(8, 0))

        self.open_log_btn = self._flat_btn(bar, "button.open_log", self._open_log, "secondary")
        self.open_log_btn.grid(row=0, column=4, padx=(8, 0))
        self.open_log_btn.configure(highlightbackground=c["border"])

        self.copy_btn = make_flat_button(bar, "", self._start_copy, "primary")
        self.copy_btn.grid(row=0, column=5, padx=(8, 0))

    def _path_row(self, parent: tk.Misc, row: int, label_key: str, var: tk.StringVar, command, btn_key: str):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        frame.columnconfigure(1, weight=1)
        label = ttk.Label(frame)
        self._bind_text(label, label_key)
        label.grid(row=0, column=0, sticky="w", padx=(0, 10))
        entry = ttk.Entry(frame, textvariable=var, font=font(10))
        entry.grid(row=0, column=1, sticky="ew")
        btn = self._flat_btn(frame, btn_key, command, "secondary")
        btn.grid(row=0, column=2, padx=(8, 0))
        return entry, btn

    def _init_sash(self) -> None:
        try:
            self.paned.sashpos(0, int(292 * self.scale))
        except tk.TclError:
            pass

    def _on_right_configure(self, event) -> None:
        try:
            reserve = 0
            if hasattr(self, "sort_btn"):
                reserve = self.sort_btn.winfo_reqwidth() + 18
            self.legend_label.configure(wraplength=max(160, event.width - 8 - reserve))
        except tk.TclError:
            pass

    def _on_tree_wheel(self, event):
        self.tree.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
        return "break"

    # ------------------------------------------------------------------ paths
    def _browse_source(self) -> None:
        if self.busy:
            return
        initial = self.source_var.get().strip() or self.cfg.last_source
        if not initial or not os.path.isdir(initial):
            candidate = str(Path(initial).parent) if initial else str(Path.home())
            initial = candidate if os.path.isdir(candidate) else str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=initial, title=self._t("dialog.choose_source"), mustexist=True
        )
        if chosen:
            self._set_var(self.source_var, os.path.normpath(chosen))
            self._invalidate_plan_if_needed()

    def _browse_dest(self) -> None:
        if self.busy:
            return
        initial = self.dest_var.get().strip() or self.cfg.last_destination
        if not initial or not os.path.isdir(initial):
            candidate = str(Path(initial).parent) if initial else str(Path.home())
            initial = candidate if os.path.isdir(candidate) else str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=initial, title=self._t("dialog.choose_destination"), mustexist=True
        )
        if chosen:
            self._set_var(self.dest_var, os.path.normpath(chosen))
            self._on_destination_changed()

    def _set_var(self, var: tk.Variable, value: str) -> None:
        self._setting_vars = True
        try:
            var.set(value)
        finally:
            self._setting_vars = False

    def _normalize_path_input(self, raw: str) -> str:
        return os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))

    @staticmethod
    def _is_same_or_inside(path: str, parent: str) -> bool:
        # realpath also resolves junctions/symlinks so a destination hidden
        # behind one cannot send the next scan back into its own output.
        p = os.path.normcase(os.path.realpath(os.path.abspath(path)))
        par = os.path.normcase(os.path.realpath(os.path.abspath(parent)))
        if p == par:
            return True
        if not par.endswith(os.sep):
            par += os.sep
        return p.startswith(par)

    def _on_source_trace(self, *_args) -> None:
        if self._setting_vars:
            return
        self._invalidate_plan_if_needed()

    def _on_dest_trace(self, *_args) -> None:
        if self._setting_vars:
            return
        self._on_destination_changed()

    def _on_destination_changed(self) -> None:
        if self.busy:
            return
        if self.run_done:
            self.run_done = False
        if self.scanned:
            # Destination is optional for "Scan" (preview only) but required to copy.
            self._update_summary()
            self._update_actions()

    def _invalidate_plan_if_needed(self) -> None:
        if self.busy or self.scan_result is None:
            return
        raw = self.source_var.get().strip()
        if not raw:
            self._invalidate_plan()
            return
        try:
            current = self._normalize_path_input(raw)
        except Exception:
            current = raw
        if os.path.normcase(current) == os.path.normcase(self.scan_result.root):
            return
        self._invalidate_plan()

    def _invalidate_plan(self) -> None:
        if self.busy:
            return
        self.scan_result = None
        self.scan_items = []
        self.items = []
        self.scanned = False
        self.run_done = False
        self.bucket = "all"
        self.folder_prefix = ""
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items([], keep_selection=False, reset_scroll=True)
        self._update_summary()
        self._update_actions()
        self._update_detail()

    # ------------------------------------------------------------------ language
    def _apply_language(self) -> None:
        for widget, option, key in list(self._text_bindings):
            try:
                widget.configure(**{option: self._t(key)})
            except tk.TclError:
                pass
        self.root.title(self._t("app.title"))
        self.grid.set_i18n(self.i18n)
        self._refresh_mode_combo()
        self._update_layout_label()
        self.grid.set_empty_text(self._grid_empty_text())
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_badge_resolver(self._badge_for)
        self.grid.refresh()
        self._update_summary()
        self._update_detail()
        self._update_actions()

    # ------------------------------------------------------------------ settings
    def _open_settings(self) -> None:
        if self.busy:
            return
        dialog_cfg = self.cfg.copy()
        dialog_cfg.language = self.i18n.language
        dlg = SettingsDialog(self.root, self.i18n, dialog_cfg)
        self.root.wait_window(dlg)
        new = dlg.result
        if new is None:
            return
        old = self.cfg
        new_language = new.language
        lang_changed = new_language != self.i18n.language
        ignore = {
            "language",
            "last_source",
            "last_destination",
            "allow_permanent_delete",
            "theme",
            "thumb_size",
            "sort_order",
            "thumb_cache_limit_mb",
            "thumb_cache_days",
            "log_keep_days",
        }
        non_lang_changed = any(
            getattr(old, name) != getattr(new, name)
            for name in Config.__dataclass_fields__
            if name not in ignore
        )
        theme_changed = old.theme != new.theme
        thumb_changed = old.thumb_size != new.thumb_size
        maintenance_changed = (
            old.thumb_cache_limit_mb != new.thumb_cache_limit_mb
            or old.thumb_cache_days != new.thumb_cache_days
            or old.log_keep_days != new.log_keep_days
        )
        self.cfg = new
        self.cfg.language = self.i18n.language
        self._setting_vars = True
        try:
            self.include_videos_var.set(new.include_videos)
            self.day_folders_var.set(new.day_folders)
        finally:
            self._setting_vars = False
        if lang_changed:
            self.i18n.set_language(new_language)
            self.cfg.language = self.i18n.language
        try:
            self.cfg.save()
        except OSError:
            pass
        if theme_changed:
            self._apply_theme()
        if thumb_changed:
            self.grid.set_thumb_size(new.thumb_size)
        if maintenance_changed:
            try:
                run_maintenance(self.cfg)
            except Exception:
                pass
        if lang_changed:
            self._apply_language()
        self._update_layout_label()
        if non_lang_changed and (self.scanned or self.scan_result is not None):
            # Filters / layout rules changed: re-scan automatically with the new rules.
            self._start_scan()
        elif non_lang_changed:
            self._update_summary()
            self._update_actions()
        else:
            self._update_summary()
            self._update_actions()

    # ------------------------------------------------------------------ tools
    def _open_tools_menu(self) -> None:
        if self.busy:
            return
        menu = themed_menu(self.root)
        menu.add_command(label=self._t("tools.duplicates"), command=self._open_duplicates_dialog)
        menu.add_command(label=self._t("tools.phone"), command=self._open_phone_dialog)
        x = self.tools_btn.winfo_rootx()
        y = self.tools_btn.winfo_rooty() + self.tools_btn.winfo_height() + 2
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _open_duplicates_dialog(self) -> None:
        if self.busy:
            return
        src = self.source_var.get().strip()
        if not src or not os.path.isdir(src):
            last = self.cfg.last_source
            src = last if last and os.path.isdir(last) else str(Path.home())
        dialog = DuplicatesDialog(
            self.root, self.i18n, initial_folder=src, rules=FilterRules(self.cfg.copy())
        )
        self.root.wait_window(dialog)

    def _open_phone_dialog(self) -> None:
        if self.busy:
            return
        dialog = PhoneDialog(self.root, self.i18n, on_use_source=self._use_phone_staging)
        self.root.wait_window(dialog)

    def _use_phone_staging(self, staging: str) -> None:
        if self.busy:
            return
        self._set_var(self.source_var, os.path.normpath(staging))
        self._invalidate_plan_if_needed()
        self._update_summary()
        self._update_actions()
        self._update_detail()

    # ------------------------------------------------------------------ preview re-targeting
    def _retarget_suggestions(self) -> list[str]:
        values: set[str] = set()
        for it in self.items:
            rel = it.target_rel
            if not rel:
                continue
            values.add(rel)
            parts = rel.split("\\")
            for k in range(1, len(parts)):
                values.add("\\".join(parts[:k]))
        return sorted(values, key=lambda s: s.casefold())

    def _menu_retarget(self, keys: list[str]) -> None:
        if self.busy:
            return
        by_key = {it.key: it for it in self.items}
        selected = [by_key[k] for k in keys if k in by_key]
        if not selected:
            return
        initial = selected[0].target_override or selected[0].target_rel
        raw = self._ask_target_override(initial)
        if raw is None:
            return
        try:
            normalized = normalize_target_override(raw)
        except ValueError:
            return
        changed = False
        for it in selected:
            if it.target_override != normalized:
                it.target_override = normalized
                changed = True
        if changed:
            self.run_done = False
            self._replan(reset_filters=False)

    def _menu_reset_target(self, keys: list[str]) -> None:
        if self.busy:
            return
        by_key = {it.key: it for it in self.items}
        changed = False
        for k in keys:
            it = by_key.get(k)
            if it is not None and it.target_override:
                it.target_override = ""
                changed = True
        if changed:
            self.run_done = False
            self._replan(reset_filters=False)

    def _ask_target_override(self, initial: str) -> str | None:
        t = self._t
        dlg = tk.Toplevel(self.root)
        dlg.title(t("retarget.title"))
        dlg.configure(bg=COLORS["bg"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        apply_titlebar_theme(dlg)
        outcome: dict[str, str | None] = {"value": None}

        outer = ttk.Frame(dlg, padding=14)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text=t("retarget.prompt"), style="Hint.TLabel", wraplength=480, justify="left"
        ).pack(anchor="w")
        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(10, 4))
        ttk.Label(row, text=t("retarget.label")).pack(side="left", padx=(0, 8))
        var = tk.StringVar(master=dlg, value=initial)
        combo = ttk.Combobox(
            row, textvariable=var, values=self._retarget_suggestions(), font=font(10)
        )
        combo.pack(side="left", fill="x", expand=True)
        error_label = tk.Label(
            outer,
            text="",
            bg=COLORS["bg"],
            fg=COLORS["danger"],
            font=font(9),
            anchor="w",
            justify="left",
            wraplength=480,
        )
        error_label.pack(fill="x", pady=(2, 0))
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(10, 0))

        def ok(_event=None):
            try:
                outcome["value"] = normalize_target_override(var.get())
            except ValueError:
                error_label.configure(text=t("retarget.error_body"))
                combo.focus_set()
                return "break"
            dlg.destroy()
            return "break"

        def cancel(_event=None):
            outcome["value"] = None
            dlg.destroy()
            return "break"

        ok_btn = make_flat_button(buttons, t("retarget.ok"), ok, "primary")
        ok_btn.pack(side="right")
        cancel_btn = make_flat_button(buttons, t("button.cancel"), cancel, "secondary")
        cancel_btn.pack(side="right", padx=(0, 8))
        dlg.bind("<Return>", ok)
        dlg.bind("<Escape>", cancel)
        dlg.protocol("WM_DELETE_WINDOW", cancel)

        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 2)
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        try:
            dlg.grab_set()
        except tk.TclError:
            pass
        combo.focus_set()
        combo.selection_range(0, "end")
        self.root.wait_window(dlg)
        return outcome["value"]

    def _on_option_change(self) -> None:
        if self.busy:
            return
        inc = bool(self.include_videos_var.get())
        days = bool(self.day_folders_var.get())
        if inc == self.cfg.include_videos and days == self.cfg.day_folders:
            return
        self.cfg.include_videos = inc
        self.cfg.day_folders = days
        try:
            self.cfg.save()
        except OSError:
            pass
        self.run_done = False
        self._update_layout_label()
        if self.scanned or self.scan_result is not None:
            self._replan(reset_filters=False)

    # ------------------------------------------------------------------ mode / undo state
    def _refresh_mode_combo(self) -> None:
        """Localized mode names in the combobox + selection matching cfg.mode."""
        labels = [self._t("mode.copy"), self._t("mode.move"), self._t("mode.hardlink")]
        self._setting_mode = True
        try:
            self.mode_combo.configure(values=labels)
            idx = self._mode_codes.index(self.cfg.mode) if self.cfg.mode in self._mode_codes else 0
            self.mode_combo.current(idx)
        finally:
            self._setting_mode = False

    def _on_mode_selected(self, _event=None) -> None:
        if self._setting_mode or self.busy:
            return
        idx = self.mode_combo.current()
        if not (0 <= idx < len(self._mode_codes)):
            return
        mode = self._mode_codes[idx]
        if mode == self.cfg.mode:
            return
        self.cfg.mode = mode
        try:
            self.cfg.save()
        except OSError:
            pass
        self.run_done = False
        self._update_actions()

    def _refresh_undo_state(self) -> None:
        try:
            self.undo_ready, self.undo_count = undo_info(self.last_log_path)
        except Exception:
            self.undo_ready, self.undo_count = False, 0

    # ------------------------------------------------------------------ tree / chips
    def _folder_items(self) -> list[MediaItem]:
        if not self.folder_prefix:
            return self.items
        p = self.folder_prefix
        prefix = p + "\\"
        return [it for it in self.items if it.target_rel == p or it.target_rel.startswith(prefix)]

    def _visible_items(self) -> list[MediaItem]:
        return sort_items(
            filter_by_bucket(self._folder_items(), self.bucket), self.cfg.sort_order
        )

    def _grid_empty_text(self) -> str:
        if self.busy == "scan":
            return self._t("grid.scanning")
        if not self.scanned:
            return self._t("grid.empty_no_scan")
        if not self.items:
            return self._t("summary.empty")
        return self._t("grid.empty_none")

    def _rebuild_tree(self) -> None:
        self._building_tree = True
        try:
            self.tree.delete(*self.tree.get_children())
            self._tree_iid_to_prefix = {}
            self._tree_prefix_to_iid = {}
            if not self.scanned or self.scan_result is None:
                self.tree_skip_label.configure(text="")
                return

            nodes: dict = {"children": {}, "included": 0}
            for it in self.items:
                node = nodes
                if it.included:
                    node["included"] += 1
                for part in it.target_rel.split("\\"):
                    child = node["children"].get(part)
                    if child is None:
                        child = {"children": {}, "included": 0}
                        node["children"][part] = child
                    node = child
                    if it.included:
                        node["included"] += 1

            root_iid = "__root__"
            root_label = self._t("tree.all_folders", count=nodes["included"])
            self.tree.insert("", "end", iid=root_iid, text=root_label, open=True)
            self._tree_iid_to_prefix[root_iid] = ""
            self._tree_prefix_to_iid[""] = root_iid

            def add_children(parent_iid: str, prefix: str, node: dict) -> None:
                for name in sorted(node["children"], key=lambda n: (n.casefold(), n)):
                    child = node["children"][name]
                    child_prefix = name if not prefix else prefix + "\\" + name
                    iid = "n::" + child_prefix
                    self.tree.insert(
                        parent_iid,
                        "end",
                        iid=iid,
                        text=f"{name}  ({child['included']})",
                        open=True,
                    )
                    self._tree_iid_to_prefix[iid] = child_prefix
                    self._tree_prefix_to_iid[child_prefix] = iid
                    add_children(iid, child_prefix, child)

            add_children(root_iid, "", nodes)

            if self.folder_prefix not in self._tree_prefix_to_iid:
                self.folder_prefix = ""
            iid = self._tree_prefix_to_iid.get(self.folder_prefix, root_iid)
            self.tree.selection_set(iid)
            self.tree.see(iid)
            self.tree_skip_label.configure(
                text=self._t(
                    "tree.auto_skipped",
                    folders=len(self.scan_result.skipped_folders),
                    files=len(self.scan_result.skipped_files),
                )
            )
        finally:
            self._building_tree = False

    def _on_tree_select(self, _event=None) -> None:
        if self._building_tree:
            return
        selection = self.tree.selection()
        if not selection:
            return
        prefix = self._tree_iid_to_prefix.get(selection[0], "")
        if prefix == self.folder_prefix:
            return
        self.folder_prefix = prefix
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items(self._visible_items(), keep_selection=True, reset_scroll=True)
        self._update_detail()

    def _rebuild_chips(self) -> None:
        for child in self.chips_frame.winfo_children():
            child.destroy()
        self.chip_buttons = []
        base = self._folder_items()
        counts = {
            "all": len(base),
            "included": sum(1 for it in base if it.included),
            "review": sum(1 for it in base if it.is_review),
            "nodate": sum(1 for it in base if it.date is None),
            "skipped": sum(1 for it in base if it.decision == DECISION_SKIP),
        }
        for bucket in ("all", "included", "review", "nodate", "skipped"):
            kind = "chip_active" if bucket == self.bucket else "chip"
            btn = make_flat_button(
                self.chips_frame,
                self._t(f"chip.{bucket}", count=counts[bucket]),
                lambda b=bucket: self._set_bucket(b),
                kind,
            )
            if self.busy is not None:
                set_flat_enabled(btn, False)
            btn.pack(side="left", padx=(0, 6))
            self.chip_buttons.append(btn)

    def _set_bucket(self, bucket: str) -> None:
        if self.busy or bucket == self.bucket:
            return
        self.bucket = bucket
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items(self._visible_items(), keep_selection=True, reset_scroll=True)
        self._update_detail()

    # ------------------------------------------------------------------ sorting / view
    def _open_sort_menu(self) -> None:
        if self.busy or not self.scanned or not self.items:
            return
        known = {key for key, _ in _SORT_OPTIONS}
        current = self.cfg.sort_order if self.cfg.sort_order in known else "folder_name"
        self.sort_var.set(current)
        menu = themed_menu(self.root)
        for order_key, label_key in _SORT_OPTIONS:
            menu.add_radiobutton(
                label=self._t(label_key),
                variable=self.sort_var,
                value=order_key,
                command=lambda key=order_key: self._set_sort_order(key),
            )
            if order_key in _SORT_SEPARATORS_AFTER:
                menu.add_separator()
        x = self.sort_btn.winfo_rootx()
        y = self.sort_btn.winfo_rooty() + self.sort_btn.winfo_height() + 2
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _set_sort_order(self, order: str) -> None:
        if self.busy:
            return
        known = {key for key, _ in _SORT_OPTIONS}
        if order not in known:
            order = "folder_name"
        self.sort_var.set(order)
        if order == self.cfg.sort_order:
            return
        self.cfg.sort_order = order
        try:
            self.cfg.save()
        except OSError:
            pass
        self._apply_sort()

    def _apply_sort(self) -> None:
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items(self._visible_items(), keep_selection=True, reset_scroll=True)
        self._update_detail()

    # ------------------------------------------------------------------ theme
    def _refresh_titlebar(self) -> None:
        """Re-apply the dark/light caption and repaint it right away.

        Windows 10 leaves the old caption colour until the window is activated
        by a click, so force the frame refresh after startup / theme switches.
        """
        if self._closing:
            return
        apply_titlebar_theme(self.root, force_repaint=True)

    def _on_root_map(self, event) -> None:
        # Re-apply after minimise/restore or withdraw/deiconify (the frame may be recreated).
        if event.widget is self.root and not self._closing:
            try:
                self.root.after(10, self._refresh_titlebar)
            except tk.TclError:
                pass

    def _apply_theme(self) -> None:
        """Re-colour the live main window after cfg.theme changed (or Windows flipped)."""
        set_theme(self.cfg.theme)
        configure_styles(self.root)
        restyle_buttons(self.root)
        self.grid.apply_theme()
        apply_titlebar_theme(self.root, force_repaint=True)

    def _poll_system_theme(self) -> None:
        if self._closing:
            return
        try:
            if self.cfg.theme == "system":
                wanted = resolve_theme("system")
                if wanted != active_theme():
                    self._apply_theme()
        except Exception:
            pass
        finally:
            if not self._closing:
                try:
                    self.root.after(3000, self._poll_system_theme)
                except tk.TclError:
                    pass

    # ------------------------------------------------------------------ planning / refresh
    def _replan(self, reset_filters: bool = False) -> None:
        if reset_filters:
            self.bucket = "all"
            self.folder_prefix = ""
        self.items = build_plan(self.scan_items, self.cfg) if self.scanned else []
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items(
            self._visible_items(),
            keep_selection=not reset_filters,
            reset_scroll=reset_filters,
        )
        self._update_summary()
        self._update_actions()
        self._update_detail()

    def _refresh_after_decision_change(self) -> None:
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items(self._visible_items(), keep_selection=True)
        self._update_summary()
        self._update_actions()
        self._update_detail()

    def _update_layout_label(self) -> None:
        sample = "2024\\07" + ("\\15" if self.cfg.day_folders else "")
        if self.cfg.include_videos:
            text = self._t(
                "label.layout_with_videos",
                layout=sample + "\\",
                video=sample + "\\" + self.cfg.video_folder + "\\",
            )
        else:
            text = self._t("label.layout", layout=sample + "\\")
        self.layout_label.configure(text=text)

    def _update_summary(self) -> None:
        if self.busy:
            return
        if not self.scanned:
            text = self._t("summary.idle")
        elif not self.items:
            text = self._t("summary.empty")
        else:
            counts = summarize(self.items)
            text = self._t(
                "summary.template",
                included=counts["included"],
                photos=counts["included_photos"],
                videos=counts["included_videos"],
                review=counts["review"],
                skipped=counts["skipped"],
                nodate=counts["nodate"],
            )
            if not self.cfg.include_videos:
                vids = sum(1 for it in self.scan_items if it.kind == KIND_VIDEO)
                if vids:
                    text += self._t("summary.videos_ignored", count=vids)
            if not self.dest_var.get().strip():
                text += self._t("summary.need_destination")
        self.summary_label.configure(text=text)

    def _update_actions(self) -> None:
        mode = self.cfg.mode if self.cfg.mode in MODES else MODE_COPY
        prefix = {MODE_COPY: "copy", MODE_MOVE: "move", MODE_HARDLINK: "link"}[mode]
        included = sum(1 for it in self.items if it.included)
        if included <= 0:
            label = self._t(f"button.{prefix}_zero")
        elif included == 1:
            label = self._t(f"button.{prefix}_one", count=1)
        else:
            label = self._t(f"button.{prefix}_count", count=included)
        self.copy_btn.configure(text=label)
        idle = self.busy is None
        has_dest = bool(self.dest_var.get().strip())
        set_flat_enabled(
            self.copy_btn,
            idle and self.scanned and included > 0 and not self.run_done and has_dest,
        )
        set_flat_enabled(self.scan_btn, idle)
        set_flat_enabled(self.settings_btn, idle)
        set_flat_enabled(self.sort_btn, idle and self.scanned and bool(self.items))
        set_flat_enabled(self.open_log_btn, idle and self._log_available())
        set_flat_enabled(self.undo_btn, idle and self.undo_ready)

    def _update_detail(self) -> None:
        if self.busy:
            return
        selected = self.grid.get_selected_items() if hasattr(self, "grid") else []
        if len(selected) == 1:
            it = selected[0]
            date_label = self._t(f"date_source.{it.date_source}")
            date_text = f"{date_label}  {it.date:%Y-%m-%d %H:%M}" if it.date is not None else date_label
            flags_text = self._flags_text(it.flags) or self._t("detail.none")
            text = self._t(
                "detail.item",
                name=it.source.name,
                target=it.target_rel + "\\",
                date=date_text,
                flags=flags_text,
            )
        elif len(selected) > 1:
            text = self._t("detail.selected_many", count=len(selected))
        else:
            text = self._t("detail.hint")
        self.detail_label.configure(text=text)

    def _flags_text(self, flags: list[str]) -> str:
        return ", ".join(self._t(f"flag.{flag}") for flag in flags)

    def _badge_for(self, item: MediaItem) -> tuple[str, str]:
        c = COLORS
        if not item.included:
            if item.is_review:
                return self._t("badge.review", flags=self._flags_text(item.flags)), c["warn"]
            return self._t("badge.not_copied"), c["danger"]
        if item.flags:
            return self._t("badge.flagged", flags=self._flags_text(item.flags)), c["warn"]
        if item.date is None:
            return self._t("badge.no_date"), c["purple"]
        if item.date_source == DATE_FILE_MODIFIED:
            return self._t("badge.file_date"), c["info"]
        if item.live_partner:
            return self._t("badge.live"), c["green"]
        if item.kind == KIND_VIDEO:
            return self._t("badge.video"), c["muted"]
        return "", c["muted"]

    # ------------------------------------------------------------------ busy / controls
    def _set_controls_busy(self, busy: bool) -> None:
        state = ["disabled"] if busy else ["!disabled"]
        self.source_entry.configure(state=state)
        self.dest_entry.configure(state=state)
        self.chk_videos.configure(state=state)
        self.chk_days.configure(state=state)
        self.mode_combo.configure(state="disabled" if busy else "readonly")
        for btn in (
            self.browse_source_btn,
            self.browse_dest_btn,
            self.tools_btn,
            self.help_btn,
            self.sort_btn,
        ):
            set_flat_enabled(btn, not busy)
        for btn in self.chip_buttons:
            set_flat_enabled(btn, not busy)
        if busy:
            self.cancel_btn.grid()
            set_flat_enabled(self.cancel_btn, True)
            self.progress.grid()
        else:
            self.cancel_btn.grid_remove()
            self.progress.grid_remove()
        self._update_actions()

    def _enter_busy(self, mode: str) -> None:
        self.busy = mode
        self.cancel_event = threading.Event()
        if mode == "scan":
            self.progress.configure(mode="indeterminate", value=0)
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
        self._set_controls_busy(True)

    def _leave_busy(self) -> None:
        self.busy = None
        self.cancel_event = None
        try:
            self.progress.stop()
        except tk.TclError:
            pass
        self.progress.configure(mode="determinate", value=0)
        self._set_controls_busy(False)

    # ------------------------------------------------------------------ scanning
    def _start_scan(self) -> None:
        if self.busy:
            return
        t = self._t
        src_raw = self.source_var.get().strip()
        if not src_raw:
            self._error("error.no_source")
            return
        source = self._normalize_path_input(src_raw)
        if not os.path.isdir(source):
            self._error("error.source_missing", path=source)
            return
        # Destination is optional here: scanning without one previews the
        # planned layout ("what would happen") and Copy asks for a folder later.
        dest_raw = self.dest_var.get().strip()
        dest = ""
        if dest_raw:
            dest = self._normalize_path_input(dest_raw)
            if os.path.exists(dest) and not os.path.isdir(dest):
                self._error("error.dest_is_file", path=dest)
                return
            if self._is_same_or_inside(dest, source):
                self._error("error.dest_inside_source")
                return

        self._set_var(self.source_var, source)
        if dest:
            self._set_var(self.dest_var, dest)
        self.cfg.last_source = source
        if dest:
            self.cfg.last_destination = dest
        try:
            self.cfg.save()
        except OSError:
            pass

        # reset any previous plan
        self.scan_result = None
        self.scan_items = []
        self.items = []
        self.scanned = False
        self.run_done = False
        self.bucket = "all"
        self.folder_prefix = ""
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_items([], keep_selection=False, reset_scroll=True)
        self.grid.set_empty_text(t("grid.scanning"))
        self.grid.refresh()

        self._enter_busy("scan")
        self.summary_label.configure(text=t("status.scanning", count=0))
        self.detail_label.configure(text=t("status.scanning_detail", path=source))

        cfg = self.cfg.copy()
        cancel = self.cancel_event
        thread = threading.Thread(
            target=self._scan_worker, args=(source, cfg, cancel), name="exiffold-scan", daemon=False
        )
        self.scan_thread = thread
        thread.start()

    def _scan_worker(self, source: str, cfg: Config, cancel: threading.Event) -> None:
        def report(count: int, rel: str) -> None:
            self._queue.put(("scan_progress", count, rel))

        try:
            rules = FilterRules(cfg)
            result = scan_folder(source, rules, cancel_event=cancel, progress=report)
            self._queue.put(("scan_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("scan_failed", f"{type(exc).__name__}: {exc}"))

    def _on_scan_progress(self, count: int, rel: str) -> None:
        self.summary_label.configure(text=self._t("status.scanning", count=count))
        if rel:
            self.detail_label.configure(text=self._t("status.scanning_detail", path=rel))

    def _on_scan_done(self, result: ScanResult) -> None:
        self.scan_thread = None
        self._leave_busy()
        if result.cancelled:
            self.scan_result = None
            self.scan_items = []
            self.items = []
            self.scanned = False
            self.bucket = "all"
            self.folder_prefix = ""
            self._rebuild_tree()
            self._rebuild_chips()
            self.grid.set_empty_text(self._grid_empty_text())
            self.grid.set_items([], keep_selection=False, reset_scroll=True)
            self.summary_label.configure(text=self._t("status.scan_cancelled"))
            self.detail_label.configure(text=self._t("detail.hint"))
            self._update_actions()
            return

        self.scan_result = result
        self.scan_items = list(result.items)
        self.scanned = True
        self.run_done = False
        self._replan(reset_filters=True)
        if result.errors:
            messagebox.showwarning(
                self._t("scan.warning_title"),
                self._t(
                    "scan.warning_body",
                    count=len(result.errors),
                    details=self._limited(result.errors),
                ),
                parent=self.root,
            )

    def _on_scan_failed(self, message: str) -> None:
        self.scan_thread = None
        self._leave_busy()
        self.scan_result = None
        self.scan_items = []
        self.items = []
        self.scanned = False
        self.bucket = "all"
        self.folder_prefix = ""
        self._rebuild_tree()
        self._rebuild_chips()
        self.grid.set_empty_text(self._grid_empty_text())
        self.grid.set_items([], keep_selection=False, reset_scroll=True)
        self.summary_label.configure(text=self._t("status.scan_failed", error=message))
        self.detail_label.configure(text=self._t("detail.hint"))
        self._update_actions()
        messagebox.showerror(self._t("error.title"), message, parent=self.root)

    # ------------------------------------------------------------------ copying
    def _start_copy(self) -> None:
        if self.busy or not self.scanned or self.scan_result is None:
            return
        included = sum(1 for it in self.items if it.included)
        if included <= 0:
            return
        t = self._t
        dest_raw = self.dest_var.get().strip()
        if not dest_raw:
            self._error("error.no_destination")
            return
        dest = self._normalize_path_input(dest_raw)
        if os.path.exists(dest) and not os.path.isdir(dest):
            self._error("error.dest_is_file", path=dest)
            return
        source = self.scan_result.root
        if not os.path.isdir(source):
            self._error("error.source_missing", path=source)
            return
        if self._is_same_or_inside(dest, source):
            self._error("error.dest_inside_source")
            return
        mode = self.cfg.mode if self.cfg.mode in MODES else MODE_COPY
        if mode == MODE_HARDLINK and not same_volume(source, dest):
            self._error("error.hardlink_cross_volume")
            return
        if mode == MODE_MOVE:
            if not messagebox.askyesno(
                t("confirm.move_title"),
                t("confirm.move_body", count=included),
                parent=self.root,
                icon="warning",
            ):
                return
        self._set_var(self.dest_var, dest)
        self.cfg.last_destination = dest
        try:
            self.cfg.save()
        except OSError:
            pass
        self.run_done = False
        self._enter_busy("copy")
        self.progress.configure(maximum=max(1, included), value=0)
        start_key = {
            MODE_COPY: "status.copying",
            MODE_MOVE: "status.moving",
            MODE_HARDLINK: "status.linking",
        }[mode]
        self.summary_label.configure(text=t(start_key, done=0, total=included, name=""))
        self.detail_label.configure(text="")
        self._update_actions()

        items = list(self.items)
        cfg = self.cfg.copy()
        scan_result = self.scan_result
        cancel = self.cancel_event
        try:
            log_dir = logs_dir()
        except OSError:
            log_dir = Path.cwd()
        thread = threading.Thread(
            target=self._copy_worker,
            args=(items, source, dest, cfg, log_dir, scan_result, cancel),
            name="exiffold-copy",
            daemon=False,
        )
        self.copy_thread = thread
        thread.start()

    def _copy_worker(
        self,
        items: list[MediaItem],
        source: str,
        dest: str,
        cfg: Config,
        log_dir: Path,
        scan_result: ScanResult | None,
        cancel: threading.Event,
    ) -> None:
        def report(done: int, total: int, name: str, target_rel: str, bytes_done: int) -> None:
            self._queue.put(("copy_progress", done, total, name, target_rel))

        try:
            result = execute_plan(
                items,
                source_root=source,
                destination_root=dest,
                cfg=cfg,
                log_dir=log_dir,
                scan_result=scan_result,
                progress=report,
                cancel_event=cancel,
            )
            self._queue.put(("copy_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("copy_failed", f"{type(exc).__name__}: {exc}"))

    def _on_copy_progress(self, done: int, total: int, name: str, target_rel: str) -> None:
        if self.busy != "copy":
            return
        try:
            self.progress.configure(value=min(done, max(1, total)))
        except tk.TclError:
            pass
        mode = self.cfg.mode if self.cfg.mode in MODES else MODE_COPY
        key = {
            MODE_COPY: "status.copying",
            MODE_MOVE: "status.moving",
            MODE_HARDLINK: "status.linking",
        }[mode]
        self.summary_label.configure(text=self._t(key, done=done, total=total, name=name))
        self.detail_label.configure(text=self._t("status.copying_detail", target=target_rel))

    def _on_copy_done(self, res: RunResult) -> None:
        t = self._t
        self.copy_thread = None
        self._leave_busy()
        mode = res.mode if res.mode in MODES else MODE_COPY
        prefix = {MODE_COPY: "copy", MODE_MOVE: "move", MODE_HARDLINK: "link"}[mode]
        if res.log_path:
            self.last_log_path = res.log_path
            self._refresh_undo_state()
        self.run_done = res.status == "completed"
        not_copied = res.skipped_user + res.skipped_flagged + res.cancelled
        if res.status == "cancelled":
            self.summary_label.configure(
                text=t(f"status.{prefix}_cancelled", copied=res.copied, skipped=not_copied, errors=res.errors)
            )
        else:
            self.summary_label.configure(
                text=t(
                    f"status.{prefix}_done",
                    copied=res.copied,
                    duplicates=res.skipped_duplicate,
                    skipped=res.skipped_user + res.skipped_flagged,
                    errors=res.errors,
                )
            )
        if res.log_path:
            self.detail_label.configure(text=t("status.log", path=res.log_path))
        else:
            self.detail_label.configure(text=t("detail.hint"))
        self._update_actions()

        body = t(
            f"{prefix}.result_body",
            copied=res.copied,
            renamed=res.copied_renamed,
            duplicates=res.skipped_duplicate,
            skipped=not_copied,
            errors=res.errors,
            duration=self._fmt_duration(res.duration),
            log=res.log_path or "-",
        )
        if res.errors:
            body += t("copy.problems_details", details=self._limited(res.error_messages))
            messagebox.showwarning(t(f"{prefix}.problems_title"), body, parent=self.root)
        elif res.status == "cancelled":
            messagebox.showinfo(t(f"{prefix}.cancelled_title"), body, parent=self.root)
        else:
            messagebox.showinfo(t(f"{prefix}.done_title"), body, parent=self.root)

    def _on_copy_failed(self, message: str) -> None:
        self.copy_thread = None
        self._leave_busy()
        self.summary_label.configure(text=self._t("status.copy_failed", error=message))
        self.detail_label.configure(text=self._t("detail.hint"))
        self._update_actions()
        messagebox.showerror(self._t("error.title"), message, parent=self.root)

    # ------------------------------------------------------------------ undo
    _UNDO_REASONS = {
        "changed since the run": "undo.reason.changed",
        "original path is occupied": "undo.reason.occupied",
        "original no longer exists": "undo.reason.original_missing",
        "not a link to the original anymore": "undo.reason.not_linked",
        "target is not a file": "undo.reason.not_file",
        "cannot compare with the original": "undo.reason.compare",
        "cannot read file info": "undo.reason.info",
    }

    def _undo_reason(self, reason: str) -> str:
        key = self._UNDO_REASONS.get(reason)
        return self._t(key) if key else reason

    def _undo_details(self, res: UndoResult) -> list[str]:
        lines = list(res.error_messages)
        for skipped in res.skipped_files:
            name = Path(skipped.get("target", "")).name
            lines.append(f"{name}: {self._undo_reason(skipped.get('reason', ''))}")
        return lines

    def _start_undo(self) -> None:
        if self.busy or not self.undo_ready or not self.last_log_path:
            return
        t = self._t
        if not messagebox.askyesno(
            t("undo.confirm_title"), t("undo.confirm_body"), parent=self.root, icon="warning"
        ):
            return
        log_path = self.last_log_path
        total = max(1, self.undo_count)
        self._enter_busy("undo")
        self.progress.configure(maximum=total, value=0)
        self.summary_label.configure(text=t("status.undoing", done=0, total=total, name=""))
        self.detail_label.configure(text="")
        self._update_actions()
        cancel = self.cancel_event
        thread = threading.Thread(
            target=self._undo_worker, args=(log_path, cancel), name="exiffold-undo", daemon=False
        )
        self.undo_thread = thread
        thread.start()

    def _undo_worker(self, log_path: str, cancel: threading.Event) -> None:
        def report(done: int, total: int, name: str) -> None:
            self._queue.put(("undo_progress", done, total, name))

        try:
            result = undo_run(log_path, progress=report, cancel_event=cancel)
            self._queue.put(("undo_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("undo_failed", f"{type(exc).__name__}: {exc}"))

    def _on_undo_progress(self, done: int, total: int, name: str) -> None:
        if self.busy != "undo":
            return
        try:
            self.progress.configure(value=min(done, max(1, total)))
        except tk.TclError:
            pass
        self.summary_label.configure(text=self._t("status.undoing", done=done, total=total, name=name))

    def _on_undo_done(self, res: UndoResult) -> None:
        t = self._t
        self.undo_thread = None
        if res.log_path:
            self.last_log_path = res.log_path
        self._refresh_undo_state()
        self.run_done = False
        self._leave_busy()
        if res.status == "cancelled":
            self.summary_label.configure(
                text=t(
                    "status.undo_cancelled",
                    removed=res.removed,
                    moved_back=res.moved_back,
                    skipped=res.skipped,
                    errors=res.errors,
                )
            )
        else:
            self.summary_label.configure(
                text=t(
                    "status.undo_done",
                    removed=res.removed,
                    moved_back=res.moved_back,
                    already_gone=res.already_gone,
                    skipped=res.skipped,
                    errors=res.errors,
                )
            )
        if res.log_path:
            self.detail_label.configure(text=t("status.log", path=res.log_path))
        else:
            self.detail_label.configure(text=t("detail.hint"))
        self._update_actions()

        if res.status == "cancelled":
            body = t(
                "undo.cancelled_body",
                removed=res.removed,
                moved_back=res.moved_back,
                already_gone=res.already_gone,
                skipped=res.skipped,
                errors=res.errors,
            )
            messagebox.showinfo(t("undo.cancelled_title"), body, parent=self.root)
            return

        body = t(
            "undo.result_body",
            removed=res.removed,
            moved_back=res.moved_back,
            already_gone=res.already_gone,
            skipped=res.skipped,
            errors=res.errors,
            folders=res.removed_folders,
            log=res.log_path or "-",
        )
        if res.errors:
            body += t("undo.problems_details", details=self._limited(self._undo_details(res)))
            messagebox.showwarning(t("undo.problems_title"), body, parent=self.root)
        else:
            if res.skipped_files:
                lines = [
                    f"{Path(s.get('target', '')).name}: {self._undo_reason(s.get('reason', ''))}"
                    for s in res.skipped_files
                ]
                body += t("undo.skipped_details", details=self._limited(lines))
            messagebox.showinfo(t("undo.done_title"), body, parent=self.root)

    def _on_undo_failed(self, message: str) -> None:
        self.undo_thread = None
        self._leave_busy()
        self.summary_label.configure(text=self._t("status.undo_failed", error=message))
        self._update_actions()
        messagebox.showerror(self._t("error.title"), message, parent=self.root)

    def _cancel_operation(self) -> None:
        if not self.busy or self.cancel_event is None:
            return
        self.cancel_event.set()
        set_flat_enabled(self.cancel_btn, False)
        self.summary_label.configure(text=self._t("status.cancelling"))

    def _fmt_duration(self, seconds: float) -> str:
        total = int(round(seconds))
        if total >= 60:
            minutes, secs = divmod(total, 60)
            return self._t("duration.min_sec", min=minutes, sec=secs)
        return self._t("duration.sec", sec=float(seconds))

    def _limited(self, lines: list[str], limit: int = 3) -> str:
        shown = "\n".join(lines[:limit])
        if len(lines) > limit:
            shown += "\n" + self._t("details.more", count=len(lines) - limit)
        return shown

    # ------------------------------------------------------------------ log
    def _log_available(self) -> bool:
        return bool(self.last_log_path and os.path.isfile(self.last_log_path))

    def _open_log(self) -> None:
        if not self._log_available():
            self._error("error.open_log_missing", path=self.last_log_path or "")
            return
        try:
            os.startfile(self.last_log_path)  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showerror(self._t("error.title"), str(exc), parent=self.root)

    # ------------------------------------------------------------------ grid callbacks
    def _on_grid_select(self) -> None:
        self._update_detail()

    def _on_thumb_ready(self, key: str, image) -> None:
        if self._closing:
            return
        try:
            self.grid.on_thumb_ready(key, image)
        except tk.TclError:
            pass

    def _on_toggle(self, keys: list[str]) -> None:
        if self.busy or not keys:
            return
        by_key = {it.key: it for it in self.items}
        changed = False
        for key in keys:
            it = by_key.get(key)
            if it is not None:
                it.toggle_decision()
                changed = True
        if not changed:
            return
        self.run_done = False
        self._refresh_after_decision_change()

    def _menu_set_decision(self, keys: list[str], decision: str) -> None:
        if self.busy:
            return
        by_key = {it.key: it for it in self.items}
        changed = False
        for key in keys:
            it = by_key.get(key)
            if it is None:
                continue
            if decision == DECISION_INCLUDE and it.included:
                continue
            if it.decision != decision:
                it.decision = decision
                changed = True
        if changed:
            self.run_done = False
            self._refresh_after_decision_change()

    def _open_item(self, item: MediaItem) -> None:
        if self.busy:
            return
        try:
            os.startfile(str(item.source))  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showerror(self._t("error.title"), f"{item.source.name}: {exc}", parent=self.root)

    def _show_in_folder(self, item: MediaItem) -> None:
        try:
            subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(str(item.source))])
        except OSError as exc:
            messagebox.showerror(self._t("error.title"), str(exc), parent=self.root)

    def _open_context_menu(self, x_root: int, y_root: int) -> None:
        if self.busy:
            return
        selected = self.grid.get_selected_items()
        if not selected:
            return
        keys = [it.key for it in selected]
        any_not_included = any(not it.included for it in selected)
        any_included = any(it.included for it in selected)
        t = self._t
        menu = themed_menu(self.root)
        # Note: Menu.add_command() returns None (it does not return the index),
        # so fetch the index from the menu itself after adding.
        menu.add_command(label=t("menu.open"), command=lambda: self._open_item(selected[0]))
        menu.add_command(
            label=t("menu.info"), command=lambda: self._show_item_info(selected[0])
        )
        if len(selected) != 1:
            menu.entryconfigure(menu.index("end"), state="disabled")
        menu.add_command(label=t("menu.show_in_folder"), command=lambda: self._show_in_folder(selected[0]))
        menu.add_separator()
        menu.add_command(
            label=t("menu.check"), command=lambda: self._menu_set_decision(keys, DECISION_INCLUDE)
        )
        if not any_not_included:
            menu.entryconfigure(menu.index("end"), state="disabled")
        menu.add_command(
            label=t("menu.uncheck"), command=lambda: self._menu_set_decision(keys, DECISION_SKIP)
        )
        if not any_included:
            menu.entryconfigure(menu.index("end"), state="disabled")
        menu.add_command(label=t("menu.check_all"), command=self._menu_check_all_shown)
        menu.add_command(label=t("menu.uncheck_all"), command=self._menu_uncheck_all_shown)
        menu.add_separator()
        menu.add_command(label=t("menu.copy_path"), command=lambda: self._copy_source_paths(selected))
        menu.add_command(
            label=t("menu.copy_files"), command=lambda: self._source_copy_move("copy", selected)
        )
        menu.add_command(
            label=t("menu.move_files"), command=lambda: self._source_copy_move("move", selected)
        )
        menu.add_separator()
        menu.add_command(label=t("menu.retarget"), command=lambda: self._menu_retarget(keys))
        menu.add_command(
            label=t("menu.reset_target"), command=lambda: self._menu_reset_target(keys)
        )
        if not any(it.target_override for it in selected):
            menu.entryconfigure(menu.index("end"), state="disabled")
        menu.add_separator()
        cleanup = themed_menu(menu)
        cleanup.add_command(
            label=t("menu.recycle"), command=lambda: self._source_recycle(selected)
        )
        if self.cfg.allow_permanent_delete:
            cleanup.add_command(
                label=t("menu.delete_permanent"),
                command=lambda: self._source_delete_permanent(selected),
            )
        menu.add_cascade(label=t("menu.source_cleanup"), menu=cleanup)
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()

    # ------------------------------------------------------------------ source actions
    def _expand_live_partners(self, items: list[MediaItem]) -> list[MediaItem]:
        """Add Live Photo partners for source file actions (keeps pairs together)."""
        by_key = {it.key: it for it in self.items}
        order = {it.key: i for i, it in enumerate(self.items)}
        out: dict[str, MediaItem] = {it.key: it for it in items}
        for it in items:
            partner = by_key.get(it.live_partner) if it.live_partner else None
            if partner is not None:
                out.setdefault(partner.key, partner)
        return sorted(out.values(), key=lambda x: order.get(x.key, 0))

    def _menu_check_all_shown(self) -> None:
        if self.busy:
            return
        changed = False
        for it in list(self.grid.items):
            if not it.included:
                it.decision = DECISION_INCLUDE
                changed = True
        if changed:
            self.run_done = False
            self._refresh_after_decision_change()

    def _menu_uncheck_all_shown(self) -> None:
        if self.busy:
            return
        changed = False
        for it in list(self.grid.items):
            if it.included:
                it.decision = DECISION_SKIP
                changed = True
        if changed:
            self.run_done = False
            self._refresh_after_decision_change()

    def _copy_source_paths(self, items: list[MediaItem]) -> None:
        if self.busy or not items:
            return
        text = "\r\n".join(str(it.source) for it in items)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self.detail_label.configure(text=self._t("source.paths_copied", count=len(items)))

    def _source_copy_move(self, action: str, items: list[MediaItem]) -> None:
        if self.busy or not items:
            return
        t = self._t
        expanded = self._expand_live_partners(items)
        partners = len(expanded) - len(items)
        src_root = self.scan_result.root if self.scan_result is not None else self.source_var.get().strip()
        initial = str(Path(src_root).parent) if src_root and os.path.isdir(src_root) else str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=initial,
            title=t(f"source.choose_target_title.{action}"),
            mustexist=True,
        )
        if not chosen:
            return
        dest = os.path.abspath(os.path.normpath(chosen))
        if src_root and self._is_same_or_inside(dest, src_root):
            self._error("source.folder_inside")
            return
        if os.path.exists(dest) and not os.path.isdir(dest):
            self._error("error.dest_is_file", path=dest)
            return
        body = t(f"source.{action}_confirm_body", count=len(expanded), dest=dest)
        if partners > 0:
            body += t("source.live_partner_note", count=partners)
        if not messagebox.askyesno(
            t(f"source.{action}_confirm_title"), body, parent=self.root, icon="warning"
        ):
            return
        self._start_source_action(action, expanded, dest)

    def _source_recycle(self, items: list[MediaItem]) -> None:
        if self.busy or not items:
            return
        t = self._t
        expanded = self._expand_live_partners(items)
        partners = len(expanded) - len(items)
        body = t("recycle.confirm_body", count=len(expanded))
        if partners > 0:
            body += t("source.live_partner_note", count=partners)
        if not messagebox.askyesno(
            t("recycle.confirm_title"), body, parent=self.root, icon="warning"
        ):
            return
        self._start_source_action("recycle", expanded)

    def _source_delete_permanent(self, items: list[MediaItem]) -> None:
        if self.busy or not items or not self.cfg.allow_permanent_delete:
            return
        expanded = self._expand_live_partners(items)
        partners = len(expanded) - len(items)
        if not self._confirm_permanent_delete(expanded, partners):
            return
        self._start_source_action("delete", expanded)

    def _confirm_permanent_delete(self, items: list[MediaItem], partners: int) -> bool:
        t = self._t
        keyword = t("source.delete_keyword")
        dlg = tk.Toplevel(self.root)
        dlg.title(t("source.delete_title"))
        dlg.configure(bg=COLORS["bg"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        apply_titlebar_theme(dlg)
        outcome = {"ok": False}
        outer = ttk.Frame(dlg, padding=16)
        outer.pack(fill="both", expand=True)

        tk.Label(
            outer,
            text=t("source.delete_prompt"),
            bg=COLORS["bg"],
            fg=COLORS["danger"],
            font=font(10, "bold"),
            justify="left",
            anchor="w",
            wraplength=520,
        ).pack(fill="x", anchor="w")
        total_size = sum(it.size for it in items)
        names = [it.source.name for it in items]
        lines = [t("source.list_header", count=len(items), size=format_bytes(total_size))]
        lines.extend("  " + n for n in names[:8])
        if len(names) > 8:
            lines.append("  " + t("details.more", count=len(names) - 8))
        tk.Label(
            outer,
            text="\n".join(lines),
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=font(10),
            justify="left",
            anchor="w",
            wraplength=520,
        ).pack(fill="x", anchor="w", pady=(10, 4))
        if partners > 0:
            tk.Label(
                outer,
                text=t("source.live_partner_note").strip(),
                bg=COLORS["bg"],
                fg=COLORS["warn"],
                font=font(9),
                justify="left",
                anchor="w",
                wraplength=520,
            ).pack(fill="x", anchor="w")
        tk.Label(
            outer,
            text=t("source.delete_type_hint", keyword=keyword),
            bg=COLORS["bg"],
            fg=COLORS["text"],
            font=font(10),
            justify="left",
            anchor="w",
        ).pack(fill="x", anchor="w", pady=(12, 4))
        var = tk.StringVar(master=dlg, value="")
        entry = ttk.Entry(outer, textvariable=var, font=font(11), width=28)
        entry.pack(anchor="w")
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(14, 0))

        def matches() -> bool:
            return var.get().strip().casefold() == keyword.casefold()

        def ok(_event=None):
            if not matches():
                return "break"
            outcome["ok"] = True
            dlg.destroy()
            return "break"

        def cancel(_event=None):
            outcome["ok"] = False
            dlg.destroy()
            return "break"

        delete_btn = make_flat_button(buttons, t("source.delete_button"), ok, "danger")
        delete_btn.pack(side="right")
        set_flat_enabled(delete_btn, False)

        def on_change(*_args):
            set_flat_enabled(delete_btn, matches())

        var.trace_add("write", on_change)
        cancel_btn = make_flat_button(buttons, t("button.cancel"), cancel, "secondary")
        cancel_btn.pack(side="right", padx=(0, 8))
        dlg.bind("<Return>", ok)
        dlg.bind("<Escape>", cancel)
        dlg.protocol("WM_DELETE_WINDOW", cancel)

        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 2)
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        try:
            dlg.grab_set()
        except tk.TclError:
            pass
        entry.focus_set()
        self.root.wait_window(dlg)
        return outcome["ok"]

    def _start_source_action(self, action: str, items: list[MediaItem], dest: str | None = None) -> None:
        if self.busy or not items:
            return
        self._source_action_running = action
        self._enter_busy("source")
        self.progress.configure(maximum=max(1, len(items)), value=0)
        self.summary_label.configure(
            text=self._t(f"source.progress.{action}", done=0, total=len(items), name="")
        )
        self.detail_label.configure(text="")
        self._update_actions()
        cancel = self.cancel_event
        try:
            log_dir = logs_dir()
        except OSError:
            log_dir = None
        thread = threading.Thread(
            target=self._source_worker,
            args=(action, list(items), dest, log_dir, cancel),
            name="exiffold-source",
            daemon=False,
        )
        self.source_thread = thread
        thread.start()

    def _source_worker(self, action: str, items: list[MediaItem], dest, log_dir, cancel) -> None:
        def report(done: int, total: int, name: str) -> None:
            self._queue.put(("source_progress", done, total, name))

        try:
            result = run_source_action(
                action,
                items,
                destination=dest,
                log_dir=log_dir,
                progress=report,
                cancel_event=cancel,
            )
            self._queue.put(("source_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("source_failed", f"{type(exc).__name__}: {exc}"))

    def _on_source_progress(self, done: int, total: int, name: str) -> None:
        if self.busy != "source":
            return
        try:
            self.progress.configure(value=min(done, max(1, total)))
        except tk.TclError:
            pass
        action = self._source_action_running or "copy"
        self.summary_label.configure(
            text=self._t(f"source.progress.{action}", done=done, total=total, name=name)
        )

    def _on_source_done(self, res: SourceActionResult) -> None:
        t = self._t
        self.source_thread = None
        self._source_action_running = None
        self._leave_busy()
        if res.removed_sources:
            removed = set(res.removed_sources)
            self.scan_items = [it for it in self.scan_items if str(it.source) not in removed]
            self.items = [it for it in self.items if str(it.source) not in removed]
            if self.scan_result is not None:
                self.scan_result.items = list(self.scan_items)
            self.run_done = False
            self._replan(reset_filters=False)
        else:
            self._update_actions()
        if res.log_path:
            self.detail_label.configure(text=t("status.log", path=res.log_path))

        size_text = format_bytes(res.bytes_processed)
        action = res.action
        if action == "copy":
            body = t(
                "source.result_body.copy",
                copied=res.copied,
                skipped=res.skipped_duplicate,
                renamed=res.renamed,
                gone=res.gone,
                errors=res.errors,
                size=size_text,
                dest=res.destination,
                log=res.log_path or "-",
            )
        elif action == "move":
            body = t(
                "source.result_body.move",
                moved=res.moved,
                skipped=res.skipped_duplicate,
                renamed=res.renamed,
                gone=res.gone,
                errors=res.errors,
                size=size_text,
                dest=res.destination,
                log=res.log_path or "-",
            )
        elif action == "recycle":
            body = t(
                "source.result_body.recycle",
                done=res.recycled,
                gone=res.gone,
                errors=res.errors,
                size=size_text,
                log=res.log_path or "-",
            )
        else:
            body = t(
                "source.result_body.delete",
                done=res.deleted,
                gone=res.gone,
                errors=res.errors,
                size=size_text,
                log=res.log_path or "-",
            )
        if res.cancelled:
            body += t("source.cancelled_note", count=res.cancelled)
        title = t(f"source.result_title.{action}")
        if res.errors:
            body += t("copy.problems_details", details=self._limited(res.error_messages))
            messagebox.showwarning(title, body, parent=self.root)
        else:
            messagebox.showinfo(title, body, parent=self.root)

    def _on_source_failed(self, message: str) -> None:
        self.source_thread = None
        self._source_action_running = None
        self._leave_busy()
        self.summary_label.configure(text=self._t("source.failed", error=message))
        self._update_actions()
        messagebox.showerror(self._t("error.title"), message, parent=self.root)

    def _show_item_info(self, item: MediaItem) -> None:
        if self.busy:
            return
        t = self._t
        dlg = tk.Toplevel(self.root)
        dlg.title(t("info.title"))
        dlg.configure(bg=COLORS["bg"])
        dlg.transient(self.root)
        dlg.minsize(600, 460)
        apply_titlebar_theme(dlg)
        outer = ttk.Frame(dlg, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        tree = ttk.Treeview(
            outer,
            columns=("value",),
            show="tree headings",
            selectmode="browse",
            height=19,
        )
        tree.heading("#0", text=t("info.property"), anchor="w")
        tree.heading("value", text=t("info.value"), anchor="w")
        tree.column("#0", width=230, minwidth=170, stretch=False, anchor="w")
        tree.column("value", width=420, minwidth=200, stretch=True, anchor="w")
        tree.tag_configure(
            "section",
            background=COLORS["section_bg"],
            foreground=COLORS["text"],
            font=font(10, "bold"),
        )
        tree.tag_configure(
            "field",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            font=font(10),
        )
        scroll = ttk.Scrollbar(outer, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        # ---- gather sections: (localized title, [(localized property, value)])
        sections: list[tuple[str, list[tuple[str, str]]]] = []

        kind_text = t("info.video") if item.kind == KIND_VIDEO else t("info.image")
        try:
            mtime = datetime.fromtimestamp(item.source.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            mtime = "-"
        sections.append(
            (
                t("info.sec_file"),
                [
                    (t("info.name"), item.source.name),
                    (t("info.folder"), str(item.source.parent)),
                    (t("info.size"), format_bytes(item.size)),
                    (t("info.type"), f"{kind_text}  ({item.source.suffix.lower() or '?'})"),
                    (t("info.modified"), mtime),
                ],
            )
        )

        if item.kind == KIND_IMAGE:
            img_rows = [(t(f"info.{fid}"), value) for fid, value in image_properties(item.source)]
            if img_rows:
                sections.append((t("info.sec_image"), img_rows))
            cam_rows = [(t(f"info.{fid}"), value) for fid, value in camera_properties(item.source)]
            if cam_rows:
                sections.append((t("info.sec_camera"), cam_rows))
                gps_rows = [(t(f"info.{fid}"), value) for fid, value in gps_properties(item.source)]
                if gps_rows:
                    sections.append((t("info.sec_gps"), gps_rows))
            else:
                sections.append(
                    (t("info.sec_camera"), [(t("info.exif"), t("info.no_exif"))])
                )

        partner_name = t("detail.none")
        if item.live_partner:
            partner = next((x for x in self.items if x.key == item.live_partner), None)
            partner_name = partner.source.name if partner is not None else Path(item.live_partner).name
        date_text = f"{item.date:%Y-%m-%d %H:%M:%S}" if item.date is not None else t("detail.none")
        sections.append(
            (
                t("info.sec_app"),
                [
                    (t("info.date"), date_text),
                    (t("info.date_source"), t(f"date_source.{item.date_source}")),
                    (t("info.target"), item.target_rel + "\\"),
                    (t("info.status"), t("info.included") if item.included else t("info.not_included")),
                    (t("info.flags"), self._flags_text(item.flags) or t("detail.none")),
                    (t("info.override"), item.target_override or t("detail.none")),
                    (t("info.live_partner"), partner_name),
                ],
            )
        )

        content_lines: list[str] = []
        first_field: str | None = None
        for si, (title, rows) in enumerate(sections):
            sid = f"s{si}"
            tree.insert("", "end", iid=sid, text=title, values=("",), open=True, tags=("section",))
            content_lines.append(title)
            for ri, (label, value) in enumerate(rows):
                fid = f"s{si}r{ri}"
                if first_field is None:
                    first_field = fid
                tree.insert(sid, "end", iid=fid, text=label, values=(value,), tags=("field",))
                content_lines.append(f"  {label}: {value}")
            content_lines.append("")
        content = "\n".join(content_lines).rstrip() + "\n"

        def copy_info() -> None:
            try:
                dlg.clipboard_clear()
                dlg.clipboard_append(content)
                dlg.update_idletasks()
            except tk.TclError:
                return

        def copy_selected(_event=None):
            sel = tree.selection()
            if not sel:
                return "break"
            values = tree.item(sel[0], "values")
            text = str(values[0]) if values else tree.item(sel[0], "text")
            try:
                dlg.clipboard_clear()
                dlg.clipboard_append(text)
                dlg.update_idletasks()
            except tk.TclError:
                pass
            return "break"

        tree.bind("<Control-c>", copy_selected)
        tree.bind("<Control-C>", copy_selected)

        buttons = ttk.Frame(outer)
        buttons.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        make_flat_button(buttons, t("info.copy_button"), copy_info, "secondary").pack(side="left")
        make_flat_button(buttons, t("button.close"), dlg.destroy, "primary").pack(side="right")
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        dlg.update_idletasks()
        w, h = max(680, dlg.winfo_reqwidth()), max(560, dlg.winfo_reqheight())
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        w, h = min(w, sw - 60), min(h, sh - 80)
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 2)
        dlg.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        try:
            dlg.grab_set()
        except tk.TclError:
            pass
        if first_field is not None:
            tree.selection_set(first_field)
            tree.focus(first_field)
        tree.focus_set()

    # ------------------------------------------------------------------ message loop
    def _poll(self) -> None:
        try:
            while True:
                try:
                    msg = self._queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_message(msg)
                except Exception:
                    traceback.print_exc()
            try:
                self.thumbs.poll()
            except Exception:
                traceback.print_exc()
        finally:
            if not self._closing:
                try:
                    self.root.after(40, self._poll)
                except tk.TclError:
                    pass

    def _handle_message(self, msg: tuple) -> None:
        kind = msg[0]
        if kind == "scan_progress":
            self._on_scan_progress(msg[1], msg[2])
        elif kind == "scan_done":
            self._on_scan_done(msg[1])
        elif kind == "scan_failed":
            self._on_scan_failed(msg[1])
        elif kind == "copy_progress":
            self._on_copy_progress(msg[1], msg[2], msg[3], msg[4])
        elif kind == "copy_done":
            self._on_copy_done(msg[1])
        elif kind == "copy_failed":
            self._on_copy_failed(msg[1])
        elif kind == "undo_progress":
            self._on_undo_progress(msg[1], msg[2], msg[3])
        elif kind == "undo_done":
            self._on_undo_done(msg[1])
        elif kind == "undo_failed":
            self._on_undo_failed(msg[1])
        elif kind == "source_progress":
            self._on_source_progress(msg[1], msg[2], msg[3])
        elif kind == "source_done":
            self._on_source_done(msg[1])
        elif kind == "source_failed":
            self._on_source_failed(msg[1])

    # ------------------------------------------------------------------ misc
    def _error(self, key: str, **kwargs) -> None:
        messagebox.showerror(self._t("error.title"), self._t(key, **kwargs), parent=self.root)

    def _on_close(self) -> None:
        if self.busy:
            if not messagebox.askyesno(
                self._t("confirm.exit_title"), self._t("confirm.exit_body"), parent=self.root
            ):
                return
            if self.cancel_event is not None:
                self.cancel_event.set()
        self.cfg.last_source = self.source_var.get().strip()
        self.cfg.last_destination = self.dest_var.get().strip()
        try:
            self.cfg.save()
        except OSError:
            pass
        self._closing = True
        try:
            self.thumbs.shutdown()
        except Exception:
            pass
        try:
            if self.busy is not None:
                if self.busy == "undo" and self.undo_thread is not None:
                    self.undo_thread.join(timeout=10)
                elif self.busy == "source" and self.source_thread is not None:
                    self.source_thread.join(timeout=10)
                elif self.copy_thread is not None:
                    self.copy_thread.join(timeout=10)
        except Exception:
            pass
        self.root.destroy()


__all__ = ["App", "APP_NAME"]
