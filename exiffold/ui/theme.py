"""Colours, fonts and ttk styling for the app."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

COLORS = {
    "bg": "#f3f4f6",
    "panel": "#ffffff",
    "border": "#d8dbe0",
    "text": "#1f2937",
    "muted": "#6b7280",
    "accent": "#2563eb",
    "accent_dark": "#1d4ed8",
    "accent_soft": "#e8f0fe",
    "accent_disabled": "#a9c1f5",
    "hover": "#e9ecf1",
    "chip_bg": "#e5e7eb",
    "chip_hover": "#d7dbe2",
    "warn": "#b45309",
    "warn_soft": "#fef3c7",
    "danger": "#b91c1c",
    "danger_dark": "#991b1b",
    "info": "#1d4ed8",
    "purple": "#6d28d9",
    "green": "#15803d",
    "disabled": "#9ca3af",
    "placeholder": "#eef1f5",
    "placeholder_ink": "#94a3b8",
}

_FAMILY = "Segoe UI"


def font(size: int = 10, weight: str = "normal"):
    return (_FAMILY, size, weight) if weight != "normal" else (_FAMILY, size)


def setup_theme(root: tk.Misc) -> float:
    """Apply the app theme; returns the UI scale factor (1.0 at 96 DPI)."""
    global _FAMILY
    c = COLORS
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        families = set()
    # Pick the first available UI font. Never use a named-font placeholder such
    # as "TkDefaultFont" as a family name: Tk would fall back to a bitmap font
    # that lacks accented characters and typographic punctuation.
    _FAMILY = ""
    for candidate in ("Segoe UI", "Calibri", "Tahoma", "Arial", "Verdana"):
        if candidate in families:
            _FAMILY = candidate
            break
    if not _FAMILY:
        try:
            _FAMILY = tkfont.nametofont("TkDefaultFont").actual("family") or "TkDefaultFont"
        except tk.TclError:
            _FAMILY = "TkDefaultFont"
    try:
        scale = float(root.winfo_fpixels("1i")) / 96.0
    except tk.TclError:
        scale = 1.0
    scale = max(1.0, min(3.0, round(scale * 4) / 4))

    for name, size, weight in (
        ("TkDefaultFont", 10, "normal"),
        ("TkTextFont", 10, "normal"),
        ("TkMenuFont", 10, "normal"),
        ("TkHeadingFont", 10, "bold"),
        ("TkTooltipFont", 9, "normal"),
    ):
        try:
            tkfont.nametofont(name).configure(family=_FAMILY, size=size, weight=weight)
        except tk.TclError:
            pass

    root.configure(bg=c["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure("TFrame", background=c["bg"])
    style.configure("Card.TFrame", background=c["panel"])
    style.configure("TLabel", background=c["bg"], foreground=c["text"], font=font(10))
    style.configure("Muted.TLabel", background=c["bg"], foreground=c["muted"], font=font(10))
    style.configure("Hint.TLabel", background=c["bg"], foreground=c["muted"], font=font(9))
    style.configure("Strong.TLabel", background=c["bg"], foreground=c["text"], font=font(10, "bold"))
    style.configure("Panel.TLabel", background=c["panel"], foreground=c["text"], font=font(10))
    style.configure("PanelStrong.TLabel", background=c["panel"], foreground=c["text"], font=font(10, "bold"))
    style.configure("PanelHint.TLabel", background=c["panel"], foreground=c["muted"], font=font(9))

    style.configure(
        "TCheckbutton",
        background=c["bg"],
        foreground=c["text"],
        focuscolor=c["bg"],
        font=font(10),
        padding=(2, 2),
    )
    style.map(
        "TCheckbutton",
        background=[("active", c["bg"])],
        foreground=[("disabled", c["disabled"])],
        indicatorcolor=[("selected", c["accent"]), ("!selected", c["panel"])],
    )

    style.configure(
        "TEntry",
        fieldbackground=c["panel"],
        foreground=c["text"],
        insertcolor=c["text"],
        bordercolor=c["border"],
        lightcolor=c["border"],
        darkcolor=c["border"],
        padding=(6, 5),
        font=font(10),
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", c["accent"])],
        lightcolor=[("focus", c["accent"])],
        darkcolor=[("focus", c["accent"])],
        fieldbackground=[("disabled", "#eef0f3")],
        foreground=[("disabled", c["muted"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=c["panel"],
        background=c["panel"],
        foreground=c["text"],
        arrowcolor=c["muted"],
        bordercolor=c["border"],
        lightcolor=c["border"],
        darkcolor=c["border"],
        padding=(6, 4),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", c["panel"])],
        foreground=[("readonly", c["text"])],
        selectbackground=[("readonly", c["panel"])],
        selectforeground=[("readonly", c["text"])],
        bordercolor=[("focus", c["accent"])],
    )

    style.configure(
        "Treeview",
        background=c["panel"],
        fieldbackground=c["panel"],
        foreground=c["text"],
        bordercolor=c["border"],
        lightcolor=c["panel"],
        darkcolor=c["panel"],
        rowheight=max(24, round(26 * scale)),
        font=font(10),
        borderwidth=1,
        relief="solid",
    )
    style.map(
        "Treeview",
        background=[("selected", c["accent_soft"])],
        foreground=[("selected", c["text"])],
    )

    for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(
            sb,
            background="#cbd5e1",
            troughcolor=c["bg"],
            bordercolor=c["bg"],
            arrowcolor=c["muted"],
            lightcolor="#cbd5e1",
            darkcolor="#cbd5e1",
            gripcount=0,
        )
        style.map(sb, background=[("active", "#94a3b8"), ("disabled", c["bg"])])

    style.configure(
        "Horizontal.TProgressbar",
        troughcolor="#e5e7eb",
        background=c["accent"],
        bordercolor="#e5e7eb",
        lightcolor=c["accent"],
        darkcolor=c["accent"],
        thickness=max(8, round(10 * scale)),
    )

    style.configure("TNotebook", background=c["bg"], bordercolor=c["border"], tabmargins=(0, 0, 0, 0))
    style.configure(
        "TNotebook.Tab",
        background=c["chip_bg"],
        foreground=c["text"],
        padding=(14, 6),
        font=font(10),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", c["panel"]), ("active", c["chip_hover"])],
        foreground=[("selected", c["text"])],
    )

    style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"])
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["text"], font=font(10, "bold"))

    return scale


def _hover_bind(btn: tk.Button) -> None:
    def on_enter(_event):
        if str(btn["state"]) != "disabled":
            btn.configure(bg=btn._hover_bg)

    def on_leave(_event):
        if str(btn["state"]) != "disabled":
            btn.configure(bg=btn._normal_bg)

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)


def make_flat_button(parent: tk.Misc, text: str, command, kind: str = "secondary") -> tk.Button:
    """A flat, theme-coloured tk.Button (primary / secondary / chip / chip_active)."""
    c = COLORS
    if kind == "primary":
        bg, hover, fg = c["accent"], c["accent_dark"], "#ffffff"
        dis_bg, dis_fg = c["accent_disabled"], "#ffffff"
        border = c["accent"]
        padx, pady, btn_font = 16, 7, font(10, "bold")
        takefocus = True
    elif kind == "chip":
        bg, hover, fg = c["chip_bg"], c["chip_hover"], c["text"]
        dis_bg, dis_fg = c["chip_bg"], c["disabled"]
        border = c["chip_bg"]
        padx, pady, btn_font = 11, 4, font(9)
        takefocus = False
    elif kind == "chip_active":
        bg, hover, fg = c["accent"], c["accent_dark"], "#ffffff"
        dis_bg, dis_fg = c["accent_disabled"], "#ffffff"
        border = c["accent"]
        padx, pady, btn_font = 11, 4, font(9, "bold")
        takefocus = False
    elif kind == "danger":
        bg, hover, fg = c["danger"], c["danger_dark"], "#ffffff"
        dis_bg, dis_fg = "#e3b1b1", "#ffffff"
        border = c["danger"]
        padx, pady, btn_font = 16, 7, font(10, "bold")
        takefocus = True
    else:
        bg, hover, fg = c["panel"], c["hover"], c["text"]
        dis_bg, dis_fg = c["panel"], c["disabled"]
        border = c["border"]
        padx, pady, btn_font = 11, 5, font(10)
        takefocus = True

    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        disabledforeground=dis_fg,
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=border,
        highlightcolor=border,
        cursor="hand2",
        padx=padx,
        pady=pady,
        font=btn_font,
        takefocus=takefocus,
    )
    btn._normal_bg = bg
    btn._hover_bg = hover
    btn._normal_fg = fg
    btn._disabled_bg = dis_bg
    btn._disabled_fg = dis_fg
    _hover_bind(btn)
    set_flat_enabled(btn, True)
    return btn


def set_flat_enabled(btn: tk.Button, enabled: bool) -> None:
    if enabled:
        btn.configure(state="normal", bg=btn._normal_bg, fg=btn._normal_fg, cursor="hand2")
    else:
        btn.configure(state="disabled", bg=btn._disabled_bg, fg=btn._disabled_fg, cursor="arrow")
