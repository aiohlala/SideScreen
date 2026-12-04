"""Shared media import utilities (GIF & MP4/MOV/WebM -> uncropped original-aspect GIF)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageOps, ImageSequence

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}
GIF_EXTS = {".gif", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"}


def find_ffmpeg(data_dir: Optional[Path] = None) -> Optional[str]:
    """Locate ffmpeg executable in SideScreenData/, next to exe, system PATH, or imageio_ffmpeg."""
    exe_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    candidates: List[Path] = []
    if data_dir is not None:
        candidates.append(data_dir / exe_name)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "SideScreenData" / exe_name)
        candidates.append(exe_dir / exe_name)
    else:
        root_dir = Path(__file__).resolve().parent
        candidates.append(root_dir / "data" / exe_name)
        candidates.append(root_dir / "dist" / "SideScreenData" / exe_name)

    for c in candidates:
        if c.exists():
            return str(c)

    found = shutil.which("ffmpeg")
    if found:
        return found

    try:
        import imageio_ffmpeg  # Optional dev/macOS fallback

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def import_animated_media(
    src_path: str | Path,
    dest_dir: Path,
    data_dir: Optional[Path] = None,
    max_frames: int = 80,
    max_seconds: int = 10,
    target_fps: int = 8,
    max_dim: int = 240,
) -> Path:
    """Import a GIF or video preserving original aspect ratio (NEVER pre-cropped).

    Cropping vs full-frame display (cover / contain) is decided dynamically at render time.
    """
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(str(src))

    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = src.stem[:36]
    dst = dest_dir / f"{stem}.gif"
    idx = 1
    while dst.exists():
        dst = dest_dir / f"{stem}_{idx}.gif"
        idx += 1

    ext = src.suffix.lower()
    if ext in VIDEO_EXTS:
        ffmpeg = find_ffmpeg(data_dir)
        if not ffmpeg:
            raise RuntimeError(
                "找不到影片轉檔工具 ffmpeg，請安裝 ffmpeg（macOS 可用 brew install ffmpeg 或安裝 imageio-ffmpeg）。"
            )
        # Preserve original aspect ratio (scale down to fit within max_dim x max_dim, zero cropping)
        vf = (
            f"fps={target_fps},"
            f"scale='min({max_dim},iw)':'min({max_dim},ih)':force_original_aspect_ratio=decrease,"
            "split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(src),
            "-t",
            str(max_seconds),
            "-vf",
            vf,
            str(dst),
        ]
        creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
            timeout=90,
        )
        if proc.returncode != 0 or not dst.exists():
            err_msg = proc.stderr.decode("utf-8", "ignore")[-160:]
            raise RuntimeError(f"影片轉檔失敗：{err_msg or '未知錯誤'}")
        return dst

    if ext in GIF_EXTS:
        frames: List[Image.Image] = []
        with Image.open(src) as im:
            raw_frames = [f.convert("RGB") for f in ImageSequence.Iterator(im)]
            duration_ms = int(im.info.get("duration", 110) or 110)
        step = max(1, len(raw_frames) // max_frames) if len(raw_frames) > max_frames else 1
        for f in raw_frames[::step][:max_frames]:
            copy_f = f.copy()
            copy_f.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            frames.append(copy_f)
        if not frames:
            raise ValueError("無法讀取動圖影格")
        duration_ms = max(70, min(250, duration_ms * step))
        frames[0].save(
            dst,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            optimize=True,
        )
        return dst

    with Image.open(src) as im:
        out = ImageOps.exif_transpose(im).convert("RGB")
        out.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out.save(dst, format="GIF")
    return dst
