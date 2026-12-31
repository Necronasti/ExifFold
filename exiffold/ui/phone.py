"""Modal dialog: import photos/videos from a phone (MTP) or This PC into a local staging folder."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ..core import phone
from ..core.duplicates import format_bytes
from ..core.phone import PhoneCopyResult, ShellNode
from .theme import COLORS, apply_titlebar_theme, font, make_flat_button, set_flat_enabled


class PhoneDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, i18n, *, on_use_source, initial_staging: str | None = None):
        super().__init__(parent)
        self.i18n = i18n
        self._t = i18n.t
        self._on_use = on_use_source
        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._closing = False
        self._close_after_done = False
        self._cancel_event: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._shell = None
        self._com_acquired = False
        self._nodes: dict[str, ShellNode] = {}
        self._loaded: set[str] = set()
        self._iid_counter = 0
        self._selected: ShellNode | None = None
        self._result: PhoneCopyResult | None = None

        self.title(self._t("phone.title"))
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", lambda _e: self._on_close())
        self.minsize(720, 540)
        self._build(initial_staging)
        self._center_on(parent)
        apply_titlebar_theme(self)
        self._init_shell()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.after(60, self._poll)

    # -- layout --------------------------------------------------------------
    def _build(self, initial_staging: str | None) -> None:
        t = self._t
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        staging_row = ttk.Frame(outer)
        staging_row.grid(row=0, column=0, sticky="ew")
        staging_row.columnconfigure(1, weight=1)
        ttk.Label(staging_row, text=t("phone.staging_label")).grid(row=0, column=0, sticky="w", padx=(0, 10))
        default_staging = initial_staging or str(phone.default_staging_folder())
        self.staging_var = tk.StringVar(master=self, value=default_staging)
        self.staging_entry = ttk.Entry(staging_row, textvariable=self.staging_var, font=font(10))
        self.staging_entry.grid(row=0, column=1, sticky="ew")
        self.browse_btn = make_flat_button(staging_row, t("button.browse"), self._browse_staging, "secondary")
        self.browse_btn.grid(row=0, column=2, padx=(8, 0))

        self.hint_label = ttk.Label(
            outer, style="Hint.TLabel", wraplength=820, justify="left", text=t("phone.staging_hint")
        )
        self.hint_label.grid(row=1, column=0, sticky="ew", pady=(6, 10))

        tree_wrap = ttk.Frame(outer)
        tree_wrap.grid(row=3, column=0, sticky="nsew")
        tree_wrap.columnconfigure(0, weight=1)
        tree_wrap.rowconfigure(1, weight=1)
        ttk.Label(tree_wrap, text=t("phone.tree_label"), style="Strong.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        self.tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse", height=12)
        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        vsb.grid(row=1, column=1, sticky="ns")
        self.tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        status_row = ttk.Frame(outer)
        status_row.grid(row=4, column=0, sticky="ew", pady=(10, 8))
        status_row.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(status_row, style="Strong.TLabel", width=1, anchor="w")
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(status_row, mode="determinate", length=180)
        self.progress.grid(row=0, column=1, padx=(10, 6))
        self.progress.grid_remove()
        self.cancel_btn = make_flat_button(status_row, t("button.cancel"), self._cancel, "secondary")
        self.cancel_btn.grid(row=0, column=2)
        self.cancel_btn.grid_remove()

        bottom = ttk.Frame(outer)
        bottom.grid(row=5, column=0, sticky="ew")
        self.copy_btn = make_flat_button(bottom, t("phone.copy"), self._start_copy, "primary")
        self.copy_btn.pack(side="left")
        set_flat_enabled(self.copy_btn, False)
        self.close_btn = make_flat_button(bottom, t("phone.close"), self._on_close, "secondary")
        self.close_btn.pack(side="right")
        self.use_btn = make_flat_button(
            bottom, t("phone.use_as_source"), self._use_as_source, "secondary"
        )
        self.use_btn.pack(side="right", padx=(0, 8))
        set_flat_enabled(self.use_btn, False)

        self.status_label.configure(text=t("phone.status_pick"))

    def _center_on(self, parent: tk.Misc) -> None:
        w, h = 900, 680
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(w, sw - 80)
            h = min(h, sh - 100)
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2 - 12)
            self.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    # -- shell namespace browsing ---------------------------------------------
    def _init_shell(self) -> None:
        t = self._t
        if not phone.shell_available():
            self._shell_error = t("phone.unavailable_body")
            self.status_label.configure(text=self._shell_error)
            return
        try:
            self._shell = phone.create_shell()
            self._com_acquired = True
        except Exception as exc:  # noqa: BLE001
            self._shell_error = str(exc)
            self.status_label.configure(text=self._shell_error)
            return
        self._load_root()

    def _load_root(self) -> None:
        try:
            nodes = phone.list_root_folders(self._shell, devices_only=True)
        except Exception as exc:  # noqa: BLE001
            self.status_label.configure(text=self._t("phone.unavailable_body"))
            self._shell_error = str(exc)
            return
        if not nodes:
            self._iid_counter += 1
            self.tree.insert("", "end", iid=f"e{self._iid_counter}", text=self._t("phone.no_devices"))
            self.status_label.configure(text=self._t("phone.no_devices"))
            return
        for node in nodes:
            self._add_folder("", node)

    def _add_folder(self, parent_iid: str, node: ShellNode) -> str:
        self._iid_counter += 1
        iid = f"n{self._iid_counter}"
        self._nodes[iid] = node
        self.tree.insert(parent_iid, "end", iid=iid, text=node.name)
        self._iid_counter += 1
        self.tree.insert(iid, "end", iid=f"d{self._iid_counter}", text="…")
        return iid

    def _on_tree_open(self, _event=None) -> None:
        iid = self.tree.focus()
        if not iid or iid not in self._nodes or iid in self._loaded:
            return
        node = self._nodes[iid]
        self._loaded.add(iid)
        for child in list(self.tree.get_children(iid)):
            if child not in self._nodes:
                self.tree.delete(child)
        try:
            kids = phone.list_child_folders(self._shell, node)
        except Exception:  # noqa: BLE001
            self._iid_counter += 1
            self.tree.insert(iid, "end", iid=f"e{self._iid_counter}", text=self._t("phone.cannot_open"))
            return
        for kid in kids:
            self._add_folder(iid, kid)
        if not kids:
            self._iid_counter += 1
            self.tree.insert(iid, "end", iid=f"e{self._iid_counter}", text=self._t("phone.empty_folder"))

    def _on_tree_select(self, _event=None) -> None:
        if self._busy:
            return
        sel = self.tree.selection()
        if sel and sel[0] in self._nodes:
            self._selected = self._nodes[sel[0]]
            self.status_label.configure(text=self._t("phone.selected", name=self._selected.name))
            set_flat_enabled(self.copy_btn, True)
        else:
            self._selected = None
            self.status_label.configure(text=self._t("phone.status_pick"))
            set_flat_enabled(self.copy_btn, False)

    # -- staging / copying ------------------------------------------------------
    def _browse_staging(self) -> None:
        if self._busy:
            return
        current = self.staging_var.get().strip()
        initial = current if current and os.path.isdir(current) else str(Path.home())
        chosen = filedialog.askdirectory(
            parent=self, initialdir=initial, title=self._t("phone.staging_label"), mustexist=False
        )
        if chosen:
            self.staging_var.set(os.path.normpath(chosen))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = ["disabled"] if busy else ["!disabled"]
        self.staging_entry.configure(state=state)
        set_flat_enabled(self.browse_btn, not busy)
        set_flat_enabled(self.copy_btn, (not busy) and self._selected is not None)
        set_flat_enabled(self.use_btn, (not busy) and self._has_staged_result())
        if busy:
            self.progress.grid()
            self.cancel_btn.grid()
            set_flat_enabled(self.cancel_btn, True)
        else:
            try:
                self.progress.stop()
            except tk.TclError:
                pass
            self.progress.grid_remove()
            self.cancel_btn.grid_remove()
            set_flat_enabled(self.close_btn, True)

    def _has_staged_result(self) -> bool:
        return bool(self._result and (self._result.copied + self._result.skipped) > 0)

    def _start_copy(self) -> None:
        if self._busy:
            return
        t = self._t
        if self._selected is None or not self._selected.chain:
            messagebox.showerror(t("error.title"), t("phone.need_selection"), parent=self)
            return
        if len(self._selected.chain) <= 2:
            # Device root or whole storage (e.g. "Internal shared storage")
            if not messagebox.askyesno(
                t("phone.big_folder_title"),
                t("phone.big_folder_body", name=self._selected.name),
                parent=self,
                icon="warning",
            ):
                return
        raw = self.staging_var.get().strip()
        if not raw:
            messagebox.showerror(t("error.title"), t("phone.need_staging"), parent=self)
            return
        staging = os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))
        if os.path.exists(staging) and not os.path.isdir(staging):
            messagebox.showerror(t("error.title"), t("phone.staging_invalid", path=staging), parent=self)
            return
        self.staging_var.set(staging)
        self._result = None
        self._set_busy(True)
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(12)
        self.status_label.configure(text=t("phone.walking", name=self._selected.name))
        self._cancel_event = threading.Event()
        cancel = self._cancel_event
        chain = tuple(self._selected.chain)
        self._thread = threading.Thread(
            target=self._worker, args=(chain, staging, cancel), name="exiffold-phone", daemon=True
        )
        self._thread.start()

    def _worker(self, chain: tuple, staging: str, cancel: threading.Event) -> None:
        def report(phase: str, done: int, total: int, label: str) -> None:
            self._queue.put(("phone_progress", phase, done, total, label))

        try:
            result = phone.import_chain(chain, staging, cancel_event=cancel, progress=report)
            self._queue.put(("phone_done", result))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("phone_failed", f"{type(exc).__name__}: {exc}"))

    def _cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            set_flat_enabled(self.cancel_btn, False)
            self.status_label.configure(text=self._t("phone.cancelling"))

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
            if not self._closing and self.winfo_exists():
                try:
                    self.after(60, self._poll)
                except tk.TclError:
                    pass

    def _handle(self, msg: tuple) -> None:
        t = self._t
        kind = msg[0]
        if kind == "phone_progress":
            _k, phase, done, total, label = msg
            if phase == "walk":
                self.status_label.configure(text=t("phone.walking", name=label or ""))
            elif phase == "bulk":
                try:
                    self.progress.stop()
                    self.progress.configure(
                        mode="determinate", maximum=max(1, total), value=min(done, max(1, total))
                    )
                except tk.TclError:
                    pass
                size_bytes = int(label) if str(label).isdigit() else 0
                self.status_label.configure(
                    text=t(
                        "phone.bulk_copying",
                        files=done,
                        total=total,
                        size=format_bytes(size_bytes),
                    )
                )
            elif phase == "copy":
                try:
                    self.progress.stop()
                    self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
                except tk.TclError:
                    pass
                self.status_label.configure(
                    text=t("phone.copying", done=done, total=total, name=label)
                )
        elif kind == "phone_done":
            self._thread = None
            self._result = msg[1]
            self._set_busy(False)
            self._finish_copy(self._result)
        elif kind == "phone_failed":
            self._thread = None
            self._set_busy(False)
            self.status_label.configure(text=t("phone.failed_title"))
            if self._close_after_done:
                self.destroy()
                return
            messagebox.showerror(t("error.title"), t("phone.failed_body", error=msg[1]), parent=self)

    def _limited(self, lines: list[str], limit: int = 3) -> str:
        shown = "\n".join(lines[:limit])
        if len(lines) > limit:
            shown += "\n" + self._t("details.more", count=len(lines) - limit)
        return shown

    def _finish_copy(self, res: PhoneCopyResult) -> None:
        t = self._t
        if res.status == "cancelled":
            self.status_label.configure(
                text=t("phone.cancelled_summary", copied=res.copied, skipped=res.skipped, errors=res.errors)
            )
            if self._close_after_done:
                self.destroy()
            return
        if res.status == "failed":
            self.status_label.configure(text=t("phone.failed_title"))
            if self._close_after_done:
                self.destroy()
                return
            messagebox.showerror(t("error.title"), t("phone.failed_body", error="\n".join(res.error_messages)), parent=self)
            return
        self.status_label.configure(
            text=t(
                "phone.done_summary",
                copied=res.copied,
                skipped=res.skipped,
                errors=res.errors,
                staging=res.staging,
            )
        )
        if self._close_after_done:
            self.destroy()
            return
        body = t(
            "phone.done_body",
            copied=res.copied,
            skipped=res.skipped,
            errors=res.errors,
            staging=res.staging,
        )
        if res.errors:
            body += t("copy.problems_details", details=self._limited(res.error_messages))
            messagebox.showwarning(t("phone.problems_title"), body, parent=self)
        else:
            messagebox.showinfo(t("phone.done_title"), body, parent=self)

    def _use_as_source(self) -> None:
        if self._busy or not self._has_staged_result() or self._result is None:
            return
        staging = self._result.staging
        self._on_use(staging)
        self.destroy()

    def _on_close(self) -> None:
        if self._busy:
            if not messagebox.askyesno(
                self._t("phone.confirm_close_title"),
                self._t("phone.confirm_close_body"),
                parent=self,
            ):
                return
            self._close_after_done = True
            if self._cancel_event is not None:
                self._cancel_event.set()
            set_flat_enabled(self.cancel_btn, False)
            set_flat_enabled(self.close_btn, False)
            return
        self.destroy()

    def destroy(self) -> None:
        self._closing = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._com_acquired:
            self._com_acquired = False
            phone.release_shell()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()
