# -*- coding: utf-8 -*-
"""Build the final ExifFold icon assets from concept 1a (folder + clock, 21:37:13).

Outputs in this folder:
  exiffold.png       1024 px RGBA master
  exiffold-256.png   256 px RGBA PNG (used as fallback / for README)
  exiffold.ico       multi-size Windows icon: 16, 20, 24, 32, 40, 48, 64, 128, 256

Run from the project root:
  python assets/icons/build_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from generate_concepts import finish, icon_1a  # noqa: E402

ICON_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]

# The final clock reading (also the icon's little signature detail).
CLOCK = (21, 37, 13)


def build_icon_assets(out_dir: Path | None = None) -> list[Path]:
    """Generate master PNG, 256 px PNG and multi-size ICO. Returns written paths."""
    out = Path(out_dir) if out_dir is not None else HERE
    out.mkdir(parents=True, exist_ok=True)
    master = finish(icon_1a(hour=CLOCK[0], minute=CLOCK[1], second=CLOCK[2]))

    master_path = out / "exiffold.png"
    master.save(master_path, optimize=True)

    png_path = out / "exiffold-256.png"
    master.resize((256, 256), Image.Resampling.LANCZOS).save(png_path, optimize=True)

    ico_path = out / "exiffold.ico"
    master.save(ico_path, format="ICO", sizes=[(size, size) for size in ICON_SIZES])
    return [master_path, png_path, ico_path]


def main() -> None:
    for path in build_icon_assets():
        print("wrote", path, path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
