"""Base widget and shared rendering helpers for SideScreen (160x80 & 80x160)."""

from __future__ import annotations

import os
import sys
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=64)
def load_font(
    size: int = 12, bold: bool = False, cjk: bool = False
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp OS font (Windows / macOS with CJK fallback) cached by size/style."""
    candidates: List[Tuple[str, int]] = []
    if sys.platform == "darwin":
        if cjk:
            # PingFang.ttc: index 7 = PingFang TC Semibold, index 1 = PingFang TC Regular
            candidates = [
                ("/System/Library/Fonts/PingFang.ttc", 7 if bold else 1),
                ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
                ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
            ]
        else:
            # HelveticaNeue.ttc: index 1 = Bold, index 0 = Regular
            candidates = [
                (
                    "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
                    if bold
                    else "/System/Library/Fonts/Supplemental/Arial.ttf",
                    0,
                ),
                ("/System/Library/Fonts/HelveticaNeue.ttc", 1 if bold else 0),
                ("/System/Library/Fonts/PingFang.ttc", 7 if bold else 1),
            ]
    elif sys.platform == "win32":
        if cjk:
            candidates = [
                (r"C:\Windows\Fonts\msjhbd.ttc" if bold else r"C:\Windows\Fonts\msjh.ttc", 0),
                (r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf", 0),
            ]
        else:
            candidates = [
                (r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf", 0),
                (r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf", 0),
                (r"C:\Windows\Fonts\msjhbd.ttc" if bold else r"C:\Windows\Fonts\msjh.ttc", 0),
            ]
    else:
        candidates = [
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
        ]

    for path, index in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size, index=index)
            except OSError:
                try:
                    return ImageFont.truetype(path, size)
                except OSError:
                    continue
    return ImageFont.load_default(size=size)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    """Wrap mixed English/CJK text to fit within max_width pixels."""
    lines: List[str] = []
    for raw_line in (text or "").splitlines() or [""]:
        current = ""
        for ch in raw_line:
            candidate = current + ch
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) > max_width and current:
                lines.append(current)
                current = ch
            else:
                current = candidate
        lines.append(current)
    return lines


class BaseWidget(ABC):
    """Abstract base class for SideScreen display widgets."""

    WIDTH = 160
    HEIGHT = 80
    name: str = "base"
    title: str = "Base"
    refresh_interval: float = 1.0

    @abstractmethod
    def render(self, width: int = WIDTH, height: int = HEIGHT) -> Image.Image:
        """Render current state into an RGB Pillow Image of (width, height)."""

    def set_active(self, active: bool) -> None:
        """Hook notified when widget becomes active/inactive (for power saving)."""

    def cleanup(self) -> None:
        """Optional cleanup hook called on shutdown."""
