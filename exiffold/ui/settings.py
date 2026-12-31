"""Modal settings dialog (language, layout defaults, filter rules)."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..core.cache import cache_stats, clear_thumb_cache
from ..core.config import (
    DEFAULT_EXCLUDED_FILE_PATTERNS,
    DEFAULT_EXCLUDED_FOLDERS,
    DEFAULT_ICON_NAME_PATTERNS,
    DEFAULT_MIN_BYTES,
    DEFAULT_MIN_LONG_EDGE,
    DEFAULT_SOFTWARE_FOLDERS,
    THUMB_SIZES,
    THEME_MODES,
    Config,
    is_valid_folder_name,
    thumbs_dir,
)
from ..core.duplicates import format_bytes
from ..core.planner import validate_event
from .theme import COLORS, apply_titlebar_theme, font, make_flat_button


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, i18n, cfg: Config):
        super().__init__(parent)
        self.i18n = i18n
        self._t = i18n.t
        self.cfg = cfg.copy()
        self.result: Config | None = None
        self._events: list[dict] = [dict(e) for e in self.cfg.events]

        self.title(self._t("settings.title"))
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())

        self._build()
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self._center_on(parent)
        apply_titlebar_theme(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()

    # -- layout ------------------------------------------------------------
    def _build(self) -> None:
        t = self._t
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)

        nb = ttk.Notebook(outer)
        nb.pack(fill="both", expand=True)
        general = ttk.Frame(nb, padding=16)
        filters = ttk.Frame(nb, padding=16)
        events = ttk.Frame(nb, padding=16)
        nb.add(general, text=t("settings.tab_general"))
        nb.add(events, text=t("settings.tab_events"))
        nb.add(filters, text=t("settings.tab_filters"))

        # ---- General tab
        general.columnconfigure(1, weight=1)
        ttk.Label(general, text=t("settings.language")).grid(row=0, column=0, sticky="w", pady=(0, 10))
        names = [self.i18n.language_name(code) for code in self.i18n.available]
        self._lang_names = names
        self._lang_codes = list(self.i18n.available)
        self.lang_var = tk.StringVar()
        self.lang_box = ttk.Combobox(
            general,
            textvariable=self.lang_var,
            values=names,
            state="readonly",
            width=24,
            font=font(10),
        )
        self.lang_box.grid(row=0, column=1, sticky="w", pady=(0, 10))
        if self.cfg.language in self._lang_codes:
            self.lang_box.current(self._lang_codes.index(self.cfg.language))
        elif names:
            self.lang_box.current(0)

        # Theme
        ttk.Label(general, text=t("settings.theme")).grid(row=1, column=0, sticky="w", pady=(0, 10))
        self._theme_codes = list(THEME_MODES)
        self._theme_labels = [t(f"theme.{code}") for code in self._theme_codes]
        self.theme_var = tk.StringVar(value=self._theme_labels[0])
        self.theme_box = ttk.Combobox(
            general,
            textvariable=self.theme_var,
            values=self._theme_labels,
            state="readonly",
            width=24,
            font=font(10),
        )
        theme = self.cfg.theme if self.cfg.theme in self._theme_codes else "light"
        self.theme_box.current(self._theme_codes.index(theme))
        self.theme_box.grid(row=1, column=1, sticky="w", pady=(0, 10))

        # Thumbnail size
        ttk.Label(general, text=t("settings.thumb_size")).grid(row=2, column=0, sticky="w", pady=(0, 12))
        self._thumb_codes = list(THUMB_SIZES)
        self._thumb_keys = ["thumb.very_small", "thumb.small", "thumb.medium", "thumb.large", "thumb.very_large"]
        self._thumb_labels = [
            t(key, px=px) for key, px in zip(self._thumb_keys, self._thumb_codes)
        ]
        self.thumb_var = tk.StringVar(value=self._thumb_labels[2])
        self.thumb_box = ttk.Combobox(
            general,
            textvariable=self.thumb_var,
            values=self._thumb_labels,
            state="readonly",
            width=34,
            font=font(10),
        )
        thumb = self.cfg.thumb_size if self.cfg.thumb_size in self._thumb_codes else 128
        self.thumb_box.current(self._thumb_codes.index(thumb))
        self.thumb_box.grid(row=2, column=1, sticky="w", pady=(0, 12))

        self.inc_videos_var = tk.BooleanVar(value=self.cfg.include_videos)
        self.day_folders_var = tk.BooleanVar(value=self.cfg.day_folders)
        self.pair_live_var = tk.BooleanVar(value=self.cfg.pair_live_photos)
        self.allow_delete_var = tk.BooleanVar(value=self.cfg.allow_permanent_delete)
        ttk.Checkbutton(general, text=t("settings.include_videos"), variable=self.inc_videos_var).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=3
        )
        ttk.Checkbutton(general, text=t("settings.day_folders"), variable=self.day_folders_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=3
        )
        ttk.Checkbutton(general, text=t("settings.pair_live"), variable=self.pair_live_var).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=3
        )
        ttk.Checkbutton(
            general, text=t("settings.allow_permanent_delete"), variable=self.allow_delete_var
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=3)
        ttk.Label(
            general,
            text=t("settings.allow_permanent_delete_hint"),
            style="Hint.TLabel",
            wraplength=520,
            justify="left",
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=(24, 0), pady=(0, 6))

        ttk.Label(general, text=t("settings.video_folder")).grid(row=8, column=0, sticky="w", pady=(14, 0))
        self.video_folder_var = tk.StringVar(value=self.cfg.video_folder)
        self.video_folder_entry = ttk.Entry(general, textvariable=self.video_folder_var, width=24, font=font(10))
        self.video_folder_entry.grid(row=8, column=1, sticky="w", pady=(14, 0))

        ttk.Label(
            general,
            text=t("settings.video_folder_hint"),
            style="Hint.TLabel",
            wraplength=520,
            justify="left",
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))

        ttk.Label(
            general,
            text=t("settings.defaults_hint"),
            style="Hint.TLabel",
            wraplength=520,
            justify="left",
        ).grid(row=10, column=0, columnspan=2, sticky="w", pady=(16, 0))

        # ---- Cache and logs
        cache = ttk.Labelframe(general, text=t("settings.cache_group"), padding=(12, 8))
        cache.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        cache.columnconfigure(1, weight=1)
        ttk.Label(cache, text=t("settings.cache_label")).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.cache_usage_label = ttk.Label(cache, text="", style="Strong.TLabel")
        self.cache_usage_label.grid(row=0, column=1, sticky="w")
        self.clear_cache_btn = make_flat_button(
            cache, t("settings.clear_cache"), self._clear_cache, "secondary"
        )
        self.clear_cache_btn.grid(row=0, column=2, sticky="e")
        self._cache_count = 0
        self._cache_size = 0
        self.cache_limit_var = tk.StringVar(value=str(self.cfg.thumb_cache_limit_mb))
        self.cache_days_var = tk.StringVar(value=str(self.cfg.thumb_cache_days))
        self.log_days_var = tk.StringVar(value=str(self.cfg.log_keep_days))
        fields = ttk.Frame(cache)
        fields.grid(row=1, column=0, columnspan=3, sticky="w", pady=(10, 0))
        for col_i, (label_key, var) in enumerate(
            (
                ("settings.cache_limit", self.cache_limit_var),
                ("settings.cache_days", self.cache_days_var),
                ("settings.log_days", self.log_days_var),
            )
        ):
            base = col_i * 2
            ttk.Label(fields, text=t(label_key)).grid(
                row=0, column=base, sticky="w", padx=(0 if col_i == 0 else 18, 0)
            )
            ttk.Entry(fields, textvariable=var, width=6, font=font(10)).grid(
                row=0, column=base + 1, sticky="w", padx=(8, 0)
            )
        ttk.Label(
            cache,
            text=t("settings.cache_hint"),
            style="Hint.TLabel",
            wraplength=640,
            justify="left",
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self._refresh_cache_usage()

        # ---- Filtering tab
        filters.columnconfigure(0, weight=1)
        filters.columnconfigure(1, weight=1)
        filters.rowconfigure(1, weight=1)
        filters.rowconfigure(2, weight=1)

        thresholds = ttk.Labelframe(filters, text=t("settings.thresholds"), padding=(12, 8))
        thresholds.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        thresholds.columnconfigure(1, weight=1)
        self.min_kb_var = tk.StringVar(value=str(self.cfg.min_bytes // 1000))
        self.min_edge_var = tk.StringVar(value=str(self.cfg.min_long_edge))
        ttk.Label(thresholds, text=t("settings.min_kb")).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(thresholds, textvariable=self.min_kb_var, width=8, font=font(10)).grid(
            row=0, column=1, sticky="w", padx=(12, 0), pady=3
        )
        ttk.Label(thresholds, text=t("settings.min_edge")).grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(thresholds, textvariable=self.min_edge_var, width=8, font=font(10)).grid(
            row=1, column=1, sticky="w", padx=(12, 0), pady=3
        )

        self.txt_excluded_folders = self._add_list_editor(
            filters, 1, 0, "settings.excluded_folders", self.cfg.excluded_folders
        )
        self.txt_excluded_files = self._add_list_editor(
            filters, 1, 1, "settings.excluded_files", self.cfg.excluded_file_patterns
        )
        self.txt_icon_patterns = self._add_list_editor(
            filters, 2, 0, "settings.icon_patterns", self.cfg.icon_name_patterns
        )
        self.txt_software_folders = self._add_list_editor(
            filters, 2, 1, "settings.software_folders", self.cfg.software_folders
        )

        ttk.Label(
            filters,
            text=t("settings.filter_hint"),
            style="Hint.TLabel",
            wraplength=640,
            justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))

        # ---- Events tab
        self._build_events_tab(events)

        # ---- bottom buttons
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(12, 0))
        self.btn_reset = make_flat_button(
            buttons, t("settings.reset_defaults"), self._reset_filters, kind="secondary"
        )
        self.btn_reset.pack(side="left")
        self.btn_save = make_flat_button(buttons, t("settings.ok"), self._save, kind="primary")
        self.btn_save.pack(side="right")
        self.btn_cancel = make_flat_button(buttons, t("button.cancel"), self._cancel, kind="secondary")
        self.btn_cancel.pack(side="right", padx=(0, 8))

    def _build_events_tab(self, tab: ttk.Frame) -> None:
        t = self._t
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        ttk.Label(
            tab,
            text=t("settings.events_hint"),
            style="Hint.TLabel",
            wraplength=640,
            justify="left",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 10))

        form = ttk.Frame(tab)
        form.grid(row=1, column=0, sticky="ew")
        self.ev_name_var = tk.StringVar()
        self.ev_start_var = tk.StringVar()
        self.ev_end_var = tk.StringVar()
        ttk.Label(form, text=t("settings.ev_name")).grid(row=0, column=0, sticky="w")
        self.ev_name_entry = ttk.Entry(form, textvariable=self.ev_name_var, width=20, font=font(10))
        self.ev_name_entry.grid(row=0, column=1, sticky="w", padx=(8, 14))
        ttk.Label(form, text=t("settings.ev_start")).grid(row=0, column=2, sticky="w")
        ttk.Entry(form, textvariable=self.ev_start_var, width=12, font=font(10)).grid(
            row=0, column=3, sticky="w", padx=(8, 14)
        )
        ttk.Label(form, text=t("settings.ev_end")).grid(row=0, column=4, sticky="w")
        ttk.Entry(form, textvariable=self.ev_end_var, width=12, font=font(10)).grid(
            row=0, column=5, sticky="w", padx=(8, 0)
        )
        self.ev_add_btn = make_flat_button(form, t("settings.ev_add"), self._add_event, "secondary")
        self.ev_add_btn.grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.ev_remove_btn = make_flat_button(form, t("settings.ev_remove"), self._remove_event, "secondary")
        self.ev_remove_btn.grid(row=1, column=2, columnspan=2, sticky="w", pady=(10, 0))

        tree_wrap = ttk.Frame(tab)
        tree_wrap.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        tree_wrap.columnconfigure(0, weight=1)
        tree_wrap.rowconfigure(0, weight=1)
        self.events_tree = ttk.Treeview(
            tree_wrap, columns=("name", "start", "end"), show="headings", height=6, selectmode="browse"
        )
        for col, key, width in (
            ("name", "settings.ev_col_name", 240),
            ("start", "settings.ev_col_start", 130),
            ("end", "settings.ev_col_end", 130),
        ):
            self.events_tree.heading(col, text=t(key), anchor="w")
            self.events_tree.column(col, width=width, anchor="w")
        sb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.events_tree.yview)
        self.events_tree.configure(yscrollcommand=sb.set)
        self.events_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self._refresh_events_tree()

    def _refresh_events_tree(self) -> None:
        self.events_tree.delete(*self.events_tree.get_children())
        for i, event in enumerate(self._events):
            self.events_tree.insert("", "end", iid=str(i), values=(event["name"], event["start"], event["end"]))

    def _add_event(self) -> None:
        t = self._t
        try:
            event = validate_event(self.ev_name_var.get(), self.ev_start_var.get(), self.ev_end_var.get())
        except ValueError as exc:
            reason = str(exc)
            if reason == "invalid name":
                key = "settings.ev_error_name"
            elif reason == "start after end":
                key = "settings.ev_error_range"
            else:
                key = "settings.ev_error_date"
            messagebox.showerror(
                t("settings.error_title"), t(key), parent=self
            )
            return
        if any(e["name"].casefold() == event["name"].casefold() for e in self._events):
            messagebox.showerror(
                t("settings.error_title"), t("settings.ev_error_duplicate"), parent=self
            )
            return
        self._events.append(event)
        self._refresh_events_tree()
        self.ev_name_var.set("")
        self.ev_start_var.set("")
        self.ev_end_var.set("")
        self.ev_name_entry.focus_set()

    def _remove_event(self) -> None:
        selection = self.events_tree.selection()
        if not selection:
            return
        try:
            idx = int(selection[0])
        except ValueError:
            return
        if 0 <= idx < len(self._events):
            self._events.pop(idx)
            self._refresh_events_tree()

    def _add_list_editor(self, parent: tk.Misc, row: int, col: int, label_key: str, values: list[str]) -> tk.Text:
        t = self._t
        c = COLORS
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=col, sticky="nsew", padx=(0, 10) if col == 0 else (10, 0), pady=4)
        ttk.Label(frame, text=t(label_key)).pack(anchor="w", pady=(0, 3))
        wrap = tk.Frame(
            frame,
            bg=c["panel"],
            highlightthickness=1,
            highlightbackground=c["border"],
            highlightcolor=c["accent"],
        )
        wrap.pack(fill="both", expand=True)
        txt = tk.Text(
            wrap,
            height=6,
            width=32,
            wrap="none",
            bd=0,
            relief="flat",
            bg=c["panel"],
            fg=c["text"],
            insertbackground=c["text"],
            font=font(9),
            padx=6,
            pady=4,
            highlightthickness=0,
        )
        sb = ttk.Scrollbar(wrap, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        self._set_text(txt, values)
        return txt

    @staticmethod
    def _set_text(txt: tk.Text, values: list[str]) -> None:
        txt.delete("1.0", "end")
        txt.insert("1.0", "\n".join(values))

    @staticmethod
    def _read_text(txt: tk.Text) -> list[str]:
        out: list[str] = []
        for line in txt.get("1.0", "end").splitlines():
            s = line.strip()
            if s and s not in out:
                out.append(s)
        return out

    def _center_on(self, parent: tk.Misc) -> None:
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = px + max(0, (pw - w) // 2)
            y = py + max(0, (ph - h) // 2)
        except tk.TclError:
            x = y = 0
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h))
        self.geometry(f"+{x}+{y}")

    # -- cache / logs ------------------------------------------------------
    def _refresh_cache_usage(self) -> None:
        try:
            count, size = cache_stats(thumbs_dir())
        except OSError:
            count, size = 0, 0
        self._cache_count, self._cache_size = count, size
        self.cache_usage_label.configure(
            text=self._t("settings.cache_usage", size=format_bytes(size), files=f"{count:,}")
        )

    def _clear_cache(self) -> None:
        t = self._t
        self._refresh_cache_usage()
        count, size = self._cache_count, self._cache_size
        if count <= 0:
            return
        if not messagebox.askyesno(
            t("settings.clear_cache_confirm_title"),
            t(
                "settings.clear_cache_confirm_body",
                size=format_bytes(size),
                files=f"{count:,}",
            ),
            parent=self,
            icon="warning",
        ):
            return
        try:
            removed, freed = clear_thumb_cache(thumbs_dir())
        except OSError:
            removed, freed = 0, 0
        self._refresh_cache_usage()
        messagebox.showinfo(
            t("settings.clear_cache_done_title"),
            t("settings.clear_cache_done_body", size=format_bytes(freed), files=f"{removed:,}"),
            parent=self,
        )

    # -- actions -----------------------------------------------------------
    def _reset_filters(self) -> None:
        self.min_kb_var.set(str(DEFAULT_MIN_BYTES // 1000))
        self.min_edge_var.set(str(DEFAULT_MIN_LONG_EDGE))
        self._set_text(self.txt_excluded_folders, list(DEFAULT_EXCLUDED_FOLDERS))
        self._set_text(self.txt_excluded_files, list(DEFAULT_EXCLUDED_FILE_PATTERNS))
        self._set_text(self.txt_icon_patterns, list(DEFAULT_ICON_NAME_PATTERNS))
        self._set_text(self.txt_software_folders, list(DEFAULT_SOFTWARE_FOLDERS))

    def _cancel(self) -> None:
        self.result = None
        self.destroy()

    def _save(self) -> None:
        t = self._t
        try:
            kb = int(self.min_kb_var.get().strip())
            edge = int(self.min_edge_var.get().strip())
            if kb < 0 or edge < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                t("settings.error_title"), t("settings.error_numbers"), parent=self
            )
            return

        try:
            cache_limit = int(self.cache_limit_var.get().strip())
            cache_days = int(self.cache_days_var.get().strip())
            log_days = int(self.log_days_var.get().strip())
            if cache_limit < 0 or cache_days < 0 or log_days < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                t("settings.error_title"), t("settings.error_cache_numbers"), parent=self
            )
            return

        video_folder = self.video_folder_var.get().strip()
        if not is_valid_folder_name(video_folder):
            messagebox.showerror(
                t("settings.error_title"), t("settings.error_video_folder"), parent=self
            )
            self.video_folder_entry.focus_set()
            return

        idx = self.lang_box.current()
        language = self._lang_codes[idx] if 0 <= idx < len(self._lang_codes) else self.cfg.language
        theme_idx = self.theme_box.current()
        theme = self._theme_codes[theme_idx] if 0 <= theme_idx < len(self._theme_codes) else self.cfg.theme
        thumb_idx = self.thumb_box.current()
        thumb = self._thumb_codes[thumb_idx] if 0 <= thumb_idx < len(self._thumb_codes) else self.cfg.thumb_size

        new = self.cfg.copy()
        new.language = language
        new.theme = theme
        new.thumb_size = thumb
        new.thumb_cache_limit_mb = cache_limit
        new.thumb_cache_days = cache_days
        new.log_keep_days = log_days
        new.include_videos = bool(self.inc_videos_var.get())
        new.day_folders = bool(self.day_folders_var.get())
        new.pair_live_photos = bool(self.pair_live_var.get())
        new.allow_permanent_delete = bool(self.allow_delete_var.get())
        new.events = [dict(e) for e in self._events]
        new.video_folder = video_folder
        new.min_bytes = kb * 1000
        new.min_long_edge = edge
        new.excluded_folders = self._read_text(self.txt_excluded_folders)
        new.excluded_file_patterns = self._read_text(self.txt_excluded_files)
        new.icon_name_patterns = self._read_text(self.txt_icon_patterns)
        new.software_folders = self._read_text(self.txt_software_folders)
        self.result = new
        self.destroy()
