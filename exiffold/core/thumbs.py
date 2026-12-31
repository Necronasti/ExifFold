"""Background thumbnail generation with an on-disk cache."""

from __future__ import annotations

import hashlib
import os
import queue
import threading
import time
from pathlib import Path
from typing import Callable

from PIL import Image, ImageOps

from .models import KIND_IMAGE, KIND_VIDEO, MediaItem

THUMB_MAX = 240
_JPEG_QUALITY = 85
# Cache entries touched on load so pruning by mtime means "last used"; at most once a day.
_TOUCH_INTERVAL = 86400.0


def thumb_cache_name(item: MediaItem) -> str:
    raw = f"{item.source}|{item.size}|{item.mtime_ns}".encode("utf-8", errors="replace")
    return hashlib.sha1(raw).hexdigest() + ".jpg"


def render_thumbnail(path: str | os.PathLike, max_size: int = THUMB_MAX) -> Image.Image:
    """Open an image, apply EXIF rotation, flatten alpha over white, resize."""
    with Image.open(path) as opened:
        img = ImageOps.exif_transpose(opened)
        has_alpha = (
            "A" in img.getbands()
            or img.mode in ("RGBA", "LA", "PA")
            or "transparency" in img.info
        )
        if has_alpha:
            rgba = img.convert("RGBA")
            flattened = Image.new("RGB", rgba.size, (255, 255, 255))
            flattened.paste(rgba, mask=rgba.getchannel("A"))
            img = flattened
        elif img.mode != "RGB":
            img = img.convert("RGB")
        else:
            img = img.copy()
    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    return img


class ThumbProvider:
    """Single background worker; results are delivered on the Tk main thread via poll()."""

    def __init__(self, cache_dir: str | os.PathLike, on_ready: Callable[[str, Image.Image | None], None]):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._on_ready = on_ready
        self._requests: queue.Queue = queue.Queue()
        self._results: queue.Queue = queue.Queue()
        self._inflight: set[str] = set()
        self._lock = threading.Lock()
        self._worker = threading.Thread(target=self._run, name="exiffold-thumbs", daemon=True)
        self._worker.start()

    def request(self, item: MediaItem) -> None:
        if item.kind != KIND_IMAGE:
            return
        key = item.key
        with self._lock:
            if key in self._inflight:
                return
            self._inflight.add(key)
        self._requests.put((key, str(item.source), thumb_cache_name(item)))

    def poll(self) -> None:
        """Call from the main thread; invokes the on_ready callback per result."""
        while True:
            try:
                key, image = self._results.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                self._inflight.discard(key)
            try:
                self._on_ready(key, image)
            except Exception:
                pass

    def shutdown(self) -> None:
        self._requests.put(None)

    # -- worker thread -------------------------------------------------
    def _run(self) -> None:
        while True:
            req = self._requests.get()
            if req is None:
                return
            key, source, cache_name = req
            image: Image.Image | None = None
            try:
                image = self._load_or_render(source, cache_name)
            except Exception:
                image = None
            self._results.put((key, image))

    def _load_or_render(self, source: str, cache_name: str) -> Image.Image:
        cache_path = self.cache_dir / cache_name
        if cache_path.is_file():
            try:
                with Image.open(cache_path) as cached:
                    image = cached.convert("RGB")
                # mark as used so age / LRU pruning keeps recently viewed thumbnails
                try:
                    if time.time() - cache_path.stat().st_mtime > _TOUCH_INTERVAL:
                        os.utime(cache_path, None)
                except OSError:
                    pass
                return image
            except Exception:
                try:
                    cache_path.unlink()
                except OSError:
                    pass
        image = render_thumbnail(source)
        try:
            tmp = cache_path.with_name(f"{cache_name}.{os.getpid()}.tmp")
            image.save(tmp, "JPEG", quality=_JPEG_QUALITY)
            os.replace(tmp, cache_path)
        except OSError:
            pass
        return image


__all__ = ["THUMB_MAX", "ThumbProvider", "render_thumbnail", "thumb_cache_name", "KIND_IMAGE", "KIND_VIDEO"]
