"""Desktop clock widget: Cyberpunk, Traditional Analog, Japanese Jelly, and Minimal."""

from __future__ import annotations

import math
from datetime import datetime

from PIL import Image, ImageDraw

from .base import BaseWidget, load_font

WEEKDAYS_ZH = ("週一", "週二", "週三", "週四", "週五", "週六", "週日")
CLOCK_THEMES = [
    ("cyberpunk", "賽博龐克"),
    ("analog", "傳統指針"),
    ("jelly", "日系果凍"),
    ("minimal", "極簡白字"),
]


class ClockWidget(BaseWidget):
    """Multi-theme digital & analog clock supporting Landscape (160x80) and Portrait (80x160)."""

    name = "clock"
    title = "桌面時鐘"
    refresh_interval = 1.0

    def __init__(self, theme: str = "cyberpunk") -> None:
        # Map legacy 'neon' to new 'cyberpunk'
        self.theme = "cyberpunk" if theme == "neon" else theme

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        now = datetime.now()
        if self.theme == "analog":
            return self._render_analog(width, height, now)
        if self.theme == "cyberpunk":
            return self._render_cyberpunk(width, height, now)
        return self._render_classic_digital(width, height, now)

    # ------------------------------------------------------------------ Cyberpunk
    def _render_cyberpunk(self, w: int, h: int, now: datetime) -> Image.Image:
        bg = (8, 6, 18)
        cyan = (0, 240, 255)
        magenta = (255, 42, 133)
        acid = (252, 238, 9)
        grid_col = (26, 18, 48)

        img = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(img)

        # Subtle cyber scanlines
        for y in range(0, h, 4):
            draw.line([(0, y), (w, y)], fill=(14, 10, 28), width=1)

        # Corner HUD brackets
        b = 10
        for pts in (
            [(2, b), (2, 2), (b, 2)],
            [(w - b - 1, 2), (w - 3, 2), (w - 3, b)],
            [(2, h - b - 1), (2, h - 3), (b, h - 3)],
            [(w - b - 1, h - 3), (w - 3, h - 3), (w - 3, h - b - 1)],
        ):
            draw.line(pts, fill=cyan, width=2)

        hh, mm, ss = now.strftime("%H"), now.strftime("%M"), now.strftime("%S")
        date_str = f"{now.month:02d}.{now.day:02d} {WEEKDAYS_ZH[now.weekday()]}"

        if h > w:  # Portrait 80x160
            f_tag = load_font(9, bold=True)
            f_big = load_font(40, bold=True)
            f_sec = load_font(13, bold=True)
            f_date = load_font(11, bold=True, cjk=True)

            draw.rectangle([6, 6, w - 7, 18], fill=(28, 12, 42), outline=magenta, width=1)
            draw.text((10, 6), "CYBER//2077", font=f_tag, fill=acid)

            # Glitch shadow + main digits
            hb = draw.textbbox((0, 0), hh, font=f_big)
            hx = (w - (hb[2] - hb[0])) // 2 - hb[0]
            draw.text((hx + 2, 24), hh, font=f_big, fill=magenta)
            draw.text((hx, 23), hh, font=f_big, fill=cyan)

            # Neon divider
            bar_col = acid if now.second % 2 == 0 else magenta
            draw.rectangle([14, 71, w - 14, 73], fill=bar_col)

            mb = draw.textbbox((0, 0), mm, font=f_big)
            mx = (w - (mb[2] - mb[0])) // 2 - mb[0]
            draw.text((mx + 2, 74), mm, font=f_big, fill=cyan)
            draw.text((mx, 73), mm, font=f_big, fill=(248, 248, 255))

            sb = draw.textbbox((0, 0), f"SEC {ss}", font=f_sec)
            draw.text(((w - (sb[2] - sb[0])) // 2, 122), f"SEC {ss}", font=f_sec, fill=acid)

            db = draw.textbbox((0, 0), date_str, font=f_date)
            draw.text(((w - (db[2] - db[0])) // 2, 140), date_str, font=f_date, fill=magenta)
            return img

        # Landscape 160x80
        f_tag = load_font(9, bold=True)
        f_big = load_font(40, bold=True)
        f_sec = load_font(14, bold=True)
        f_date = load_font(11, bold=True, cjk=True)

        # Top cyber header strip
        draw.rectangle([10, 4, w - 10, 15], fill=grid_col)
        draw.text((14, 4), "CYBER//HUD", font=f_tag, fill=acid)
        db = draw.textbbox((0, 0), date_str, font=f_date)
        draw.text((w - (db[2] - db[0]) - 12, 2), date_str, font=f_date, fill=cyan)

        time_str = f"{hh}:{mm}" if now.second % 2 == 0 else f"{hh} {mm}"
        tb = draw.textbbox((0, 0), f"{hh}:{mm}", font=f_big)
        tw = tb[2] - tb[0]
        tx = max(10, (w - tw - 26) // 2)
        ty = 16

        # Chromatic aberration glitch shadow
        draw.text((tx + 2, ty + 1), time_str, font=f_big, fill=magenta)
        draw.text((tx - 1, ty), time_str, font=f_big, fill=cyan)
        draw.text((tx, ty), time_str, font=f_big, fill=(246, 250, 255))

        # Seconds neon pill
        draw.rounded_rectangle([w - 34, 30, w - 8, 52], radius=4, fill=(32, 10, 38), outline=magenta, width=1)
        draw.text((w - 29, 32), ss, font=f_sec, fill=acid)

        # Bottom glowing seconds progress rail
        draw.rectangle([10, h - 10, w - 10, h - 6], fill=grid_col)
        fw = int((w - 20) * (now.second / 59.0))
        if fw > 0:
            draw.rectangle([10, h - 10, 10 + fw, h - 6], fill=cyan)
            draw.rectangle([max(10, 10 + fw - 4), h - 10, 10 + fw, h - 6], fill=magenta)
        return img

    # ------------------------------------------------------------------ Traditional Analog Clock
    def _render_analog(self, w: int, h: int, now: datetime) -> Image.Image:
        img = Image.new("RGB", (w, h), (14, 17, 26))
        draw = ImageDraw.Draw(img)

        is_portrait = h > w
        if is_portrait:
            cx, cy, radius = w // 2, 44, 34
        else:
            cx, cy, radius = 42, h // 2, 34

        # Outer clock dial bezel
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            fill=(248, 250, 255),
            outline=(110, 145, 210),
            width=2,
        )
        draw.ellipse(
            [cx - radius + 2, cy - radius + 2, cx + radius - 2, cy + radius - 2],
            outline=(215, 224, 240),
            width=1,
        )

        # 12 hour tick marks
        for i in range(12):
            ang = math.radians(i * 30 - 90)
            is_cardinal = i % 3 == 0
            r_out = radius - 3
            r_in = radius - (8 if is_cardinal else 5)
            x1, y1 = cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in
            x2, y2 = cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out
            draw.line(
                [(x1, y1), (x2, y2)],
                fill=(35, 45, 68) if is_cardinal else (140, 152, 176),
                width=2 if is_cardinal else 1,
            )

        # Hands angles
        sec = now.second
        minute = now.minute + sec / 60.0
        hour = (now.hour % 12) + minute / 60.0

        def hand_end(angle_deg: float, length: float):
            rad = math.radians(angle_deg - 90)
            return cx + math.cos(rad) * length, cy + math.sin(rad) * length

        # Hour hand (thick dark slate)
        hx, hy = hand_end(hour * 30.0, radius * 0.50)
        draw.line([(cx, cy), (hx, hy)], fill=(28, 36, 56), width=3)

        # Minute hand (medium slate)
        mx, my = hand_end(minute * 6.0, radius * 0.72)
        draw.line([(cx, cy), (mx, my)], fill=(45, 62, 95), width=2)

        # Second hand (vivid coral red)
        sx, sy = hand_end(sec * 6.0, radius * 0.80)
        draw.line([(cx, cy), (sx, sy)], fill=(255, 78, 106), width=1)

        # Center pin
        draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(255, 78, 106), outline=(28, 36, 56), width=1)

        # Companion date & digital readout
        date_str = f"{now.month:02d}/{now.day:02d}"
        wk_str = WEEKDAYS_ZH[now.weekday()]
        hm_str = now.strftime("%H:%M")
        ampm = "AM" if now.hour < 12 else "PM"

        f_hm = load_font(17 if not is_portrait else 18, bold=True)
        f_dt = load_font(12, bold=True, cjk=True)
        f_sub = load_font(10, bold=True)

        if is_portrait:
            hb = draw.textbbox((0, 0), hm_str, font=f_hm)
            draw.text(((w - (hb[2] - hb[0])) // 2, 90), hm_str, font=f_hm, fill=(240, 246, 255))
            db = draw.textbbox((0, 0), date_str, font=f_dt)
            draw.text(((w - (db[2] - db[0])) // 2, 114), date_str, font=f_dt, fill=(135, 195, 255))
            wb = draw.textbbox((0, 0), f"{wk_str} {ampm}", font=f_sub)
            draw.text(((w - (wb[2] - wb[0])) // 2, 134), f"{wk_str} {ampm}", font=f_sub, fill=(175, 188, 212))
        else:
            rx = 84
            draw.text((rx, 10), ampm, font=f_sub, fill=(255, 125, 150))
            draw.text((rx, 24), hm_str, font=f_hm, fill=(245, 248, 255))
            draw.text((rx, 48), f"{date_str} {wk_str}", font=f_dt, fill=(135, 195, 255))
        return img

    # ------------------------------------------------------------------ Jelly & Minimal
    def _render_classic_digital(self, w: int, h: int, now: datetime) -> Image.Image:
        if self.theme == "jelly":
            pal = {
                "bg": (245, 247, 255),
                "card": (255, 255, 255),
                "border": (205, 220, 250),
                "hour": (255, 118, 152),
                "minute": (78, 168, 255),
                "colon": (92, 210, 172),
                "sub": (95, 112, 145),
            }
        else:  # minimal
            pal = {
                "bg": (12, 14, 18),
                "card": (18, 22, 30),
                "border": (45, 52, 68),
                "hour": (245, 248, 255),
                "minute": (245, 248, 255),
                "colon": (120, 215, 255),
                "sub": (150, 165, 190),
            }

        img = Image.new("RGB", (w, h), pal["bg"])
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([3, 3, w - 4, h - 4], radius=10, fill=pal["card"], outline=pal["border"], width=1)

        hh, mm, ss = now.strftime("%H"), now.strftime("%M"), now.strftime("%S")
        date_str = f"{now.month:02d}/{now.day:02d} {WEEKDAYS_ZH[now.weekday()]}"

        if h > w:
            f_big = load_font(42, bold=True)
            f_sec = load_font(14, bold=True)
            f_date = load_font(12, bold=True, cjk=True)
            hb = draw.textbbox((0, 0), hh, font=f_big)
            draw.text(((w - (hb[2] - hb[0])) // 2 - hb[0], 10), hh, font=f_big, fill=pal["hour"])
            dot_col = pal["colon"] if now.second % 2 == 0 else pal["border"]
            draw.ellipse([w // 2 - 8, 60, w // 2 - 4, 64], fill=dot_col)
            draw.ellipse([w // 2 + 4, 60, w // 2 + 8, 64], fill=dot_col)
            mb = draw.textbbox((0, 0), mm, font=f_big)
            draw.text(((w - (mb[2] - mb[0])) // 2 - mb[0], 64), mm, font=f_big, fill=pal["minute"])
            sb = draw.textbbox((0, 0), f":{ss}", font=f_sec)
            draw.text(((w - (sb[2] - sb[0])) // 2, 114), f":{ss}", font=f_sec, fill=pal["colon"])
            db = draw.textbbox((0, 0), f"{now.month:02d}/{now.day:02d}", font=f_date)
            draw.text(((w - (db[2] - db[0])) // 2, 132), f"{now.month:02d}/{now.day:02d}", font=f_date, fill=pal["sub"])
            wb = draw.textbbox((0, 0), WEEKDAYS_ZH[now.weekday()], font=load_font(10, bold=True, cjk=True))
            draw.text(((w - (wb[2] - wb[0])) // 2, 145), WEEKDAYS_ZH[now.weekday()], font=load_font(10, bold=True, cjk=True), fill=pal["sub"])
            return img

        f_big = load_font(44, bold=True)
        f_sec = load_font(14, bold=True)
        f_date = load_font(12, bold=True, cjk=True)
        hb = draw.textbbox((0, 0), hh, font=f_big)
        cb = draw.textbbox((0, 0), ":", font=f_big)
        mb = draw.textbbox((0, 0), mm, font=f_big)
        hw, cw, mw = hb[2] - hb[0], cb[2] - cb[0], mb[2] - mb[0]
        start_x = max(6, (w - (hw + cw + mw + 6)) // 2 - 8)
        draw.text((start_x, 2), hh, font=f_big, fill=pal["hour"])
        if now.second % 2 == 0:
            draw.text((start_x + hw + 2, 0), ":", font=f_big, fill=pal["colon"])
        draw.text((start_x + hw + cw + 5, 2), mm, font=f_big, fill=pal["minute"])
        draw.text((w - 26, 26), ss, font=f_sec, fill=pal["colon"])
        db = draw.textbbox((0, 0), date_str, font=f_date)
        draw.text(((w - (db[2] - db[0])) // 2, 55), date_str, font=f_date, fill=pal["sub"])
        return img
