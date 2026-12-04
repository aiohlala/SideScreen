"""Scheduled alarm manager with flashing visual alert for SideScreen."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw

from widgets.base import load_font, wrap_text

try:
    import winsound
except ImportError:
    winsound = None  # type: ignore[assignment]


def _play_alert_sound() -> None:
    """Play a non-blocking system alert sound on Windows or macOS."""
    if winsound is not None:
        try:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass
        return
    if sys.platform == "darwin":
        try:
            sound_path = "/System/Library/Sounds/Glass.aiff"
            if os.path.exists(sound_path):
                subprocess.run(
                    ["afplay", sound_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
            else:
                subprocess.run(
                    ["osascript", "-e", "beep"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
        except Exception:
            pass


class AlarmManager:
    """Manages scheduled alarms and renders a flashing screen overlay when triggered."""

    AUTO_DISMISS_SECONDS = 60.0

    def __init__(self, initial_alarms: Optional[List[Dict[str, Any]]] = None) -> None:
        self._lock = threading.Lock()
        self._alarms: List[Dict[str, Any]] = [dict(a) for a in (initial_alarms or [])]
        self._active_alarm: Optional[Dict[str, Any]] = None
        self._triggered_at: float = 0.0
        self._last_fired_key: Dict[str, str] = {}
        self._last_beep_ts: float = 0.0
        self._blink_phase: int = 0

    def list_alarms(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(a) for a in self._alarms]

    def add_alarm(self, time_hhmm: str, text: str, repeat: bool = True) -> Dict[str, Any]:
        # Validate HH:MM
        parts = time_hhmm.strip().split(":")
        if len(parts) != 2:
            raise ValueError("時間格式須為 HH:MM（例如 14:30）")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("時間範圍須為 00:00 ~ 23:59")
        norm_time = f"{hh:02d}:{mm:02d}"
        item = {
            "id": uuid.uuid4().hex[:8],
            "time": norm_time,
            "text": (text.strip() or "時間到！"),
            "enabled": True,
            "repeat": bool(repeat),
        }
        with self._lock:
            self._alarms.append(item)
            self._alarms.sort(key=lambda x: x["time"])
        return dict(item)

    def delete_alarm(self, alarm_id: str) -> None:
        with self._lock:
            self._alarms = [a for a in self._alarms if a["id"] != alarm_id]

    def toggle_alarm(self, alarm_id: str) -> None:
        with self._lock:
            for a in self._alarms:
                if a["id"] == alarm_id:
                    a["enabled"] = not a.get("enabled", True)
                    break

    def trigger_test(self, text: str = "鬧鐘閃爍測試提醒！") -> None:
        with self._lock:
            self._active_alarm = {
                "id": "test",
                "time": datetime.now().strftime("%H:%M"),
                "text": text.strip() or "鬧鐘閃爍測試提醒！",
            }
            self._triggered_at = time.monotonic()
            self._last_beep_ts = 0.0

    def dismiss(self) -> bool:
        with self._lock:
            was_active = self._active_alarm is not None
            self._active_alarm = None
            return was_active

    @property
    def is_ringing(self) -> bool:
        with self._lock:
            return self._active_alarm is not None

    @property
    def active_alarm(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self._active_alarm) if self._active_alarm else None

    def check_schedule(self) -> bool:
        """Check if any alarm should trigger or auto-dismiss. Returns True if ringing."""
        now_dt = datetime.now()
        hhmm = now_dt.strftime("%H:%M")
        minute_key = now_dt.strftime("%Y-%m-%d %H:%M")
        now_mono = time.monotonic()

        should_beep = False
        with self._lock:
            if self._active_alarm is not None:
                if (now_mono - self._triggered_at) >= self.AUTO_DISMISS_SECONDS:
                    self._active_alarm = None
                    return False
                if (now_mono - self._last_beep_ts) >= 2.2:
                    self._last_beep_ts = now_mono
                    should_beep = True
            else:
                for a in self._alarms:
                    if not a.get("enabled", True):
                        continue
                    if a.get("time") == hhmm and self._last_fired_key.get(a["id"]) != minute_key:
                        self._last_fired_key[a["id"]] = minute_key
                        self._active_alarm = dict(a)
                        self._triggered_at = now_mono
                        self._last_beep_ts = now_mono
                        should_beep = True
                        if not a.get("repeat", True):
                            a["enabled"] = False
                        break

        if should_beep:
            try:
                threading.Thread(
                    target=_play_alert_sound,
                    daemon=True,
                ).start()
            except Exception:
                pass

        return self.is_ringing

    def render_alert(self, width: int = 160, height: int = 80) -> Image.Image:
        """Render high-contrast flashing alert image (Landscape & Portrait)."""
        with self._lock:
            alarm = dict(self._active_alarm) if self._active_alarm else {"time": "00:00", "text": "ALARM"}
            self._blink_phase = (self._blink_phase + 1) % 2
            flash_on = self._blink_phase == 0

        bg = (255, 76, 108) if flash_on else (18, 22, 40)
        border = (255, 240, 120) if flash_on else (255, 92, 122)
        title_col = (255, 255, 255) if flash_on else (255, 220, 95)
        body_col = (255, 250, 235) if flash_on else (245, 248, 255)

        img = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([2, 2, width - 3, height - 3], radius=8, outline=border, width=3)

        is_portrait = height > width
        f_time = load_font(18 if not is_portrait else 20, bold=True)
        f_body = load_font(14 if not is_portrait else 13, bold=True, cjk=True)
        f_hint = load_font(9, bold=False, cjk=True)

        hdr = f"⏰ {alarm['time']}" if not is_portrait else alarm["time"]
        hb = draw.textbbox((0, 0), hdr, font=f_time)
        draw.text(((width - (hb[2] - hb[0])) // 2, 6 if not is_portrait else 14), hdr, font=f_time, fill=title_col)

        lines = wrap_text(draw, alarm.get("text", "時間到！"), f_body, width - 16)
        y = 30 if not is_portrait else 48
        for line in lines[: (4 if is_portrait else 2)]:
            lb = draw.textbbox((0, 0), line, font=f_body)
            draw.text(((width - (lb[2] - lb[0])) // 2, y), line, font=f_body, fill=body_col)
            y += 19

        hint = "觸控關閉" if is_portrait else "輕觸感應區關閉提醒"
        hint_b = draw.textbbox((0, 0), hint, font=f_hint)
        draw.text(((width - (hint_b[2] - hint_b[0])) // 2, height - 15), hint, font=f_hint, fill=border)
        return img
