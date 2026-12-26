"""Ventana principal de RollSync con bandeja del sistema y detección WM_DEVICECHANGE."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rollsync.config import AppConfig, load_config
from rollsync.sd_detector import (
    DBT_DEVICEARRIVAL,
    DBT_DEVICEREMOVECOMPLETE,
    DBT_DEVTYP_VOLUME,
    WM_DEVICECHANGE,
    drive_letters_from_unitmask,
    find_camera_sd,
    inspect_drive,
)
from rollsync.ui.converter_view import ConverterView
from rollsync.ui.import_view import ImportView
from rollsync.ui.settings_view import SettingsView
from rollsync.ui.share_dialog import ShareDialog
from rollsync.utils import format_bytes


class _DEV_BROADCAST_HDR(ctypes.Structure):
    _fields_ = [
        ("dbch_size", ctypes.c_uint32),
        ("dbch_devicetype", ctypes.c_uint32),
        ("dbch_reserved", ctypes.c_uint32),
    ]


class _DEV_BROADCAST_VOLUME(ctypes.Structure):
    _fields_ = [
        ("dbcv_size", ctypes.c_uint32),
        ("dbcv_devicetype", ctypes.c_uint32),
        ("dbcv_reserved", ctypes.c_uint32),
        ("dbcv_unitmask", ctypes.c_uint32),
        ("dbcv_flags", ctypes.c_uint16),
    ]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


def _create_app_icon() -> QIcon:
    """Genera un icono vectorial minimalista para la ventana y la bandeja."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#3b7bff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(6, 14, 52, 38, 10, 10)
    painter.drawRoundedRect(20, 8, 24, 10, 4, 4)
    painter.setBrush(QColor("#111318"))
    painter.drawEllipse(20, 21, 24, 24)
    painter.setBrush(QColor("#8ab4ff"))
    painter.drawEllipse(25, 26, 14, 14)
    painter.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    """Ventana principal de RollSync."""

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self.config = config or load_config()
        self._quitting = False
        self._current_sd_letter = ""

        self.setWindowTitle("RollSync")
        self.resize(1040, 720)
        self.setMinimumSize(860, 560)
        self.app_icon = _create_app_icon()
        self.setWindowIcon(self.app_icon)

        self._build_ui()
        self._setup_tray()

        # Comprobar si la SD ya está insertada al arrancar
        QTimer.singleShot(200, lambda: self.check_for_camera_sd(auto_popup=False))

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Cabecera
        header = QFrame()
        header.setObjectName("HeaderBar")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 12, 20, 12)
        h_layout.setSpacing(12)

        lbl_title = QLabel("RollSync")
        lbl_title.setObjectName("AppTitle")
        h_layout.addWidget(lbl_title)

        self.lbl_sd_badge = QLabel("SD no detectada")
        self.lbl_sd_badge.setObjectName("BadgeNeutral")
        h_layout.addWidget(self.lbl_sd_badge)
        h_layout.addStretch()

        btn_open_folder = QPushButton("Abrir carpeta…")
        btn_open_folder.clicked.connect(self._open_manual_folder)
        h_layout.addWidget(btn_open_folder)

        btn_share = QPushButton("Compartir Drive…")
        btn_share.clicked.connect(lambda: self.open_share_dialog(""))
        h_layout.addWidget(btn_share)

        root.addWidget(header)

        # Pestañas
        self.tabs = QTabWidget()
        self.import_view = ImportView(self.config)
        self.import_view.share_folder_requested.connect(self.open_share_dialog)
        self.import_view.open_settings_requested.connect(
            lambda: self.tabs.setCurrentWidget(self.settings_view)
        )
        self.converter_view = ConverterView(self.config)
        self.settings_view = SettingsView(self.config)
        self.settings_view.config_saved.connect(self._on_config_saved)

        self.tabs.addTab(self.import_view, "Importar SD")
        self.tabs.addTab(self.converter_view, "Conversor")
        self.tabs.addTab(self.settings_view, "Ajustes")
        root.addWidget(self.tabs, stretch=1)

        self.setCentralWidget(central)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip("RollSync — Vigilando tarjeta SD")

        menu = QMenu()
        act_open = QAction("Abrir RollSync", self)
        act_open.triggered.connect(self.restore_and_focus)
        act_scan = QAction("Escanear SD ahora", self)
        act_scan.triggered.connect(lambda: (self.restore_and_focus(), self.check_for_camera_sd(auto_popup=False)))
        act_quit = QAction("Salir", self)
        act_quit.triggered.connect(self._quit_app)

        menu.addAction(act_open)
        menu.addAction(act_scan)
        menu.addSeparator()
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        if self.config.minimize_to_tray_on_close:
            self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore_and_focus()

    def restore_and_focus(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._quitting = True
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.config.minimize_to_tray_on_close:
            event.ignore()
            self.hide()
            if not self.tray.isVisible():
                self.tray.show()
            self.tray.showMessage(
                "RollSync sigue activo",
                "Te avisaré automáticamente cuando conectes la tarjeta SD.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return
        self._quitting = True
        self.import_view._stop_thumbnails()
        self.tray.hide()
        event.accept()
        QApplication.quit()

    def _on_config_saved(self, config: AppConfig) -> None:
        self.config = config
        self.import_view.apply_config(config)
        self.converter_view.config = config
        app = QApplication.instance()
        if app is not None:
            app.setQuitOnLastWindowClosed(not config.minimize_to_tray_on_close)
        if config.minimize_to_tray_on_close:
            self.tray.show()
        else:
            self.tray.hide()

    def _open_manual_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta de fotos/vídeos", str(Path.home()))
        if folder:
            self.tabs.setCurrentWidget(self.import_view)
            self.lbl_sd_badge.setText(f"Carpeta: {Path(folder).name}")
            self.lbl_sd_badge.setObjectName("BadgeWarn")
            self.lbl_sd_badge.style().unpolish(self.lbl_sd_badge)
            self.lbl_sd_badge.style().polish(self.lbl_sd_badge)
            self.import_view.load_source(Path(folder))

    def open_share_dialog(self, folder_path: str = "") -> None:
        dlg = ShareDialog(self.config, initial_folder=folder_path, parent=self)
        dlg.exec()

    def check_for_camera_sd(self, auto_popup: bool = False) -> None:
        sd = find_camera_sd(preferred_label=self.config.sd_volume_label)
        if sd is None:
            self._current_sd_letter = ""
            self.lbl_sd_badge.setText("SD no detectada")
            self.lbl_sd_badge.setObjectName("BadgeNeutral")
            self.lbl_sd_badge.style().unpolish(self.lbl_sd_badge)
            self.lbl_sd_badge.style().polish(self.lbl_sd_badge)
            return

        self._current_sd_letter = sd.letter
        self.lbl_sd_badge.setText(
            f"● {sd.display_name} · {format_bytes(sd.used_bytes)} usados"
        )
        self.lbl_sd_badge.setObjectName("BadgeOk")
        self.lbl_sd_badge.style().unpolish(self.lbl_sd_badge)
        self.lbl_sd_badge.style().polish(self.lbl_sd_badge)

        self.tabs.setCurrentWidget(self.import_view)
        self.import_view.load_source(Path(sd.letter))

        if auto_popup and self.config.auto_open_on_sd_insert:
            self.restore_and_focus()

    def nativeEvent(self, eventType, message):  # noqa: N802
        """Intercepta WM_DEVICECHANGE en Windows para detectar inserción/extracción de SD."""
        if os.name == "nt" and eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == WM_DEVICECHANGE and msg.lParam:
                    hdr = _DEV_BROADCAST_HDR.from_address(msg.lParam)
                    if hdr.dbch_devicetype == DBT_DEVTYP_VOLUME:
                        vol = _DEV_BROADCAST_VOLUME.from_address(msg.lParam)
                        letters = drive_letters_from_unitmask(vol.dbcv_unitmask)
                        if msg.wParam == DBT_DEVICEARRIVAL:
                            for letter in letters:
                                info = inspect_drive(letter, preferred_label=self.config.sd_volume_label)
                                if info and info.is_camera_sd:
                                    QTimer.singleShot(
                                        400, lambda: self.check_for_camera_sd(auto_popup=True)
                                    )
                                    break
                        elif msg.wParam == DBT_DEVICEREMOVECOMPLETE:
                            if self._current_sd_letter in letters:
                                QTimer.singleShot(
                                    100, lambda: self.check_for_camera_sd(auto_popup=False)
                                )
            except Exception:
                pass
        return super().nativeEvent(eventType, message)
