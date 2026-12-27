from __future__ import annotations

import unittest

from PIL import Image

from exiffold.core.config import assets_dir, icon_ico_path, icon_png_path

EXPECTED_ICO_SIZES = {
    (16, 16),
    (20, 20),
    (24, 24),
    (32, 32),
    (40, 40),
    (48, 48),
    (64, 64),
    (128, 128),
    (256, 256),
}


class IconAssetsTests(unittest.TestCase):
    def test_asset_files_exist(self):
        self.assertTrue(icon_ico_path().is_file(), icon_ico_path())
        self.assertTrue(icon_png_path().is_file(), icon_png_path())
        master = assets_dir() / "icons" / "exiffold.png"
        self.assertTrue(master.is_file(), master)

    def test_ico_contains_all_sizes_with_transparency(self):
        with Image.open(icon_ico_path()) as im:
            self.assertEqual(im.format, "ICO")
            sizes = {(w, h) for w, h in im.info.get("sizes", set())}
            self.assertTrue(EXPECTED_ICO_SIZES <= sizes, sorted(sizes))
            for size in ((16, 16), (32, 32), (48, 48), (256, 256)):
                im.size = size
                im.load()
                self.assertEqual(im.size, size)
                self.assertEqual(im.mode, "RGBA")
                # rounded-square tile: corner transparent, centre opaque
                self.assertLess(im.getpixel((0, 0))[3], 16, f"corner not transparent at {size}")
                self.assertEqual(im.getpixel((size[0] // 2, size[1] // 2))[3], 255)

    def test_png_sizes_and_alpha(self):
        with Image.open(icon_png_path()) as png:
            self.assertEqual(png.size, (256, 256))
            self.assertEqual(png.mode, "RGBA")
            self.assertEqual(png.getpixel((0, 0))[3], 0)
            self.assertEqual(png.getpixel((128, 128))[3], 255)
        master = assets_dir() / "icons" / "exiffold.png"
        with Image.open(master) as img:
            self.assertEqual(img.size, (1024, 1024))
            self.assertEqual(img.mode, "RGBA")
            self.assertEqual(img.getpixel((0, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()
