"""Performance monitor widget (CPU, RAM, Battery, Disk/Network) - Landscape & Portrait."""

from __future__ import annotations

import sys
import time
from datetime import datetime

import psutil
from PIL import Image, ImageDraw

from .base import BaseWidget, load_font


class SystemWidget(BaseWidget):
    """Displays CPU, RAM, Battery, and Network/Disk telemetry."""

    name = "system"
    title = "性能監控屏"
    refresh_interval = 1.0

    def __init__(self) -> None:
        psutil.cpu_percent(interval=None)
        self._last_net = psutil.net_io_counters()
        self._last_net_ts = time.monotonic()
        self._rx_kbps = 0.0
        self._tx_kbps = 0.0
        self._disk_pct = 0.0
        self._last_disk_ts = 0.0

    @staticmethod
    def _metric_color(pct: float, invert: bool = False) -> tuple[int, int, int]:
        if invert:  # Battery: low is red, high is mint
            if pct <= 20:
                return (255, 85, 105)
            if pct <= 45:
                return (255, 196, 61)
            return (72, 230, 170)
        if pct >= 85:
            return (255, 85, 105)
        if pct >= 65:
            return (255, 196, 61)
        return (105, 225, 255)

    def _sample(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        bat = psutil.sensors_battery()
        bat_pct = bat.percent if bat is not None else -1.0
        bat_plug = bool(bat.power_plugged) if bat is not None else False

        now = time.monotonic()
        dt = now - self._last_net_ts
        if dt >= 0.8:
            cur = psutil.net_io_counters()
            self._rx_kbps = max(0.0, (cur.bytes_recv - self._last_net.bytes_recv) / dt / 1024.0)
            self._tx_kbps = max(0.0, (cur.bytes_sent - self._last_net.bytes_sent) / dt / 1024.0)
            self._last_net = cur
            self._last_net_ts = now

        if (now - self._last_disk_ts) >= 30.0:
            try:
                disk_root = "C:\\" if sys.platform == "win32" else "/"
                self._disk_pct = psutil.disk_usage(disk_root).percent
            except Exception:
                self._disk_pct = 0.0
            self._last_disk_ts = now

        return cpu, mem, bat_pct, bat_plug, self._disk_pct

    @staticmethod
    def _fmt_speed(kbps: float) -> str:
        if kbps >= 1024:
            return f"{kbps / 1024:.1f}M"
        return f"{kbps:.0f}K"

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        cpu, mem, bat_pct, bat_plug, disk_pct = self._sample()
        if height > width:
            return self._render_portrait(width, height, cpu, mem, bat_pct, bat_plug, disk_pct)
        return self._render_landscape(width, height, cpu, mem, bat_pct, bat_plug, disk_pct)

    def _render_landscape(self, w: int, h: int, cpu, mem, bat_pct, bat_plug, disk_pct) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 12, 20))
        draw = ImageDraw.Draw(img)

        f_lbl = load_font(11, bold=True, cjk=True)
        f_num = load_font(20, bold=True)
        f_sub = load_font(9, bold=False)

        # 2x2 glowing telemetry grid (inspired by the screenshot)
        tiles = [
            (2, 2, 78, 38, "核心", f"{int(round(cpu)):02d}", "%", self._metric_color(cpu), cpu),
            (81, 2, 157, 38, "內存", f"{int(round(mem.percent)):02d}", "%", (210, 125, 255), mem.percent),
            (2, 41, 78, 77, "硬碟", f"{int(round(disk_pct)):02d}", "%", (110, 210, 255), disk_pct),
            (
                81,
                41,
                157,
                77,
                "電池" if bat_pct >= 0 else "網速",
                f"{int(round(bat_pct)):02d}" if bat_pct >= 0 else self._fmt_speed(self._rx_kbps),
                ("⚡" if bat_plug else "%") if bat_pct >= 0 else "",
                self._metric_color(bat_pct, invert=True) if bat_pct >= 0 else (72, 230, 170),
                bat_pct if bat_pct >= 0 else min(100.0, self._rx_kbps / 20.0),
            ),
        ]

        for x0, y0, x1, y1, label, val, unit, col, pct in tiles:
            draw.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=(20, 24, 38), outline=(42, 50, 76), width=1)
            draw.text((x0 + 5, y0 + 3), label, font=f_lbl, fill=(205, 165, 255))
            draw.text((x0 + 5, y0 + 16), unit, font=f_sub, fill=(130, 145, 175))
            vbbox = draw.textbbox((0, 0), val, font=f_num)
            vw = vbbox[2] - vbbox[0]
            draw.text((x1 - vw - 5, y0 + 4), val, font=f_num, fill=col)

            # Bottom slim progress bar
            bar_x0, bar_x1 = x0 + 5, x1 - 5
            bar_y = y1 - 6
            draw.rectangle([bar_x0, bar_y, bar_x1, bar_y + 3], fill=(34, 40, 60))
            fw = int((bar_x1 - bar_x0) * min(max(pct, 0.0), 100.0) / 100.0)
            if fw > 0:
                draw.rectangle([bar_x0, bar_y, bar_x0 + fw, bar_y + 3], fill=col)

        return img

    def _render_portrait(self, w: int, h: int, cpu, mem, bat_pct, bat_plug, disk_pct) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 12, 20))
        draw = ImageDraw.Draw(img)

        f_hdr = load_font(10, bold=True)
        f_lbl = load_font(10, bold=True, cjk=True)
        f_num = load_font(16, bold=True)
        f_tiny = load_font(9, bold=False)

        draw.rectangle([0, 0, w - 1, 16], fill=(22, 28, 44))
        clk = datetime.now().strftime("%H:%M")
        draw.text((5, 2), "SYS", font=f_hdr, fill=(105, 225, 255))
        cb = draw.textbbox((0, 0), clk, font=f_hdr)
        draw.text((w - (cb[2] - cb[0]) - 5, 2), clk, font=f_hdr, fill=(230, 236, 250))

        rows = [
            ("核心 CPU", f"{int(round(cpu)):02d}%", self._metric_color(cpu), cpu),
            ("內存 RAM", f"{int(round(mem.percent)):02d}%", (210, 125, 255), mem.percent),
            (
                "電池 BAT" if bat_pct >= 0 else ("硬碟 C:" if sys.platform == "win32" else "硬碟 SSD"),
                f"{int(round(bat_pct)):02d}%" if bat_pct >= 0 else f"{int(round(disk_pct)):02d}%",
                self._metric_color(bat_pct, invert=True) if bat_pct >= 0 else (110, 210, 255),
                bat_pct if bat_pct >= 0 else disk_pct,
            ),
        ]

        y = 21
        for title, val, col, pct in rows:
            draw.rounded_rectangle([3, y, w - 4, y + 34], radius=6, fill=(20, 24, 38), outline=(42, 50, 76), width=1)
            draw.text((7, y + 3), title, font=f_lbl, fill=(195, 205, 228))
            vb = draw.textbbox((0, 0), val, font=f_num)
            draw.text((w - (vb[2] - vb[0]) - 7, y + 11), val, font=f_num, fill=col)
            draw.rectangle([7, y + 28, w - 8, y + 31], fill=(34, 40, 60))
            fw = int((w - 15) * min(max(pct, 0.0), 100.0) / 100.0)
            if fw > 0:
                draw.rectangle([7, y + 28, 7 + fw, y + 31], fill=col)
            y += 38

        # Network speed footer
        draw.rounded_rectangle([3, y, w - 4, h - 4], radius=6, fill=(18, 24, 36), outline=(38, 48, 70), width=1)
        draw.text((7, y + 4), f"D: {self._fmt_speed(self._rx_kbps)}/s", font=f_tiny, fill=(72, 230, 170))
        draw.text((7, y + 16), f"U: {self._fmt_speed(self._tx_kbps)}/s", font=f_tiny, fill=(105, 200, 255))
        return img
