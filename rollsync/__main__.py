"""Punto de entrada de RollSync (`python -m rollsync`)."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from rollsync.config import load_config
from rollsync.ui.main_window import MainWindow
from rollsync.ui.theme import APP_STYLESHEET

_INSTANCE_SERVER_NAME = "RollSyncSingleInstanceSocket"


def _notify_existing_instance() -> bool:
    """Devuelve True si ya había una instancia abierta y se le envió señal de foco."""
    socket = QLocalSocket()
    socket.connectToServer(_INSTANCE_SERVER_NAME)
    if socket.waitForConnected(250):
        socket.write(b"SHOW")
        socket.flush()
        socket.waitForBytesWritten(250)
        socket.disconnectFromServer()
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RollSync - Gestor de SD de cámara")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Iniciar minimizado en la bandeja del sistema.",
    )
    args = parser.parse_args(argv)

    config = load_config()
    app = QApplication(sys.argv)
    app.setApplicationName("RollSync")
    app.setQuitOnLastWindowClosed(not config.minimize_to_tray_on_close)
    app.setStyleSheet(APP_STYLESHEET)

    if _notify_existing_instance():
        return 0

    QLocalServer.removeServer(_INSTANCE_SERVER_NAME)
    server = QLocalServer()
    server.listen(_INSTANCE_SERVER_NAME)

    window = MainWindow(config=config)

    def _on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(lambda: (window.restore_and_focus(), conn.close()))

    server.newConnection.connect(_on_new_connection)

    if not args.minimized:
        window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
