"""Pestaña de ajustes persistentes de RollSync organizada por apartados."""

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
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rollsync.autostart import (
    is_sd_watcher_registered,
    register_sd_watcher_task,
    set_windows_autostart,
    unregister_sd_watcher_task,
)
from rollsync.config import AppConfig, save_config
from rollsync.models import ImageOutputFormat, VideoOutputFormat, VideoQualityPreset
from rollsync.utils import find_media_binary


class SettingsView(QWidget):
    """Panel de configuración dividido en apartados: General, Compresión, Sistema y Compartir."""

    config_saved = Signal(object)  # AppConfig

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 12, 18, 16)
        root.setSpacing(12)

        self.sub_tabs = QTabWidget()
        self.sub_tabs.addTab(self._build_general_tab(), "General")
        self.sub_tabs.addTab(self._build_compression_tab(), "Compresión")
        self.sub_tabs.addTab(self._build_system_tab(), "Sistema")
        self.sub_tabs.addTab(self._build_share_tab(), "Compartir")
        root.addWidget(self.sub_tabs, stretch=1)

        footer = QHBoxLayout()
        note = QLabel("Los cambios se guardan en %APPDATA%\\RollSync\\config.json y se aplican al instante.")
        note.setObjectName("MutedText")
        footer.addWidget(note, stretch=1)

        btn_save = QPushButton("Guardar ajustes")
        btn_save.setObjectName("PrimaryButton")
        btn_save.clicked.connect(self._save)
        footer.addWidget(btn_save)
        root.addLayout(footer)

    def _wrap_panel(self, panel: QFrame, title: str, subtitle: str) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(4, 14, 4, 8)
        page_layout.setSpacing(10)

        lbl_title = QLabel(title)
        lbl_title.setObjectName("SectionTitle")
        lbl_sub = QLabel(subtitle)
        lbl_sub.setObjectName("MutedText")
        lbl_sub.setWordWrap(True)

        page_layout.addWidget(lbl_title)
        page_layout.addWidget(lbl_sub)
        page_layout.addWidget(panel)
        page_layout.addStretch()
        return page

    def _panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("SubPanel")
        return panel

    def _build_general_tab(self) -> QWidget:
        panel = self._panel()
        form = QFormLayout(panel)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)

        dest_row = QHBoxLayout()
        self.edit_dest = QLineEdit(self.config.destination_root)
        btn_dest = QPushButton("Elegir…")
        btn_dest.clicked.connect(self._browse_dest)
        dest_row.addWidget(self.edit_dest, stretch=1)
        dest_row.addWidget(btn_dest)
        form.addRow("Carpeta destino por defecto:", dest_row)

        self.edit_sd_label = QLineEdit(self.config.sd_volume_label)
        form.addRow("Etiqueta de la SD de cámara:", self.edit_sd_label)

        self.spin_cutoff = QSpinBox()
        self.spin_cutoff.setRange(0, 12)
        self.spin_cutoff.setSuffix(" h")
        self.spin_cutoff.setValue(self.config.cutoff_hour)
        self.spin_cutoff.setToolTip(
            "Las fotos tomadas antes de esta hora se agrupan con la noche/día anterior (0 h desactiva el corte)."
        )
        form.addRow("Corte de madrugada:", self.spin_cutoff)

        self.chk_clear_sd = QCheckBox("Vaciar la SD automáticamente tras verificar la copia")
        self.chk_clear_sd.setChecked(self.config.clear_sd_after_transfer)
        form.addRow("", self.chk_clear_sd)

        self.chk_skip_existing = QCheckBox("Omitir archivos ya existentes en la carpeta de destino")
        self.chk_skip_existing.setChecked(self.config.skip_existing_files)
        form.addRow("", self.chk_skip_existing)

        return self._wrap_panel(
            panel,
            "Organización y transferencia",
            "Controla la carpeta destino, el corte horario de fiestas y la limpieza automática de la tarjeta SD.",
        )

    def _build_compression_tab(self) -> QWidget:
        panel = self._panel()
        form = QFormLayout(panel)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)

        self.chk_auto_compress = QCheckBox(
            "Comprimir y convertir automáticamente al mover fotos y vídeos desde la SD"
        )
        self.chk_auto_compress.setChecked(self.config.auto_compress_on_import)
        self.chk_auto_compress.toggled.connect(self._update_compression_enabled)
        form.addRow("", self.chk_auto_compress)

        self.cmb_img_fmt = QComboBox()
        for fmt, label in (
            (ImageOutputFormat.JPEG, "JPG optimizado (recomendado)"),
            (ImageOutputFormat.WEBP, "WebP"),
            (ImageOutputFormat.PNG, "PNG"),
            (ImageOutputFormat.ORIGINAL, "Sin recomprimir (copia directa)"),
        ):
            self.cmb_img_fmt.addItem(label, fmt.value)
        self._select_combo_data(self.cmb_img_fmt, self.config.image_format)
        form.addRow("Formato de salida fotos:", self.cmb_img_fmt)

        self.spin_jpg_q = QSpinBox()
        self.spin_jpg_q.setRange(30, 100)
        self.spin_jpg_q.setValue(self.config.jpeg_quality)
        form.addRow("Calidad JPEG:", self.spin_jpg_q)

        self.spin_webp_q = QSpinBox()
        self.spin_webp_q.setRange(30, 100)
        self.spin_webp_q.setValue(self.config.webp_quality)
        form.addRow("Calidad WebP:", self.spin_webp_q)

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
        form.addRow("Formato de salida vídeos:", self.cmb_vid_fmt)

        self.cmb_vid_preset = QComboBox()
        for preset in VideoQualityPreset:
            self.cmb_vid_preset.addItem(preset.label, preset.value)
        self._select_combo_data(self.cmb_vid_preset, self.config.video_preset)
        form.addRow("Calidad / compresión vídeo:", self.cmb_vid_preset)

        ffmpeg_found = find_media_binary("ffmpeg", self.config.ffmpeg_path)
        self.edit_ffmpeg = QLineEdit(self.config.ffmpeg_path)
        self.edit_ffmpeg.setPlaceholderText(ffmpeg_found or "No detectado — indica la ruta a ffmpeg.exe")
        form.addRow("Ruta FFmpeg (opcional):", self.edit_ffmpeg)

        self._update_compression_enabled(self.config.auto_compress_on_import)

        return self._wrap_panel(
            panel,
            "Compresión y conversión automática",
            "Se aplica directamente al importar desde la SD manteniendo siempre la resolución original y los metadatos EXIF.",
        )

    def _build_system_tab(self) -> QWidget:
        panel = self._panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Opción recomendada: Task Scheduler (0 MB en reposo)
        task_title = QLabel("Detección automática mediante Windows (recomendado — 0 MB en memoria)")
        task_title.setStyleSheet("font-weight: 600;")
        layout.addWidget(task_title)

        task_desc = QLabel(
            "Registra una tarea en el Programador de tareas de Windows que se dispara solo "
            "cuando insertas una unidad extraíble: si detecta la SD de tu cámara, abre RollSync; "
            "cuando cierras la ventana, RollSync se cierra por completo."
        )
        task_desc.setObjectName("MutedText")
        task_desc.setWordWrap(True)
        layout.addWidget(task_desc)

        task_row = QHBoxLayout()
        self.lbl_task_status = QLabel()
        task_row.addWidget(self.lbl_task_status)
        task_row.addStretch()

        self.btn_install_task = QPushButton("Activar detección automática")
        self.btn_install_task.setObjectName("PrimaryButton")
        self.btn_install_task.clicked.connect(self._install_sd_task)
        task_row.addWidget(self.btn_install_task)

        self.btn_remove_task = QPushButton("Desactivar")
        self.btn_remove_task.clicked.connect(self._remove_sd_task)
        task_row.addWidget(self.btn_remove_task)
        layout.addLayout(task_row)

        self._refresh_task_status()

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #262b36;")
        layout.addWidget(sep)

        tray_title = QLabel("Modo opcional en segundo plano (bandeja del sistema)")
        tray_title.setStyleSheet("font-weight: 600;")
        layout.addWidget(tray_title)

        self.chk_tray = QCheckBox(
            "Mantener activo en la bandeja del sistema al cerrar la ventana (ocupa RAM en segundo plano)"
        )
        self.chk_tray.setChecked(self.config.minimize_to_tray_on_close)
        self.chk_auto_open = QCheckBox(
            "Traer ventana al frente al insertar la SD (solo si RollSync está abierto o en bandeja)"
        )
        self.chk_auto_open.setChecked(self.config.auto_open_on_sd_insert)
        self.chk_autostart = QCheckBox("Iniciar RollSync minimizado al arrancar Windows")
        self.chk_autostart.setChecked(self.config.start_with_windows)

        layout.addWidget(self.chk_tray)
        layout.addWidget(self.chk_auto_open)
        layout.addWidget(self.chk_autostart)

        return self._wrap_panel(
            panel,
            "Sistema y detección automática",
            "Por defecto RollSync se cierra del todo al pulsar la X. Usa la tarea de Windows para abrirlo solo al meter la SD.",
        )

    def _refresh_task_status(self) -> None:
        registered = is_sd_watcher_registered()
        if registered:
            self.lbl_task_status.setText("● Tarea de Windows activa")
            self.lbl_task_status.setObjectName("BadgeOk")
            self.btn_install_task.setText("Reinstalar tarea")
            self.btn_remove_task.setEnabled(True)
        else:
            self.lbl_task_status.setText("Tarea no activada")
            self.lbl_task_status.setObjectName("BadgeNeutral")
            self.btn_install_task.setText("Activar detección automática")
            self.btn_remove_task.setEnabled(False)
        self.lbl_task_status.style().unpolish(self.lbl_task_status)
        self.lbl_task_status.style().polish(self.lbl_task_status)

    def _install_sd_task(self) -> None:
        ok, msg = register_sd_watcher_task()
        self._refresh_task_status()
        if ok:
            QMessageBox.information(
                self,
                "Detección activada",
                "Tarea 'RollSync-SD-Watcher' registrada en el Programador de tareas de Windows.\n\n"
                "RollSync se abrirá automáticamente al insertar tu SD sin quedarse en memoria.",
            )
        else:
            QMessageBox.warning(self, "No se pudo registrar la tarea", msg)

    def _remove_sd_task(self) -> None:
        ok, msg = unregister_sd_watcher_task()
        self._refresh_task_status()
        if ok:
            QMessageBox.information(self, "Detección desactivada", msg or "Tarea eliminada.")
        else:
            QMessageBox.warning(self, "Error", msg)

    def _build_share_tab(self) -> QWidget:
        panel = self._panel()
        form = QFormLayout(panel)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)

        self.edit_drive_root = QLineEdit(self.config.share.drive_root_marker)
        form.addRow("Raíz de Google Drive local:", self.edit_drive_root)

        cred_row = QHBoxLayout()
        self.edit_creds = QLineEdit(self.config.share.credentials_file)
        self.edit_creds.setPlaceholderText("Archivo credentials.json de OAuth2 (Google Cloud)")
        btn_creds = QPushButton("Elegir…")
        btn_creds.clicked.connect(self._browse_credentials)
        cred_row.addWidget(self.edit_creds, stretch=1)
        cred_row.addWidget(btn_creds)
        form.addRow("Credenciales Drive API:", cred_row)

        self.edit_smtp_host = QLineEdit(self.config.share.smtp_host)
        form.addRow("Servidor SMTP:", self.edit_smtp_host)

        self.spin_smtp_port = QSpinBox()
        self.spin_smtp_port.setRange(1, 65535)
        self.spin_smtp_port.setValue(self.config.share.smtp_port)
        form.addRow("Puerto SMTP:", self.spin_smtp_port)

        self.edit_smtp_user = QLineEdit(self.config.share.smtp_user)
        self.edit_smtp_user.setPlaceholderText("tu.correo@gmail.com")
        form.addRow("Correo remitente:", self.edit_smtp_user)

        self.edit_smtp_pass = QLineEdit(self.config.share.smtp_password)
        self.edit_smtp_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_smtp_pass.setPlaceholderText("Contraseña de aplicación (16 caracteres)")
        form.addRow("Contraseña de aplicación:", self.edit_smtp_pass)

        self.edit_recipient = QLineEdit(self.config.share.recipient_email)
        self.edit_recipient.setPlaceholderText("Opcional (por defecto, el mismo correo remitente)")
        form.addRow("Correo destinatario:", self.edit_recipient)

        return self._wrap_panel(
            panel,
            "Compartir carpeta (Google Drive y correo)",
            "Configura las credenciales OAuth2 de Google Drive API y el envío de enlaces por correo SMTP.",
        )

    def _update_compression_enabled(self, enabled: bool) -> None:
        for widget in (
            self.cmb_img_fmt,
            self.spin_jpg_q,
            self.spin_webp_q,
            self.cmb_vid_fmt,
            self.cmb_vid_preset,
        ):
            widget.setEnabled(enabled)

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
        self.config.skip_existing_files = self.chk_skip_existing.isChecked()

        self.config.auto_compress_on_import = self.chk_auto_compress.isChecked()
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
