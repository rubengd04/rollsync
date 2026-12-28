"""Gestión del inicio automático y tarea de detección SD en Windows."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "RollSync"
SD_TASK_NAME = "RollSync-SD-Watcher"


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _build_launch_command() -> str:
    vbs_launcher = _project_root() / "scripts" / "launch_rollsync.vbs"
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


def is_sd_watcher_registered() -> bool:
    """Comprueba si la tarea programada 'RollSync-SD-Watcher' existe en Windows."""
    if os.name != "nt":
        return False
    try:
        proc = subprocess.run(
            ["schtasks", "/Query", "/TN", SD_TASK_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _run_ps_script(script_name: str) -> tuple[bool, str]:
    if os.name != "nt":
        return False, "Solo disponible en Windows."
    script_path = _project_root() / "scripts" / script_name
    if not script_path.is_file():
        return False, f"No se encontró el script {script_path}"
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy", "Bypass",
                "-File", str(script_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        output = (proc.stdout or proc.stderr or "").strip()
        return proc.returncode == 0, output
    except Exception as exc:
        return False, str(exc)


def register_sd_watcher_task() -> tuple[bool, str]:
    """Registra la tarea programada de Windows para abrir RollSync al insertar la SD."""
    return _run_ps_script("register_sd_task.ps1")


def unregister_sd_watcher_task() -> tuple[bool, str]:
    """Elimina la tarea programada de Windows."""
    return _run_ps_script("unregister_sd_task.ps1")
