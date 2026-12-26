"""Pestaña de ajustes persistentes de RollSync."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rollsync.autostart import set_windows_autostart
from rollsync.config import AppConfig, save_config
from rollsync.models import ImageOutputFormat, VideoOutputFormat, VideoQualityPreset
from rollsync.utils import find_media_binary


class SettingsView(QWidget):
    """Panel de configuración de rutas, compresión, bandeja y compartir."""

    config_saved = Signal(object)  # AppConfig

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(14)

        # --- General ---
        layout.addWidget(self._section_label("General y organización"))
        gen_panel = self._panel()
        gen_form = QFormLayout(gen_panel)
        gen_form.setSpacing(10)

        dest_row = QHBoxLayout()
        self.edit_dest = QLineEdit(self.config.destination_root)
        btn_dest = QPushButton("Elegir…")
        btn_dest.clicked.connect(self._browse_dest)
        dest_row.addWidget(self.edit_dest, stretch=1)
        dest_row.addWidget(btn_dest)
        gen_form.addRow("Carpeta destino por defecto:", dest_row)

        self.edit_sd_label = QLineEdit(self.config.sd_volume_label)
        gen_form.addRow("Etiqueta de la SD de cámara:", self.edit_sd_label)

        self.spin_cutoff = QSpinBox()
        self.spin_cutoff.setRange(0, 12)
        self.spin_cutoff.setSuffix(" h")
        self.spin_cutoff.setValue(self.config.cutoff_hour)
        gen_form.addRow("Corte de madrugada:", self.spin_cutoff)

        self.chk_clear_sd = QCheckBox("Vaciar la SD tras verificar la copia por defecto")
        self.chk_clear_sd.setChecked(self.config.clear_sd_after_transfer)
        gen_form.addRow("", self.chk_clear_sd)

        layout.addWidget(gen_panel)

        # --- Compresión y formatos ---
        layout.addWidget(self._section_label("Compresión y conversión (resolución original)"))
        media_panel = self._panel()
        media_form = QFormLayout(media_panel)
        media_form.setSpacing(10)

        self.cmb_img_fmt = QComboBox()
        for fmt, label in (
            (ImageOutputFormat.JPEG, "JPG optimizado (recomendado)"),
            (ImageOutputFormat.WEBP, "WebP"),
            (ImageOutputFormat.PNG, "PNG"),
            (ImageOutputFormat.ORIGINAL, "Sin recomprimir (copia directa)"),
        ):
            self.cmb_img_fmt.addItem(label, fmt.value)
        self._select_combo_data(self.cmb_img_fmt, self.config.image_format)
        media_form.addRow("Formato de salida fotos:", self.cmb_img_fmt)

        self.spin_jpg_q = QSpinBox()
        self.spin_jpg_q.setRange(30, 100)
        self.spin_jpg_q.setValue(self.config.jpeg_quality)
        media_form.addRow("Calidad JPEG:", self.spin_jpg_q)

        self.spin_webp_q = QSpinBox()
        self.spin_webp_q.setRange(30, 100)
        self.spin_webp_q.setValue(self.config.webp_quality)
        media_form.addRow("Calidad WebP:", self.spin_webp_q)

        self.cmb_vid_fmt = QComboBox()
        for fmt, label in (
            (VideoOutputFormat.MP4_H264, "MP4 universal (H.264 + AAC)"),
            (VideoOutputFormat.MOV_H264, "MOV (H.264 + AAC)"),
            (VideoOutputFormat.MKV_H264, "MKV (H.264 + AAC)"),
            (VideoOutputFormat.WEBM_VP9, "WebM (VP9 + Opus)"),
            (VideoOutputFormat.ORIGINAL, "Sin recomprimir (copia directa)"),
        ):
            self.cmb_vid_fmt.addItem(label, fmt.value)
        self._select_combo_data(self.cmb_vid_fmt, self.config.video_format)
        media_form.addRow("Formato de salida vídeos:", self.cmb_vid_fmt)

        self.cmb_vid_preset = QComboBox()
        for preset in VideoQualityPreset:
            self.cmb_vid_preset.addItem(preset.label, preset.value)
        self._select_combo_data(self.cmb_vid_preset, self.config.video_preset)
        media_form.addRow("Calidad / compresión vídeo:", self.cmb_vid_preset)

        ffmpeg_found = find_media_binary("ffmpeg", self.config.ffmpeg_path)
        self.edit_ffmpeg = QLineEdit(self.config.ffmpeg_path)
        self.edit_ffmpeg.setPlaceholderText(ffmpeg_found or "No detectado — indica la ruta a ffmpeg.exe")
        media_form.addRow("Ruta FFmpeg (opcional):", self.edit_ffmpeg)

        layout.addWidget(media_panel)

        # --- Detección automática y sistema ---
        layout.addWidget(self._section_label("Sistema y bandeja"))
        sys_panel = self._panel()
        sys_layout = QVBoxLayout(sys_panel)
        sys_layout.setSpacing(8)

        self.chk_auto_open = QCheckBox("Abrir ventana automáticamente al insertar la SD")
        self.chk_auto_open.setChecked(self.config.auto_open_on_sd_insert)
        self.chk_tray = QCheckBox("Minimizar a la bandeja del sistema al cerrar la ventana")
        self.chk_tray.setChecked(self.config.minimize_to_tray_on_close)
        self.chk_autostart = QCheckBox("Iniciar RollSync minimizado al arrancar Windows")
        self.chk_autostart.setChecked(self.config.start_with_windows)

        sys_layout.addWidget(self.chk_auto_open)
        sys_layout.addWidget(self.chk_tray)
        sys_layout.addWidget(self.chk_autostart)
        layout.addWidget(sys_panel)

        # --- Compartir (Fase 2) ---
        layout.addWidget(self._section_label("Compartir carpeta (Google Drive API y correo)"))
        share_panel = self._panel()
        share_form = QFormLayout(share_panel)
        share_form.setSpacing(10)

        self.edit_drive_root = QLineEdit(self.config.share.drive_root_marker)
        share_form.addRow("Raíz de Google Drive local:", self.edit_drive_root)

        cred_row = QHBoxLayout()
        self.edit_creds = QLineEdit(self.config.share.credentials_file)
        self.edit_creds.setPlaceholderText("Archivo credentials.json de OAuth2 (Google Cloud)")
        btn_creds = QPushButton("Elegir…")
        btn_creds.clicked.connect(self._browse_credentials)
        cred_row.addWidget(self.edit_creds, stretch=1)
        cred_row.addWidget(btn_creds)
        share_form.addRow("Credenciales Drive API:", cred_row)

        self.edit_smtp_host = QLineEdit(self.config.share.smtp_host)
        share_form.addRow("Servidor SMTP:", self.edit_smtp_host)

        self.spin_smtp_port = QSpinBox()
        self.spin_smtp_port.setRange(1, 65535)
        self.spin_smtp_port.setValue(self.config.share.smtp_port)
        share_form.addRow("Puerto SMTP:", self.spin_smtp_port)

        self.edit_smtp_user = QLineEdit(self.config.share.smtp_user)
        self.edit_smtp_user.setPlaceholderText("tu.correo@gmail.com")
        share_form.addRow("Correo remitente:", self.edit_smtp_user)

        self.edit_smtp_pass = QLineEdit(self.config.share.smtp_password)
        self.edit_smtp_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_smtp_pass.setPlaceholderText("Contraseña de aplicación (16 caracteres)")
        share_form.addRow("Contraseña de aplicación:", self.edit_smtp_pass)

        self.edit_recipient = QLineEdit(self.config.share.recipient_email)
        self.edit_recipient.setPlaceholderText("Opcional (por defecto, el mismo correo remitente)")
        share_form.addRow("Correo destinatario:", self.edit_recipient)

        layout.addWidget(share_panel)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_save = QPushButton("Guardar ajustes")
        btn_save.setObjectName("PrimaryButton")
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_save)
        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("SectionTitle")
        return lbl

    def _panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("SubPanel")
        return panel

    def _select_combo_data(self, combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _browse_dest(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Seleccionar carpeta destino", self.edit_dest.text() or str(Path.home())
        )
        if folder:
            self.edit_dest.setText(folder)

    def _browse_credentials(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar credentials.json", str(Path.home()), "JSON (*.json);;Todos (*.*)"
        )
        if file_path:
            self.edit_creds.setText(file_path)

    def _save(self) -> None:
        self.config.destination_root = self.edit_dest.text().strip()
        self.config.sd_volume_label = self.edit_sd_label.text().strip()
        self.config.cutoff_hour = self.spin_cutoff.value()
        self.config.clear_sd_after_transfer = self.chk_clear_sd.isChecked()

        self.config.image_format = self.cmb_img_fmt.currentData()
        self.config.jpeg_quality = self.spin_jpg_q.value()
        self.config.webp_quality = self.spin_webp_q.value()
        self.config.video_format = self.cmb_vid_fmt.currentData()
        self.config.video_preset = self.cmb_vid_preset.currentData()
        self.config.ffmpeg_path = self.edit_ffmpeg.text().strip()

        self.config.auto_open_on_sd_insert = self.chk_auto_open.isChecked()
        self.config.minimize_to_tray_on_close = self.chk_tray.isChecked()
        self.config.start_with_windows = self.chk_autostart.isChecked()

        self.config.share.drive_root_marker = self.edit_drive_root.text().strip()
        self.config.share.credentials_file = self.edit_creds.text().strip()
        self.config.share.smtp_host = self.edit_smtp_host.text().strip()
        self.config.share.smtp_port = self.spin_smtp_port.value()
        self.config.share.smtp_user = self.edit_smtp_user.text().strip()
        self.config.share.smtp_password = self.edit_smtp_pass.text()
        self.config.share.recipient_email = self.edit_recipient.text().strip()

        save_config(self.config)
        set_windows_autostart(self.config.start_with_windows)

        self.config_saved.emit(self.config)
        QMessageBox.information(self, "Ajustes guardados", "La configuración se ha guardado correctamente.")
