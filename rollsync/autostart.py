"""Gestión del inicio automático con Windows (registro HKCU)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "RollSync"


def _build_launch_command() -> str:
    project_root = Path(__file__).resolve().parent.parent
    vbs_launcher = project_root / "scripts" / "launch_rollsync.vbs"
    if vbs_launcher.exists():
        return f'wscript.exe "{vbs_launcher}" --minimized'
    python_exe = Path(sys.executable)
    return f'"{python_exe}" -m rollsync --minimized'


def set_windows_autostart(enabled: bool) -> bool:
    """Activa o desactiva el arranque automático de RollSync en Windows."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, _build_launch_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
