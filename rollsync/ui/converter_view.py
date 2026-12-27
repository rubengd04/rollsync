"""Pestaña de compresión y conversión directa dentro de carpetas seleccionadas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rollsync.config import AppConfig
from rollsync.models import (
    CompressionSettings,
    ImageOutputFormat,
    TransferSummary,
    VideoOutputFormat,
    VideoQualityPreset,
)
from rollsync.scanner import scan_media_source
from rollsync.ui.workers import InPlaceCompressWorker
from rollsync.utils import format_bytes


class ConverterView(QWidget):
    """Permite elegir una o varias carpetas y comprimir sus medios dentro de ellas mismas."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._folders: list[Path] = []
        self._worker: InPlaceCompressWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        title = QLabel("Comprimir carpetas")
        title.setObjectName("SectionTitle")
        subtitle = QLabel(
            "Selecciona una o varias carpetas desde el explorador de archivos. "
            "Sus fotos y vídeos se comprimirán y convertirán directamente dentro de las mismas carpetas, "
            "manteniendo la resolución original."
        )
        subtitle.setObjectName("MutedText")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Botones de selección de carpetas
        btn_row = QHBoxLayout()
        self.btn_add_folder = QPushButton("Añadir carpeta…")
        self.btn_add_folder.setObjectName("PrimaryButton")
        self.btn_add_folder.clicked.connect(self._browse_folder)

        self.btn_remove = QPushButton("Quitar seleccionada")
        self.btn_remove.setEnabled(False)
        self.btn_remove.clicked.connect(self._remove_selected)

        self.btn_clear = QPushButton("Vaciar lista")
        self.btn_clear.setEnabled(False)
        self.btn_clear.clicked.connect(self._clear_list)

        btn_row.addWidget(self.btn_add_folder)
        btn_row.addWidget(self.btn_remove)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # Lista de carpetas elegidas
        self.list_widget = QListWidget()
        self.list_widget.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self.list_widget, stretch=1)

        # Opciones de compresión / formato
        opts_panel = QFrame()
        opts_panel.setObjectName("SubPanel")
        form = QFormLayout(opts_panel)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(10)

        img_row = QHBoxLayout()
        self.cmb_img_fmt = QComboBox()
        for fmt, label in (
            (ImageOutputFormat.JPEG, "JPG optimizado"),
            (ImageOutputFormat.WEBP, "WebP"),
            (ImageOutputFormat.PNG, "PNG"),
            (ImageOutputFormat.ORIGINAL, "Sin recomprimir"),
        ):
            self.cmb_img_fmt.addItem(label, fmt.value)
        self._select_combo_data(self.cmb_img_fmt, self.config.image_format)
        img_row.addWidget(self.cmb_img_fmt)

        img_row.addSpacing(14)
        img_row.addWidget(QLabel("Calidad JPG:"))
        self.spin_jpg_q = QSpinBox()
        self.spin_jpg_q.setRange(30, 100)
        self.spin_jpg_q.setValue(self.config.jpeg_quality)
        img_row.addWidget(self.spin_jpg_q)
        img_row.addStretch()
        form.addRow("Fotos:", img_row)

        vid_row = QHBoxLayout()
        self.cmb_vid_fmt = QComboBox()
        for fmt, label in (
            (VideoOutputFormat.MP4_H264, "MP4 universal (H.264 + AAC)"),
            (VideoOutputFormat.MOV_H264, "MOV (H.264 + AAC)"),
            (VideoOutputFormat.MKV_H264, "MKV (H.264 + AAC)"),
            (VideoOutputFormat.WEBM_VP9, "WebM (VP9 + Opus)"),
            (VideoOutputFormat.ORIGINAL, "Sin recomprimir"),
        ):
            self.cmb_vid_fmt.addItem(label, fmt.value)
        self._select_combo_data(self.cmb_vid_fmt, self.config.video_format)
        vid_row.addWidget(self.cmb_vid_fmt)

        vid_row.addSpacing(14)
        self.cmb_vid_preset = QComboBox()
        for preset in VideoQualityPreset:
            self.cmb_vid_preset.addItem(preset.label, preset.value)
        self._select_combo_data(self.cmb_vid_preset, self.config.video_preset)
        vid_row.addWidget(self.cmb_vid_preset)
        vid_row.addStretch()
        form.addRow("Vídeos:", vid_row)

        layout.addWidget(opts_panel)

        # Panel de progreso (visible al comprimir)
        self.progress_panel = QFrame()
        self.progress_panel.setObjectName("SubPanel")
        p_layout = QVBoxLayout(self.progress_panel)
        p_layout.setContentsMargins(14, 10, 14, 10)
        p_layout.setSpacing(6)

        p_top = QHBoxLayout()
        self.lbl_progress_file = QLabel("Preparando…")
        self.lbl_progress_count = QLabel("0 / 0")
        self.lbl_progress_count.setObjectName("MutedText")
        p_top.addWidget(self.lbl_progress_file, stretch=1)
        p_top.addWidget(self.lbl_progress_count)
        p_layout.addLayout(p_top)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        p_layout.addWidget(self.progress_bar)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(110)
        p_layout.addWidget(self.log_box)
        self.progress_panel.setVisible(False)
        layout.addWidget(self.progress_panel)

        # Barra inferior
        bottom = QHBoxLayout()
        self.lbl_status = QLabel("No hay carpetas seleccionadas.")
        self.lbl_status.setObjectName("MutedText")
        bottom.addWidget(self.lbl_status, stretch=1)

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setObjectName("DangerButton")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_compress)
        bottom.addWidget(self.btn_cancel)

        self.btn_compress = QPushButton("Comprimir carpetas")
        self.btn_compress.setObjectName("PrimaryButton")
        self.btn_compress.setEnabled(False)
        self.btn_compress.clicked.connect(self._start_compress)
        bottom.addWidget(self.btn_compress)

        layout.addLayout(bottom)

    def _select_combo_data(self, combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _browse_folder(self) -> None:
        start_dir = str(self._folders[-1].parent) if self._folders else (
            self.config.destination_root if Path(self.config.destination_root).exists() else str(Path.home())
        )
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta para comprimir", start_dir)
        if not folder:
            return
        self.add_folder(Path(folder))

    def add_folder(self, folder: Path) -> None:
        if not folder.is_dir():
            return
        resolved = folder.resolve()
        if any(f.resolve() == resolved for f in self._folders):
            return

        scan = scan_media_source(folder, ffprobe_path=self.config.ffprobe_path, recursive=True)
        info = f"{folder}  —  {scan.image_count} fotos, {scan.video_count} vídeos ({format_bytes(scan.total_size_bytes)})"
        self._folders.append(folder)
        self.list_widget.addItem(QListWidgetItem(info))
        self._update_buttons()

    def _remove_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
            del self._folders[row]
            self._update_buttons()

    def _clear_list(self) -> None:
        self._folders.clear()
        self.list_widget.clear()
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_items = len(self._folders) > 0
        running = self._worker is not None and self._worker.isRunning()
        self.btn_compress.setEnabled(has_items and not running)
        self.btn_clear.setEnabled(has_items and not running)
        self.btn_remove.setEnabled(self.list_widget.currentRow() >= 0 and not running)
        self.btn_add_folder.setEnabled(not running)

        if has_items:
            self.lbl_status.setText(f"{len(self._folders)} carpeta(s) seleccionada(s).")
        else:
            self.lbl_status.setText("No hay carpetas seleccionadas.")

    def _start_compress(self) -> None:
        if not self._folders:
            return

        reply = QMessageBox.question(
            self,
            "Confirmar compresión en las mismas carpetas",
            f"Se comprimirán y convertirán los archivos dentro de {len(self._folders)} carpeta(s), "
            "reemplazando cada original solo tras verificar la nueva versión.\n\n"
            "¿Quieres continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        settings = CompressionSettings(
            image_format=ImageOutputFormat(self.cmb_img_fmt.currentData()),
            jpeg_quality=self.spin_jpg_q.value(),
            webp_quality=self.config.webp_quality,
            video_format=VideoOutputFormat(self.cmb_vid_fmt.currentData()),
            video_preset=VideoQualityPreset(self.cmb_vid_preset.currentData()),
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path,
        )

        self.progress_panel.setVisible(True)
        self.log_box.clear()
        self.progress_bar.setValue(0)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)

        self._worker = InPlaceCompressWorker(
            self._folders,
            settings,
            ffprobe_path=self.config.ffprobe_path,
            parent=self,
        )
        self._worker.progress_changed.connect(self._on_progress)
        self._worker.log_message.connect(self.log_box.appendPlainText)
        self._worker.finished_compress.connect(self._on_finished)
        self._update_buttons()
        self._worker.start()

    def _cancel_compress(self) -> None:
        if self._worker and self._worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self._worker.cancel()

    def _on_progress(self, idx: int, total: int, name: str, frac: float) -> None:
        self.lbl_progress_file.setText(f"Comprimiendo: {name}")
        self.lbl_progress_count.setText(f"{idx} / {total}")
        self.progress_bar.setValue(int((((idx - 1) + frac) / max(1, total)) * 1000))

    def _on_finished(self, summary: TransferSummary) -> None:
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self._update_buttons()

        if summary.cancelled:
            self.lbl_progress_file.setText("Compresión cancelada.")
            QMessageBox.information(self, "Cancelado", "Compresión cancelada.")
            return

        self.progress_bar.setValue(1000)
        saved = format_bytes(max(0, summary.saved_bytes))
        self.lbl_progress_file.setText(
            f"Hecho: {summary.processed_count} archivo(s) · Ahorrado {saved} ({summary.saved_percent:.1f}%)"
        )
        self.lbl_status.setText(
            f"Completado: {summary.processed_count} comprimidos · {summary.error_count} errores · Ahorrado {saved}"
        )
        QMessageBox.information(
            self,
            "Compresión completada",
            f"Archivos comprimidos: {summary.processed_count}\n"
            f"Errores: {summary.error_count}\n\n"
            f"Peso original: {format_bytes(summary.total_original_bytes)}\n"
            f"Peso final: {format_bytes(summary.total_output_bytes)}\n"
            f"Espacio ahorrado: {saved} ({summary.saved_percent:.1f}%)",
        )
