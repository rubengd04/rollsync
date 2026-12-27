"""Utilidades compartidas: binarios FFmpeg/ffprobe, lector rápido MP4, sanitización y formato."""

from __future__ import annotations

import os
import re
import shutil
import struct
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MP4_EPOCH = datetime(1904, 1, 1, 0, 0, 0)


@lru_cache(maxsize=16)
def find_media_binary(name: str, custom_path: str = "") -> str | None:
    """Localiza ffmpeg o ffprobe en ruta personalizada, PATH o instalación WinGet (cacheado)."""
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


def default_worker_counts() -> tuple[int, int]:
    """Devuelve (hilos_imagenes, hilos_videos) recomendados según la CPU."""
    cpus = os.cpu_count() or 4
    image_workers = min(6, max(2, cpus // 2))
    video_workers = 2 if cpus >= 4 else 1
    return image_workers, video_workers


def read_mp4_mvhd_info(path: Path) -> tuple[datetime | None, int]:
    """Lee creation_time y duration_us directamente del átomo `moov/mvhd` sin lanzar ffprobe.

    Salta bloques `mdat` con `seek()`, por lo que tarda <1 ms incluso en vídeos de 50+ MB.
    Devuelve `(captured_at_or_None, duration_us)`.
    """
    try:
        file_size = path.stat().st_size
        if file_size < 16:
            return None, 0

        with path.open("rb") as f:
            pos = 0
            moov_end = 0
            # Buscar caja top-level 'moov'
            while pos + 8 <= file_size:
                f.seek(pos)
                header = f.read(8)
                if len(header) < 8:
                    break
                size, box_type = struct.unpack(">I4s", header)
                header_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    header_len = 16
                elif size == 0:
                    size = file_size - pos

                if size < header_len:
                    break

                if box_type == b"moov":
                    moov_end = min(file_size, pos + size)
                    pos += header_len
                    break
                pos += size

            if moov_end == 0:
                return None, 0

            # Buscar sub-caja 'mvhd' dentro de 'moov'
            while pos + 8 <= moov_end:
                f.seek(pos)
                header = f.read(8)
                if len(header) < 8:
                    break
                size, box_type = struct.unpack(">I4s", header)
                header_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack(">Q", ext)[0]
                    header_len = 16
                elif size == 0:
                    size = moov_end - pos

                if size < header_len:
                    break

                if box_type == b"mvhd":
                    payload = f.read(min(32, size - header_len))
                    if len(payload) < 20:
                        return None, 0
                    version = payload[0]
                    if version == 0:
                        creation_secs, _mod_secs, timescale, duration = struct.unpack(
                            ">IIII", payload[4:20]
                        )
                    elif version == 1 and len(payload) >= 32:
                        creation_secs, _mod_secs, timescale, duration = struct.unpack(
                            ">QQIQ", payload[4:32]
                        )
                    else:
                        return None, 0

                    captured_at: datetime | None = None
                    if creation_secs > 0:
                        candidate = _MP4_EPOCH + timedelta(seconds=creation_secs)
                        if 1990 <= candidate.year <= 2100:
                            captured_at = candidate

                    duration_us = int((duration / timescale) * 1_000_000) if timescale > 0 and duration > 0 else 0
                    return captured_at, duration_us

                pos += size
    except Exception:
        return None, 0

    return None, 0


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
