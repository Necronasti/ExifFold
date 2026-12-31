"""Colours, fonts, ttk styling and classic push buttons for the app.

Light / dark palettes live here. ``COLORS`` is a single dict that is updated
in place by :func:`set_theme`, so modules that did ``from .theme import COLORS``
always see the current palette. Call :func:`configure_styles` afterwards and
re-style existing tk widgets (``restyle_buttons``) to switch themes live.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

LIGHT: dict[str, str] = {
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
    "chip_active_bg": "#2563eb",
    "chip_active_hover": "#1d4ed8",
    "chip_active_fg": "#ffffff",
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
    "video_bg": "#e8ebef",
    "video_ink": "#64748b",
    "failed_bg": "#f1f3f5",
    "fade": "#ffffff",
    "entry_disabled_bg": "#eef0f3",
    "scrollbar": "#cbd5e1",
    "scrollbar_active": "#94a3b8",
    "progress_trough": "#e5e7eb",
    "section_bg": "#eef1f6",
    # classic push buttons (light): grey 3D bevel, blue focus
    "btn_bg": "#f0f0f0",
    "btn_hover": "#e8f1fb",
    "btn_focus": "#cce4f7",
    "btn_active": "#cce4f7",
    "btn_border": "#adadad",
    "btn_focus_border": "#0078d7",
    "btn_fg": "#1a1a1a",
    "btn_disabled_bg": "#f0f0f0",
    "btn_disabled_fg": "#a0a0a0",
    "primary_bg": "#2563eb",
    "primary_hover": "#2f6ff0",
    "primary_active": "#1d4ed8",
    "primary_border": "#1d4ed8",
    "primary_focus_border": "#93c5fd",
    "primary_fg": "#ffffff",
    "primary_disabled_bg": "#a9c1f5",
    "primary_disabled_fg": "#ffffff",
    "danger_btn_bg": "#b91c1c",
    "danger_btn_hover": "#c53030",
    "danger_btn_active": "#991b1b",
    "danger_btn_border": "#991b1b",
    "danger_btn_focus_border": "#fca5a5",
    "danger_btn_fg": "#ffffff",
    "danger_btn_disabled_bg": "#e3b1b1",
    "danger_btn_disabled_fg": "#ffffff",
}

DARK: dict[str, str] = {
    "bg": "#1e1f22",
    "panel": "#26282b",
    "border": "#3a3d42",
    "text": "#dfe1e5",
    "muted": "#9aa0a6",
    "accent": "#4c8dff",
    "accent_dark": "#3b78e7",
    "accent_soft": "#2b3a55",
    "accent_disabled": "#3a4a63",
    "hover": "#30343a",
    "chip_bg": "#2f3237",
    "chip_hover": "#3a3f46",
    "chip_active_bg": "#3b82f6",
    "chip_active_hover": "#2f6fde",
    "chip_active_fg": "#ffffff",
    "warn": "#e5a85c",
    "warn_soft": "#4a3a1f",
    "danger": "#f06a6a",
    "danger_dark": "#c94b4b",
    "info": "#7cb0ff",
    "purple": "#c39bff",
    "green": "#6fcf8f",
    "disabled": "#6b7078",
    "placeholder": "#2d3035",
    "placeholder_ink": "#7a8087",
    "video_bg": "#2f3237",
    "video_ink": "#9aa0a6",
    "failed_bg": "#303337",
    "fade": "#111214",
    "entry_disabled_bg": "#242629",
    "scrollbar": "#3a3d42",
    "scrollbar_active": "#4c5057",
    "progress_trough": "#2f3237",
    "section_bg": "#2b2d31",
    # dark push buttons: dark grey 3D bevel, blue focus
    "btn_bg": "#33363b",
    "btn_hover": "#3d4148",
    "btn_focus": "#2c3b55",
    "btn_active": "#26344a",
    "btn_border": "#4a4d53",
    "btn_focus_border": "#4c9aff",
    "btn_fg": "#e3e5e8",
    "btn_disabled_bg": "#2a2c30",
    "btn_disabled_fg": "#6c7076",
    "primary_bg": "#2f6fde",
    "primary_hover": "#3b7ef2",
    "primary_active": "#2459b8",
    "primary_border": "#1c4da3",
    "primary_focus_border": "#9cc2ff",
    "primary_fg": "#ffffff",
    "primary_disabled_bg": "#2a3d5e",
    "primary_disabled_fg": "#8ea3c4",
    "danger_btn_bg": "#b93c3c",
    "danger_btn_hover": "#c94a4a",
    "danger_btn_active": "#992f2f",
    "danger_btn_border": "#7f2626",
    "danger_btn_focus_border": "#ffb4b4",
    "danger_btn_fg": "#ffffff",
    "danger_btn_disabled_bg": "#5a3030",
    "danger_btn_disabled_fg": "#c9a3a3",
}

# The live palette. Never rebind this name - update it in place so every
# module holding ``COLORS`` sees theme switches.
COLORS: dict[str, str] = dict(LIGHT)

_FAMILY = "Segoe UI"
_SCALE = 1.0
_MODE = "light"  # configured mode: light | dark | system
_ACTIVE = "light"  # resolved mode: light | dark


def font(size: int = 10, weight: str = "normal"):
    return (_FAMILY, size, weight) if weight != "normal" else (_FAMILY, size)


# --------------------------------------------------------------------------- theme resolution
def system_prefers_dark() -> bool:
    """True when Windows is set to dark app mode (AppsUseLightTheme == 0)."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:
        return False


def resolve_theme(mode: str) -> str:
    """Resolve ``light`` / ``dark`` / ``system`` to the palette actually used."""
    if mode == "dark":
        return "dark"
    if mode == "system":
        return "dark" if system_prefers_dark() else "light"
    return "light"


def set_theme(mode: str) -> str:
    """Select the palette (updating ``COLORS`` in place); returns the resolved mode."""
    global _MODE, _ACTIVE
    _MODE = mode if mode in ("light", "dark", "system") else "light"
    _ACTIVE = resolve_theme(_MODE)
    COLORS.clear()
    COLORS.update(DARK if _ACTIVE == "dark" else LIGHT)
    return _ACTIVE


def is_dark() -> bool:
    return _ACTIVE == "dark"


def active_theme() -> str:
    return _ACTIVE


def themed_menu(parent: tk.Misc, **kwargs) -> tk.Menu:
    """Create a popup menu with the current palette colours."""
    c = COLORS
    opts = dict(
        tearoff=0,
        bg=c["panel"],
        fg=c["text"],
        activebackground=c["accent"],
        activeforeground="#ffffff",
        disabledforeground=c["disabled"],
        bd=1,
        relief="solid",
    )
    opts.update(kwargs)
    return tk.Menu(parent, **opts)


def apply_titlebar_theme(window: tk.Misc, dark: bool | None = None, *, force_repaint: bool = False) -> None:
    """Ask Windows 10/11 to draw the title bar dark (or light).

    Windows 10 keeps painting the old caption colour when the attribute is set
    on a window that is already on screen (it only refreshes after the window
    is activated by a click). ``force_repaint`` briefly nudges the window alpha
    so DWM re-evaluates the frame immediately - needed for the main window at
    startup and when the theme is switched live. Newly created dialogs are
    mapped after the attribute is set and do not need it.
    """
    if os.name != "nt":
        return
    if dark is None:
        dark = is_dark()
    try:
        import ctypes
        from ctypes import wintypes

        window.update_idletasks()
        wid = window.winfo_id()
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetParent(wid) or user32.GetAncestor(wid, 2) or wid
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        dwm.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.restype = ctypes.c_long
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            try:
                dwm(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
            except Exception:
                pass
        if force_repaint:
            try:
                current = float(window.attributes("-alpha") or 1.0)
                window.attributes("-alpha", min(1.0, current * 0.99))
                window.update()
                window.attributes("-alpha", current)
                window.update_idletasks()
            except Exception:
                try:
                    window.attributes("-alpha", 1.0)
                except Exception:
                    pass
    except Exception:
        pass


# --------------------------------------------------------------------------- ttk styles
def setup_theme(root: tk.Misc) -> float:
    """Pick the UI font, apply ttk styles and return the UI scale (1.0 at 96 DPI)."""
    global _FAMILY, _SCALE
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
    _SCALE = scale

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

    configure_styles(root)
    return scale


def configure_styles(root: tk.Misc) -> None:
    """(Re)apply the ttk styles for the current ``COLORS`` palette."""
    c = COLORS
    scale = _SCALE
    root.configure(bg=c["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    # option database: combobox dropdown lists and plain tk widgets follow the theme
    try:
        root.option_add("*TCombobox*Listbox.background", c["panel"])
        root.option_add("*TCombobox*Listbox.foreground", c["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
        root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        root.option_add("*Menu.background", c["panel"])
        root.option_add("*Menu.foreground", c["text"])
        root.option_add("*Menu.activeBackground", c["accent"])
        root.option_add("*Menu.activeForeground", "#ffffff")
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
        indicatorbackground=c["panel"],
        indicatorforeground=c["text"],
        upperbordercolor=c["border"],
        lowerbordercolor=c["border"],
    )
    style.map(
        "TCheckbutton",
        background=[("active", c["bg"])],
        foreground=[("disabled", c["disabled"])],
        indicatorbackground=[
            ("disabled", c["entry_disabled_bg"]),
            ("selected", c["panel"]),
            ("!selected", c["panel"]),
        ],
        indicatorforeground=[
            ("disabled", c["disabled"]),
            ("selected", c["text"]),
            ("!selected", c["panel"]),
        ],
        upperbordercolor=[("selected", c["accent"]), ("!selected", c["border"])],
        lowerbordercolor=[("selected", c["accent"]), ("!selected", c["border"])],
    )

    style.configure(
        "TEntry",
        # clam draws the 1px border corners with "background" (default #dcdad5,
        # which leaves bright corner pixels on the dark theme).
        background=c["border"],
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
        background=[("disabled", c["border"]), ("readonly", c["border"])],
        bordercolor=[("focus", c["accent"])],
        lightcolor=[("focus", c["accent"])],
        darkcolor=[("focus", c["accent"])],
        fieldbackground=[("disabled", c["entry_disabled_bg"])],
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
        fieldbackground=[("readonly", c["panel"]), ("disabled", c["entry_disabled_bg"])],
        foreground=[("readonly", c["text"]), ("disabled", c["muted"])],
        selectbackground=[("readonly", c["panel"])],
        selectforeground=[("readonly", c["text"])],
        bordercolor=[("focus", c["accent"])],
        arrowcolor=[("disabled", c["disabled"])],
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
    style.configure(
        "Treeview.Heading",
        background=c["chip_bg"],
        foreground=c["text"],
        bordercolor=c["border"],
        lightcolor=c["chip_bg"],
        darkcolor=c["chip_bg"],
        relief="raised",
        font=font(9, "bold"),
        padding=(5, 4),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", c["chip_hover"])],
        foreground=[("active", c["text"])],
    )
    style.configure("TPanedwindow", background=c["bg"])
    style.configure("Sash", background=c["border"], lightcolor=c["border"], darkcolor=c["border"], bordercolor=c["border"])

    for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(
            sb,
            background=c["scrollbar"],
            troughcolor=c["bg"],
            bordercolor=c["bg"],
            arrowcolor=c["muted"],
            lightcolor=c["scrollbar"],
            darkcolor=c["scrollbar"],
            gripcount=0,
        )
        style.map(sb, background=[("active", c["scrollbar_active"]), ("disabled", c["bg"])])
        style.configure(
            f"{sb}.Dark",
            background=c["scrollbar"],
            troughcolor=c["bg"],
            bordercolor=c["bg"],
            arrowcolor=c["muted"],
            lightcolor=c["scrollbar"],
            darkcolor=c["scrollbar"],
            gripcount=0,
        )

    style.configure(
        "Horizontal.TProgressbar",
        troughcolor=c["progress_trough"],
        background=c["accent"],
        bordercolor=c["progress_trough"],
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

    style.configure(
        "TLabelframe",
        background=c["bg"],
        bordercolor=c["border"],
        lightcolor=c["border"],
        darkcolor=c["border"],
    )
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["text"], font=font(10, "bold"))


# --------------------------------------------------------------------------- buttons
def _button_roles(kind: str) -> dict[str, str]:
    c = COLORS
    if kind == "primary":
        return {
            "bg": c["primary_bg"],
            "hover": c["primary_hover"],
            "focus": c["primary_active"],
            "active": c["primary_active"],
            "fg": c["primary_fg"],
            "dis_bg": c["primary_disabled_bg"],
            "dis_fg": c["primary_disabled_fg"],
            "border": c["primary_border"],
            "focus_border": c["primary_focus_border"],
            "kind": "classic",
        }
    if kind == "danger":
        return {
            "bg": c["danger_btn_bg"],
            "hover": c["danger_btn_hover"],
            "focus": c["danger_btn_active"],
            "active": c["danger_btn_active"],
            "fg": c["danger_btn_fg"],
            "dis_bg": c["danger_btn_disabled_bg"],
            "dis_fg": c["danger_btn_disabled_fg"],
            "border": c["danger_btn_border"],
            "focus_border": c["danger_btn_focus_border"],
            "kind": "classic",
        }
    if kind == "chip_active":
        return {
            "bg": c["chip_active_bg"],
            "hover": c["chip_active_hover"],
            "focus": c["chip_active_hover"],
            "active": c["chip_active_hover"],
            "fg": c["chip_active_fg"],
            "dis_bg": c["accent_disabled"],
            "dis_fg": "#ffffff",
            "border": c["chip_active_bg"],
            "focus_border": c["chip_active_bg"],
            "kind": "chip",
        }
    if kind == "chip":
        return {
            "bg": c["chip_bg"],
            "hover": c["chip_hover"],
            "focus": c["chip_hover"],
            "active": c["chip_hover"],
            "fg": c["text"],
            "dis_bg": c["chip_bg"],
            "dis_fg": c["disabled"],
            "border": c["chip_bg"],
            "focus_border": c["chip_bg"],
            "kind": "chip",
        }
    return {
        "bg": c["btn_bg"],
        "hover": c["btn_hover"],
        "focus": c["btn_focus"],
        "active": c["btn_active"],
        "fg": c["btn_fg"],
        "dis_bg": c["btn_disabled_bg"],
        "dis_fg": c["btn_disabled_fg"],
        "border": c["btn_border"],
        "focus_border": c["btn_focus_border"],
        "kind": "classic",
    }


def _button_paint(btn: tk.Button) -> None:
    """Apply colours for the button's current state (normal/hover/focus/disabled)."""
    try:
        if not bool(btn.winfo_exists()):
            return
    except tk.TclError:
        return
    roles = _button_roles(btn._kind)
    enabled = str(btn["state"]) != "disabled"
    if not enabled:
        bg = roles["dis_bg"]
        fg = roles["dis_fg"]
    else:
        fg = roles["fg"]
        if getattr(btn, "_focused", False):
            bg = roles["focus"]
        elif getattr(btn, "_hovered", False):
            bg = roles["hover"]
        else:
            bg = roles["bg"]
    try:
        btn.configure(bg=bg, fg=fg, activebackground=roles["active"], activeforeground=roles["fg"])
    except tk.TclError:
        pass


def _hover_bind(btn: tk.Button) -> None:
    def on_enter(_event):
        btn._hovered = True
        _button_paint(btn)

    def on_leave(_event):
        btn._hovered = False
        _button_paint(btn)

    def on_focus(_event):
        btn._focused = True
        _button_paint(btn)

    def on_blur(_event):
        btn._focused = False
        _button_paint(btn)

    btn.bind("<Enter>", on_enter, add="+")
    btn.bind("<Leave>", on_leave, add="+")
    btn.bind("<FocusIn>", on_focus, add="+")
    btn.bind("<FocusOut>", on_blur, add="+")


def make_flat_button(parent: tk.Misc, text: str, command, kind: str = "secondary") -> tk.Button:
    """Create a themed push button.

    Kinds: primary (blue accent), secondary (classic grey 3D push button),
    danger (red), chip / chip_active (flat filter tabs). Colours are looked up
    again on every theme switch, so existing buttons can be restyled live.
    """
    roles = _button_roles(kind)
    chip = roles["kind"] == "chip"
    if chip:
        padx, pady, btn_font = 11, 4, font(9, "bold" if kind == "chip_active" else "normal")
        takefocus = False
        relief, bd, highlight = "flat", 0, 1
    else:
        if kind == "primary":
            padx, pady, btn_font = 16, 6, font(10, "bold")
        elif kind == "danger":
            padx, pady, btn_font = 16, 6, font(10, "bold")
        else:
            padx, pady, btn_font = 12, 4, font(10)
        takefocus = True
        # classic Windows-like raised bevel (Tk draws light/dark edges from bg)
        relief, bd, highlight = "raised", 2, 1

    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=roles["bg"],
        fg=roles["fg"],
        activebackground=roles["active"],
        activeforeground=roles["fg"],
        disabledforeground=roles["dis_fg"],
        relief=relief,
        bd=bd,
        highlightthickness=highlight,
        highlightbackground=roles["border"],
        highlightcolor=roles["focus_border"],
        cursor="hand2",
        padx=padx,
        pady=pady,
        font=btn_font,
        takefocus=takefocus,
    )
    btn._kind = kind
    btn._normal_bg = roles["bg"]
    btn._normal_fg = roles["fg"]
    btn._disabled_bg = roles["dis_bg"]
    btn._disabled_fg = roles["dis_fg"]
    btn._hovered = False
    btn._focused = False
    _hover_bind(btn)
    _button_paint(btn)
    return btn


def restyle_button(btn: tk.Button) -> None:
    """Re-apply palette colours to one button after a theme change."""
    try:
        kind = getattr(btn, "_kind", "secondary")
    except Exception:
        return
    roles = _button_roles(kind)
    chip = roles["kind"] == "chip"
    try:
        btn.configure(
            highlightbackground=roles["border"],
            highlightcolor=roles["focus_border"],
            disabledforeground=roles["dis_fg"],
            relief="flat" if chip else "raised",
        )
    except tk.TclError:
        return
    _button_paint(btn)


def restyle_buttons(widget: tk.Misc) -> None:
    """Restyle every button created by :func:`make_flat_button` below *widget*."""
    try:
        children = widget.winfo_children()
    except tk.TclError:
        return
    for child in children:
        if isinstance(child, tk.Button) and hasattr(child, "_kind"):
            restyle_button(child)
        restyle_buttons(child)


def set_flat_enabled(btn: tk.Button, enabled: bool) -> None:
    try:
        btn.configure(state="normal" if enabled else "disabled", cursor="hand2" if enabled else "arrow")
    except tk.TclError:
        return
    _button_paint(btn)
