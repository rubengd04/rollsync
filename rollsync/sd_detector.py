"""Detección de tarjetas SD de cámara en Windows mediante Win32 API."""

from __future__ import annotations

import ctypes
import os
import string
from pathlib import Path

from rollsync.models import DriveInfo

DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3

# Constantes WM_DEVICECHANGE usadas en la Ronda 4 (bandeja del sistema)
WM_DEVICECHANGE = 0x0219
DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_VOLUME = 0x00000002


def _get_drive_type(root: str) -> int:
    if os.name != "nt":
        return 0
    return int(ctypes.windll.kernel32.GetDriveTypeW(root))


def _get_volume_info(root: str) -> tuple[str, str]:
    """Devuelve (etiqueta, sistema_de_archivos) para una unidad Windows."""
    if os.name != "nt":
        return "", ""
    volume_name_buf = ctypes.create_unicode_buffer(261)
    fs_name_buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(
        root,
        volume_name_buf,
        len(volume_name_buf),
        None,
        None,
        None,
        fs_name_buf,
        len(fs_name_buf),
    )
    if not ok:
        return "", ""
    return volume_name_buf.value.strip(), fs_name_buf.value.strip()


def _get_disk_space(root: str) -> tuple[int, int]:
    """Devuelve (total_bytes, free_bytes)."""
    if os.name != "nt":
        return 0, 0
    free_bytes_available = ctypes.c_ulonglong(0)
    total_bytes = ctypes.c_ulonglong(0)
    total_free_bytes = ctypes.c_ulonglong(0)
    ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        root,
        ctypes.byref(free_bytes_available),
        ctypes.byref(total_bytes),
        ctypes.byref(total_free_bytes),
    )
    if not ok:
        return 0, 0
    return int(total_bytes.value), int(total_free_bytes.value)


def _list_logical_drive_letters() -> list[str]:
    if os.name != "nt":
        return []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    drives: list[str] = []
    for idx, letter in enumerate(string.ascii_uppercase):
        if bitmask & (1 << idx):
            drives.append(f"{letter}:\\")
    return drives


def inspect_drive(root: str, preferred_label: str = "SDCAMARA") -> DriveInfo | None:
    """Inspecciona una unidad y determina si es la SD de la cámara."""
    normalized = root if root.endswith("\\") else f"{root}\\"
    root_path = Path(normalized)
    if not root_path.exists():
        return None

    label, filesystem = _get_volume_info(normalized)
    total_bytes, free_bytes = _get_disk_space(normalized)
    has_dcim = (root_path / "DCIM").is_dir()
    has_mp_root = (root_path / "MP_ROOT").is_dir()

    label_match = bool(preferred_label) and label.casefold() == preferred_label.casefold()
    is_camera_sd = label_match or (has_dcim and has_mp_root) or has_dcim

    return DriveInfo(
        letter=normalized,
        label=label,
        filesystem=filesystem,
        total_bytes=total_bytes,
        free_bytes=free_bytes,
        is_camera_sd=is_camera_sd,
        has_dcim=has_dcim,
        has_mp_root=has_mp_root,
    )


def list_removable_drives(preferred_label: str = "SDCAMARA") -> list[DriveInfo]:
    """Lista todas las unidades extraíbles conectadas (incluyendo lectores SD)."""
    results: list[DriveInfo] = []
    for letter in _list_logical_drive_letters():
        if _get_drive_type(letter) != DRIVE_REMOVABLE:
            continue
        info = inspect_drive(letter, preferred_label=preferred_label)
        if info is not None:
            results.append(info)
    return results


def find_camera_sd(preferred_label: str = "SDCAMARA") -> DriveInfo | None:
    """Busca la tarjeta SD de la cámara priorizando coincidencia exacta de etiqueta."""
    drives = list_removable_drives(preferred_label=preferred_label)
    if not drives:
        return None

    if preferred_label:
        for d in drives:
            if d.label.casefold() == preferred_label.casefold():
                return d

    for d in drives:
        if d.has_dcim and d.has_mp_root:
            return d

    for d in drives:
        if d.has_dcim:
            return d

    return None


def drive_letters_from_unitmask(unitmask: int) -> list[str]:
    """Convierte la máscara de bits DEV_BROADCAST_VOLUME.dbcv_unitmask a letras."""
    letters: list[str] = []
    for idx, ch in enumerate(string.ascii_uppercase):
        if unitmask & (1 << idx):
            letters.append(f"{ch}:\\")
    return letters
