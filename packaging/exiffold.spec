# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one-file windowed ExifFold.exe with icon, locales and assets."""

from pathlib import Path

ROOT = Path(SPECPATH).resolve()
if ROOT.name == "packaging":
    ROOT = ROOT.parent

datas = [
    (str(ROOT / "exiffold" / "locales"), "exiffold/locales"),
    (str(ROOT / "assets" / "icons" / "exiffold.ico"), "assets/icons"),
    (str(ROOT / "assets" / "icons" / "exiffold-256.png"), "assets/icons"),
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "pillow_heif",
        "send2trash",
        "comtypes",
        "comtypes.client",
        "PIL._tkinter_finder",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "numpy", "matplotlib"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ExifFold",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icons" / "exiffold.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)
