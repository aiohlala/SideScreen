"""SideScreen - Japanese Minimalist Jelly GUI & System Tray Controller for MSN01."""

from __future__ import annotations

import argparse
import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional

try:
    import pystray
except ImportError:
    pystray = None  # type: ignore[assignment]
from PIL import Image, ImageDraw, ImageTk

from alarm_manager import AlarmManager
from config_store import ConfigStore
from display_driver import MSN01Display
from jelly_ui import FONT_FAMILY, PALETTE, JellyButton, JellyCard, JellyToggle, get_dpi_scale
from symbol_resolver import SymbolCandidate, resolve_symbol, search_symbols
from widgets import (
    BUILTIN_THEMES,
    CLOCK_THEMES,
    TIMEFRAME_OPTIONS,
    AlbumWidget,
    AmbientWidget,
    BaseWidget,
    ClockWidget,
    MarketWidget,
    NoticeWidget,
    SystemWidget,
)


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _apply_low_priority(enabled: bool) -> None:
    """Lower Windows process priority so SideScreen never competes with foreground apps."""
    if sys.platform != "win32":
        return
    try:
        import psutil

        proc = psutil.Process()
        proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if enabled else psutil.NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


def create_app_icon_image(size: int = 64) -> Image.Image:
    """Generate a Japanese jelly-style app/tray icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 16)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=size // 4,
        fill=(92, 188, 255, 255),
        outline=(255, 255, 255, 220),
        width=max(2, size // 24),
    )
    # Glossy top highlight
    draw.rounded_rectangle(
        [pad + 4, pad + 3, size - pad - 4, size // 2 - 2],
        radius=size // 6,
        fill=(185, 232, 255, 130),
    )
    # Mini screen bezel inside icon
    draw.rounded_rectangle(
        [size // 5, size // 4, size - size // 5, size - size // 4],
        radius=size // 10,
        fill=(22, 28, 44, 255),
        outline=(255, 255, 255, 230),
        width=max(1, size // 32),
    )
    # Mini K-line spark inside bezel
    x0, x1 = size // 4 + 2, size - size // 4 - 2
    y_mid = size // 2
    draw.line(
        [(x0, y_mid + 4), (x0 + (x1 - x0) // 3, y_mid - 3), (x0 + 2 * (x1 - x0) // 3, y_mid + 2), (x1, y_mid - 5)],
        fill=(72, 238, 178, 255),
        width=max(2, size // 20),
    )
    return img


class SideScreenApp:
    """Main Tkinter + pystray application controlling the MSN01 USB SideScreen."""

    MODE_META = [
        ("system", "性能監控屏", PALETTE["mint"], "核心/內存/電池"),
        ("ambient", "動態氛圍屏", PALETTE["sakura"], "動圖/影片/特效"),
        ("album", "電子相簿", PALETTE["peach"], "自訂照片輪播"),
        ("clock", "桌面時鐘", PALETTE["sky"], "大字時鐘/日期"),
        ("market", "股票/加密", PALETTE["lavender"], "台/日/美/幣K線"),
        ("notice", "自訂看板", PALETTE["amber"], "文字備忘公告"),
    ]
    MODE_ORDER = [m[0] for m in MODE_META]
    ROTATION_OPTIONS = [
        (180, "180° 左側"),
        (0, "0° 右側"),
        (90, "90° 直立"),
        (270, "270° 直立"),
    ]

    def __init__(self, port_override: Optional[str] = None, start_minimized: bool = False) -> None:
        _enable_dpi_awareness()
        self.cfg = ConfigStore()
        _apply_low_priority(bool(self.cfg.get("low_power_mode", True)))

        port = port_override or str(self.cfg.get("port", "COM14"))
        rot = int(self.cfg.get("rotate_deg", 180))
        self.driver = MSN01Display(port=port, rotate_deg=rot, chunk_delay=0.0)

        # Initialize all 6 widgets + AlarmManager
        self.system_widget = SystemWidget()
        self.ambient_widget = AmbientWidget(
            self.cfg.ambient_dir,
            data_dir=self.cfg.data_dir,
            source=str(self.cfg.get("ambient_source", "sakura")),
            auto_play=bool(self.cfg.get("ambient_auto_play", False)),
            interval_s=float(self.cfg.get("ambient_interval_s", 15.0)),
            fit_mode=str(self.cfg.get("ambient_fit", "cover")),
            selected_sources=self.cfg.get("ambient_selected"),
        )
        self.album_widget = AlbumWidget(
            self.cfg.album_dir,
            data_dir=self.cfg.data_dir,
            auto_play=bool(self.cfg.get("album_auto_play", True)),
            interval_s=float(self.cfg.get("album_interval_s", 5.0)),
            fit_mode=str(self.cfg.get("album_fit", "cover")),
            selected_files=self.cfg.get("album_selected"),
        )
        self.clock_widget = ClockWidget(theme=str(self.cfg.get("clock_theme", "cyberpunk")))
        self.market_widget = MarketWidget(
            watchlist=self.cfg.get("watchlist"),
            tw_colors=bool(self.cfg.get("tw_colors", True)),
            show_chart=bool(self.cfg.get("market_show_chart", True)),
            timeframe=str(self.cfg.get("market_timeframe", "15m")),
            cycle_enabled=bool(self.cfg.get("market_cycle", True)),
            cycle_seconds=float(self.cfg.get("market_cycle_s", 12.0)),
        )
        self.market_widget.select_index(int(self.cfg.get("active_symbol_idx", 0)))
        self.notice_widget = NoticeWidget(
            header=str(self.cfg.get("notice_header", "NOTICE")),
            message=str(self.cfg.get("notice_message", "SideScreen Ready!")),
        )
        self.alarm_mgr = AlarmManager(initial_alarms=self.cfg.get("alarms", []))

        self.widgets: Dict[str, BaseWidget] = {
            "system": self.system_widget,
            "ambient": self.ambient_widget,
            "album": self.album_widget,
            "clock": self.clock_widget,
            "market": self.market_widget,
            "notice": self.notice_widget,
        }

        self._state_lock = threading.Lock()
        initial_mode = str(self.cfg.get("active_mode", "system"))
        if initial_mode not in self.widgets:
            initial_mode = "system"
        self._active_mode: str = initial_mode
        self._auto_rotate: bool = bool(self.cfg.get("auto_rotate", False))
        self._rotate_interval_s: float = float(self.cfg.get("rotate_interval_s", 10.0))
        self._touch_enabled: bool = bool(self.cfg.get("touch_enabled", True))
        self._low_power_mode: bool = bool(self.cfg.get("low_power_mode", True))
        self._last_mode_switch: float = time.monotonic()
        self._latest_preview: Optional[Image.Image] = None
        self._touch_flash_until: float = 0.0
        self._force_push: bool = True
        self._stop_event = threading.Event()
        self._window_visible: bool = not start_minimized
        self._ui_queue: "queue.SimpleQueue[Callable[[], None]]" = queue.SimpleQueue()

        for key, w in self.widgets.items():
            w.set_active(key == self._active_mode)

        # Build main window (freely resizable & DPI-adaptive)
        self.root = tk.Tk()
        self.root.title("SideScreen · 0.96\" 日系果凍副屏控制台")
        self.root.configure(bg=PALETTE["bg"])
        self.root.resizable(True, True)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self._scale = get_dpi_scale(self.root)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        base_w = 1020 if sys.platform == "darwin" else 980
        base_h = 740 if sys.platform == "darwin" else 680
        init_w = min(int(base_w * self._scale), int(sw * 0.92))
        init_h = min(int(base_h * self._scale), int(sh * 0.88))
        pos_x = max(0, (sw - init_w) // 2)
        pos_y = max(0, (sh - init_h) // 2)
        self.root.geometry(f"{init_w}x{init_h}+{pos_x}+{pos_y}")
        self.root.minsize(min(int(780 * self._scale), int(sw * 0.80)), min(int(620 * self._scale), int(sh * 0.78)))

        # Window icon
        try:
            self._win_icon = ImageTk.PhotoImage(create_app_icon_image(64))
            self.root.iconphoto(True, self._win_icon)
        except Exception:
            pass

        self._preview_photo: Optional[ImageTk.PhotoImage] = None
        self._album_thumb_photo: Optional[ImageTk.PhotoImage] = None
        self._tray_icon: Optional[Any] = None
        self._mode_buttons: Dict[str, JellyButton] = {}
        self._rot_buttons: Dict[int, JellyButton] = {}
        self._tab_buttons: Dict[str, JellyButton] = {}
        self._tab_frames: Dict[str, tk.Frame] = {}
        self._search_candidates: List[SymbolCandidate] = []

        self._setup_ttk_style()
        self._build_ui()
        if sys.platform == "darwin":
            self._setup_macos_menu()
        self._start_tray()

        self._worker = threading.Thread(target=self._device_loop, daemon=True)
        self._worker.start()

        self.root.after(50, self._drain_ui_queue)
        self.root.after(200, self._ui_refresh_loop)
        if start_minimized:
            self.root.after(50, self.hide_to_tray)

    def _post_ui(self, fn: Callable[[], None]) -> None:
        """Thread-safe dispatch to the Tk main thread (avoids macOS Tcl/Tk 9.0 allocator crashes)."""
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        if self._stop_event.is_set():
            return
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        self.root.after(50, self._drain_ui_queue)

    def _setup_ttk_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Jelly.TEntry",
            fieldbackground=PALETTE["surface_soft"],
            foreground=PALETTE["text"],
            bordercolor=PALETTE["card_border"],
            padding=5,
        )
        style.configure(
            "Jelly.TCheckbutton",
            background=PALETTE["card"],
            foreground=PALETTE["text"],
            font=(FONT_FAMILY, 9),
        )
        style.map("Jelly.TCheckbutton", background=[("active", PALETTE["card"])])

    # ------------------------------------------------------------------ UI Layout
    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=PALETTE["bg"], padx=14, pady=12)
        container.pack(fill="both", expand=True)

        # Header Bar
        header = tk.Frame(container, bg=PALETTE["bg"])
        header.pack(fill="x", pady=(0, 10))
        tk.Label(
            header,
            text="SideScreen",
            bg=PALETTE["bg"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 16, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text="  0.96\" USB 彩色副屏 · 零原廠程式安全控制",
            bg=PALETTE["bg"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 9),
        ).pack(side="left", pady=(4, 0))

        self.alarm_banner = tk.Frame(header, bg=PALETTE["sakura_soft"], padx=8, pady=3)
        self.alarm_banner_lbl = tk.Label(
            self.alarm_banner,
            text="⏰ 鬧鐘提醒中！",
            bg=PALETTE["sakura_soft"],
            fg=PALETTE["danger"],
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.alarm_banner_lbl.pack(side="left", padx=(0, 6))
        JellyButton(
            self.alarm_banner,
            text="關閉提醒",
            command=self._dismiss_alarm,
            color=PALETTE["danger"],
            width=74,
            height=24,
            radius=12,
            font_size=8,
            bg=PALETTE["sakura_soft"],
        ).pack(side="left")

        body = tk.Frame(container, bg=PALETTE["bg"])
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1, minsize=int(290 * self._scale))
        body.columnconfigure(1, weight=2, minsize=int(480 * self._scale))

        # Left column: Hardware Mockup + Orientation + Controls
        left_col = tk.Frame(body, bg=PALETTE["bg"])
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, int(12 * self._scale)))
        self._build_left_dock(left_col)

        # Right column: Jelly Tab Bar + Feature Pages
        right_col = tk.Frame(body, bg=PALETTE["bg"])
        right_col.grid(row=0, column=1, sticky="nsew")
        self._build_right_tabs(right_col)

    def _build_left_dock(self, parent: tk.Frame) -> None:
        # Bottom Action Pills (pack bottom-first so they are NEVER clipped on smaller screens)
        act_row = tk.Frame(parent, bg=PALETTE["bg"])
        act_row.pack(side="bottom", fill="x")
        act_row.columnconfigure(0, weight=2)
        act_row.columnconfigure(1, weight=1)
        act_row.columnconfigure(2, weight=1)
        JellyButton(
            act_row,
            text="背景常駐" if sys.platform == "darwin" else "縮小至托盤",
            command=self.hide_to_tray,
            color=PALETTE["mint"],
            height=34,
            radius=15,
            font_size=9,
            bg=PALETTE["bg"],
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")
        JellyButton(
            act_row,
            text="重連",
            command=self._reconnect,
            color=PALETTE["neutral"],
            text_color=PALETTE["text"],
            height=34,
            radius=15,
            font_size=9,
            bg=PALETTE["bg"],
        ).grid(row=0, column=1, padx=(0, 6), sticky="ew")
        JellyButton(
            act_row,
            text="結束",
            command=self.quit_app,
            color=PALETTE["sakura"],
            height=34,
            radius=15,
            font_size=9,
            bg=PALETTE["bg"],
        ).grid(row=0, column=2, sticky="ew")

        # System Options Card
        opt_card = JellyCard(parent, title="輪播與低耗能設定", accent=PALETTE["lavender"], pad=10)
        opt_card.pack(side="bottom", fill="x", pady=(0, int(10 * self._scale)))

        row1 = tk.Frame(opt_card.inner, bg=PALETTE["card"])
        row1.pack(fill="x", pady=int(3 * self._scale))
        self.auto_rotate_var = tk.BooleanVar(value=self._auto_rotate)
        JellyToggle(
            row1,
            text="模式自動輪播",
            variable=self.auto_rotate_var,
            command=self._save_carousel,
            color=PALETTE["lavender"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")
        tk.Label(row1, text="秒:", bg=PALETTE["card"], fg=PALETTE["text_muted"], font=(FONT_FAMILY, 8)).pack(
            side="left", padx=(8, 2)
        )
        self.rotate_sec_var = tk.StringVar(value=str(int(self._rotate_interval_s)))
        e_sec = ttk.Entry(row1, textvariable=self.rotate_sec_var, width=4, style="Jelly.TEntry")
        e_sec.pack(side="left")
        e_sec.bind("<FocusOut>", lambda _e: self._save_carousel())
        e_sec.bind("<Return>", lambda _e: self._save_carousel())

        row2 = tk.Frame(opt_card.inner, bg=PALETTE["card"])
        row2.pack(fill="x", pady=int(3 * self._scale))
        self.touch_var = tk.BooleanVar(value=self._touch_enabled)
        JellyToggle(
            row2,
            text="啟用硬體觸控切頁",
            variable=self.touch_var,
            command=self._toggle_touch,
            color=PALETTE["mint"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")

        row3 = tk.Frame(opt_card.inner, bg=PALETTE["card"])
        row3.pack(fill="x", pady=int(3 * self._scale))
        self.low_power_var = tk.BooleanVar(value=self._low_power_mode)
        JellyToggle(
            row3,
            text="低資源省電模式",
            variable=self.low_power_var,
            command=self._toggle_low_power,
            color=PALETTE["sky"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")

        # Rotation Card (0 / 90 / 180 / 270)
        rot_card = JellyCard(parent, title="畫面方向旋轉", accent=PALETTE["sky"], pad=10)
        rot_card.pack(side="bottom", fill="x", pady=(0, int(10 * self._scale)))
        rot_grid = tk.Frame(rot_card.inner, bg=PALETTE["card"])
        rot_grid.pack(fill="x")
        rot_grid.columnconfigure(0, weight=1, uniform="rot")
        rot_grid.columnconfigure(1, weight=1, uniform="rot")
        for idx, (deg, label) in enumerate(self.ROTATION_OPTIONS):
            r_row, r_col = divmod(idx, 2)
            is_sel = self.driver.rotate_deg == deg
            btn = JellyButton(
                rot_grid,
                text=label,
                command=lambda d=deg: self.set_rotation(d),
                color=PALETTE["sky"] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                height=32,
                radius=14,
                font_size=9,
                bg=PALETTE["card"],
                active=is_sel,
            )
            btn.grid(row=r_row, column=r_col, padx=3, pady=3, sticky="ew")
            self._rot_buttons[deg] = btn

        # Preview Card (fills remaining space at top)
        prev_card = JellyCard(parent, title="即時畫面預覽", accent=PALETTE["mint"], pad=10)
        prev_card.pack(side="top", fill="both", expand=True, pady=(0, int(10 * self._scale)))

        self.preview_canvas = tk.Canvas(
            prev_card.inner,
            width=int(240 * self._scale),
            height=int(140 * self._scale),
            bg=PALETTE["surface_soft"],
            highlightthickness=0,
        )
        self.preview_canvas.pack(fill="both", expand=True)

        # Connection & Touch status line
        self.status_lbl = tk.Label(
            prev_card.inner,
            text="連線中...",
            bg=PALETTE["card"],
            fg=PALETTE["sky"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        )
        self.status_lbl.pack(fill="x", pady=(6, 0))
        self.touch_lbl = tk.Label(
            prev_card.inner,
            text="觸控感應：輕觸切頁 · 雙擊上頁 · 長按旋轉",
            bg=PALETTE["card"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.touch_lbl.pack(fill="x", pady=(2, 0))

    def _build_right_tabs(self, parent: tk.Frame) -> None:
        tab_bar = tk.Frame(parent, bg=PALETTE["bg"])
        tab_bar.pack(fill="x", pady=(0, int(10 * self._scale)))

        tabs = [
            ("overview", "總覽模式", PALETTE["mint"]),
            ("ambient", "動態氛圍", PALETTE["sakura"]),
            ("album", "電子相簿", PALETTE["peach"]),
            ("market", "股票/加密", PALETTE["lavender"]),
            ("alarm", "鬧鐘提醒", PALETTE["amber"]),
        ]
        for idx, (key, label, col) in enumerate(tabs):
            tab_bar.columnconfigure(idx, weight=1, uniform="tabs")
            btn = JellyButton(
                tab_bar,
                text=label,
                command=lambda k=key: self._select_tab(k),
                color=col if key == "overview" else PALETTE["neutral"],
                text_color="#FFFFFF" if key == "overview" else PALETTE["text"],
                height=36,
                radius=16,
                font_size=9,
                bg=PALETTE["bg"],
                active=(key == "overview"),
            )
            btn.grid(row=0, column=idx, padx=(0, 6 if idx < len(tabs) - 1 else 0), sticky="ew")
            self._tab_buttons[key] = btn

        self._tab_colors = {k: c for k, _, c in tabs}
        self._tab_host = tk.Frame(parent, bg=PALETTE["bg"])
        self._tab_host.pack(fill="both", expand=True)

        self._build_tab_overview()
        self._build_tab_ambient()
        self._build_tab_album()
        self._build_tab_market()
        self._build_tab_alarm()
        self._select_tab("overview")

    def _select_tab(self, tab_key: str) -> None:
        for k, frame in self._tab_frames.items():
            if k == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for k, btn in self._tab_buttons.items():
            is_sel = k == tab_key
            btn.set_style(
                color=self._tab_colors[k] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                active=is_sel,
            )

    # ---------------- Tab 1: Overview (6 Modes + Clock Theme + Notice) ----------------
    def _build_tab_overview(self) -> None:
        page = tk.Frame(self._tab_host, bg=PALETTE["bg"])
        self._tab_frames["overview"] = page

        mode_card = JellyCard(page, title="一鍵切換顯示模式（與副屏硬體觸控同步）", accent=PALETTE["mint"], pad=12)
        mode_card.pack(fill="x", pady=(0, int(10 * self._scale)))
        grid = tk.Frame(mode_card.inner, bg=PALETTE["card"])
        grid.pack(fill="x")
        for c_i in range(3):
            grid.columnconfigure(c_i, weight=1, uniform="modes")

        for idx, (key, title, col, desc) in enumerate(self.MODE_META):
            r, c = divmod(idx, 3)
            is_sel = key == self._active_mode
            btn = JellyButton(
                grid,
                text=f"{title}\n{desc}",
                command=lambda k=key: self.set_mode(k),
                color=col if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                height=56,
                radius=16,
                font_size=9,
                bg=PALETTE["card"],
                active=is_sel,
            )
            btn.grid(row=r, column=c, padx=4, pady=4, sticky="ew")
            self._mode_buttons[key] = btn

        # Clock Theme Selector (Cyberpunk / Analog / Jelly / Minimal)
        clk_card = JellyCard(page, title="桌面時鐘風格", accent=PALETTE["sky"], pad=10)
        clk_card.pack(fill="x", pady=(0, int(10 * self._scale)))
        clk_row = tk.Frame(clk_card.inner, bg=PALETTE["card"])
        clk_row.pack(fill="x")
        self._clock_theme_btns: Dict[str, JellyButton] = {}
        clk_colors = {
            "cyberpunk": PALETTE["lavender"],
            "analog": PALETTE["mint"],
            "jelly": PALETTE["sakura"],
            "minimal": PALETTE["sky"],
        }
        for c_i, (key, label) in enumerate(CLOCK_THEMES):
            clk_row.columnconfigure(c_i, weight=1, uniform="clk")
            is_sel = self.clock_widget.theme == key
            b = JellyButton(
                clk_row,
                text=label,
                command=lambda k=key: self._set_clock_theme(k),
                color=clk_colors.get(key, PALETTE["sky"]) if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                height=34,
                radius=15,
                font_size=9,
                bg=PALETTE["card"],
                active=is_sel,
            )
            b.grid(row=0, column=c_i, padx=3, sticky="ew")
            self._clock_theme_btns[key] = b

        # Custom Notice Board
        notice_card = JellyCard(page, title="自訂文字 / 備忘看板", accent=PALETTE["amber"], pad=10)
        notice_card.pack(fill="both", expand=True)
        r_hdr = tk.Frame(notice_card.inner, bg=PALETTE["card"])
        r_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(r_hdr, text="標題:", bg=PALETTE["card"], fg=PALETTE["text"], font=(FONT_FAMILY, 9)).pack(side="left")
        self.notice_hdr_var = tk.StringVar(value=str(self.cfg.get("notice_header", "NOTICE")))
        ttk.Entry(r_hdr, textvariable=self.notice_hdr_var, width=20, style="Jelly.TEntry").pack(side="left", padx=6)
        JellyButton(
            r_hdr,
            text="推送至看板",
            command=self._apply_notice,
            color=PALETTE["amber"],
            width=104,
            height=30,
            radius=14,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="right")

        self.notice_text = tk.Text(
            notice_card.inner,
            height=3,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            font=(FONT_FAMILY, 9),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
            padx=6,
            pady=4,
        )
        self.notice_text.insert("1.0", str(self.cfg.get("notice_message", "")))
        self.notice_text.pack(fill="both", expand=True)

    # ---------------- Tab 2: Ambient (Built-in + Night Sleep Lights + GIF/Video + Selective Rotation) ----------------
    def _build_tab_ambient(self) -> None:
        page = tk.Frame(self._tab_host, bg=PALETTE["bg"])
        self._tab_frames["ambient"] = page

        builtin_card = JellyCard(page, title="內建動態氛圍 & 夜間睡眠燈光（點擊立即預覽）", accent=PALETTE["sakura"], pad=10)
        builtin_card.pack(fill="x", pady=(0, int(10 * self._scale)))
        b_grid = tk.Frame(builtin_card.inner, bg=PALETTE["card"])
        b_grid.pack(fill="x")
        for c_i in range(4):
            b_grid.columnconfigure(c_i, weight=1, uniform="amb_b")

        for idx, (key, label) in enumerate(BUILTIN_THEMES):
            r, c = divmod(idx, 4)
            col = PALETTE["lavender"] if key.startswith("night_") else PALETTE["sakura"]
            JellyButton(
                b_grid,
                text=label,
                command=lambda k=key: self._select_ambient(k),
                color=col,
                height=32,
                radius=14,
                font_size=8,
                bg=PALETTE["card"],
            ).grid(row=r, column=c, padx=3, pady=3, sticky="ew")

        media_card = JellyCard(
            page,
            title="氛圍輪播清單 & 自訂 GIF / 影片（雙擊勾選參與輪播）",
            accent=PALETTE["lavender"],
            pad=10,
        )
        media_card.pack(fill="both", expand=True)

        top_bar = tk.Frame(media_card.inner, bg=PALETTE["card"])
        top_bar.pack(fill="x", pady=(0, int(6 * self._scale)))
        JellyButton(
            top_bar,
            text="+ 匯入 GIF / 影片",
            command=self._import_ambient_media,
            color=PALETTE["sakura"],
            height=32,
            radius=15,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            top_bar,
            text="勾選/取消輪播",
            command=self._toggle_ambient_selected,
            color=PALETTE["sky"],
            height=32,
            radius=15,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            top_bar,
            text="全選",
            command=self._ambient_select_all,
            color=PALETTE["neutral"],
            text_color=PALETTE["text"],
            height=32,
            radius=15,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            top_bar,
            text="刪除自訂檔",
            command=self._delete_ambient_media,
            color=PALETTE["neutral"],
            text_color=PALETTE["danger"],
            height=32,
            radius=15,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="right")

        opt_bar = tk.Frame(media_card.inner, bg=PALETTE["card"])
        opt_bar.pack(fill="x", pady=(0, int(6 * self._scale)))
        self.ambient_auto_var = tk.BooleanVar(value=self.ambient_widget.auto_play)
        JellyToggle(
            opt_bar,
            text="自動輪播已勾選項目",
            variable=self.ambient_auto_var,
            command=self._save_ambient_settings,
            color=PALETTE["sakura"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")
        tk.Label(opt_bar, text="間隔(秒):", bg=PALETTE["card"], fg=PALETTE["text_muted"], font=(FONT_FAMILY, 8)).pack(
            side="left", padx=(10, 4)
        )
        self.ambient_sec_var = tk.StringVar(value=str(int(self.ambient_widget.interval_s)))
        e_amb_sec = ttk.Entry(opt_bar, textvariable=self.ambient_sec_var, width=4, style="Jelly.TEntry")
        e_amb_sec.pack(side="left")
        e_amb_sec.bind("<Return>", lambda _e: self._save_ambient_settings())
        e_amb_sec.bind("<FocusOut>", lambda _e: self._save_ambient_settings())

        self.ambient_cover_var = tk.BooleanVar(value=(self.ambient_widget.fit_mode == "cover"))
        JellyToggle(
            opt_bar,
            text="滿版裁切",
            variable=self.ambient_cover_var,
            command=self._save_ambient_settings,
            color=PALETTE["mint"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="right")

        self.ambient_status_lbl = tk.Label(
            media_card.inner,
            text="匯入影片保留原始比例不預先裁切；可隨時切換「滿版裁切」顯示效果",
            bg=PALETTE["card"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.ambient_status_lbl.pack(fill="x", pady=(0, 4))

        self.ambient_listbox = tk.Listbox(
            media_card.inner,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            selectbackground=PALETTE["sakura"],
            selectforeground="#FFFFFF",
            font=(FONT_FAMILY, 9),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
            height=7,
        )
        self.ambient_listbox.pack(fill="both", expand=True)
        self.ambient_listbox.bind("<<ListboxSelect>>", self._on_ambient_list_select)
        self.ambient_listbox.bind("<Double-Button-1>", lambda _e: self._toggle_ambient_selected())
        self._ambient_keys: List[str] = []
        self._refresh_ambient_list()

    # ---------------- Tab 3: Electronic Photo Album (Photos + GIF + Video + Selective Slideshow) ----------------
    def _build_tab_album(self) -> None:
        page = tk.Frame(self._tab_host, bg=PALETTE["bg"])
        self._tab_frames["album"] = page

        card = JellyCard(
            page,
            title="電子相簿管理（支援相片 / GIF / 影片 · 雙擊勾選參與輪播）",
            accent=PALETTE["peach"],
            pad=10,
        )
        card.pack(fill="both", expand=True)

        bar1 = tk.Frame(card.inner, bg=PALETTE["card"])
        bar1.pack(fill="x", pady=(0, int(6 * self._scale)))
        JellyButton(
            bar1,
            text="+ 新增相片/GIF/影片",
            command=self._add_album_photos,
            color=PALETTE["peach"],
            height=32,
            radius=15,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            bar1,
            text="勾選/取消輪播",
            command=self._toggle_album_selected,
            color=PALETTE["sky"],
            height=32,
            radius=15,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            bar1,
            text="全選",
            command=self._album_select_all,
            color=PALETTE["neutral"],
            text_color=PALETTE["text"],
            height=32,
            radius=15,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            bar1,
            text="刪除所選",
            command=self._delete_album_photo,
            color=PALETTE["neutral"],
            text_color=PALETTE["danger"],
            height=32,
            radius=15,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="right")

        bar2 = tk.Frame(card.inner, bg=PALETTE["card"])
        bar2.pack(fill="x", pady=(0, int(6 * self._scale)))
        self.album_auto_var = tk.BooleanVar(value=self.album_widget.auto_play)
        JellyToggle(
            bar2,
            text="自動輪播已勾選",
            variable=self.album_auto_var,
            command=self._save_album_settings,
            color=PALETTE["peach"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")

        tk.Label(bar2, text="秒數:", bg=PALETTE["card"], fg=PALETTE["text_muted"], font=(FONT_FAMILY, 8)).pack(
            side="left", padx=(10, 4)
        )
        self.album_sec_var = tk.StringVar(value=str(int(self.album_widget.interval_s)))
        e_asec = ttk.Entry(bar2, textvariable=self.album_sec_var, width=4, style="Jelly.TEntry")
        e_asec.pack(side="left", padx=(0, 12))
        e_asec.bind("<Return>", lambda _e: self._save_album_settings())
        e_asec.bind("<FocusOut>", lambda _e: self._save_album_settings())

        self.album_cover_var = tk.BooleanVar(value=(self.album_widget.fit_mode == "cover"))
        JellyToggle(
            bar2,
            text="滿版裁切",
            variable=self.album_cover_var,
            command=self._save_album_settings,
            color=PALETTE["mint"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="right")

        self.album_status_lbl = tk.Label(
            card.inner,
            text="單擊立即預覽 · 雙擊項目切換 [✓] 輪播狀態",
            bg=PALETTE["card"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.album_status_lbl.pack(fill="x", pady=(0, 4))

        split = tk.Frame(card.inner, bg=PALETTE["card"])
        split.pack(fill="both", expand=True)
        split.rowconfigure(0, weight=1)
        split.columnconfigure(0, weight=3)
        split.columnconfigure(1, weight=2)

        self.album_listbox = tk.Listbox(
            split,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            selectbackground=PALETTE["peach"],
            selectforeground="#FFFFFF",
            font=(FONT_FAMILY, 9),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
        )
        self.album_listbox.grid(row=0, column=0, sticky="nsew", padx=(0, int(10 * self._scale)))
        self.album_listbox.bind("<<ListboxSelect>>", self._on_album_select)
        self.album_listbox.bind("<Double-Button-1>", lambda _e: self._toggle_album_selected())

        thumb_box = tk.Frame(split, bg=PALETTE["surface_soft"])
        thumb_box.grid(row=0, column=1, sticky="nsew")
        self.album_thumb_lbl = tk.Label(
            thumb_box,
            text="點選清單\n預覽相片/動圖",
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 9),
        )
        self.album_thumb_lbl.pack(fill="both", expand=True)
        self._album_names: List[str] = []
        self._refresh_album_list()

    # ---------------- Tab 4: Stock & Crypto Watchlist ----------------
    def _build_tab_market(self) -> None:
        page = tk.Frame(self._tab_host, bg=PALETTE["bg"])
        self._tab_frames["market"] = page

        add_card = JellyCard(page, title="智慧搜尋新增標的（例：8136、0050、2330、BTC、NVDA）", accent=PALETTE["lavender"], pad=10)
        add_card.pack(fill="x", pady=(0, 10))

        row = tk.Frame(add_card.inner, bg=PALETTE["card"])
        row.pack(fill="x")
        self.sym_query_var = tk.StringVar()
        ent = ttk.Entry(row, textvariable=self.sym_query_var, width=22, style="Jelly.TEntry")
        ent.pack(side="left", padx=(0, 6))
        ent.bind("<Return>", lambda _e: self._smart_add_symbol())

        JellyButton(
            row,
            text="直接新增",
            command=self._smart_add_symbol,
            color=PALETTE["lavender"],
            width=86,
            height=30,
            radius=14,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            row,
            text="搜尋候選",
            command=self._search_symbol_candidates,
            color=PALETTE["sky"],
            width=86,
            height=30,
            radius=14,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")

        self.search_status_lbl = tk.Label(
            add_card.inner,
            text="支援台股(.TW)、日股(.T，如 8136 三麗鷗)、美股、加密貨幣(BTC / BTCUSDT)",
            bg=PALETTE["card"],
            fg=PALETTE["text_muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.search_status_lbl.pack(fill="x", pady=(6, 4))

        self.cand_listbox = tk.Listbox(
            add_card.inner,
            height=3,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            selectbackground=PALETTE["sky"],
            selectforeground="#FFFFFF",
            font=(FONT_FAMILY, 8),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
        )
        self.cand_listbox.pack(fill="x")
        self.cand_listbox.bind("<Double-Button-1>", self._add_selected_candidate)

        wl_card = JellyCard(page, title="追蹤清單（單擊立即顯示 · 雙擊勾選參與輪播）", accent=PALETTE["mint"], pad=10)
        wl_card.pack(fill="both", expand=True)

        wl_bar = tk.Frame(wl_card.inner, bg=PALETTE["card"])
        wl_bar.pack(fill="x", pady=(0, int(6 * self._scale)))
        self.tw_colors_var = tk.BooleanVar(value=self.market_widget.tw_colors)
        JellyToggle(
            wl_bar,
            text="紅漲綠跌",
            variable=self.tw_colors_var,
            command=self._save_market_opts,
            color=PALETTE["sakura"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left")

        self.mkt_chart_var = tk.BooleanVar(value=self.market_widget.show_chart)
        JellyToggle(
            wl_bar,
            text="顯示K線圖",
            variable=self.mkt_chart_var,
            command=self._save_market_opts,
            color=PALETTE["mint"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(10, 0))

        self.mkt_cycle_var = tk.BooleanVar(value=self.market_widget.cycle_enabled)
        JellyToggle(
            wl_bar,
            text="輪播已勾選",
            variable=self.mkt_cycle_var,
            command=self._save_market_opts,
            color=PALETTE["lavender"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(10, 4))
        tk.Label(wl_bar, text="秒:", bg=PALETTE["card"], fg=PALETTE["text_muted"], font=(FONT_FAMILY, 8)).pack(
            side="left", padx=(2, 2)
        )
        self.mkt_sec_var = tk.StringVar(value=str(int(self.market_widget.cycle_seconds)))
        e_msec = ttk.Entry(wl_bar, textvariable=self.mkt_sec_var, width=4, style="Jelly.TEntry")
        e_msec.pack(side="left")
        e_msec.bind("<FocusOut>", lambda _e: self._save_market_opts())
        e_msec.bind("<Return>", lambda _e: self._save_market_opts())

        # K-line Timeframe selector bar
        tf_bar = tk.Frame(wl_card.inner, bg=PALETTE["card"])
        tf_bar.pack(fill="x", pady=(0, int(6 * self._scale)))
        self._tf_buttons: Dict[str, JellyButton] = {}
        for t_i, (tf_key, tf_lbl) in enumerate(TIMEFRAME_OPTIONS):
            tf_bar.columnconfigure(t_i, weight=1, uniform="tf")
            is_sel = self.market_widget.timeframe == tf_key
            tb = JellyButton(
                tf_bar,
                text=tf_lbl,
                command=lambda k=tf_key: self._set_market_timeframe(k),
                color=PALETTE["sky"] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                height=26,
                radius=12,
                font_size=8,
                pad_x=6,
                pad_y=4,
                bg=PALETTE["card"],
                active=is_sel,
            )
            tb.grid(row=0, column=t_i, padx=2, sticky="ew")
            self._tf_buttons[tf_key] = tb

        wl_bar2 = tk.Frame(wl_card.inner, bg=PALETTE["card"])
        wl_bar2.pack(fill="x", pady=(0, int(6 * self._scale)))
        JellyButton(
            wl_bar2,
            text="勾選/取消輪播",
            command=self._toggle_watchlist_selected,
            color=PALETTE["sky"],
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            wl_bar2,
            text="全選",
            command=self._watchlist_select_all,
            color=PALETTE["neutral"],
            text_color=PALETTE["text"],
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left")
        JellyButton(
            wl_bar2,
            text="刪除所選",
            command=self._delete_watchlist_item,
            color=PALETTE["neutral"],
            text_color=PALETTE["danger"],
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="right")

        self.watchlist_box = tk.Listbox(
            wl_card.inner,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            selectbackground=PALETTE["lavender"],
            selectforeground="#FFFFFF",
            font=(FONT_FAMILY, 9),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
            height=6,
        )
        self.watchlist_box.pack(fill="both", expand=True)
        self.watchlist_box.bind("<<ListboxSelect>>", self._on_watchlist_select)
        self.watchlist_box.bind("<Double-Button-1>", lambda _e: self._toggle_watchlist_selected())
        self._refresh_watchlist_box()

    # ---------------- Tab 5: Alarm Manager ----------------
    def _build_tab_alarm(self) -> None:
        page = tk.Frame(self._tab_host, bg=PALETTE["bg"])
        self._tab_frames["alarm"] = page

        add_card = JellyCard(page, title="新增鬧鐘 / 定時閃爍提醒", accent=PALETTE["amber"], pad=10)
        add_card.pack(fill="x", pady=(0, 10))

        r1 = tk.Frame(add_card.inner, bg=PALETTE["card"])
        r1.pack(fill="x", pady=(0, 6))
        tk.Label(r1, text="時間 (HH:MM):", bg=PALETTE["card"], fg=PALETTE["text"], font=(FONT_FAMILY, 9)).pack(
            side="left"
        )
        self.alarm_time_var = tk.StringVar(value="12:00")
        ttk.Entry(r1, textvariable=self.alarm_time_var, width=8, style="Jelly.TEntry").pack(side="left", padx=6)

        self.alarm_repeat_var = tk.BooleanVar(value=True)
        JellyToggle(
            r1,
            text="每日重複",
            variable=self.alarm_repeat_var,
            color=PALETTE["amber"],
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="left", padx=10)

        JellyButton(
            r1,
            text="測試閃爍",
            command=self._test_alarm,
            color=PALETTE["sakura"],
            width=88,
            height=30,
            radius=14,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="right")

        r2 = tk.Frame(add_card.inner, bg=PALETTE["card"])
        r2.pack(fill="x")
        tk.Label(r2, text="提醒文字:", bg=PALETTE["card"], fg=PALETTE["text"], font=(FONT_FAMILY, 9)).pack(side="left")
        self.alarm_text_var = tk.StringVar(value="休息喝水時間！")
        ttk.Entry(r2, textvariable=self.alarm_text_var, width=28, style="Jelly.TEntry").pack(side="left", padx=6)
        JellyButton(
            r2,
            text="+ 新增鬧鐘",
            command=self._add_alarm,
            color=PALETTE["amber"],
            width=96,
            height=30,
            radius=14,
            font_size=9,
            bg=PALETTE["card"],
        ).pack(side="right")

        list_card = JellyCard(page, title="已設定的提醒清單（到點自動全螢幕閃爍，輕觸螢幕可關閉）", accent=PALETTE["sakura"], pad=10)
        list_card.pack(fill="both", expand=True)

        lbar = tk.Frame(list_card.inner, bg=PALETTE["card"])
        lbar.pack(fill="x", pady=(0, 6))
        JellyButton(
            lbar,
            text="啟用 / 停用",
            command=self._toggle_alarm,
            color=PALETTE["sky"],
            width=96,
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left", padx=(0, 6))
        JellyButton(
            lbar,
            text="刪除所選",
            command=self._delete_alarm,
            color=PALETTE["neutral"],
            text_color=PALETTE["danger"],
            width=84,
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="left")
        JellyButton(
            lbar,
            text="立即關閉響鈴",
            command=self._dismiss_alarm,
            color=PALETTE["danger"],
            width=102,
            height=28,
            radius=13,
            font_size=8,
            bg=PALETTE["card"],
        ).pack(side="right")

        self.alarm_listbox = tk.Listbox(
            list_card.inner,
            bg=PALETTE["surface_soft"],
            fg=PALETTE["text"],
            selectbackground=PALETTE["amber"],
            selectforeground="#FFFFFF",
            font=(FONT_FAMILY, 9),
            relief="flat",
            highlightbackground=PALETTE["card_border"],
            highlightthickness=1,
            height=9,
        )
        self.alarm_listbox.pack(fill="both", expand=True)
        self._refresh_alarm_list()

    # ------------------------------------------------------------------ Actions
    def set_mode(self, mode: str) -> None:
        if mode not in self.widgets:
            return
        with self._state_lock:
            self._active_mode = mode
            self._last_mode_switch = time.monotonic()
            self._force_push = True
        for k, w in self.widgets.items():
            w.set_active(k == mode)
        self.cfg.set("active_mode", mode)
        self._update_mode_button_styles()

    def _cycle_mode(self, delta: int = 1) -> None:
        with self._state_lock:
            idx = (self.MODE_ORDER.index(self._active_mode) + delta) % len(self.MODE_ORDER)
            nxt = self.MODE_ORDER[idx]
        self._post_ui(lambda m=nxt: self.set_mode(m))

    def _update_mode_button_styles(self) -> None:
        color_map = {m[0]: m[2] for m in self.MODE_META}
        with self._state_lock:
            cur = self._active_mode
        for k, btn in self._mode_buttons.items():
            is_sel = k == cur
            btn.set_style(
                color=color_map[k] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                active=is_sel,
            )

    def set_rotation(self, deg: int) -> None:
        self.driver.set_rotation(deg)
        self.cfg.set("rotate_deg", deg % 360)
        with self._state_lock:
            self._force_push = True
        for d, btn in self._rot_buttons.items():
            is_sel = d == (deg % 360)
            btn.set_style(
                color=PALETTE["sky"] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                active=is_sel,
            )

    def _cycle_rotation(self) -> None:
        order = [180, 90, 0, 270]
        cur = self.driver.rotate_deg
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else 180
        self._post_ui(lambda d=nxt: self.set_rotation(d))

    def _save_carousel(self) -> None:
        try:
            sec = max(2.0, float(self.rotate_sec_var.get()))
        except ValueError:
            sec = 10.0
            self.rotate_sec_var.set("10")
        with self._state_lock:
            self._auto_rotate = self.auto_rotate_var.get()
            self._rotate_interval_s = sec
            self._last_mode_switch = time.monotonic()
        self.cfg.set("auto_rotate", self._auto_rotate, autosave=False)
        self.cfg.set("rotate_interval_s", sec, autosave=True)

    def _toggle_touch(self) -> None:
        with self._state_lock:
            self._touch_enabled = self.touch_var.get()
        self.cfg.set("touch_enabled", self._touch_enabled)

    def _toggle_low_power(self) -> None:
        val = self.low_power_var.get()
        with self._state_lock:
            self._low_power_mode = val
        _apply_low_priority(val)
        self.cfg.set("low_power_mode", val)

    def _set_clock_theme(self, theme: str) -> None:
        self.clock_widget.theme = theme
        self.cfg.set("clock_theme", theme)
        colors = {
            "cyberpunk": PALETTE["lavender"],
            "analog": PALETTE["mint"],
            "jelly": PALETTE["sakura"],
            "minimal": PALETTE["sky"],
        }
        for k, btn in self._clock_theme_btns.items():
            is_sel = k == theme
            btn.set_style(
                color=colors.get(k, PALETTE["sky"]) if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                active=is_sel,
            )
        self.set_mode("clock")

    def _apply_notice(self) -> None:
        hdr = self.notice_hdr_var.get().strip() or "NOTICE"
        msg = self.notice_text.get("1.0", "end").strip()
        self.notice_widget.set_content(hdr, msg)
        self.cfg.set("notice_header", hdr, autosave=False)
        self.cfg.set("notice_message", msg, autosave=True)
        self.set_mode("notice")

    # Ambient actions
    def _refresh_ambient_list(self) -> None:
        self.ambient_listbox.delete(0, "end")
        self._ambient_keys = []
        cur = self.ambient_widget.source
        for key, label in self.ambient_widget.list_all_sources():
            chk = "[✓]" if self.ambient_widget.is_selected(key) else "[  ]"
            mark = " ▶ " if key == cur else "   "
            self.ambient_listbox.insert("end", f"{chk}{mark}{label}")
            self._ambient_keys.append(key)

    def _select_ambient(self, source: str) -> None:
        self.ambient_widget.set_source(source)
        self.cfg.set("ambient_source", source)
        self._refresh_ambient_list()
        self.set_mode("ambient")

    def _on_ambient_list_select(self, _event) -> None:
        sel = self.ambient_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._ambient_keys):
            key = self._ambient_keys[idx]
            self.ambient_widget.set_source(key)
            self.cfg.set("ambient_source", key)
            self.set_mode("ambient")

    def _toggle_ambient_selected(self) -> None:
        sel = self.ambient_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._ambient_keys):
            key = self._ambient_keys[idx]
            self.ambient_widget.toggle_selected(key)
            self.cfg.set("ambient_selected", self.ambient_widget.get_selected())
            self._refresh_ambient_list()
            self.ambient_listbox.selection_set(idx)

    def _ambient_select_all(self) -> None:
        all_keys = [k for k, _ in self.ambient_widget.list_all_sources()]
        already_all = len(self.ambient_widget.get_selected()) >= len(all_keys)
        self.ambient_widget.select_all(not already_all)
        self.cfg.set("ambient_selected", self.ambient_widget.get_selected())
        self._refresh_ambient_list()

    def _save_ambient_settings(self) -> None:
        try:
            sec = max(3.0, float(self.ambient_sec_var.get()))
        except ValueError:
            sec = 15.0
            self.ambient_sec_var.set("15")
        auto = bool(self.ambient_auto_var.get())
        fit = "cover" if self.ambient_cover_var.get() else "contain"
        self.ambient_widget.set_auto_play(auto)
        self.ambient_widget.set_interval(sec)
        self.ambient_widget.set_fit_mode(fit)
        self.cfg.set("ambient_auto_play", auto, autosave=False)
        self.cfg.set("ambient_interval_s", sec, autosave=False)
        self.cfg.set("ambient_fit", fit, autosave=True)
        with self._state_lock:
            self._force_push = True

    def _pick_media_files(
        self, title: str, win_filetypes: List[tuple[str, str]], multiple: bool = False
    ) -> List[str]:
        """Cross-platform file picker (avoids macOS Tk 9.0 Aqua NSOpenPanel filetypes bugs)."""
        kwargs: Dict[str, Any] = {"parent": self.root, "title": title}
        if sys.platform != "darwin":
            kwargs["filetypes"] = win_filetypes
        if multiple:
            res = filedialog.askopenfilenames(**kwargs)
            if not res:
                return []
            if isinstance(res, str):
                try:
                    return list(self.root.tk.splitlist(res))
                except Exception:
                    return [res]
            return [str(p) for p in res if p]
        else:
            res = filedialog.askopenfilename(**kwargs)
            return [str(res)] if res else []

    def _import_ambient_media(self) -> None:
        picked = self._pick_media_files(
            title="選擇動態 GIF 或影片檔案",
            win_filetypes=[
                ("動態媒體 (GIF/MP4/MOV/WebM/AVI)", "*.gif *.webp *.mp4 *.mov *.avi *.webm *.mkv *.m4v"),
                ("所有檔案", "*.*"),
            ],
            multiple=False,
        )
        if not picked:
            return
        path = picked[0]
        self.ambient_status_lbl.config(text="正在轉換並最佳化動態檔案，請稍候...", fg=PALETTE["sakura"])

        def _worker() -> None:
            try:
                dst = self.ambient_widget.import_media(path)
                self.cfg.set("ambient_source", dst.name, autosave=False)
                self.cfg.set("ambient_selected", self.ambient_widget.get_selected(), autosave=True)
                self._post_ui(lambda name=dst.name: self._on_ambient_import_done(name, None))
            except Exception as exc:
                self._post_ui(lambda e=str(exc): self._on_ambient_import_done("", e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ambient_import_done(self, filename: str, err: Optional[str]) -> None:
        if err:
            self.ambient_status_lbl.config(text=f"匯入失敗：{err}", fg=PALETTE["danger"])
            messagebox.showerror("匯入失敗", err)
            return
        self.ambient_status_lbl.config(text=f"已匯入並勾選輪播：{filename}", fg=PALETTE["mint"])
        self._refresh_ambient_list()
        self.set_mode("ambient")

    def _delete_ambient_media(self) -> None:
        sel = self.ambient_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._ambient_keys):
            key = self._ambient_keys[idx]
            if not self.ambient_widget.delete_media(key):
                self.ambient_status_lbl.config(text="內建氛圍主題不可刪除（可取消勾選輪播）", fg=PALETTE["amber"])
                return
            self.cfg.set("ambient_source", self.ambient_widget.source, autosave=False)
            self.cfg.set("ambient_selected", self.ambient_widget.get_selected(), autosave=True)
            self._refresh_ambient_list()

    # Album actions
    def _refresh_album_list(self) -> None:
        self.album_listbox.delete(0, "end")
        self._album_names = []
        for p in self.album_widget.list_photos():
            chk = "[✓]" if self.album_widget.is_selected(p.name) else "[  ]"
            tag = " [動]" if p.suffix.lower() in (".gif", ".webp") else ""
            self.album_listbox.insert("end", f"{chk}  {p.name}{tag}")
            self._album_names.append(p.name)

    def _add_album_photos(self) -> None:
        paths = self._pick_media_files(
            title="選擇要加入電子相簿的相片、GIF 或影片",
            win_filetypes=[
                ("圖片與動態影像", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.mp4 *.mov *.avi *.webm *.mkv *.m4v"),
                ("所有檔案", "*.*"),
            ],
            multiple=True,
        )
        if not paths:
            return
        self.album_status_lbl.config(text="正在匯入媒體至電子相簿，請稍候...", fg=PALETTE["peach"])

        def _worker() -> None:
            errs: List[str] = []
            for p in paths:
                try:
                    self.album_widget.add_media(p)
                except Exception as exc:
                    errs.append(f"{Path(p).name}: {exc}")
            self.cfg.set("album_selected", self.album_widget.get_selected())
            self._post_ui(lambda e=errs, n=len(paths): self._on_album_import_done(n - len(e), e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_album_import_done(self, ok_count: int, errs: List[str]) -> None:
        if errs:
            messagebox.showwarning("部分檔案匯入失敗", "\n".join(errs[:5]))
        self.album_status_lbl.config(
            text=f"已新增 {ok_count} 個項目並勾選輪播（雙擊項目可切換勾選）",
            fg=PALETTE["mint"] if ok_count else PALETTE["danger"],
        )
        self._refresh_album_list()
        if ok_count:
            self.set_mode("album")

    def _toggle_album_selected(self) -> None:
        sel = self.album_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._album_names):
            name = self._album_names[idx]
            self.album_widget.toggle_selected(name)
            self.cfg.set("album_selected", self.album_widget.get_selected())
            self._refresh_album_list()
            self.album_listbox.selection_set(idx)

    def _album_select_all(self) -> None:
        total = len(self.album_widget.list_photos())
        already_all = len(self.album_widget.get_selected()) >= total and total > 0
        self.album_widget.select_all(not already_all)
        self.cfg.set("album_selected", self.album_widget.get_selected())
        self._refresh_album_list()

    def _delete_album_photo(self) -> None:
        sel = self.album_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._album_names):
            name = self._album_names[idx]
            self.album_widget.delete_photo(name)
            self.cfg.set("album_selected", self.album_widget.get_selected())
            self._refresh_album_list()
            self.album_thumb_lbl.config(image="", text="已刪除")
            with self._state_lock:
                self._force_push = True

    def _on_album_select(self, _event) -> None:
        sel = self.album_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if not (0 <= idx < len(self._album_names)):
            return
        name = self._album_names[idx]
        self.album_widget.select_photo(name)
        self.set_mode("album")
        p = self.cfg.album_dir / name
        if p.exists():
            try:
                max_sz = max(160, int(180 * self._scale))
                with Image.open(p) as im:
                    thumb = im.convert("RGB")
                    thumb.thumbnail((max_sz, max_sz), Image.Resampling.LANCZOS)
                    self._album_thumb_photo = ImageTk.PhotoImage(thumb)
                    self.album_thumb_lbl.config(image=self._album_thumb_photo, text="")
            except Exception:
                pass

    def _save_album_settings(self) -> None:
        try:
            sec = max(1.0, float(self.album_sec_var.get()))
        except ValueError:
            sec = 5.0
            self.album_sec_var.set("5")
        auto = bool(self.album_auto_var.get())
        fit = "cover" if self.album_cover_var.get() else "contain"
        self.album_widget.set_auto_play(auto)
        self.album_widget.set_interval(sec)
        self.album_widget.set_fit_mode(fit)
        self.cfg.set("album_auto_play", auto, autosave=False)
        self.cfg.set("album_interval_s", sec, autosave=False)
        self.cfg.set("album_fit", fit, autosave=True)
        with self._state_lock:
            self._force_push = True

    # Market actions
    def _refresh_watchlist_box(self) -> None:
        self.watchlist_box.delete(0, "end")
        items = self.market_widget.get_watchlist()
        active_sym = self.market_widget.active_item.get("symbol")
        for idx, item in enumerate(items):
            chk = "[✓]" if item.get("selected", True) else "[  ]"
            mark = " ▶ " if item["symbol"] == active_sym else "   "
            self.watchlist_box.insert("end", f"{chk}{mark}{item['symbol']}  —  {item.get('name', '')}")
            if item["symbol"] == active_sym:
                self.watchlist_box.selection_set(idx)

    def _toggle_watchlist_selected(self) -> None:
        sel = self.watchlist_box.curselection()
        if not sel:
            return
        idx = sel[0]
        self.market_widget.toggle_selected(idx)
        self.cfg.set("watchlist", self.market_widget.get_watchlist())
        self._refresh_watchlist_box()
        self.watchlist_box.selection_set(idx)

    def _watchlist_select_all(self) -> None:
        items = self.market_widget.get_watchlist()
        already_all = all(x.get("selected", True) for x in items) and bool(items)
        self.market_widget.select_all(not already_all)
        self.cfg.set("watchlist", self.market_widget.get_watchlist())
        self._refresh_watchlist_box()

    def _smart_add_symbol(self) -> None:
        q = self.sym_query_var.get().strip()
        if not q:
            return
        self.search_status_lbl.config(text=f"正在解析「{q}」...", fg=PALETTE["lavender"])

        def _worker() -> None:
            cand = resolve_symbol(q)
            self._post_ui(lambda c=cand: self._commit_symbol_candidate(c))

        threading.Thread(target=_worker, daemon=True).start()

    def _search_symbol_candidates(self) -> None:
        q = self.sym_query_var.get().strip()
        if not q:
            return
        self.search_status_lbl.config(text=f"搜尋「{q}」中...", fg=PALETTE["sky"])

        def _worker() -> None:
            cands = search_symbols(q, limit=6)
            self._post_ui(lambda res=cands: self._show_candidates(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_candidates(self, cands: List[SymbolCandidate]) -> None:
        self._search_candidates = cands
        self.cand_listbox.delete(0, "end")
        if not cands:
            self.search_status_lbl.config(text="查無結果，請確認代號或加上市場後綴（如 .TW / .T）", fg=PALETTE["danger"])
            return
        for c in cands:
            exch = f" [{c.exchange}]" if c.exchange else ""
            self.cand_listbox.insert("end", f"{c.symbol} — {c.name}{exch}")
        self.search_status_lbl.config(text="雙擊下方候選項目即可加入追蹤清單", fg=PALETTE["mint"])

    def _add_selected_candidate(self, _event) -> None:
        sel = self.cand_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._search_candidates):
            self._commit_symbol_candidate(self._search_candidates[idx])

    def _commit_symbol_candidate(self, cand: SymbolCandidate) -> None:
        idx = self.market_widget.add_item(cand.symbol, cand.name)
        self.cfg.set("watchlist", self.market_widget.get_watchlist(), autosave=False)
        self.cfg.set("active_symbol_idx", idx, autosave=True)
        self.sym_query_var.set("")
        self.search_status_lbl.config(text=f"已加入並切換至：{cand.symbol} ({cand.name})", fg=PALETTE["mint"])
        self._refresh_watchlist_box()
        self.set_mode("market")

    def _on_watchlist_select(self, _event) -> None:
        sel = self.watchlist_box.curselection()
        if not sel:
            return
        idx = sel[0]
        self.market_widget.select_index(idx)
        self.cfg.set("active_symbol_idx", idx)
        self.set_mode("market")

    def _delete_watchlist_item(self) -> None:
        sel = self.watchlist_box.curselection()
        if not sel:
            return
        self.market_widget.remove_index(sel[0])
        self.cfg.set("watchlist", self.market_widget.get_watchlist())
        self._refresh_watchlist_box()

    def _set_market_timeframe(self, tf: str) -> None:
        self.market_widget.set_timeframe(tf)
        self.cfg.set("market_timeframe", tf)
        for k, btn in self._tf_buttons.items():
            is_sel = k == tf
            btn.set_style(
                color=PALETTE["sky"] if is_sel else PALETTE["neutral"],
                text_color="#FFFFFF" if is_sel else PALETTE["text"],
                active=is_sel,
            )
        self.set_mode("market")

    def _save_market_opts(self) -> None:
        try:
            sec = max(3.0, float(self.mkt_sec_var.get()))
        except ValueError:
            sec = 12.0
            self.mkt_sec_var.set("12")
        self.market_widget.tw_colors = self.tw_colors_var.get()
        self.market_widget.set_show_chart(self.mkt_chart_var.get())
        self.market_widget.cycle_enabled = self.mkt_cycle_var.get()
        self.market_widget.cycle_seconds = sec
        self.cfg.set("tw_colors", self.market_widget.tw_colors, autosave=False)
        self.cfg.set("market_show_chart", self.market_widget.show_chart, autosave=False)
        self.cfg.set("market_cycle", self.market_widget.cycle_enabled, autosave=False)
        self.cfg.set("market_cycle_s", sec, autosave=True)
        with self._state_lock:
            self._force_push = True

    # Alarm actions
    def _refresh_alarm_list(self) -> None:
        self.alarm_listbox.delete(0, "end")
        for a in self.alarm_mgr.list_alarms():
            st = "● 啟用" if a.get("enabled", True) else "○ 停用"
            rep = "每日" if a.get("repeat", True) else "單次"
            self.alarm_listbox.insert("end", f"[{st}]  {a['time']}  ({rep})  {a['text']}")

    def _add_alarm(self) -> None:
        try:
            self.alarm_mgr.add_alarm(
                self.alarm_time_var.get(),
                self.alarm_text_var.get(),
                repeat=self.alarm_repeat_var.get(),
            )
            self.cfg.set("alarms", self.alarm_mgr.list_alarms())
            self._refresh_alarm_list()
        except Exception as exc:
            messagebox.showwarning("格式錯誤", str(exc))

    def _toggle_alarm(self) -> None:
        sel = self.alarm_listbox.curselection()
        if not sel:
            return
        alarms = self.alarm_mgr.list_alarms()
        if 0 <= sel[0] < len(alarms):
            self.alarm_mgr.toggle_alarm(alarms[sel[0]]["id"])
            self.cfg.set("alarms", self.alarm_mgr.list_alarms())
            self._refresh_alarm_list()

    def _delete_alarm(self) -> None:
        sel = self.alarm_listbox.curselection()
        if not sel:
            return
        alarms = self.alarm_mgr.list_alarms()
        if 0 <= sel[0] < len(alarms):
            self.alarm_mgr.delete_alarm(alarms[sel[0]]["id"])
            self.cfg.set("alarms", self.alarm_mgr.list_alarms())
            self._refresh_alarm_list()

    def _test_alarm(self) -> None:
        self.alarm_mgr.trigger_test(self.alarm_text_var.get())
        with self._state_lock:
            self._force_push = True

    def _dismiss_alarm(self) -> None:
        if self.alarm_mgr.dismiss():
            with self._state_lock:
                self._force_push = True

    def _reconnect(self) -> None:
        threading.Thread(target=self.driver.connect, daemon=True).start()

    # ------------------------------------------------------------------ Background Engine
    def _handle_touch_event(self, evt: str) -> None:
        self._touch_flash_until = time.monotonic() + 0.8
        if self.alarm_mgr.is_ringing:
            self.alarm_mgr.dismiss()
            with self._state_lock:
                self._force_push = True
            return
        if evt == "single":
            self._cycle_mode(1)
        elif evt == "double":
            self._cycle_mode(-1)
        elif evt == "long":
            self._cycle_rotation()

    def _device_loop(self) -> None:
        last_render_ts = 0.0
        last_touch_ts = 0.0
        last_alarm_check_ts = 0.0

        while not self._stop_event.is_set():
            now = time.monotonic()

            # 1. Alarm schedule check (every 0.5s)
            if (now - last_alarm_check_ts) >= 0.5:
                last_alarm_check_ts = now
                was_ringing = self.alarm_mgr.is_ringing
                now_ringing = self.alarm_mgr.check_schedule()
                if was_ringing != now_ringing:
                    with self._state_lock:
                        self._force_push = True
                    # Persist one-shot alarm auto-disable
                    self.cfg.set("alarms", self.alarm_mgr.list_alarms())

            ringing = self.alarm_mgr.is_ringing

            # 2. Auto-carousel mode switching
            with self._state_lock:
                if (
                    not ringing
                    and self._auto_rotate
                    and (now - self._last_mode_switch) >= self._rotate_interval_s
                ):
                    idx = (self.MODE_ORDER.index(self._active_mode) + 1) % len(self.MODE_ORDER)
                    next_mode = self.MODE_ORDER[idx]
                    self._active_mode = next_mode
                    self._last_mode_switch = now
                    self._force_push = True
                    for k, w in self.widgets.items():
                        w.set_active(k == next_mode)
                mode = self._active_mode
                touch_on = self._touch_enabled
                low_power = self._low_power_mode
                force_push = self._force_push
                self._force_push = False

            # 3. Adaptive render interval (minimize CPU!)
            w_interval = self.widgets[mode].refresh_interval
            if ringing:
                target_interval = 0.30
            elif w_interval < 0.25:
                target_interval = 0.16 if low_power else 0.11
            else:
                target_interval = w_interval

            if force_push or (now - last_render_ts) >= target_interval:
                w, h = self.driver.logical_size
                if ringing:
                    img = self.alarm_mgr.render_alert(w, h)
                else:
                    img = self.widgets[mode].render(w, h)

                with self._state_lock:
                    self._latest_preview = img

                self.driver.push_image(img, force=force_push or ringing)
                last_render_ts = time.monotonic()

            # 4. Poll hardware capacitive touch pad (ADC CH9, also acts as keepalive!)
            touch_gap = 0.15 if low_power else 0.08
            if touch_on and self.driver.is_connected and (now - last_touch_ts) >= touch_gap:
                last_touch_ts = now
                evt = self.driver.poll_touch()
                if evt:
                    self._handle_touch_event(evt)

            self._stop_event.wait(timeout=0.05 if (mode == "ambient" or ringing) else 0.10)

    # ------------------------------------------------------------------ UI Refresh & Tray
    def _ui_refresh_loop(self) -> None:
        if self._stop_event.is_set():
            return

        # Skip all Tkinter preview rendering when minimized to tray (~0% GUI CPU!)
        if self._window_visible:
            with self._state_lock:
                preview = self._latest_preview
                mode = self._active_mode

            self._update_mode_button_styles()

            # Alarm banner visibility
            if self.alarm_mgr.is_ringing:
                al = self.alarm_mgr.active_alarm or {}
                self.alarm_banner_lbl.config(text=f"⏰ {al.get('time', '')} {al.get('text', '')[:12]}")
                if not self.alarm_banner.winfo_ismapped():
                    self.alarm_banner.pack(side="right")
            else:
                if self.alarm_banner.winfo_ismapped():
                    self.alarm_banner.pack_forget()

            # Draw sleek USB dongle bezel + live preview (dynamically scaled to canvas size)
            if preview is not None:
                cw = max(160, self.preview_canvas.winfo_width())
                ch = max(120, self.preview_canvas.winfo_height())
                self.preview_canvas.delete("all")
                margin_x = max(28, int(cw * 0.14))
                margin_y = max(20, int(ch * 0.12))
                avail_w = max(40, cw - margin_x * 2)
                avail_h = max(40, ch - margin_y * 2)
                ratio = min(avail_w / preview.width, avail_h / preview.height)
                pw = max(32, int(preview.width * ratio))
                ph = max(32, int(preview.height * ratio))
                x0 = (cw - pw) // 2
                y0 = (ch - ph) // 2
                bezel_pad = max(8, int(10 * self._scale))
                right_pad = max(14, int(18 * self._scale))

                # Dark glossy dongle bezel
                self.preview_canvas.create_rectangle(
                    x0 - bezel_pad, y0 - bezel_pad, x0 + pw + right_pad, y0 + ph + bezel_pad,
                    fill="#1E2538", outline="#384463", width=2,
                )
                # Touch zone indicator on bezel right side
                dot_r = max(4, int(5 * self._scale))
                dot_cx = x0 + pw + right_pad // 2 + 1
                dot_cy = y0 + ph // 2
                touch_col = PALETTE["mint"] if time.monotonic() < self._touch_flash_until else "#3D4B6B"
                self.preview_canvas.create_oval(
                    dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r,
                    fill=touch_col, outline="",
                )

                scaled = preview.resize((pw, ph), Image.Resampling.NEAREST)
                self._preview_photo = ImageTk.PhotoImage(scaled)
                self.preview_canvas.create_image(x0, y0, anchor="nw", image=self._preview_photo)

            if self.driver.is_connected:
                port_label = self.driver.active_port or ""
                if port_label.startswith("/dev/"):
                    port_label = port_label[5:]
                adc_info = f" · ADC:{self.driver.adc_last}" if self.driver.adc_last > 0 else ""
                self.status_lbl.config(
                    text=f"● {port_label} 已連線 · {self.driver.last_frame_ms:.0f}ms{adc_info}",
                    fg=PALETTE["mint"],
                )
            else:
                err = self.driver.last_error or "等待裝置..."
                self.status_lbl.config(text=f"○ 未連線 ({err[:24]})", fg=PALETTE["sakura"])

        delay_ms = 220 if (self._active_mode == "ambient" or self.alarm_mgr.is_ringing) else 500
        self.root.after(delay_ms if self._window_visible else 1200, self._ui_refresh_loop)

    def _setup_macos_menu(self) -> None:
        """Configure native macOS menu bar & Dock reopen/quit hooks (avoids pystray Cocoa main-thread conflict)."""
        try:
            menubar = tk.Menu(self.root)
            mode_menu = tk.Menu(menubar, tearoff=0)
            for key, label, _col, _sub in self.MODE_META:
                mode_menu.add_command(label=label, command=lambda m=key: self.set_mode(m))
            mode_menu.add_separator()
            mode_menu.add_command(label="旋轉方向 (0/90/180/270)", command=self._cycle_rotation)
            mode_menu.add_command(label="關閉鬧鐘響鈴", command=self._dismiss_alarm)
            mode_menu.add_separator()
            mode_menu.add_command(label="顯示控制台", command=self.show_window)
            mode_menu.add_command(label="結束 SideScreen", command=self.quit_app)
            menubar.add_cascade(label="副屏控制", menu=mode_menu)
            self.root.config(menu=menubar)
        except Exception:
            pass
        try:
            self.root.createcommand("::tk::mac::ReopenApplication", self.show_window)
            self.root.createcommand("::tk::mac::Quit", self.quit_app)
        except Exception:
            pass

    def _start_tray(self) -> None:
        # On macOS, Cocoa requires UI/status-bar loops on the main thread (owned by Tk).
        if sys.platform == "darwin" or pystray is None:
            return
        menu = pystray.Menu(
            pystray.MenuItem("顯示控制台", lambda _i, _m: self._post_ui(self.show_window), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("性能監控屏", lambda _i, _m: self._post_ui(lambda: self.set_mode("system"))),
            pystray.MenuItem("動態氛圍屏", lambda _i, _m: self._post_ui(lambda: self.set_mode("ambient"))),
            pystray.MenuItem("電子相簿", lambda _i, _m: self._post_ui(lambda: self.set_mode("album"))),
            pystray.MenuItem("桌面時鐘", lambda _i, _m: self._post_ui(lambda: self.set_mode("clock"))),
            pystray.MenuItem("股票 / 加密貨幣", lambda _i, _m: self._post_ui(lambda: self.set_mode("market"))),
            pystray.MenuItem("自訂通知看板", lambda _i, _m: self._post_ui(lambda: self.set_mode("notice"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("旋轉方向 (0/90/180/270)", lambda _i, _m: self._cycle_rotation()),
            pystray.MenuItem("關閉鬧鐘響鈴", lambda _i, _m: self._post_ui(self._dismiss_alarm)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("結束 SideScreen", lambda _i, _m: self._post_ui(self.quit_app)),
        )
        self._tray_icon = pystray.Icon("SideScreen", create_app_icon_image(64), "SideScreen USB 副屏", menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()

    def hide_to_tray(self) -> None:
        self._window_visible = False
        self.root.withdraw()

    def show_window(self) -> None:
        self._window_visible = True
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit_app(self) -> None:
        self._stop_event.set()
        self.cfg.save()
        for w in self.widgets.values():
            w.cleanup()
        self.driver.disconnect()
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description="SideScreen USB 0.96\" Controller")
    parser.add_argument("--port", default=None, help="Override COM port (e.g. COM14)")
    parser.add_argument("--minimized", action="store_true", help="Start minimized to system tray")
    args = parser.parse_args()

    app = SideScreenApp(port_override=args.port, start_minimized=args.minimized)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
