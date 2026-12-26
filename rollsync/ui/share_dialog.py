"""Diálogo para compartir una carpeta de Google Drive por enlace, correo o WhatsApp."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from rollsync.config import AppConfig
from rollsync.sharing.gdrive_api import make_folder_public_and_get_link
from rollsync.sharing.notifier import (
    build_share_message,
    open_whatsapp_share,
    send_link_by_email,
)


class ShareDialog(QDialog):
    """Permite hacer pública una carpeta de Drive y enviar su enlace."""

    def __init__(self, config: AppConfig, initial_folder: str = "", parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Compartir carpeta de Google Drive")
        self.setMinimumWidth(520)
        self._last_link = ""
        self._build_ui(initial_folder)

    def _build_ui(self, initial_folder: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        lbl = QLabel(
            "Elige una carpeta dentro de tu Google Drive para activarle acceso público "
            "(cualquier persona con el enlace) y enviarte el link."
        )
        lbl.setWordWrap(True)
        lbl.setObjectName("MutedText")
        layout.addWidget(lbl)

        folder_row = QHBoxLayout()
        self.edit_folder = QLineEdit(initial_folder or self.config.destination_root)
        btn_browse = QPushButton("Elegir…")
        btn_browse.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.edit_folder, stretch=1)
        folder_row.addWidget(btn_browse)
        layout.addLayout(folder_row)

        btn_generate = QPushButton("1. Hacer pública y obtener enlace")
        btn_generate.setObjectName("PrimaryButton")
        btn_generate.clicked.connect(self._generate_link)
        layout.addWidget(btn_generate)

        self.edit_link = QLineEdit()
        self.edit_link.setReadOnly(True)
        self.edit_link.setPlaceholderText("Aquí aparecerá el enlace público de Google Drive…")
        layout.addWidget(self.edit_link)

        actions_row = QHBoxLayout()
        self.btn_copy = QPushButton("Copiar enlace")
        self.btn_copy.setEnabled(False)
        self.btn_copy.clicked.connect(self._copy_link)

        self.btn_email = QPushButton("Enviar por correo")
        self.btn_email.setEnabled(False)
        self.btn_email.clicked.connect(self._send_email)

        self.btn_wa = QPushButton("Abrir en WhatsApp")
        self.btn_wa.setEnabled(False)
        self.btn_wa.clicked.connect(self._open_whatsapp)

        actions_row.addWidget(self.btn_copy)
        actions_row.addWidget(self.btn_email)
        actions_row.addWidget(self.btn_wa)
        layout.addLayout(actions_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        layout.addWidget(self.lbl_status)

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Seleccionar carpeta en Google Drive", self.edit_folder.text() or str(Path.home())
        )
        if folder:
            self.edit_folder.setText(folder)

    def _generate_link(self) -> None:
        folder_text = self.edit_folder.text().strip()
        if not folder_text:
            return
        self.lbl_status.setText("Conectando con Google Drive API…")
        QApplication.processEvents()
        try:
            link = make_folder_public_and_get_link(Path(folder_text), self.config.share)
            self._last_link = link
            self.edit_link.setText(link)
            self.btn_copy.setEnabled(True)
            self.btn_email.setEnabled(True)
            self.btn_wa.setEnabled(True)
            self.lbl_status.setText("Enlace público listo.")
        except Exception as exc:
            self.lbl_status.setText("")
            QMessageBox.warning(self, "No se pudo obtener el enlace", str(exc))

    def _copy_link(self) -> None:
        if not self._last_link:
            return
        folder_name = Path(self.edit_folder.text().strip()).name
        QApplication.clipboard().setText(build_share_message(folder_name, self._last_link))
        self.lbl_status.setText("Mensaje y enlace copiados al portapapeles.")

    def _send_email(self) -> None:
        if not self._last_link:
            return
        folder_name = Path(self.edit_folder.text().strip()).name
        try:
            send_link_by_email(folder_name, self._last_link, self.config.share)
            self.lbl_status.setText("Correo enviado correctamente.")
        except Exception as exc:
            QMessageBox.warning(self, "Error enviando correo", str(exc))

    def _open_whatsapp(self) -> None:
        if not self._last_link:
            return
        folder_name = Path(self.edit_folder.text().strip()).name
        open_whatsapp_share(folder_name, self._last_link)
