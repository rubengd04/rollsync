"""Punto de entrada de RollSync (`python -m rollsync`) usando pywebview (WebView2)."""

from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path

import webview

from rollsync.config import load_config
from rollsync.web_api import RollSyncApi

_MUTEX_NAME = "Global\\RollSyncSingleInstanceMutex"
_ERROR_ALREADY_EXISTS = 183
_SW_RESTORE = 9


def _acquire_single_instance_mutex():
    """Adquiere un mutex Win32 para evitar dos ventanas abiertas a la vez."""
    if os.name != "nt":
        return object(), False
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    already_exists = kernel32.GetLastError() == _ERROR_ALREADY_EXISTS
    return handle, already_exists


def _focus_existing_window() -> None:
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, "RollSync")
    if hwnd:
        user32.ShowWindow(hwnd, _SW_RESTORE)
        user32.SetForegroundWindow(hwnd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RollSync - Gestor de SD de cámara")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Activar herramientas de desarrollo de WebView2.",
    )
    args = parser.parse_args(argv)

    mutex_handle, already_running = _acquire_single_instance_mutex()
    if already_running:
        _focus_existing_window()
        return 0

    try:
        config = load_config()
        api = RollSyncApi(config=config)
        index_html = Path(__file__).resolve().parent / "web_ui" / "index.html"

        window = webview.create_window(
            "RollSync",
            url=index_html.as_uri(),
            js_api=api,
            width=1080,
            height=740,
            min_size=(880, 580),
            background_color="#0e1015",
            text_select=False,
        )
        api.attach_window(window)
        webview.start(gui="edgechromium", debug=args.debug)
        return 0
    finally:
        if os.name == "nt" and mutex_handle:
            ctypes.windll.kernel32.CloseHandle(mutex_handle)


if __name__ == "__main__":
    raise SystemExit(main())
