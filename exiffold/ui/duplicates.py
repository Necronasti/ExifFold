"""Modal duplicate-finder dialog (size + SHA-256, with optional safe cleanup)."""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from send2trash import send2trash

from ..core.duplicates import DuplicateReport, find_duplicates, format_bytes
from ..core.filters import FilterRules
from .theme import COLORS, apply_titlebar_theme, font, make_flat_button, set_flat_enabled


class DuplicatesDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, i18n, *, initial_folder: str, rules: FilterRules):
        super().__init__(parent)
        self.i18n = i18n
        self._t = i18n.t
        self._rules = rules
        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._closing = False
        self._cancel_event: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._report: DuplicateReport | None = None
        self._nodes: dict[str, Path] = {}
        self._mode_codes = ["exact", "similar"]

        self.title(self._t("dup.title"))
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.minsize(900, 580)
        self._build(initial_folder)
        self._center_on(parent)
        apply_titlebar_theme(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.after(60, self._poll)

    # -- layout --------------------------------------------------------------
    def _build(self, initial_folder: str) -> None:
        t = self._t
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        top = ttk.Frame(outer)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text=t("dup.folder")).grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.folder_var = tk.StringVar(master=self, value=initial_folder)
        self.folder_entry = ttk.Entry(top, textvariable=self.folder_var, font=font(10))
        self.folder_entry.grid(row=0, column=1, sticky="ew")
        self.browse_btn = make_flat_button(top, t("button.browse"), self._browse, "secondary")
        self.browse_btn.grid(row=0, column=2, padx=(8, 0))
        self.scan_btn = make_flat_button(top, t("dup.scan"), self._start_scan, "primary")
        self.scan_btn.grid(row=0, column=3, padx=(8, 0))

        mode_row = ttk.Frame(outer)
        mode_row.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(mode_row, text=t("dup.mode")).grid(row=0, column=0, sticky="w", padx=(0, 10))
        self._mode_labels = [t("dup.mode_exact"), t("dup.mode_similar")]
        self.mode_var = tk.StringVar(master=self, value=self._mode_labels[0])
        self.mode_box = ttk.Combobox(
            mode_row,
            textvariable=self.mode_var,
            values=self._mode_labels,
            state="readonly",
            width=22,
            font=font(10),
        )
        self.mode_box.current(0)
        self.mode_box.grid(row=0, column=1, sticky="w")
        self.mode_box.bind("<<ComboboxSelected>>", self._on_mode_selected)
        self.hint_label = ttk.Label(
            mode_row, text="", style="Hint.TLabel", justify="left", wraplength=560
        )
        self.hint_label.grid(row=0, column=2, sticky="w", padx=(14, 0))

        status_row = ttk.Frame(outer)
        status_row.grid(row=2, column=0, sticky="ew", pady=(10, 8))
        status_row.columnconfigure(0, weight=1)
        self.summary_label = ttk.Label(status_row, style="Strong.TLabel", width=1, anchor="w")
        self.summary_label.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(status_row, mode="determinate", length=180)
        self.progress.grid(row=0, column=1, padx=(10, 6), sticky="ew")
        self.progress.grid_remove()
        self.cancel_btn = make_flat_button(status_row, t("button.cancel"), self._cancel, "secondary")
        self.cancel_btn.grid(row=0, column=2)
        self.cancel_btn.grid_remove()

        tree_frame = ttk.Frame(outer)
        tree_frame.grid(row=3, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            tree_frame,
            columns=("path", "size", "modified"),
            show="tree headings",
            selectmode="browse",
            height=14,
        )
        self.tree.heading("#0", text=t("dup.col_item"), anchor="w")
        self.tree.heading("path", text=t("dup.col_path"), anchor="w")
        self.tree.heading("size", text=t("dup.col_size"), anchor="e")
        self.tree.heading("modified", text=t("dup.col_modified"), anchor="w")
        self.tree.column("#0", width=380, minwidth=220, stretch=True)
        self.tree.column("path", width=420, minwidth=180, stretch=True)
        self.tree.column("size", width=100, minwidth=70, stretch=False, anchor="e")
        self.tree.column("modified", width=140, minwidth=110, stretch=False)
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<Double-1>", lambda _e: self._open_location())

        bottom = ttk.Frame(outer)
        bottom.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.open_btn = make_flat_button(bottom, t("dup.open_location"), self._open_location, "secondary")
        self.open_btn.pack(side="left")
        self.recycle_btn = make_flat_button(
            bottom, t("dup.recycle"), self._recycle_extras, "secondary"
        )
        self.recycle_btn.pack(side="left", padx=(8, 0))
        set_flat_enabled(self.recycle_btn, False)
        self.close_btn = make_flat_button(bottom, t("dup.close"), self._close, "primary")
        self.close_btn.pack(side="right")

        self._update_hint()
        self._show_idle_summary()
        self._update_open_button()

    # -- mode ---------------------------------------------------------------
    def _current_mode(self) -> str:
        idx = self.mode_box.current()
        return self._mode_codes[idx] if 0 <= idx < len(self._mode_codes) else "exact"

    def _update_hint(self) -> None:
        key = "dup.similar_hint" if self._current_mode() == "similar" else ""
        self.hint_label.configure(text=self._t(key) if key else "")

    def _show_idle_summary(self) -> None:
        if self._current_mode() == "similar":
            self.summary_label.configure(text=self._t("dup.similar_summary_empty", files=0))
        else:
            self.summary_label.configure(text=self._t("dup.summary_empty", files=0))

    def _on_mode_selected(self, _event=None) -> None:
        self._update_hint()
        # A report from the other mode no longer applies.
        if self._report is not None and self._report.mode != self._current_mode():
            self._report = None
            self._clear_tree()
            set_flat_enabled(self.recycle_btn, False)
            self._update_open_button()
        if self._report is None and not self._busy:
            self._show_idle_summary()

    def _center_on(self, parent: tk.Misc) -> None:
        w, h = 1120, 680
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(w, sw - 60)
            h = min(h, sh - 90)
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2 - 12)
        except tk.TclError:
            x = y = 0
            sw = sh = 0
        try:
            self.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    # -- controls --------------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = ["disabled"] if busy else ["!disabled"]
        self.folder_entry.configure(state=state)
        self.mode_box.configure(state="disabled" if busy else "readonly")
        set_flat_enabled(self.browse_btn, not busy)
        set_flat_enabled(self.scan_btn, not busy)
        set_flat_enabled(self.open_btn, not busy)
        set_flat_enabled(self.close_btn, not busy)
        set_flat_enabled(self.recycle_btn, (not busy) and self._has_duplicates())
        if busy:
            self.progress.grid()
            self.cancel_btn.grid()
            set_flat_enabled(self.cancel_btn, True)
        else:
            self.progress.stop()
            self.progress.grid_remove()
            self.cancel_btn.grid_remove()

    def _has_duplicates(self) -> bool:
        return bool(self._report and self._report.duplicates > 0)

    def _update_open_button(self) -> None:
        set_flat_enabled(self.open_btn, bool(self.tree.selection()) and not self._busy)

    def _browse(self) -> None:
        if self._busy:
            return
        current = self.folder_var.get().strip()
        initial = current if current and os.path.isdir(current) else str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self, initialdir=initial, title=self._t("dup.pick_folder"), mustexist=True
        )
        if chosen:
            self.folder_var.set(os.path.normpath(chosen))

    # -- scanning --------------------------------------------------------------
    def _clear_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._nodes.clear()

    def _start_scan(self) -> None:
        if self._busy:
            return
        raw = self.folder_var.get().strip()
        if not raw:
            messagebox.showerror(self._t("error.title"), self._t("dup.need_folder"), parent=self)
            return
        folder = os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))
        if not os.path.isdir(folder):
            messagebox.showerror(
                self._t("error.title"), self._t("error.source_missing", path=folder), parent=self
            )
            return
        self.folder_var.set(folder)
        self._clear_tree()
        self._report = None
        self._set_busy(True)
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(12)
        self.summary_label.configure(text=self._t("dup.scanning", count=0))
        self._cancel_event = threading.Event()
        cancel = self._cancel_event
        mode = self._current_mode()
        self._thread = threading.Thread(
            target=self._worker, args=(folder, mode, cancel), name="exiffold-duplicates", daemon=True
        )
        self._thread.start()

    def _worker(self, folder: str, mode: str, cancel: threading.Event) -> None:
        def report(phase: str, done: int, total: int, label: str) -> None:
            self._queue.put(("dup_progress", phase, done, total, label))

        try:
            result = find_duplicates(folder, self._rules, mode=mode, cancel_event=cancel, progress=report)
            self._queue.put(("dup_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("dup_failed", f"{type(exc).__name__}: {exc}"))

    def _cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            set_flat_enabled(self.cancel_btn, False)
            self.summary_label.configure(text=self._t("status.cancelling"))

    def _poll(self) -> None:
        if self._closing:
            return
        try:
            while True:
                try:
                    msg = self._queue.get_nowait()
                except queue.Empty:
                    break
                self._handle(msg)
        finally:
            if not self._closing:
                try:
                    self.after(60, self._poll)
                except tk.TclError:
                    pass

    def _handle(self, msg: tuple) -> None:
        kind = msg[0]
        if kind == "dup_progress":
            _kind, phase, done, total, _label = msg
            if phase == "walk":
                self.summary_label.configure(text=self._t("dup.scanning", count=done))
            elif phase == "hash":
                try:
                    self.progress.stop()
                    self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
                except tk.TclError:
                    pass
                key = (
                    "dup.hashing_similar"
                    if self._current_mode() == "similar"
                    else "dup.hashing"
                )
                self.summary_label.configure(text=self._t(key, done=done, total=total))
        elif kind == "dup_done":
            self._thread = None
            self._set_busy(False)
            report: DuplicateReport = msg[1]
            if report.cancelled:
                self.summary_label.configure(text=self._t("dup.cancelled"))
                return
            self._render_report(report)
            if report.errors:
                lines = report.errors[:3]
                if len(report.errors) > 3:
                    lines.append(self._t("details.more", count=len(report.errors) - 3))
                messagebox.showwarning(
                    self._t("scan.warning_title"),
                    self._t("scan.warning_body", count=len(report.errors), details="\n".join(lines)),
                    parent=self,
                )
        elif kind == "dup_failed":
            self._thread = None
            self._set_busy(False)
            self.summary_label.configure(text=self._t("dup.failed_title"))
            messagebox.showerror(self._t("error.title"), msg[1], parent=self)

    def _render_report(self, report: DuplicateReport) -> None:
        self._report = report
        similar = report.mode == "similar"
        if self._current_mode() != report.mode:
            self.mode_box.current(self._mode_codes.index(report.mode))
            self._update_hint()
        self._clear_tree()
        if not report.groups:
            self.summary_label.configure(
                text=self._t(
                    "dup.similar_summary_empty" if similar else "dup.summary_empty",
                    files=report.files_seen,
                )
            )
            set_flat_enabled(self.recycle_btn, False)
            self._update_open_button()
            return
        self.summary_label.configure(
            text=self._t(
                "dup.similar_summary" if similar else "dup.summary",
                files=report.files_seen,
                groups=len(report.groups),
                duplicates=report.duplicates,
                wasted=format_bytes(report.wasted_bytes),
            )
        )
        for gi, group in enumerate(report.groups):
            parent_iid = f"g{gi}"
            if similar:
                title = self._t(
                    "dup.group_similar",
                    count=len(group.files),
                    best=format_bytes(group.size),
                    wasted=format_bytes(group.wasted_bytes),
                )
            else:
                title = self._t(
                    "dup.group",
                    count=len(group.files),
                    size=format_bytes(group.size),
                    wasted=format_bytes(group.wasted_bytes),
                )
            self.tree.insert("", "end", iid=parent_iid, text=title, values=("", "", ""), open=True)
            if group.files:
                self._nodes[parent_iid] = group.files[0]
            for fi, path in enumerate(group.files):
                iid = f"g{gi}f{fi}"
                self._nodes[iid] = path
                label = path.name + ("  (" + self._t("dup.keep") + ")" if fi == 0 else "")
                try:
                    st = path.stat()
                    size_text = format_bytes(st.st_size)
                    modified = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                except OSError:
                    size_text = format_bytes(group.size)
                    modified = ""
                self.tree.insert(
                    parent_iid, "end", iid=iid, text=label, values=(str(path), size_text, modified)
                )
        set_flat_enabled(self.recycle_btn, self._has_duplicates())
        self._update_open_button()

    # -- row actions -----------------------------------------------------------
    def _open_location(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        path = self._nodes.get(sel[0])
        if path is None:
            return
        try:
            target = path if path.exists() else path.parent
            if target.is_dir() and not path.exists():
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(str(path))])
        except OSError as exc:
            messagebox.showerror(self._t("error.title"), str(exc), parent=self)

    def _recycle_extras(self) -> None:
        if self._busy or not self._report or self._report.duplicates <= 0:
            return
        extras = [p for g in self._report.groups for p in g.files[1:]]
        if not extras:
            return
        if not messagebox.askyesno(
            self._t("dup.recycle_confirm_title"),
            self._t(
                "dup.recycle_confirm_body",
                count=len(extras),
                wasted=format_bytes(self._report.wasted_bytes),
            ),
            parent=self,
            icon="warning",
        ):
            return
        moved = 0
        reclaimed = 0
        errors: list[str] = []
        for path in extras:
            try:
                if path.exists():
                    size = path.stat().st_size
                    send2trash(str(path))
                    moved += 1
                    reclaimed += size
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{path.name}: {exc}")
        # drop removed files from the groups
        for group in self._report.groups:
            group.files = [p for p in group.files if p.exists()]
            if group.kind == "similar" and group.files:
                sizes = []
                for p in group.files:
                    try:
                        sizes.append(p.stat().st_size)
                    except OSError:
                        sizes.append(0)
                group.size = sizes[0]
                group.extra_bytes = sum(sizes[1:])
        self._report.groups = [g for g in self._report.groups if len(g.files) >= 2]
        self._report.duplicates = sum(len(g.files) - 1 for g in self._report.groups)
        self._report.wasted_bytes = sum(g.wasted_bytes for g in self._report.groups)
        self._render_report(self._report)
        if moved:
            messagebox.showinfo(
                self._t("dup.recycle_done_title"),
                self._t("dup.recycle_done_body", moved=moved, wasted=format_bytes(reclaimed)),
                parent=self,
            )
        if errors:
            lines = errors[:3]
            if len(errors) > 3:
                lines.append(self._t("details.more", count=len(errors) - 3))
            messagebox.showerror(
                self._t("dup.recycle_error_title"),
                self._t("dup.recycle_error_body", count=len(errors), details="\n".join(lines)),
                parent=self,
            )

    # -- lifecycle -------------------------------------------------------------
    def _close(self) -> None:
        if self._busy:
            if self._cancel_event is not None:
                self._cancel_event.set()
        self._closing = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
