"""Virtualised thumbnail grid (Canvas) with multi-selection and keyboard support."""

from __future__ import annotations

import math
import tkinter as tk
from collections import OrderedDict
from tkinter import font as tkfont
from typing import Callable

from PIL import Image, ImageTk

from ..core.models import KIND_VIDEO, MediaItem
from .theme import COLORS, font as theme_font

_MAX_PHOTOS = 320


class PhotoGrid(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        *,
        scale: float,
        i18n,
        open_cb: Callable[[MediaItem], None],
        context_cb: Callable[[int, int], None],
        toggle_cb: Callable[[list[str]], None],
        select_cb: Callable[[], None],
    ):
        super().__init__(
            parent,
            bg=COLORS["panel"],
            highlightthickness=0,
            bd=0,
            takefocus=True,
        )
        self.scale = scale
        self.i18n = i18n
        self.open_cb = open_cb
        self.context_cb = context_cb
        self.toggle_cb = toggle_cb
        self.select_cb = select_cb
        self.thumb_provider = None
        self.badge_resolver: Callable[[MediaItem], tuple[str, str]] | None = None

        s = scale
        self._thumb_px = 128  # logical px at 96 DPI; see set_thumb_size()
        self._apply_metrics()

        family = theme_font(9)[0]
        self._badge_font = tkfont.Font(root=self, family=family, size=8, weight="bold")
        self._name_font = tkfont.Font(root=self, family=family, size=9)
        self._empty_font = tkfont.Font(root=self, family=family, size=11)
        self._video_font = tkfont.Font(root=self, family=family, size=9, weight="bold")
        self._big_font = tkfont.Font(root=self, family=family, size=16, weight="bold")

        self.items: list[MediaItem] = []
        self._key_index: dict[str, int] = {}
        self.selected: set[str] = set()
        self.anchor: int | None = None  # where a Shift range starts
        self.cursor: int | None = None  # keyboard focus (moves with every arrow key)
        self._photos: OrderedDict[str, ImageTk.PhotoImage] = OrderedDict()
        self._failed: set[str] = set()
        self._requested: set[str] = set()
        self._empty_text = ""
        self._redraw_scheduled = False
        self._sb_set: Callable | None = None
        self._cols = 1
        self._rows = 0
        self._last_size = (0, 0)

        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<Button-3>", self._on_right_click)
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Delete>", self._on_delete_key)
        self.bind("<BackSpace>", self._on_delete_key)
        self.bind("<space>", self._on_delete_key)
        self.bind("<Control-a>", self._on_select_all)
        self.bind("<Control-A>", self._on_select_all)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Return>", self._on_return)
        for key, delta in (
            ("<Left>", "left"),
            ("<Right>", "right"),
            ("<Up>", "up"),
            ("<Down>", "down"),
            ("<Prior>", "pageup"),
            ("<Next>", "pagedown"),
            ("<Home>", "home"),
            ("<End>", "end"),
        ):
            self.bind(key, lambda e, d=delta: self._on_nav_key(d, e))

    # -- configuration callbacks ----------------------------------------
    def _apply_metrics(self) -> None:
        """Recompute thumbnail / cell geometry from ``_thumb_px`` and scale."""
        s = self.scale
        self._thumb = max(32, round(self._thumb_px * s))
        self._pad = round(8 * s)
        self._cell_w = self._thumb + round(14 * s) * 2
        self._line1 = round(15 * s)
        self._line2 = round(17 * s)
        self._gap_badge = round(4 * s)
        self._cell_h = self._pad + self._thumb + self._gap_badge + self._line1 + self._line2 + self._pad
        try:
            self.configure(yscrollincrement=max(12, self._cell_h // 3))
        except tk.TclError:
            pass

    def set_thumb_size(self, px: int) -> None:
        """Change the thumbnail box (logical px) and re-layout the grid live."""
        px = max(32, min(512, int(px)))
        if px == self._thumb_px:
            return
        self._thumb_px = px
        self._apply_metrics()
        # cached PhotoImages are sized for the old box; re-request from provider
        self._photos.clear()
        self._requested.clear()
        self._recalc_layout()
        try:
            self.yview_moveto(0.0)
        except tk.TclError:
            pass
        self._schedule_redraw()

    def apply_theme(self) -> None:
        """Re-read colours after a palette switch."""
        try:
            self.configure(bg=COLORS["panel"])
        except tk.TclError:
            pass
        self._schedule_redraw()

    def attach_scrollbar(self, scrollbar) -> None:
        """Drive *scrollbar* from this canvas and redraw on every scroll."""
        self._sb_set = scrollbar.set
        self.configure(yscrollcommand=self._on_yscroll)

    def set_i18n(self, i18n) -> None:
        self.i18n = i18n
        self._schedule_redraw()

    def set_empty_text(self, text: str) -> None:
        if text != self._empty_text:
            self._empty_text = text
            if not self.items:
                self._schedule_redraw()

    def set_badge_resolver(self, fn: Callable[[MediaItem], tuple[str, str]]) -> None:
        self.badge_resolver = fn
        self._schedule_redraw()

    # -- data -------------------------------------------------------------
    def set_items(self, items: list[MediaItem], *, keep_selection: bool = True, reset_scroll: bool = False) -> None:
        anchor_key = (
            self.items[self.anchor].key
            if self.anchor is not None and 0 <= self.anchor < len(self.items)
            else None
        )
        cursor_key = (
            self.items[self.cursor].key
            if self.cursor is not None and 0 <= self.cursor < len(self.items)
            else None
        )
        self.items = list(items)
        self._key_index = {it.key: i for i, it in enumerate(self.items)}
        keys = set(self._key_index)
        if keep_selection:
            self.selected &= keys
            first_selected = next(
                (i for i, it in enumerate(self.items) if it.key in self.selected), None
            )
            if anchor_key is not None and anchor_key in self.selected:
                self.anchor = self._key_index[anchor_key]
            else:
                self.anchor = first_selected
            if cursor_key is not None and cursor_key in self._key_index:
                self.cursor = self._key_index[cursor_key]
            elif self.anchor is not None:
                self.cursor = self.anchor
            elif self.cursor is not None and not (0 <= self.cursor < len(self.items)):
                self.cursor = None
        else:
            self.selected.clear()
            self.anchor = None
            self.cursor = None
        if reset_scroll:
            self.yview_moveto(0.0)
        self._recalc_layout()
        self._schedule_redraw()

    def get_selected_items(self) -> list[MediaItem]:
        return [it for it in self.items if it.key in self.selected]

    def get_selected_keys(self) -> list[str]:
        return [it.key for it in self.items if it.key in self.selected]

    def clear_selection(self) -> None:
        if self.selected or self.anchor is not None or self.cursor is not None:
            self.selected.clear()
            self.anchor = None
            self.cursor = None
            self._schedule_redraw()

    def on_thumb_ready(self, key: str, image: Image.Image | None) -> None:
        if image is None:
            self._failed.add(key)
        else:
            try:
                thumb = image
                if max(thumb.size) > self._thumb:
                    thumb = thumb.copy()
                    thumb.thumbnail((self._thumb, self._thumb), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(thumb, master=self)
            except Exception:
                self._failed.add(key)
            else:
                self._photos[key] = photo
                self._photos.move_to_end(key)
                while len(self._photos) > _MAX_PHOTOS:
                    old_key, _ = self._photos.popitem(last=False)
                    self._requested.discard(old_key)
        if self._key_is_visible(key):
            self._schedule_redraw()

    def _key_is_visible(self, key: str) -> bool:
        idx = self._key_index.get(key)
        if idx is None:
            return False
        row = idx // max(1, self._cols)
        top = self.canvasy(0)
        h = self.winfo_height()
        y0 = row * self._cell_h
        return y0 + self._cell_h > top and y0 < top + h

    def refresh(self) -> None:
        self._schedule_redraw()

    # -- layout / scrolling ----------------------------------------------
    def _recalc_layout(self) -> None:
        w = self.winfo_width()
        cols = max(1, int(w // self._cell_w)) if w > 1 else 1
        rows = math.ceil(len(self.items) / cols) if self.items else 0
        changed = (cols, rows) != (self._cols, self._rows)
        self._cols, self._rows = cols, rows
        total_w = cols * self._cell_w
        total_h = rows * self._cell_h
        try:
            self.configure(scrollregion=(0, 0, total_w, max(1, total_h)))
        except tk.TclError:
            pass
        if changed:
            self._schedule_redraw()

    def _on_configure(self, event) -> None:
        size = (event.width, event.height)
        if size == self._last_size:
            return
        self._last_size = size
        self._recalc_layout()
        self._schedule_redraw()

    def _on_yscroll(self, first: str, last: str) -> None:
        if self._sb_set is not None:
            self._sb_set(first, last)
        self._schedule_redraw()

    def _on_mousewheel(self, event):
        delta = getattr(event, "delta", 0)
        if not delta:
            return "break"
        notches = -int(delta / 120)
        if notches == 0:
            notches = -1 if delta > 0 else 1
        self.yview_scroll(notches, "units")
        return "break"

    def _see(self, idx: int) -> None:
        total_h = self._rows * self._cell_h
        height = self.winfo_height()
        if total_h <= 0 or height <= 0:
            return
        row = idx // max(1, self._cols)
        y0 = row * self._cell_h
        y1 = y0 + self._cell_h
        top = self.canvasy(0)
        bottom = top + height
        if y0 < top:
            self.yview_moveto(max(0.0, y0 / total_h))
        elif y1 > bottom:
            self.yview_moveto(max(0.0, min(1.0, (y1 - height) / total_h)))

    def scroll_to_top(self) -> None:
        self.yview_moveto(0.0)

    # -- drawing -----------------------------------------------------------
    def _schedule_redraw(self) -> None:
        if self._redraw_scheduled:
            return
        self._redraw_scheduled = True
        try:
            self.after_idle(self._redraw)
        except tk.TclError:
            pass

    def _elide(self, text: str, font: tkfont.Font, max_width: int) -> str:
        if max_width <= 0 or not text:
            return ""
        if font.measure(text) <= max_width:
            return text
        ell = "…"
        if font.measure(ell) > max_width:
            return ""
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid].rstrip() + ell) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + ell

    def _redraw(self) -> None:
        self._redraw_scheduled = False
        try:
            self.delete("all")
        except tk.TclError:
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            return
        if not self.items:
            if self._empty_text:
                y = max(60, min(h * 0.42, h - 50))
                self.create_text(
                    w / 2,
                    y,
                    text=self._empty_text,
                    width=max(200, w - 100),
                    justify="center",
                    font=self._empty_font,
                    fill=COLORS["muted"],
                    anchor="center",
                )
            return
        cols = max(1, self._cols)
        rows = self._rows
        top = self.canvasy(0)
        first_row = max(0, int(top // self._cell_h))
        last_row = min(rows - 1, int((top + h) // self._cell_h) + 1)
        for row in range(first_row, last_row + 1):
            for col in range(cols):
                idx = row * cols + col
                if idx >= len(self.items):
                    break
                self._draw_cell(self.items[idx], col * self._cell_w, row * self._cell_h)

    def _draw_cell(self, item: MediaItem, x: int, y: int) -> None:
        c = COLORS
        s = self.scale
        cw, ch, th = self._cell_w, self._cell_h, self._thumb
        key = item.key
        selected = key in self.selected
        included = item.included

        fill = c["accent_soft"] if selected else c["panel"]
        outline = c["accent"] if selected else c["border"]
        self.create_rectangle(
            x + 2, y + 2, x + cw - 2, y + ch - 2, fill=fill, outline=outline, width=2 if selected else 1
        )

        tx = x + (cw - th) // 2
        ty = y + self._pad
        cx = tx + th / 2
        cy = ty + th / 2

        if item.kind == KIND_VIDEO:
            self.create_rectangle(tx, ty, tx + th, ty + th, fill=c["video_bg"], outline="")
            tri = th * 0.15
            tcx = cx
            tcy = cy - 7 * s
            self.create_polygon(
                tcx - tri * 0.7,
                tcy - tri,
                tcx - tri * 0.7,
                tcy + tri,
                tcx + tri * 0.95,
                tcy,
                fill=c["video_ink"],
                outline="",
            )
            self.create_text(
                cx,
                cy + 20 * s,
                text=self.i18n.t("grid.video"),
                font=self._video_font,
                fill=c["video_ink"],
                anchor="center",
            )
        elif key in self._failed:
            self.create_rectangle(tx, ty, tx + th, ty + th, fill=c["failed_bg"], outline="")
            self.create_text(cx, cy - 8 * s, text="!", font=self._big_font, fill=c["disabled"], anchor="center")
            self.create_text(
                cx,
                cy + 16 * s,
                text=self._elide(self.i18n.t("grid.no_preview"), self._name_font, th - 10),
                font=self._name_font,
                fill=c["muted"],
                anchor="center",
            )
        else:
            photo = self._photos.get(key)
            if photo is not None:
                self._photos.move_to_end(key)
                self.create_image(cx, cy, image=photo, anchor="center")
            else:
                self.create_rectangle(tx, ty, tx + th, ty + th, fill=c["placeholder"], outline="")
                self.create_text(
                    cx, cy, text="…", font=self._name_font, fill=c["placeholder_ink"], anchor="center"
                )
                if self.thumb_provider is not None and key not in self._requested:
                    self._requested.add(key)
                    self.thumb_provider.request(item)

        if not included:
            # Fade the thumbnail to signal "will not be copied".
            self.create_rectangle(tx, ty, tx + th, ty + th, fill=c["fade"], stipple="gray50", outline="")

        badge_text, badge_color = ("", c["muted"])
        if self.badge_resolver is not None:
            badge_text, badge_color = self.badge_resolver(item)
        badge_y = ty + th + self._gap_badge
        if badge_text:
            self.create_text(
                cx,
                badge_y,
                text=self._elide(badge_text, self._badge_font, cw - 12),
                font=self._badge_font,
                fill=badge_color,
                anchor="n",
            )
        name_y = badge_y + self._line1
        self.create_text(
            cx,
            name_y,
            text=self._elide(item.source.name, self._name_font, cw - 12),
            font=self._name_font,
            fill=c["text"] if included else c["muted"],
            anchor="n",
        )

    # -- selection / input ---------------------------------------------------
    def _notify(self) -> None:
        try:
            self.select_cb()
        except Exception:
            pass

    def _index_at(self, x: int, y: int) -> int | None:
        if not self.items:
            return None
        px = self.canvasx(x)
        py = self.canvasy(y)
        if px < 0 or py < 0:
            return None
        col = int(px // self._cell_w)
        row = int(py // self._cell_h)
        if col < 0 or col >= max(1, self._cols):
            return None
        idx = row * max(1, self._cols) + col
        if 0 <= idx < len(self.items):
            return idx
        return None

    def _on_click(self, event):
        self.focus_set()
        idx = self._index_at(event.x, event.y)
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if idx is None:
            if not ctrl and not shift and self.selected:
                self.clear_selection()
                self._notify()
            return
        key = self.items[idx].key
        if ctrl:
            if key in self.selected:
                self.selected.discard(key)
            else:
                self.selected.add(key)
            self.anchor = idx
            self.cursor = idx
        elif shift:
            if self.anchor is None or self.anchor >= len(self.items):
                self.anchor = idx
                self.cursor = idx
                self.selected = {key}
            else:
                self.cursor = idx
                lo, hi = sorted((self.anchor, idx))
                self.selected = {self.items[i].key for i in range(lo, hi + 1)}
        else:
            self.selected = {key}
            self.anchor = idx
            self.cursor = idx
        self._notify()
        self._schedule_redraw()

    def _on_double_click(self, event):
        idx = self._index_at(event.x, event.y)
        if idx is not None:
            self.open_cb(self.items[idx])
        return "break"

    def _on_right_click(self, event):
        self.focus_set()
        idx = self._index_at(event.x, event.y)
        if idx is not None:
            key = self.items[idx].key
            if key not in self.selected:
                self.selected = {key}
                self.anchor = idx
                self.cursor = idx
                self._notify()
                self._schedule_redraw()
            else:
                self.cursor = idx
                if self.anchor is None:
                    self.anchor = idx
        if self.selected:
            self.context_cb(event.x_root, event.y_root)

    def _on_delete_key(self, _event):
        keys = self.get_selected_keys()
        if keys:
            self.toggle_cb(keys)
        return "break"

    def _on_select_all(self, _event):
        if self.items:
            self.selected = {it.key for it in self.items}
            self.anchor = 0
            self.cursor = 0
            self._notify()
            self._schedule_redraw()
        return "break"

    def _on_escape(self, _event):
        if self.selected:
            self.clear_selection()
            self._notify()
        return "break"

    def _on_return(self, _event):
        selected = self.get_selected_items()
        if selected:
            self.open_cb(selected[0])
        return "break"

    def _on_nav_key(self, delta: str, event):
        n = len(self.items)
        if n == 0:
            return "break"
        cols = max(1, self._cols)
        visible_rows = max(1, self.winfo_height() // self._cell_h)
        # The keyboard cursor moves on every arrow press; ``anchor`` stays put
        # while Shift is held so the selected range grows (or shrinks) from it.
        if self.cursor is not None and 0 <= self.cursor < n:
            cur = self.cursor
        elif self.anchor is not None and 0 <= self.anchor < n:
            cur = self.anchor
        else:
            cur = next((i for i, it in enumerate(self.items) if it.key in self.selected), 0)
        if delta == "left":
            target = cur - 1
        elif delta == "right":
            target = cur + 1
        elif delta == "up":
            target = cur - cols
        elif delta == "down":
            target = cur + cols
        elif delta == "pageup":
            target = cur - cols * visible_rows
        elif delta == "pagedown":
            target = cur + cols * visible_rows
        elif delta == "home":
            target = 0
        else:
            target = n - 1
        target = max(0, min(n - 1, target))
        extend = bool(event.state & 0x0001)
        if extend:
            if self.anchor is None or not (0 <= self.anchor < n):
                self.anchor = cur
            self.cursor = target
            lo, hi = sorted((self.anchor, target))
            self.selected = {self.items[i].key for i in range(lo, hi + 1)}
        else:
            self.cursor = target
            self.anchor = target
            self.selected = {self.items[target].key}
        self._see(target)
        self._notify()
        self._schedule_redraw()
        return "break"
