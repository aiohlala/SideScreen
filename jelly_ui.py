"""Japanese minimalist jelly-style Tkinter components (DPI-aware & freely resizable)."""

from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Optional, Tuple

PALETTE = {
    "bg": "#F3F6FD",
    "card": "#FFFFFF",
    "card_border": "#E1E8F5",
    "surface_soft": "#F7F9FE",
    "text": "#2D3748",
    "text_muted": "#718096",
    "mint": "#42C6A0",
    "mint_soft": "#E5F9F2",
    "sakura": "#FF7E9D",
    "sakura_soft": "#FFEBF0",
    "sky": "#56B4FF",
    "sky_soft": "#E6F4FF",
    "lavender": "#8B7CFF",
    "lavender_soft": "#EFEBFF",
    "peach": "#FF9B66",
    "peach_soft": "#FFF0E6",
    "amber": "#F5A623",
    "amber_soft": "#FFF5E0",
    "neutral": "#EDF2FA",
    "neutral_hover": "#DFE8F6",
    "danger": "#FF6B7D",
}

FONT_FAMILY = "PingFang TC" if sys.platform == "darwin" else "Microsoft JhengHei UI"
POINTER_CURSOR = "pointinghand" if sys.platform == "darwin" else "hand2"


def get_dpi_scale(root: tk.Misc) -> float:
    """Return Windows display DPI scale factor (e.g. 1.0, 1.25, 1.5, 2.0)."""
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except Exception:
        return 1.0


def _hex_to_rgb(hx: str) -> Tuple[int, int, int]:
    hx = hx.lstrip("#")
    return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)


def _blend(hx1: str, hx2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(hx1)
    r2, g2, b2 = _hex_to_rgb(hx2)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    **kwargs,
) -> int:
    r = min(radius, max(1.0, (x2 - x1) / 2), max(1.0, (y2 - y1) / 2))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=18, **kwargs)


class JellyButton(tk.Canvas):
    """DPI-aware, auto-sizing & stretchable glossy pill button in Japanese jelly style."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Optional[Callable[[], None]] = None,
        color: str = PALETTE["sky"],
        text_color: str = "#FFFFFF",
        width: Optional[int] = None,
        height: Optional[int] = None,
        radius: int = 14,
        font_size: int = 9,
        bold: bool = True,
        bg: Optional[str] = None,
        active: bool = False,
        pad_x: int = 18,
        pad_y: int = 10,
    ) -> None:
        parent_bg = bg or parent.cget("bg")
        scale = get_dpi_scale(parent)
        self._font_spec = (FONT_FAMILY, font_size, "bold" if bold else "normal")
        font_obj = tkfont.Font(root=parent, family=FONT_FAMILY, size=font_size, weight="bold" if bold else "normal")

        # Measure text at real DPI so labels are NEVER clipped
        lines = (text or " ").splitlines()
        text_w = max(font_obj.measure(line) for line in lines)
        line_h = font_obj.metrics("linespace")
        text_h = line_h * len(lines)

        min_w = int(text_w + pad_x * 2 * scale)
        min_h = int(text_h + pad_y * 2 * scale)
        init_w = max(min_w, int(width * scale)) if width is not None else min_w
        init_h = max(min_h, int(height * scale)) if height is not None else min_h

        super().__init__(
            parent,
            width=init_w,
            height=init_h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor=POINTER_CURSOR,
        )
        self._text = text
        self._command = command
        self._base_color = color
        self._text_color = text_color
        self._btn_w = init_w
        self._btn_h = init_h
        self._radius = int(radius * scale)
        self._hovered = False
        self._pressed = False
        self._active = active

        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def _on_configure(self, event) -> None:
        if event.width > 4 and event.height > 4:
            self._btn_w = event.width
            self._btn_h = event.height
            self._redraw()

    def set_style(
        self,
        color: Optional[str] = None,
        text_color: Optional[str] = None,
        text: Optional[str] = None,
        active: Optional[bool] = None,
    ) -> None:
        if color is not None:
            self._base_color = color
        if text_color is not None:
            self._text_color = text_color
        if text is not None:
            self._text = text
        if active is not None:
            self._active = active
        self._redraw()

    def _on_enter(self, _event) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _event) -> None:
        self._hovered = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _event) -> None:
        self._pressed = True
        self._redraw()

    def _on_release(self, _event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and self._command:
            if sys.platform == "darwin":
                self.after(10, self._command)
            else:
                self._command()

    def _redraw(self) -> None:
        self.delete("all")
        w, h = max(10, self._btn_w), max(10, self._btn_h)
        r = min(self._radius, (h - 4) // 2)
        col = self._base_color
        if self._pressed:
            col = _blend(col, "#1E293B", 0.14)
        elif self._hovered:
            col = _blend(col, "#FFFFFF", 0.12)

        # Soft pastel drop shadow
        shadow_col = _blend(col, PALETTE["bg"], 0.68)
        draw_rounded_rect(self, 2, 3, w - 2, h - 1, r, fill=shadow_col, outline="")

        # Main jelly capsule
        y_off = 1 if self._pressed else 0
        outline_col = _blend(col, "#1E293B", 0.28) if self._active else _blend(col, "#FFFFFF", 0.35)
        outline_w = 2 if self._active else 1
        draw_rounded_rect(
            self,
            2,
            1 + y_off,
            w - 2,
            h - 3 + y_off,
            r,
            fill=col,
            outline=outline_col,
            width=outline_w,
        )

        # Top glossy jelly sheen
        gloss_col = _blend(col, "#FFFFFF", 0.38)
        draw_rounded_rect(
            self,
            6,
            3 + y_off,
            w - 6,
            max(8, (h - 4) * 0.42) + y_off,
            max(4, r - 4),
            fill=gloss_col,
            outline="",
        )

        self.create_text(
            w / 2,
            (h - 2) / 2 + y_off,
            text=self._text,
            fill=self._text_color,
            font=self._font_spec,
            justify="center",
        )


class JellyCard(tk.Frame):
    """Soft frosted card container with pastel border and dot-badged title."""

    def __init__(
        self,
        parent: tk.Widget,
        title: str = "",
        accent: str = PALETTE["sky"],
        pad: int = 10,
    ) -> None:
        scale = get_dpi_scale(parent)
        spad = int(pad * scale)
        super().__init__(
            parent,
            bg=PALETTE["card"],
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
            bd=0,
        )
        self.inner = tk.Frame(self, bg=PALETTE["card"], padx=spad, pady=spad)
        self.inner.pack(fill="both", expand=True)

        if title:
            hdr = tk.Frame(self.inner, bg=PALETTE["card"])
            hdr.pack(fill="x", pady=(0, int(6 * scale)))
            dsz = max(8, int(10 * scale))
            dot = tk.Canvas(hdr, width=dsz, height=dsz, bg=PALETTE["card"], highlightthickness=0)
            dot.create_oval(1, 1, dsz - 1, dsz - 1, fill=accent, outline="")
            dot.pack(side="left", padx=(0, int(6 * scale)))
            tk.Label(
                hdr,
                text=title,
                bg=PALETTE["card"],
                fg=PALETTE["text"],
                font=(FONT_FAMILY, 10, "bold"),
            ).pack(side="left")


class JellyToggle(tk.Frame):
    """DPI-aware Japanese jelly pill toggle switch (replaces tiny ttk.Checkbutton)."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
        color: str = PALETTE["mint"],
        font_size: int = 9,
        bg: Optional[str] = None,
    ) -> None:
        parent_bg = bg or parent.cget("bg")
        super().__init__(parent, bg=parent_bg, cursor=POINTER_CURSOR)
        self._var = variable
        self._command = command
        self._color = color
        self._scale = get_dpi_scale(parent)

        self._tw = int(38 * self._scale)
        self._th = int(20 * self._scale)
        self._canvas = tk.Canvas(
            self,
            width=self._tw,
            height=self._th,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor=POINTER_CURSOR,
        )
        self._canvas.pack(side="left", padx=(0, int(6 * self._scale)))

        self._lbl = tk.Label(
            self,
            text=text,
            bg=parent_bg,
            fg=PALETTE["text"],
            font=(FONT_FAMILY, font_size),
            cursor=POINTER_CURSOR,
        )
        self._lbl.pack(side="left")

        for widget in (self, self._canvas, self._lbl):
            widget.bind("<Button-1>", self._toggle)

        self._var.trace_add("write", lambda *_a: self._redraw())
        self._redraw()

    def _toggle(self, _event=None) -> None:
        self._var.set(not self._var.get())
        self._redraw()
        if self._command:
            self._command()

    def _redraw(self) -> None:
        self._canvas.delete("all")
        w, h = self._tw, self._th
        r = h / 2
        on = bool(self._var.get())
        track_col = self._color if on else "#CBD5E1"
        draw_rounded_rect(self._canvas, 1, 1, w - 1, h - 1, r, fill=track_col, outline="")

        # Glossy top highlight on track
        gloss = _blend(track_col, "#FFFFFF", 0.35)
        draw_rounded_rect(self._canvas, 4, 2, w - 4, h * 0.45, max(2, r - 3), fill=gloss, outline="")

        # Circular white jelly knob
        pad = max(2, int(2.5 * self._scale))
        d = h - pad * 2
        kx = (w - pad - d) if on else pad
        self._canvas.create_oval(
            kx,
            pad,
            kx + d,
            pad + d,
            fill="#FFFFFF",
            outline=_blend(track_col, "#1E293B", 0.15),
            width=1,
        )
