"""Electronic photo album widget supporting photos, GIFs, videos, selective slideshow & caching."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import List, Optional, Set, Tuple

from PIL import Image, ImageDraw, ImageOps, ImageSequence

from media_utils import GIF_EXTS, VIDEO_EXTS, import_animated_media

from .base import BaseWidget, load_font

SUPPORTED_STATIC_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}
SUPPORTED_ALBUM_EXTS = SUPPORTED_STATIC_EXTS | GIF_EXTS


class AlbumWidget(BaseWidget):
    """Displays user-managed photo/GIF/video album with selective slideshow."""

    name = "album"
    title = "電子相簿"

    def __init__(
        self,
        album_dir: Path,
        data_dir: Optional[Path] = None,
        auto_play: bool = True,
        interval_s: float = 5.0,
        fit_mode: str = "cover",
        selected_files: Optional[List[str]] = None,
    ) -> None:
        self.album_dir = Path(album_dir)
        self.album_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir or self.album_dir.parent
        self.auto_play = bool(auto_play)
        self.interval_s = max(1.0, float(interval_s))
        self.fit_mode = fit_mode if fit_mode in ("cover", "contain") else "cover"

        self._lock = threading.Lock()
        self._photos: List[Path] = []
        self._selected: Set[str] = set(selected_files or [])
        self._index: int = 0
        self._last_switch: float = time.monotonic()

        # Static or animated frame cache
        self._cache_key: Optional[Tuple[str, int, int, str]] = None
        self._cached_frames: List[Image.Image] = []
        self._anim_idx: int = 0
        self._is_current_animated: bool = False
        self.reload_photos(init_select_all=(not selected_files))

    @property
    def refresh_interval(self) -> float:  # type: ignore[override]
        return 0.14 if self._is_current_animated else 1.0

    def set_active(self, active: bool) -> None:
        if not active:
            with self._lock:
                self._cached_frames = []
                self._cache_key = None

    def reload_photos(self, init_select_all: bool = False) -> List[Path]:
        with self._lock:
            files = [
                p
                for p in sorted(self.album_dir.iterdir(), key=lambda x: x.name.lower())
                if p.is_file() and p.suffix.lower() in SUPPORTED_ALBUM_EXTS
            ]
            self._photos = files
            existing = {p.name for p in files}
            self._selected &= existing
            if init_select_all and not self._selected:
                self._selected = set(existing)
            if self._index >= len(self._photos):
                self._index = 0
            self._cache_key = None
            return list(self._photos)

    def list_photos(self) -> List[Path]:
        with self._lock:
            return list(self._photos)

    def get_selected(self) -> List[str]:
        with self._lock:
            return sorted(self._selected)

    def is_selected(self, filename: str) -> bool:
        with self._lock:
            return filename in self._selected

    def toggle_selected(self, filename: str) -> bool:
        with self._lock:
            if filename in self._selected:
                self._selected.remove(filename)
                return False
            self._selected.add(filename)
            return True

    def select_all(self, flag: bool = True) -> None:
        with self._lock:
            self._selected = {p.name for p in self._photos} if flag else set()

    def add_media(self, src_path: str | Path) -> Optional[Path]:
        """Import a static image, GIF, or video (MP4/MOV/WebM/AVI) into the album."""
        src = Path(src_path)
        if not src.exists():
            return None
        ext = src.suffix.lower()

        if ext in GIF_EXTS or ext in VIDEO_EXTS:
            dst = import_animated_media(src, self.album_dir, data_dir=self.data_dir)
        else:
            stem = src.stem[:40]
            dst = self.album_dir / f"{stem}.jpg"
            counter = 1
            while dst.exists():
                dst = self.album_dir / f"{stem}_{counter}.jpg"
                counter += 1
            try:
                with Image.open(src) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((480, 480), Image.Resampling.LANCZOS)
                    im.save(dst, format="JPEG", quality=90, optimize=True)
            except Exception:
                shutil.copy2(src, dst)

        self.reload_photos()
        with self._lock:
            self._selected.add(dst.name)
            if dst in self._photos:
                self._index = self._photos.index(dst)
                self._last_switch = time.monotonic()
                self._cache_key = None
        return dst

    # Backwards-compatible alias
    add_photo = add_media

    def delete_photo(self, filename: str) -> bool:
        target = self.album_dir / filename
        ok = False
        try:
            if target.exists():
                target.unlink()
                ok = True
        except Exception:
            pass
        self.reload_photos()
        return ok

    def select_photo(self, filename: str) -> None:
        with self._lock:
            for idx, p in enumerate(self._photos):
                if p.name == filename:
                    self._index = idx
                    self._last_switch = time.monotonic()
                    self._cache_key = None
                    break

    def set_fit_mode(self, fit_mode: str) -> None:
        with self._lock:
            self.fit_mode = fit_mode if fit_mode in ("cover", "contain") else "cover"
            self._cache_key = None

    def set_interval(self, interval_s: float) -> None:
        with self._lock:
            self.interval_s = max(1.0, float(interval_s))

    def set_auto_play(self, enabled: bool) -> None:
        with self._lock:
            self.auto_play = bool(enabled)
            self._last_switch = time.monotonic()

    def _fit_image(self, im: Image.Image, width: int, height: int) -> Image.Image:
        if self.fit_mode == "cover":
            return ImageOps.fit(im, (width, height), method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (width, height), (14, 16, 24))
        fitted = ImageOps.contain(im, (width, height), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        return canvas

    def _render_empty(self, width: int, height: int) -> Image.Image:
        self._is_current_animated = False
        img = Image.new("RGB", (width, height), (242, 246, 255))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            [4, 4, width - 5, height - 5], radius=10, fill=(255, 255, 255), outline=(255, 175, 130), width=2
        )
        f_title = load_font(12, bold=True, cjk=True)
        f_sub = load_font(10, bold=False, cjk=True)
        t1 = "電子相簿"
        t2 = "請新增相片/動圖" if width > height else "請新增媒體"
        b1 = draw.textbbox((0, 0), t1, font=f_title)
        b2 = draw.textbbox((0, 0), t2, font=f_sub)
        cy = height // 2
        draw.text(((width - (b1[2] - b1[0])) // 2, cy - 18), t1, font=f_title, fill=(245, 125, 78))
        draw.text(((width - (b2[2] - b2[0])) // 2, cy + 2), t2, font=f_sub, fill=(115, 128, 155))
        return img

    def _load_frames_locked(self, path: Path, width: int, height: int) -> List[Image.Image]:
        key = (str(path), width, height, self.fit_mode)
        if self._cache_key == key and self._cached_frames:
            return self._cached_frames

        frames: List[Image.Image] = []
        with Image.open(path) as raw:
            is_anim = getattr(raw, "is_animated", False) and getattr(raw, "n_frames", 1) > 1
            if is_anim:
                for f in ImageSequence.Iterator(raw):
                    frames.append(self._fit_image(f.convert("RGB"), width, height))
                    if len(frames) >= 90:
                        break
            else:
                frames.append(self._fit_image(ImageOps.exif_transpose(raw).convert("RGB"), width, height))

        self._cached_frames = frames
        self._cache_key = key
        self._anim_idx = 0
        self._is_current_animated = len(frames) > 1
        return frames

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        with self._lock:
            if not self._photos:
                return self._render_empty(width, height)

            now = time.monotonic()
            if self.auto_play and (now - self._last_switch) >= self.interval_s:
                eligible = [i for i, p in enumerate(self._photos) if p.name in self._selected]
                if len(eligible) > 1:
                    if self._index in eligible:
                        nxt_pos = (eligible.index(self._index) + 1) % len(eligible)
                    else:
                        nxt_pos = 0
                    self._index = eligible[nxt_pos]
                    self._last_switch = now
                    self._cache_key = None
                elif len(eligible) == 1 and self._index != eligible[0]:
                    self._index = eligible[0]
                    self._last_switch = now
                    self._cache_key = None

            photo_path = self._photos[self._index % len(self._photos)]
            try:
                frames = self._load_frames_locked(photo_path, width, height)
                if not frames:
                    return self._render_empty(width, height)
                frame = frames[self._anim_idx % len(frames)]
                if len(frames) > 1:
                    self._anim_idx = (self._anim_idx + 1) % len(frames)
                return frame
            except Exception:
                return self._render_empty(width, height)
