"""Escaneo de tarjetas SD/carpetas y extracción precisa de fechas de captura."""

from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image

from rollsync.models import MediaFile, MediaType, ScanResult
from rollsync.utils import default_worker_counts, find_media_binary, read_mp4_mvhd_info

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mts", ".m4v", ".mkv", ".webm", ".3gp"}
IGNORED_EXTENSIONS = {".thm"}
SKIP_DIR_NAMES = {"AVF_INFO", "System Volume Information", "$RECYCLE.BIN", ".Spotlight-V100", ".Trashes"}

# Etiquetas EXIF estándar para fecha de captura
_EXIF_DATE_ORIGINAL = 36867  # DateTimeOriginal
_EXIF_DATE_DIGITIZED = 36868 # DateTimeDigitized
_EXIF_DATETIME = 306         # DateTime


def parse_exif_datetime(raw: str | bytes | None) -> datetime | None:
    """Parsea una fecha EXIF 'YYYY:MM:DD HH:MM:SS'."""
    if not raw:
        return None
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8", errors="ignore")
        except Exception:
            return None
    text = str(raw).strip().rstrip("\x00")
    if not text or text.startswith("0000:00:00"):
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def parse_video_creation_time(raw: str | None) -> datetime | None:
    """Parsea creation_time de vídeos Sony/MP4 tratándolo como hora local.

    Las cámaras Sony Cyber-shot escriben la hora local de cámara en el tag
    `creation_time` con sufijo `Z` (ej. '2026-10-31T21:39:08.000000Z').
    Convertir de UTC a hora local desplazaría mal el día en noches de fiesta,
    por lo que se conserva la hora nominal sin offset de zona horaria.
    """
    if not raw:
        return None
    text = raw.strip()
    if not text or text.startswith("0000-00-00"):
        return None
    # Quitar 'Z' o offset final si existe para preservar la hora grabada por la cámara
    if text.endswith("Z"):
        text = text[:-1]
    elif "+" in text[10:]:
        text = text.split("+", 1)[0]
    text = text.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def extract_image_capture_date(path: Path) -> tuple[datetime, str]:
    """Obtiene la fecha real de una imagen (EXIF -> mtime)."""
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if exif:
                # Sub-IFD Exif (0x8769) suele contener DateTimeOriginal y DateTimeDigitized
                exif_ifd = {}
                try:
                    exif_ifd = exif.get_ifd(0x8769) or {}
                except Exception:
                    exif_ifd = {}

                for tag in (_EXIF_DATE_ORIGINAL, _EXIF_DATE_DIGITIZED):
                    dt = parse_exif_datetime(exif_ifd.get(tag) or exif.get(tag))
                    if dt is not None:
                        return dt, "exif"

                dt = parse_exif_datetime(exif.get(_EXIF_DATETIME))
                if dt is not None:
                    return dt, "exif"
    except Exception:
        pass

    return datetime.fromtimestamp(path.stat().st_mtime), "mtime"


def extract_video_capture_date(path: Path, ffprobe_path: str = "") -> tuple[datetime, str]:
    """Obtiene la fecha real de un vídeo (mvhd rápido -> ffprobe -> mtime)."""
    if path.suffix.lower() in {".mp4", ".m4v", ".mov"}:
        mvhd_dt, _ = read_mp4_mvhd_info(path)
        if mvhd_dt is not None:
            return mvhd_dt, "mvhd"

    ffprobe = find_media_binary("ffprobe", ffprobe_path)
    if ffprobe:
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-print_format", "json",
                    "-show_entries", "format_tags=creation_time",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=creationflags,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                raw = data.get("format", {}).get("tags", {}).get("creation_time")
                dt = parse_video_creation_time(raw)
                if dt is not None:
                    return dt, "ffprobe"
        except Exception:
            pass

    return datetime.fromtimestamp(path.stat().st_mtime), "mtime"


def _iter_scan_roots(source_root: Path) -> list[Path]:
    """Si es una SD de cámara, escanea DCIM y MP_ROOT; si no, la carpeta raíz."""
    dcim = source_root / "DCIM"
    mp_root = source_root / "MP_ROOT"
    if dcim.is_dir() or mp_root.is_dir():
        roots = []
        if dcim.is_dir():
            roots.append(dcim)
        if mp_root.is_dir():
            roots.append(mp_root)
        return roots
    return [source_root]


def scan_media_source(
    source_root: Path | str,
    ffprobe_path: str = "",
    recursive: bool = True,
) -> ScanResult:
    """Escanea una SD de cámara o una carpeta de medios."""
    root = Path(source_root)
    result = ScanResult(source_root=root)

    if not root.exists():
        result.errors.append(f"La ruta no existe: {root}")
        return result

    scan_roots = _iter_scan_roots(root)
    seen: set[Path] = set()
    candidates: list[tuple[Path, MediaType, str]] = []

    for scan_dir in scan_roots:
        if recursive:
            walker = os.walk(scan_dir)
        else:
            try:
                entries = list(os.scandir(scan_dir))
                files_only = [e.name for e in entries if e.is_file()]
                walker = iter([(str(scan_dir), [], files_only)])
            except OSError as exc:
                result.errors.append(f"No se pudo leer {scan_dir}: {exc}")
                continue

        for dirpath, dirnames, filenames in walker:
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES]
            base = Path(dirpath)
            for fname in filenames:
                fpath = base / fname
                if fpath in seen:
                    continue
                seen.add(fpath)

                ext = fpath.suffix.lower()
                if ext in IGNORED_EXTENSIONS:
                    result.thm_files.append(fpath)
                    continue

                if ext in IMAGE_EXTENSIONS:
                    candidates.append((fpath, MediaType.IMAGE, ext))
                elif ext in VIDEO_EXTENSIONS:
                    candidates.append((fpath, MediaType.VIDEO, ext))

    def _inspect_candidate(item: tuple[Path, MediaType, str]) -> tuple[MediaFile | None, str | None]:
        fpath, media_type, ext = item
        try:
            size_bytes = fpath.stat().st_size
        except OSError as exc:
            return None, f"Error leyendo {fpath.name}: {exc}"

        if media_type == MediaType.IMAGE:
            captured_at, source = extract_image_capture_date(fpath)
        else:
            captured_at, source = extract_video_capture_date(fpath, ffprobe_path=ffprobe_path)

        return (
            MediaFile(
                path=fpath,
                media_type=media_type,
                size_bytes=size_bytes,
                captured_at=captured_at,
                extension=ext,
                date_source=source,
            ),
            None,
        )

    if len(candidates) > 1:
        max_workers, _ = default_worker_counts()
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for media_file, err in pool.map(_inspect_candidate, candidates):
                if err:
                    result.errors.append(err)
                elif media_file is not None:
                    result.media_files.append(media_file)
    elif len(candidates) == 1:
        media_file, err = _inspect_candidate(candidates[0])
        if err:
            result.errors.append(err)
        elif media_file is not None:
            result.media_files.append(media_file)

    result.media_files.sort(key=lambda m: (m.captured_at, m.name.lower()))
    result.thm_files.sort()
    return result
