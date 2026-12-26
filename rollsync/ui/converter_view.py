"""Pestaña de conversor/compresor independiente con soporte drag-and-drop."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rollsync.config import AppConfig
from rollsync.models import (
    CompressionSettings,
    EventGroup,
    ImageOutputFormat,
    PlannedFolder,
    TransferSummary,
    VideoOutputFormat,
    VideoQualityPreset,
)
from rollsync.scanner import scan_media_source
from rollsync.ui.workers import TransferWorker
from rollsync.utils import format_bytes


class _DropListWidget(QListWidget):
    def __init__(self, on_paths_dropped, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._on_paths_dropped = on_paths_dropped

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._on_paths_dropped(paths)
            event.acceptProposedAction()


class ConverterView(QWidget):
    """Permite convertir o recomprimir archivos o carpetas sueltas (ej. Drive antiguo)."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._paths: list[Path] = []
        self._worker: TransferWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        title = QLabel("Conversor y compresor de archivos")
        title.setObjectName("SectionTitle")
        subtitle = QLabel(
            "Arrastra fotos, vídeos o carpetas completas (por ejemplo, vídeos antiguos de tu Drive) "
            "para convertirlos a un formato universal manteniendo la resolución original."
        )
        subtitle.setObjectName("MutedText")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self.list_widget = _DropListWidget(self._add_paths)
        layout.addWidget(self.list_widget, stretch=1)

        btn_row = QHBoxLayout()
        btn_add_files = QPushButton("Añadir archivos…")
        btn_add_files.clicked.connect(self._browse_files)
        btn_add_folder = QPushButton("Añadir carpeta…")
        btn_add_folder.clicked.connect(self._browse_folder)
        btn_clear = QPushButton("Vaciar lista")
        btn_clear.clicked.connect(self._clear_list)
        btn_row.addWidget(btn_add_files)
        btn_row.addWidget(btn_add_folder)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        opts_panel = QFrame()
        opts_panel.setObjectName("SubPanel")
        o_layout = QVBoxLayout(opts_panel)
        o_layout.setContentsMargins(14, 12, 14, 12)
        o_layout.setSpacing(10)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Formato fotos:"))
        self.cmb_img_fmt = QComboBox()
        for fmt, label in (
            (ImageOutputFormat.JPEG, "JPG optimizado"),
            (ImageOutputFormat.WEBP, "WebP"),
            (ImageOutputFormat.PNG, "PNG"),
            (ImageOutputFormat.ORIGINAL, "Sin recomprimir"),
        ):
            self.cmb_img_fmt.addItem(label, fmt.value)
        row1.addWidget(self.cmb_img_fmt)

        row1.addSpacing(12)
        row1.addWidget(QLabel("Calidad JPG:"))
        self.spin_jpg_q = QSpinBox()
        self.spin_jpg_q.setRange(30, 100)
        self.spin_jpg_q.setValue(self.config.jpeg_quality)
        row1.addWidget(self.spin_jpg_q)

        row1.addSpacing(18)
        row1.addWidget(QLabel("Formato vídeo:"))
        self.cmb_vid_fmt = QComboBox()
        for fmt, label in (
            (VideoOutputFormat.MP4_H264, "MP4 universal (H.264 + AAC)"),
            (VideoOutputFormat.MOV_H264, "MOV (H.264 + AAC)"),
            (VideoOutputFormat.MKV_H264, "MKV (H.264 + AAC)"),
            (VideoOutputFormat.WEBM_VP9, "WebM (VP9 + Opus)"),
            (VideoOutputFormat.ORIGINAL, "Sin recomprimir"),
        ):
            self.cmb_vid_fmt.addItem(label, fmt.value)
        row1.addWidget(self.cmb_vid_fmt)

        row1.addSpacing(12)
        self.cmb_vid_preset = QComboBox()
        for preset in VideoQualityPreset:
            self.cmb_vid_preset.addItem(preset.label, preset.value)
        self.cmb_vid_preset.setCurrentIndex(1)
        row1.addWidget(self.cmb_vid_preset)
        row1.addStretch()
        o_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Carpeta salida:"))
        self.edit_out = QLineEdit()
        self.edit_out.setPlaceholderText("Elige una carpeta destino para los archivos convertidos")
        btn_out = QPushButton("Elegir…")
        btn_out.clicked.connect(self._browse_output)
        row2.addWidget(self.edit_out, stretch=1)
        row2.addWidget(btn_out)
        o_layout.addLayout(row2)

        self.chk_delete_origin = QCheckBox("Eliminar originales tras verificar la conversión")
        self.chk_delete_origin.setChecked(False)
        o_layout.addWidget(self.chk_delete_origin)

        layout.addWidget(opts_panel)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        bottom = QHBoxLayout()
        self.lbl_status = QLabel("Sin elementos en la lista.")
        self.lbl_status.setObjectName("MutedText")
        bottom.addWidget(self.lbl_status, stretch=1)

        self.btn_convert = QPushButton("Convertir ahora")
        self.btn_convert.setObjectName("PrimaryButton")
        self.btn_convert.setEnabled(False)
        self.btn_convert.clicked.connect(self._start_convert)
        bottom.addWidget(self.btn_convert)
        layout.addLayout(bottom)

    def _add_paths(self, paths: list[Path]) -> None:
        existing = set(self._paths)
        for p in paths:
            if p not in existing and p.exists():
                self._paths.append(p)
                self.list_widget.addItem(str(p))
                existing.add(p)
        self._update_status()

    def _browse_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleccionar fotos o vídeos",
            str(Path.home()),
            "Medios (*.jpg *.jpeg *.png *.webp *.mp4 *.mov *.avi *.mts *.mkv *.webm);;Todos (*.*)",
        )
        if files:
            self._add_paths([Path(f) for f in files])

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta", str(Path.home()))
        if folder:
            self._add_paths([Path(folder)])

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Seleccionar carpeta de salida", self.edit_out.text() or str(Path.home())
        )
        if folder:
            self.edit_out.setText(folder)

    def _clear_list(self) -> None:
        self._paths.clear()
        self.list_widget.clear()
        self._update_status()

    def _update_status(self) -> None:
        n = len(self._paths)
        self.btn_convert.setEnabled(n > 0)
        self.lbl_status.setText(f"{n} elemento(s) en cola." if n else "Sin elementos en la lista.")

    def _start_convert(self) -> None:
        out_text = self.edit_out.text().strip()
        if not out_text:
            QMessageBox.warning(self, "Falta carpeta de salida", "Elige una carpeta de salida.")
            return
        out_dir = Path(out_text)

        all_media = []
        for p in self._paths:
            if p.is_dir():
                all_media.extend(scan_media_source(p, ffprobe_path=self.config.ffprobe_path).media_files)
            elif p.is_file():
                all_media.extend(
                    scan_media_source(p.parent, ffprobe_path=self.config.ffprobe_path, recursive=False).media_files
                )
                all_media = [m for m in all_media if m.path in self._paths or m.path.parent.is_dir()]

        # Deduplicar por ruta
        seen = set()
        unique_media = []
        for m in all_media:
            if m.path not in seen:
                seen.add(m.path)
                unique_media.append(m)

        if not unique_media:
            QMessageBox.information(self, "Sin medios", "No se encontraron fotos o vídeos compatibles.")
            return

        group = EventGroup(group_id="convert", dates=[], files=unique_media, name="")
        plan = [PlannedFolder(group=group, folder_name=out_dir.name, target_dir=out_dir, already_exists=out_dir.exists())]

        settings = CompressionSettings(
            image_format=ImageOutputFormat(self.cmb_img_fmt.currentData()),
            jpeg_quality=self.spin_jpg_q.value(),
            webp_quality=self.config.webp_quality,
            video_format=VideoOutputFormat(self.cmb_vid_fmt.currentData()),
            video_preset=VideoQualityPreset(self.cmb_vid_preset.currentData()),
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path,
        )

        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.btn_convert.setEnabled(False)

        self._worker = TransferWorker(
            plan,
            settings,
            clear_source=self.chk_delete_origin.isChecked(),
            skip_existing=False,
            parent=self,
        )
        self._worker.progress_changed.connect(
            lambda idx, total, name, frac: self._on_progress(idx, total, name, frac)
        )
        self._worker.finished_transfer.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, idx: int, total: int, name: str, frac: float) -> None:
        self.lbl_status.setText(f"Convirtiendo ({idx}/{total}): {name}")
        self.progress.setValue(int((((idx - 1) + frac) / max(1, total)) * 1000))

    def _on_finished(self, summary: TransferSummary) -> None:
        self.progress.setValue(1000)
        self.btn_convert.setEnabled(True)
        saved = format_bytes(max(0, summary.saved_bytes))
        self.lbl_status.setText(
            f"Hecho: {summary.processed_count} archivo(s) · Ahorrado {saved} ({summary.saved_percent:.1f}%)"
        )
        QMessageBox.information(
            self,
            "Conversión completada",
            f"Convertidos: {summary.processed_count}\nErrores: {summary.error_count}\nEspacio ahorrado: {saved}",
        )
