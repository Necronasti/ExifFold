"""Entry point: ``python -m exiffold``."""

from __future__ import annotations


def _enable_dpi_awareness() -> None:
    """Make the Tk window crisp on scaled Windows displays."""
    try:
        import ctypes

        # PROCESS_SYSTEM_DPI_AWARE = 1
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _set_app_user_model_id(app_id: str) -> None:
    """Give the process its own taskbar identity so Windows shows our icon."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except Exception:
        pass


def main() -> int:
    _enable_dpi_awareness()
    from . import APP_USER_MODEL_ID

    _set_app_user_model_id(APP_USER_MODEL_ID)
    import tkinter as tk

    from .ui.app import App

    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
