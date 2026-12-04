"""Custom text / notification board widget (Landscape & Portrait)."""

from __future__ import annotations

import threading
from datetime import datetime

from PIL import Image, ImageDraw

from .base import BaseWidget, load_font, wrap_text


class NoticeWidget(BaseWidget):
    """Displays custom title and multi-line wrapped notification text."""

    name = "notice"
    title = "自訂通知看板"
    refresh_interval = 5.0

    def __init__(
        self,
        header: str = "NOTICE",
        message: str = "SideScreen Ready!\n輕觸右側感應區可切換畫面",
        accent_color: tuple[int, int, int] = (90, 210, 255),
    ) -> None:
        self._lock = threading.Lock()
        self._header = header
        self._message = message
        self._accent = accent_color

    def set_content(self, header: str, message: str) -> None:
        with self._lock:
            self._header = header.strip() or "NOTICE"
            self._message = message.strip() or "..."

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        img = Image.new("RGB", (width, height), (12, 15, 24))
        draw = ImageDraw.Draw(img)

        with self._lock:
            header = self._header
            message = self._message
            accent = self._accent

        is_portrait = height > width
        font_hdr = load_font(11 if not is_portrait else 10, bold=True, cjk=True)
        font_body = load_font(13 if not is_portrait else 12, bold=False, cjk=True)

        draw.rounded_rectangle([1, 1, width - 2, height - 2], radius=6, outline=accent, width=1)
        draw.rectangle([2, 2, width - 3, 18], fill=(24, 30, 46))
        draw.text((6, 3), header[: 12 if not is_portrait else 7], font=font_hdr, fill=accent)

        now_str = datetime.now().strftime("%H:%M")
        tbox = draw.textbbox((0, 0), now_str, font=font_hdr)
        draw.text((width - (tbox[2] - tbox[0]) - 5, 3), now_str, font=font_hdr, fill=(185, 198, 220))

        lines = wrap_text(draw, message, font_body, width - 12)
        max_lines = 7 if is_portrait else 3
        y = 22
        step = 18
        for line in lines[:max_lines]:
            draw.text((6, y), line, font=font_body, fill=(245, 248, 255))
            y += step

        return img
