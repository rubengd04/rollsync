"""Utilidades compartidas: binarios FFmpeg/ffprobe, sanitización y formato."""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path

_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def find_media_binary(name: str, custom_path: str = "") -> str | None:
    """Localiza ffmpeg o ffprobe en ruta personalizada, PATH o instalación WinGet."""
    if custom_path:
        p = Path(custom_path)
        if p.is_file():
            return str(p)

    found = shutil.which(name)
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        winget_dir = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.is_dir():
            exe_name = f"{name}.exe" if os.name == "nt" and not name.endswith(".exe") else name
            for match in winget_dir.glob(f"*FFmpeg*/**/bin/{exe_name}"):
                if match.is_file():
                    return str(match)

    return None


def sanitize_folder_name(name: str) -> str:
    """Limpia un nombre de evento/carpeta para que sea válido en Windows y Drive."""
    cleaned = _INVALID_WIN_CHARS.sub(" ", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.rstrip(". ")
    if not cleaned:
        return ""
    if cleaned.upper() in _RESERVED_WIN_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def preserve_file_timestamp(target: Path, captured_at: datetime, source: Path | None = None) -> None:
    """Conserva la fecha de modificación en el archivo destino."""
    try:
        if source is not None and source.exists():
            stat = source.stat()
            os.utime(target, (stat.st_atime, stat.st_mtime))
            return
        ts = captured_at.timestamp()
        os.utime(target, (ts, ts))
    except OSError:
        pass


def format_bytes(num_bytes: int) -> str:
    """Formatea un tamaño en bytes de forma legible (ej. '12,4 MB')."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}".replace(".", ",")
        value /= 1024.0
    return f"{num_bytes} B"
