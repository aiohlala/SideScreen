"""Persistent configuration and media directory manager for SideScreen."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict


def get_app_data_dir() -> Path:
    """Return writable persistent data directory (env override, next to exe, or AppData fallback)."""
    env_dir = os.environ.get("SIDESCREEN_DATA_DIR")
    if env_dir:
        p = Path(env_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidate = exe_dir / "SideScreenData"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            test_file = candidate / ".write_test"
            test_file.write_text("ok", encoding="utf-8")
            test_file.unlink(missing_ok=True)
            return candidate
        except OSError:
            if sys.platform == "darwin":
                fallback = Path.home() / "Library" / "Application Support" / "SideScreen"
            else:
                fallback = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SideScreen"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback
    else:
        data_dir = Path(__file__).resolve().parent / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir


DEFAULT_CONFIG: Dict[str, Any] = {
    "port": "COM14",
    "rotate_deg": 180,
    "active_mode": "system",
    "auto_rotate": False,
    "rotate_interval_s": 10.0,
    "touch_enabled": True,
    "low_power_mode": True,
    "clock_theme": "cyberpunk",
    "ambient_source": "sakura",
    "ambient_auto_play": False,
    "ambient_interval_s": 15.0,
    "ambient_fit": "cover",
    "ambient_selected": ["sakura", "night_warm", "night_breath"],
    "album_auto_play": True,
    "album_interval_s": 5.0,
    "album_fit": "cover",
    "album_selected": [],
    "tw_colors": True,
    "market_show_chart": True,
    "market_timeframe": "15m",
    "market_cycle": True,
    "market_cycle_s": 12.0,
    "active_symbol_idx": 0,
    "watchlist": [
        {"symbol": "BTC-USD", "name": "Bitcoin", "selected": True},
        {"symbol": "0050.TW", "name": "元大台灣50", "selected": True},
        {"symbol": "8136.T", "name": "三麗鷗", "selected": True},
        {"symbol": "NVDA", "name": "NVIDIA", "selected": True},
    ],
    "notice_header": "NOTICE",
    "notice_message": "SideScreen Ready!\n輕觸右側感應區可切換畫面",
    "alarms": [],
}


class ConfigStore:
    """Loads and saves SideScreen settings + manages album/ambient asset folders."""

    def __init__(self) -> None:
        self.data_dir = get_app_data_dir()
        self.album_dir = self.data_dir / "album"
        self.ambient_dir = self.data_dir / "ambient"
        self.config_path = self.data_dir / "config.json"

        self.album_dir.mkdir(parents=True, exist_ok=True)
        self.ambient_dir.mkdir(parents=True, exist_ok=True)
        self.data: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        merged = json.loads(json.dumps(DEFAULT_CONFIG))
        if self.config_path.exists():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    merged.update(loaded)
            except Exception:
                pass
        return merged

    def save(self) -> None:
        try:
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.config_path)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any, autosave: bool = True) -> None:
        self.data[key] = value
        if autosave:
            self.save()
