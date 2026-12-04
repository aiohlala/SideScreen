"""Real-time stock & crypto watchlist with Price-Only / K-Line modes & multi-timeframe support."""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from .base import BaseWidget, load_font

Candle = Tuple[float, float, float, float]  # (open, high, low, close)

TIMEFRAME_OPTIONS = [
    ("1s", "1秒"),
    ("1m", "1分"),
    ("15m", "15分"),
    ("2h", "2小時"),
    ("4h", "4小時"),
    ("1d", "1天"),
    ("1w", "1周"),
    ("1M", "1月"),
]

# Yahoo Finance mapping: timeframe -> (yahoo_interval, yahoo_range, aggregate_n)
YAHOO_TF_MAP: Dict[str, Tuple[str, str, int]] = {
    "1s": ("1m", "1d", 1),
    "1m": ("1m", "1d", 1),
    "15m": ("15m", "5d", 1),
    "2h": ("60m", "1mo", 2),
    "4h": ("60m", "1mo", 4),
    "1d": ("1d", "3mo", 1),
    "1w": ("1wk", "1y", 1),
    "1M": ("1mo", "5y", 1),
}

# Adaptive fetch TTL per timeframe to balance responsiveness & low resource usage
TF_REFRESH_TTL: Dict[str, float] = {
    "1s": 3.0,
    "1m": 10.0,
    "15m": 20.0,
    "2h": 30.0,
    "4h": 45.0,
    "1d": 60.0,
    "1w": 90.0,
    "1M": 120.0,
}


@dataclass
class MarketSnapshot:
    symbol: str
    timeframe: str
    actual_tf_label: str
    price: float
    prev_close: float
    candles: List[Candle]
    updated_at: float
    source: str
    error: str = ""


def _aggregate_candles(candles: List[Candle], group_n: int) -> List[Candle]:
    if group_n <= 1 or not candles:
        return candles
    out: List[Candle] = []
    for i in range(0, len(candles), group_n):
        grp = candles[i : i + group_n]
        out.append(
            (
                grp[0][0],
                max(c[1] for c in grp),
                min(c[2] for c in grp),
                grp[-1][3],
            )
        )
    return out


class MarketWidget(BaseWidget):
    """Displays stock/crypto in Price-Only or Price+K-Line mode across selectable timeframes."""

    name = "market"
    title = "股票/加密行情"
    refresh_interval = 1.0

    def __init__(
        self,
        watchlist: Optional[List[Dict[str, object]]] = None,
        tw_colors: bool = True,
        show_chart: bool = True,
        timeframe: str = "15m",
        cycle_enabled: bool = True,
        cycle_seconds: float = 12.0,
    ) -> None:
        self._lock = threading.Lock()
        self._watchlist: List[Dict[str, object]] = [
            {"symbol": str(x["symbol"]), "name": str(x.get("name", x["symbol"])), "selected": bool(x.get("selected", True))}
            for x in (watchlist or [{"symbol": "BTC-USD", "name": "Bitcoin", "selected": True}])
        ]
        self._active_idx: int = 0
        self.tw_colors = tw_colors
        self.show_chart = bool(show_chart)
        self.timeframe = timeframe if timeframe in YAHOO_TF_MAP else "15m"
        self.cycle_enabled = cycle_enabled
        self.cycle_seconds = max(3.0, cycle_seconds)
        self._last_cycle_ts = time.monotonic()

        self._cache: Dict[Tuple[str, str], MarketSnapshot] = {}
        self._is_active: bool = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = threading.Thread(target=self._fetch_loop, daemon=True)
        self._thread.start()

    def set_active(self, active: bool) -> None:
        with self._lock:
            changed = active and not self._is_active
            self._is_active = active
        if changed:
            self._wake_event.set()

    def set_show_chart(self, enabled: bool) -> None:
        with self._lock:
            self.show_chart = bool(enabled)

    def set_timeframe(self, tf: str) -> None:
        if tf not in YAHOO_TF_MAP:
            return
        with self._lock:
            self.timeframe = tf
        self._wake_event.set()

    def get_watchlist(self) -> List[Dict[str, object]]:
        with self._lock:
            return [dict(x) for x in self._watchlist]

    def add_item(self, symbol: str, name: str = "") -> int:
        sym = symbol.strip().upper()
        if not sym:
            return self._active_idx
        with self._lock:
            for idx, item in enumerate(self._watchlist):
                if str(item["symbol"]).upper() == sym:
                    self._active_idx = idx
                    self._last_cycle_ts = time.monotonic()
                    self._wake_event.set()
                    return idx
            self._watchlist.append({"symbol": sym, "name": name.strip() or sym, "selected": True})
            self._active_idx = len(self._watchlist) - 1
            self._last_cycle_ts = time.monotonic()
        self._wake_event.set()
        return self._active_idx

    def toggle_selected(self, idx: int) -> bool:
        with self._lock:
            if 0 <= idx < len(self._watchlist):
                cur = bool(self._watchlist[idx].get("selected", True))
                self._watchlist[idx]["selected"] = not cur
                return not cur
            return False

    def select_all(self, flag: bool = True) -> None:
        with self._lock:
            for item in self._watchlist:
                item["selected"] = bool(flag)

    def remove_index(self, idx: int) -> None:
        with self._lock:
            if 0 <= idx < len(self._watchlist) and len(self._watchlist) > 1:
                self._watchlist.pop(idx)
                self._active_idx = min(self._active_idx, len(self._watchlist) - 1)
                self._last_cycle_ts = time.monotonic()
        self._wake_event.set()

    def select_index(self, idx: int) -> None:
        with self._lock:
            if 0 <= idx < len(self._watchlist):
                self._active_idx = idx
                self._last_cycle_ts = time.monotonic()
        self._wake_event.set()

    @property
    def active_item(self) -> Dict[str, object]:
        with self._lock:
            if not self._watchlist:
                return {"symbol": "BTC-USD", "name": "Bitcoin", "selected": True}
            return dict(self._watchlist[self._active_idx % len(self._watchlist)])

    def cleanup(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def _fetch_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                active = self._is_active
                item = self._watchlist[self._active_idx % len(self._watchlist)] if self._watchlist else None
                sym = str(item["symbol"]) if item else ""
                tf = self.timeframe
                cached = self._cache.get((sym, tf))

            ttl = TF_REFRESH_TTL.get(tf, 20.0)
            if active and sym:
                now = time.time()
                if cached is None or (now - cached.updated_at) >= ttl:
                    snap = self._fetch_symbol(sym, tf)
                    with self._lock:
                        prev = self._cache.get((sym, tf))
                        if snap.error and prev is not None and not prev.error:
                            prev.error = snap.error
                            prev.updated_at = now
                        else:
                            self._cache[(sym, tf)] = snap

            wait_s = min(2.0, ttl) if active else 10.0
            self._wake_event.wait(timeout=wait_s)
            self._wake_event.clear()

    @staticmethod
    def _fetch_symbol(symbol: str, timeframe: str = "15m") -> MarketSnapshot:
        try:
            if symbol.endswith("USDT") and "-" not in symbol:
                return MarketWidget._fetch_binance(symbol, timeframe)
            return MarketWidget._fetch_yahoo(symbol, timeframe)
        except Exception as exc:
            return MarketSnapshot(
                symbol=symbol,
                timeframe=timeframe,
                actual_tf_label=timeframe,
                price=0.0,
                prev_close=0.0,
                candles=[],
                updated_at=time.time(),
                source="error",
                error=str(exc)[:28],
            )

    @staticmethod
    def _fetch_binance(symbol: str, timeframe: str) -> MarketSnapshot:
        # Binance natively supports 1s, 1m, 15m, 2h, 4h, 1d, 1w, 1M!
        bn_tf = timeframe if timeframe in ("1s", "1m", "15m", "2h", "4h", "1d", "1w", "1M") else "15m"
        url = f"https://api.binance.com/api/v3/klines?symbol={urllib.parse.quote(symbol)}&interval={bn_tf}&limit=26"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        candles = [(float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in rows]
        if not candles:
            raise ValueError("No kline data")
        return MarketSnapshot(
            symbol=symbol,
            timeframe=timeframe,
            actual_tf_label=bn_tf,
            price=candles[-1][3],
            prev_close=candles[0][0],
            candles=candles,
            updated_at=time.time(),
            source="Binance",
        )

    @staticmethod
    def _fetch_yahoo(symbol: str, timeframe: str) -> MarketSnapshot:
        encoded = urllib.parse.quote(symbol)
        y_int, y_rng, agg_n = YAHOO_TF_MAP.get(timeframe, ("15m", "5d", 1))
        attempts = [(y_int, y_rng, agg_n, "1m*" if timeframe == "1s" else timeframe)]
        if (y_int, y_rng) != ("1d", "1mo"):
            attempts.append(("1d", "1mo", 1, "1d"))

        for interval, rng, grp, label in attempts:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval={interval}&range={rng}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            res_list = payload.get("chart", {}).get("result")
            if not res_list:
                continue
            result = res_list[0]
            meta = result.get("meta", {})
            quote = result.get("indicators", {}).get("quote", [{}])[0]
            candles: List[Candle] = []
            for o, h, l, c in zip(
                quote.get("open", []),
                quote.get("high", []),
                quote.get("low", []),
                quote.get("close", []),
            ):
                if None in (o, h, l, c):
                    continue
                candles.append((float(o), float(h), float(l), float(c)))
            if grp > 1:
                candles = _aggregate_candles(candles, grp)
            if candles or meta.get("regularMarketPrice"):
                candles = candles[-26:]
                price = float(meta.get("regularMarketPrice") or (candles[-1][3] if candles else 0.0))
                prev_close = float(
                    meta.get("chartPreviousClose")
                    or meta.get("previousClose")
                    or (candles[0][0] if candles else price)
                )
                return MarketSnapshot(
                    symbol=symbol,
                    timeframe=timeframe,
                    actual_tf_label=label,
                    price=price,
                    prev_close=prev_close,
                    candles=candles,
                    updated_at=time.time(),
                    source="Yahoo",
                )
        raise ValueError("查無報價")

    @staticmethod
    def _format_price(price: float) -> str:
        if price >= 10000:
            return f"{price:,.0f}"
        if price >= 100:
            return f"{price:,.2f}"
        if price >= 1:
            return f"{price:.2f}"
        return f"{price:.5f}"

    def _up_down_colors(self) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
        green = (0, 230, 118)
        red = (255, 78, 92)
        return (red, green) if self.tw_colors else (green, red)

    def _draw_candles(
        self,
        draw: ImageDraw.ImageDraw,
        candles: List[Candle],
        left: int,
        top: int,
        right: int,
        bottom: int,
        up_col: Tuple[int, int, int],
        down_col: Tuple[int, int, int],
    ) -> Tuple[float, float]:
        if not candles:
            return 0.0, 0.0
        hi_all = max(c[1] for c in candles)
        lo_all = min(c[2] for c in candles)
        span = hi_all - lo_all if hi_all > lo_all else 1e-6

        def y_map(val: float) -> int:
            return int(bottom - ((val - lo_all) / span) * (bottom - top))

        n = len(candles)
        step = (right - left) / max(n, 1)
        body_w = max(2, int(step * 0.64))
        for idx, (o, h, l, c) in enumerate(candles):
            cx = int(left + idx * step + step / 2)
            col = up_col if c >= o else down_col
            yh, yl, yo, yc = y_map(h), y_map(l), y_map(o), y_map(c)
            draw.line([(cx, yh), (cx, yl)], fill=col, width=1)
            tb, bb = min(yo, yc), max(yo, yc)
            if bb == tb:
                bb = tb + 1
            x0 = cx - body_w // 2
            draw.rectangle([x0, tb, x0 + body_w - 1, bb], fill=col)
        return hi_all, lo_all

    def render(self, width: int = BaseWidget.WIDTH, height: int = BaseWidget.HEIGHT) -> Image.Image:
        with self._lock:
            now = time.monotonic()
            if (
                self.cycle_enabled
                and len(self._watchlist) > 1
                and (now - self._last_cycle_ts) >= self.cycle_seconds
            ):
                eligible = [i for i, x in enumerate(self._watchlist) if x.get("selected", True)]
                if len(eligible) > 1:
                    nxt_pos = (eligible.index(self._active_idx) + 1) % len(eligible) if self._active_idx in eligible else 0
                    self._active_idx = eligible[nxt_pos]
                    self._last_cycle_ts = now
                    self._wake_event.set()
                elif len(eligible) == 1 and self._active_idx != eligible[0]:
                    self._active_idx = eligible[0]
                    self._last_cycle_ts = now
                    self._wake_event.set()

            item = self._watchlist[self._active_idx % len(self._watchlist)] if self._watchlist else {"symbol": "BTC-USD", "name": "Bitcoin"}
            sym = str(item["symbol"])
            label_name = str(item.get("name", sym))
            tf = self.timeframe
            show_chart = self.show_chart
            snap = self._cache.get((sym, tf))
            total_n = len(self._watchlist)
            cur_i = self._active_idx + 1

        if not show_chart:
            return self._render_price_only(width, height, sym, label_name, snap)
        if height > width:
            return self._render_portrait_chart(width, height, sym, label_name, snap, cur_i, total_n, tf)
        return self._render_landscape_chart(width, height, sym, label_name, snap, tf)

    # ------------------------------------------------------------------ Price-Only Mode
    def _render_price_only(
        self, w: int, h: int, sym: str, label_name: str, snap: Optional[MarketSnapshot]
    ) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 12, 20))
        draw = ImageDraw.Draw(img)
        is_portrait = h > w

        f_hdr = load_font(12 if not is_portrait else 11, bold=True, cjk=True)
        f_sym = load_font(10, bold=False)

        draw.rectangle([0, 0, w - 1, 18], fill=(22, 26, 42))
        title_str = (label_name if label_name and label_name != sym else sym)[: (11 if not is_portrait else 6)]
        draw.text((5, 2), title_str, font=f_hdr, fill=(235, 242, 255))
        if not is_portrait:
            sb = draw.textbbox((0, 0), sym[:10], font=f_sym)
            draw.text((w - (sb[2] - sb[0]) - 5, 4), sym[:10], font=f_sym, fill=(135, 165, 215))

        if snap is None:
            draw.text((8, h // 2 - 8), "Loading...", font=load_font(15, bold=True), fill=(150, 165, 195))
            return img
        if snap.error and snap.price <= 0:
            draw.text((8, h // 2 - 8), "取得失敗", font=load_font(13, bold=True, cjk=True), fill=(255, 95, 105))
            return img

        up_col, down_col = self._up_down_colors()
        diff = snap.price - snap.prev_close
        pct = (diff / snap.prev_close * 100.0) if snap.prev_close else 0.0
        trend_col = up_col if pct >= 0 else down_col
        arrow = "▲" if pct >= 0 else "▼"
        price_str = self._format_price(snap.price)

        if is_portrait:
            draw.text((5, 22), sym[:10], font=f_sym, fill=(135, 165, 215))
            p_size = 20 if len(price_str) <= 6 else (16 if len(price_str) <= 8 else 13)
            f_p = load_font(p_size, bold=True)
            pb = draw.textbbox((0, 0), price_str, font=f_p)
            draw.text(((w - (pb[2] - pb[0])) // 2, 54), price_str, font=f_p, fill=(255, 255, 255))

            pct_str = f"{arrow} {'+' if pct >= 0 else ''}{pct:.2f}%"
            f_pct = load_font(13, bold=True)
            cb = draw.textbbox((0, 0), pct_str, font=f_pct)
            draw.rounded_rectangle([6, 92, w - 7, 118], radius=6, fill=(22, 28, 44), outline=trend_col, width=1)
            draw.text(((w - (cb[2] - cb[0])) // 2, 97), pct_str, font=f_pct, fill=trend_col)

            diff_str = f"{'+' if diff >= 0 else ''}{self._format_price(abs(diff))}"
            db = draw.textbbox((0, 0), diff_str, font=load_font(11, bold=False))
            draw.text(((w - (db[2] - db[0])) // 2, 128), diff_str, font=load_font(11, bold=False), fill=(170, 185, 210))
            return img

        # Landscape oversized price
        p_size = 28 if len(price_str) <= 7 else (23 if len(price_str) <= 9 else 19)
        f_p = load_font(p_size, bold=True)
        draw.text((6, 20), price_str, font=f_p, fill=(255, 255, 255))

        pct_str = f"{arrow} {'+' if pct >= 0 else ''}{pct:.2f}%"
        diff_str = f"({'+' if diff >= 0 else '-'}{self._format_price(abs(diff))})"
        f_pct = load_font(14, bold=True)
        draw.rounded_rectangle([5, 54, w - 6, h - 5], radius=6, fill=(20, 26, 42), outline=trend_col, width=1)
        draw.text((10, 56), pct_str, font=f_pct, fill=trend_col)
        db = draw.textbbox((0, 0), diff_str, font=load_font(11, bold=False))
        draw.text((w - (db[2] - db[0]) - 10, 58), diff_str, font=load_font(11, bold=False), fill=(190, 202, 225))
        return img

    # ------------------------------------------------------------------ Chart Modes
    def _render_landscape_chart(
        self, w: int, h: int, sym: str, label_name: str, snap: Optional[MarketSnapshot], tf: str
    ) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 12, 20))
        draw = ImageDraw.Draw(img)

        f_hdr = load_font(11, bold=True, cjk=True)
        f_pct = load_font(11, bold=True)
        f_price = load_font(17, bold=True)
        f_tiny = load_font(9, bold=False)

        draw.rectangle([0, 0, w - 1, 15], fill=(20, 24, 38))
        title_str = (label_name if label_name and label_name != sym else sym)[:9]
        draw.text((4, 1), title_str, font=f_hdr, fill=(235, 242, 255))

        if snap is None:
            draw.text((6, 28), f"{sym} [{tf}]", font=f_hdr, fill=(140, 180, 255))
            draw.text((6, 46), "Loading...", font=f_price, fill=(150, 165, 195))
            return img

        if snap.error and not snap.candles:
            draw.text((6, 24), sym, font=f_hdr, fill=(255, 195, 120))
            draw.text((6, 42), "報價取得失敗", font=load_font(12, bold=True, cjk=True), fill=(255, 95, 105))
            return img

        up_col, down_col = self._up_down_colors()
        pct = ((snap.price - snap.prev_close) / snap.prev_close * 100.0) if snap.prev_close else 0.0
        trend_col = up_col if pct >= 0 else down_col
        pct_str = f"{'+' if pct >= 0 else ''}{pct:.2f}%"
        pb = draw.textbbox((0, 0), pct_str, font=f_pct)
        draw.text((w - (pb[2] - pb[0]) - 4, 1), pct_str, font=f_pct, fill=trend_col)

        draw.text((4, 16), self._format_price(snap.price), font=f_price, fill=(255, 255, 255))
        draw.line([(4, 37), (w - 4, 37)], fill=(35, 42, 60), width=1)

        hi_all, lo_all = self._draw_candles(draw, snap.candles, 4, 40, w - 4, h - 4, up_col, down_col)
        # Timeframe badge + H/L
        tf_badge = snap.actual_tf_label
        draw.text((w - 48, 17), f"[{tf_badge}]", font=f_tiny, fill=(130, 195, 255))
        if snap.candles:
            draw.text((w - 48, 27), f"H:{self._format_price(hi_all)}"[:9], font=f_tiny, fill=(135, 150, 178))
        return img

    def _render_portrait_chart(
        self,
        w: int,
        h: int,
        sym: str,
        label_name: str,
        snap: Optional[MarketSnapshot],
        cur_i: int,
        total_n: int,
        tf: str,
    ) -> Image.Image:
        img = Image.new("RGB", (w, h), (10, 12, 20))
        draw = ImageDraw.Draw(img)

        f_hdr = load_font(11, bold=True, cjk=True)
        f_sym = load_font(10, bold=False)
        f_price = load_font(16, bold=True)
        f_pct = load_font(12, bold=True)

        draw.rectangle([0, 0, w - 1, 18], fill=(20, 24, 38))
        title_str = (label_name if label_name and label_name != sym else sym)[:6]
        draw.text((4, 2), title_str, font=f_hdr, fill=(235, 242, 255))
        tf_s = snap.actual_tf_label if snap else tf
        ib = draw.textbbox((0, 0), tf_s, font=f_sym)
        draw.text((w - (ib[2] - ib[0]) - 4, 4), tf_s, font=f_sym, fill=(130, 195, 255))

        draw.text((4, 21), sym[:11], font=f_sym, fill=(140, 180, 255))

        if snap is None:
            draw.text((6, 65), "Loading...", font=f_hdr, fill=(150, 165, 195))
            return img
        if snap.error and not snap.candles:
            draw.text((6, 65), "取得失敗", font=f_hdr, fill=(255, 95, 105))
            return img

        up_col, down_col = self._up_down_colors()
        pct = ((snap.price - snap.prev_close) / snap.prev_close * 100.0) if snap.prev_close else 0.0
        trend_col = up_col if pct >= 0 else down_col
        pct_str = f"{'+' if pct >= 0 else ''}{pct:.2f}%"

        draw.text((4, 35), self._format_price(snap.price), font=f_price, fill=(255, 255, 255))
        draw.text((4, 56), pct_str, font=f_pct, fill=trend_col)
        draw.line([(4, 74), (w - 4, 74)], fill=(35, 42, 60), width=1)
        self._draw_candles(draw, snap.candles[-16:], 4, 78, w - 4, h - 6, up_col, down_col)
        return img
