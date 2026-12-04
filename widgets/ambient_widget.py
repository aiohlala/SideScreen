"""Dynamic ambient widget with night sleep lights, GIF/video import, and selective rotation."""

from __future__ import annotations

import math
import random
import threading
import time
from pathlib import Path
from typing import List, Optional, Set, Tuple

from PIL import Image, ImageDraw, ImageOps, ImageSequence

from media_utils import GIF_EXTS, import_animated_media

from .base import BaseWidget

BUILTIN_THEMES = [
    ("sakura", "櫻花微風"),
    ("ocean", "治癒海浪"),
    ("aurora", "果凍極光"),
    ("fireplace", "暖冬壁爐"),
    ("night_warm", "暖光小夜燈"),
    ("night_breath", "助眠呼吸燈"),
    ("night_star", "靜謐星空燈"),
]
BUILTIN_KEYS = {k for k, _ in BUILTIN_THEMES}


class AmbientWidget(BaseWidget):
    """Low-CPU ambient animation widget with night lights, GIF/video import & selective rotation."""

    name = "ambient"
    title = "動態氛圍屏"
    refresh_interval = 0.14  # ~7 FPS smooth & gentle on CPU

    def __init__(
        self,
        ambient_dir: Path,
        data_dir: Optional[Path] = None,
        source: str = "sakura",
        auto_play: bool = False,
        interval_s: float = 15.0,
        fit_mode: str = "cover",
        selected_sources: Optional[List[str]] = None,
    ) -> None:
        self.ambient_dir = Path(ambient_dir)
        self.ambient_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir or self.ambient_dir.parent

        self._lock = threading.Lock()
        self._source = source or "sakura"
        self.auto_play = bool(auto_play)
        self.interval_s = max(3.0, float(interval_s))
        self.fit_mode = fit_mode if fit_mode in ("cover", "contain") else "cover"
        self._selected: Set[str] = set(selected_sources or ["sakura", "night_warm", "night_breath"])
        self._last_switch: float = time.monotonic()
        self._tick = 0

        # Pre-cached frames for custom GIFs / converted videos
        self._cached_source: Optional[Tuple[str, int, int, str]] = None
        self._frames: List[Image.Image] = []
        self._frame_idx: int = 0

        rng = random.Random(42)
        self._petals = [
            [rng.uniform(0, 160), rng.uniform(0, 160), rng.uniform(1.2, 3.0), rng.uniform(0.6, 1.5), rng.uniform(0, 6.28)]
            for _ in range(18)
        ]

    @property
    def source(self) -> str:
        with self._lock:
            return self._source

    def set_source(self, source: str) -> None:
        with self._lock:
            self._source = source or "sakura"
            self._cached_source = None
            self._frames = []
            self._frame_idx = 0
            self._last_switch = time.monotonic()

    def set_auto_play(self, enabled: bool) -> None:
        with self._lock:
            self.auto_play = bool(enabled)
            self._last_switch = time.monotonic()

    def set_interval(self, interval_s: float) -> None:
        with self._lock:
            self.interval_s = max(3.0, float(interval_s))

    def set_fit_mode(self, fit_mode: str) -> None:
        with self._lock:
            self.fit_mode = fit_mode if fit_mode in ("cover", "contain") else "cover"
            self._cached_source = None
            self._frames = []

    def list_custom_media(self) -> List[Path]:
        return [
            p
            for p in sorted(self.ambient_dir.iterdir(), key=lambda x: x.name.lower())
            if p.is_file() and p.suffix.lower() in GIF_EXTS
        ]

    def list_all_sources(self) -> List[Tuple[str, str]]:
        """Return [(source_key, display_label), ...] for built-ins + custom files."""
        items = [(k, f"{label} (內建)") for k, label in BUILTIN_THEMES]
        for p in self.list_custom_media():
            items.append((p.name, f"{p.name} (自訂)"))
        return items

    def get_selected(self) -> List[str]:
        with self._lock:
            return sorted(self._selected)

    def is_selected(self, source_key: str) -> bool:
        with self._lock:
            return source_key in self._selected

    def toggle_selected(self, source_key: str) -> bool:
        with self._lock:
            if source_key in self._selected:
                self._selected.remove(source_key)
                return False
            self._selected.add(source_key)
            return True

    def select_all(self, flag: bool = True) -> None:
        all_keys = [k for k, _ in self.list_all_sources()]
        with self._lock:
            self._selected = set(all_keys) if flag else set()

    def delete_media(self, filename: str) -> bool:
        target = self.ambient_dir / filename
        ok = False
        try:
            if target.exists():
                target.unlink()
                ok = True
        except Exception:
            pass
        with self._lock:
            self._selected.discard(filename)
            if self._source == filename:
                self._source = "sakura"
                self._cached_source = None
                self._frames = []
        return ok

    def import_media(self, src_path: str | Path) -> Path:
        """Import a GIF or video (MP4/MOV/WebM/AVI) into lightweight 160x80 looping GIF."""
        dst = import_animated_media(src_path, self.ambient_dir, data_dir=self.data_dir)
        with self._lock:
            self._selected.add(dst.name)
        self.set_source(dst.name)
        return dst

    def set_active(self, active: bool) -> None:
        if not active:
            with self._lock:
                self._frames = []
                self._cached_source = None

    def _fit_frame(self, rgb: Image.Image, width: int, height: int) -> Image.Image:
        if self.fit_mode == "cover":
            return ImageOps.fit(rgb, (width, height), method=Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (width, height), (10, 12, 18))
        fitted = ImageOps.contain(rgb, (width, height), method=Image.Resampling.BILINEAR)
        canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        return canvas

    def _ensure_custom_frames(self, filename: str, width: int, height: int) -> bool:
        key = (filename, width, height, self.fit_mode)
        if self._cached_source == key and self._frames:
            return True
        path = self.ambient_dir / filename
        if not path.exists():
            return False
        try:
            loaded: List[Image.Image] = []
            with Image.open(path) as im:
                for f in ImageSequence.Iterator(im):
                    rgb = f.convert("RGB")
                    if rgb.size != (width, height):
                        rgb = self._fit_frame(rgb, width, height)
                    loaded.append(rgb)
                    if len(loaded) >= 90:
                        break
            self._frames = loaded
            self._cached_source = key
            self._frame_idx = 0
            return bool(self._frames)
        except Exception:
            self._frames = []
            self._cached_source = None
            return False

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        with self._lock:
            now = time.monotonic()
            if self.auto_play and (now - self._last_switch) >= self.interval_s:
                all_keys = [k for k, _ in BUILTIN_THEMES] + [p.name for p in self.list_custom_media()]
                eligible = [k for k in all_keys if k in self._selected]
                if len(eligible) > 1:
                    nxt = (eligible.index(self._source) + 1) % len(eligible) if self._source in eligible else 0
                    self._source = eligible[nxt]
                    self._cached_source = None
                    self._frames = []
                    self._frame_idx = 0
                    self._last_switch = now
                elif len(eligible) == 1 and self._source != eligible[0]:
                    self._source = eligible[0]
                    self._cached_source = None
                    self._frames = []
                    self._frame_idx = 0
                    self._last_switch = now

            src = self._source
            self._tick += 1

            if src not in BUILTIN_KEYS:
                if self._ensure_custom_frames(src, width, height):
                    frame = self._frames[self._frame_idx % len(self._frames)]
                    self._frame_idx = (self._frame_idx + 1) % len(self._frames)
                    return frame
                src = "sakura"

            if src == "ocean":
                return self._render_ocean(width, height, self._tick)
            if src == "aurora":
                return self._render_aurora(width, height, self._tick)
            if src == "fireplace":
                return self._render_fireplace(width, height, self._tick)
            if src == "night_warm":
                return self._render_night_warm(width, height, self._tick)
            if src == "night_breath":
                return self._render_night_breath(width, height, self._tick)
            if src == "night_star":
                return self._render_night_star(width, height, self._tick)
            return self._render_sakura(width, height, self._tick)

    def _render_sakura(self, w: int, h: int, tick: int) -> Image.Image:
        img = Image.new("RGB", (w, h), (25, 22, 48))
        draw = ImageDraw.Draw(img)
        bands = 16
        for i in range(bands):
            t = i / max(1, bands - 1)
            r, g, b = int(28 + t * 95), int(26 + t * 44), int(62 + t * 68)
            draw.rectangle([0, int(i * h / bands), w, int((i + 1) * h / bands)], fill=(r, g, b))

        mx, my = int(w * 0.78), int(h * 0.24)
        draw.ellipse([mx - 12, my - 12, mx + 12, my + 12], fill=(255, 232, 210))
        draw.ellipse([mx - 8, my - 8, mx + 10, my + 10], fill=(255, 248, 238))

        for p in self._petals:
            p[0] = (p[0] + p[2] * 0.75 + math.sin(tick * 0.15 + p[4]) * 0.8) % w
            p[1] = (p[1] + p[3]) % h
            px, py = int(p[0]), int(p[1])
            sz = 2 if p[3] < 1.1 else 3
            draw.ellipse([px, py, px + sz + 1, py + sz], fill=(255, 185, 210))
            draw.point((px + 1, py + 1), fill=(255, 235, 245))
        return img

    def _render_ocean(self, w: int, h: int, tick: int) -> Image.Image:
        img = Image.new("RGB", (w, h), (16, 48, 86))
        draw = ImageDraw.Draw(img)
        sky_h = int(h * 0.45)
        for i in range(10):
            t = i / 9
            c = (int(28 + t * 90), int(78 + t * 110), int(145 + t * 85))
            draw.rectangle([0, int(i * sky_h / 10), w, int((i + 1) * sky_h / 10)], fill=c)

        phase = tick * 0.28
        layers = [
            (0.46, 5, (42, 162, 224)),
            (0.60, 6, (28, 132, 200)),
            (0.75, 5, (18, 98, 168)),
            (0.88, 4, (14, 72, 136)),
        ]
        for idx, (ratio, amp, col) in enumerate(layers):
            pts = [(0, h)]
            base_y = int(h * ratio)
            for x in range(0, w + 4, 4):
                pts.append((x, base_y + int(math.sin(x * 0.06 + phase + idx * 1.4) * amp)))
            pts.append((w, h))
            draw.polygon(pts, fill=col)
            for x in range(0, w, 10):
                wy = base_y + int(math.sin(x * 0.06 + phase + idx * 1.4) * amp)
                draw.line([(x, wy), (x + 4, wy)], fill=(195, 240, 255), width=1)
        return img

    def _render_aurora(self, w: int, h: int, tick: int) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 14, 28))
        draw = ImageDraw.Draw(img)
        phase = tick * 0.2
        ribbons = [
            (0.32, (62, 232, 185), 10),
            (0.50, (110, 185, 255), 12),
            (0.66, (188, 132, 255), 10),
        ]
        for idx, (ratio, col, thickness) in enumerate(ribbons):
            base_y = int(h * ratio)
            for x in range(0, w, 3):
                wy = base_y + int(math.sin(x * 0.05 + phase + idx * 1.7) * (h * 0.14))
                draw.line([(x, wy - thickness // 2), (x, wy + thickness // 2)], fill=col, width=2)
        for s in range(10):
            sx, sy = (s * 37 + 13) % w, (s * 23 + 7) % (h // 2)
            bright = 180 + int(70 * math.sin(tick * 0.4 + s))
            draw.point((sx, sy), fill=(bright, bright, 255))
        return img

    def _render_fireplace(self, w: int, h: int, tick: int) -> Image.Image:
        img = Image.new("RGB", (w, h), (22, 10, 8))
        draw = ImageDraw.Draw(img)
        for i in range(8):
            draw.rectangle([0, int(i * h / 8), w, h], fill=(min(255, 45 + i * 14), min(255, 12 + i * 5), 8))
        flames = 7
        for i in range(flames):
            cx = int((i + 0.5) * w / flames)
            sway = int(math.sin(tick * 0.45 + i * 1.3) * 5)
            fh = int(h * (0.42 + 0.18 * math.sin(tick * 0.6 + i * 2.1)))
            draw.polygon([(cx - 12, h), (cx + sway, h - fh), (cx + 12, h)], fill=(255, 96, 24))
            draw.polygon([(cx - 7, h), (cx + sway // 2, h - int(fh * 0.72)), (cx + 7, h)], fill=(255, 185, 38))
            draw.polygon([(cx - 4, h), (cx, h - int(fh * 0.4)), (cx + 4, h)], fill=(255, 245, 165))
        for e in range(8):
            ex, ey = int((e * 23 + tick * 2) % w), int(h - (tick * 3 + e * 17) % h)
            draw.rectangle([ex, ey, ex + 1, ey + 1], fill=(255, 210, 95))
        return img

    def _render_night_warm(self, w: int, h: int, tick: int) -> Image.Image:
        """Soothing warm amber bedside night lamp with gentle breathing glow."""
        pulse = 0.5 + 0.5 * math.sin(tick * 0.08)
        bg_r, bg_g, bg_b = int(18 + pulse * 14), int(10 + pulse * 7), int(4 + pulse * 2)
        img = Image.new("RGB", (w, h), (bg_r, bg_g, bg_b))
        draw = ImageDraw.Draw(img)
        cx, cy = w // 2, h // 2
        max_rx, max_ry = int(w * (0.36 + 0.08 * pulse)), int(h * (0.38 + 0.08 * pulse))
        for step in range(8, 0, -1):
            t = 1.0 - step / 8.0
            rx, ry = int(max_rx * (step / 8.0)), int(max_ry * (step / 8.0))
            col = (
                int(bg_r + (165 + 40 * pulse - bg_r) * t),
                int(bg_g + (88 + 26 * pulse - bg_g) * t),
                int(bg_b + (22 + 12 * pulse - bg_b) * t),
            )
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=col)
        return img

    def _render_night_breath(self, w: int, h: int, tick: int) -> Image.Image:
        """Deep sleep 4-7-8 cadence soft indigo/violet breathing halo."""
        cycle = (tick % 84) / 84.0
        if cycle < 0.25:
            amp = cycle / 0.25
        elif cycle < 0.60:
            amp = 1.0
        else:
            amp = max(0.0, 1.0 - (cycle - 0.60) / 0.40)

        img = Image.new("RGB", (w, h), (5, 7, 16))
        draw = ImageDraw.Draw(img)
        cx, cy = w // 2, h // 2
        base_r = min(w, h) * (0.18 + 0.26 * amp)
        for step in range(6, 0, -1):
            frac = step / 6.0
            r = int(base_r * frac)
            glow = (1.0 - frac * 0.65) * (0.4 + 0.6 * amp)
            col = (int(28 + 68 * glow), int(42 + 88 * glow), int(95 + 115 * glow))
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
        return img

    def _render_night_star(self, w: int, h: int, tick: int) -> Image.Image:
        """Ultra-dim midnight starry sky for sleep without glare."""
        img = Image.new("RGB", (w, h), (3, 5, 12))
        draw = ImageDraw.Draw(img)
        # Faint crescent moon
        mx, my = int(w * 0.8), int(h * 0.25)
        draw.ellipse([mx - 8, my - 8, mx + 8, my + 8], fill=(92, 96, 125))
        draw.ellipse([mx - 5, my - 9, mx + 10, my + 7], fill=(3, 5, 12))
        for s in range(22):
            sx = (s * 41 + 11) % (w - 4) + 2
            sy = (s * 29 + 7) % (h - 4) + 2
            b = int(32 + 58 * (0.5 + 0.5 * math.sin(tick * 0.1 + s * 0.9)))
            draw.point((sx, sy), fill=(b, b, min(255, int(b * 1.25))))
        return img
