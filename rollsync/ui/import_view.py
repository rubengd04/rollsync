"""Vista principal de importación de SD con tarjetas por día, miniaturas y agrupación."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rollsync.config import AppConfig, FOLDER_SEPARATOR, save_config
from rollsync.models import EventGroup, ScanResult, TransferSummary
from rollsync.organizer import (
    build_transfer_plan,
    format_event_folder_name,
    group_media_by_day,
    merge_groups,
    split_group,
)
from rollsync.ui.workers import ScanWorker, ThumbnailWorker, TransferWorker, qimage_to_pixmap
from rollsync.utils import format_bytes


class DayGroupCard(QFrame):
    """Tarjeta visual de un día o evento multi-día."""

    selection_changed = Signal(str, bool)
    name_changed = Signal(str, str)
    included_changed = Signal(str, bool)
    split_requested = Signal(str)

    def __init__(self, group: EventGroup, dest_root: Path, parent=None) -> None:
        super().__init__(parent)
        self.group = group
        self.dest_root = dest_root
        self.setObjectName("Card")
        self._is_selected = False
        self._thumb_labels: list[QLabel] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(14)

        # Columna izquierda: selección para agrupar + incluir
        left_col = QVBoxLayout()
        left_col.setSpacing(8)
        self.chk_include = QCheckBox("Importar")
        self.chk_include.setChecked(self.group.included)
        self.chk_include.toggled.connect(
            lambda checked: self.included_changed.emit(self.group.group_id, checked)
        )
        self.chk_select = QCheckBox("Agrupar")
        self.chk_select.setToolTip("Marca dos o más días para fusionarlos en una carpeta de viaje/evento")
        self.chk_select.toggled.connect(self._on_select_toggled)
        left_col.addWidget(self.chk_include)
        left_col.addWidget(self.chk_select)
        left_col.addStretch()
        root.addLayout(left_col)

        # Miniaturas (hasta 3)
        thumbs_row = QHBoxLayout()
        thumbs_row.setSpacing(6)
        for _ in range(3):
            lbl = QLabel("…")
            lbl.setFixedSize(84, 63)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                "background-color: #101218; border: 1px solid #252a36; "
                "border-radius: 6px; color: #5c6575; font-size: 11px;"
            )
            self._thumb_labels.append(lbl)
            thumbs_row.addWidget(lbl)
        root.addLayout(thumbs_row)

        # Datos y nombre editable
        info_col = QVBoxLayout()
        info_col.setSpacing(6)

        top_line = QHBoxLayout()
        date_title = format_event_folder_name(self.group.dates, "", separator=FOLDER_SEPARATOR)
        lbl_date = QLabel(f"{self.group.year} · {date_title}")
        lbl_date.setObjectName("SectionTitle")
        top_line.addWidget(lbl_date)

        counts_parts = []
        if self.group.image_count:
            counts_parts.append(f"{self.group.image_count} fotos")
        if self.group.video_count:
            counts_parts.append(f"{self.group.video_count} vídeos")
        counts_text = ", ".join(counts_parts) or "0 archivos"
        lbl_stats = QLabel(f"{counts_text} · {format_bytes(self.group.total_size_bytes)}")
        lbl_stats.setObjectName("MutedText")
        top_line.addWidget(lbl_stats)
        top_line.addStretch()

        if self.group.is_multi_day:
            btn_split = QPushButton("Desagrupar")
            btn_split.clicked.connect(lambda: self.split_requested.emit(self.group.group_id))
            top_line.addWidget(btn_split)

        info_col.addLayout(top_line)

        name_row = QHBoxLayout()
        self.edit_name = QLineEdit(self.group.name)
        self.edit_name.setPlaceholderText("Nombre opcional del día o evento (ej. Paellas diciembre)")
        self.edit_name.textChanged.connect(self._on_name_edited)
        name_row.addWidget(self.edit_name)
        info_col.addLayout(name_row)

        self.lbl_preview = QLabel()
        self.lbl_preview.setObjectName("FolderPreview")
        self._update_preview()
        info_col.addWidget(self.lbl_preview)

        root.addLayout(info_col, stretch=1)

    def _on_select_toggled(self, checked: bool) -> None:
        self._is_selected = checked
        self.setObjectName("CardSelected" if checked else "Card")
        self.style().unpolish(self)
        self.style().polish(self)
        self.selection_changed.emit(self.group.group_id, checked)

    def _on_name_edited(self, text: str) -> None:
        self.group.name = text
        self._update_preview()
        self.name_changed.emit(self.group.group_id, text)

    def _update_preview(self) -> None:
        folder_name = format_event_folder_name(self.group.dates, self.group.name)
        target = self.dest_root / str(self.group.year) / folder_name
        exists_note = "  [ya existe — se combinará]" if target.exists() else ""
        self.lbl_preview.setText(f"→ {self.group.year}\\{folder_name}{exists_note}")

    def set_dest_root(self, dest_root: Path) -> None:
        self.dest_root = dest_root
        self._update_preview()

    def add_thumbnail(self, qimg: QImage) -> None:
        for lbl in self._thumb_labels:
            if lbl.pixmap() is None or lbl.pixmap().isNull():
                lbl.setPixmap(qimage_to_pixmap(qimg, 84, 63))
                lbl.setText("")
                return


class ImportView(QWidget):
    """Pestaña principal de importación desde SD o carpeta."""

    share_folder_requested = Signal(str)

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._source_root: Path | None = None
        self._scan_result: ScanResult | None = None
        self._groups: list[EventGroup] = []
        self._cards: dict[str, DayGroupCard] = {}
        self._selected_ids: set[str] = set()
        self._scan_worker: ScanWorker | None = None
        self._thumb_worker: ThumbnailWorker | None = None
        self._transfer_worker: TransferWorker | None = None
        self._last_summary: TransferSummary | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        # Barra de origen / destino
        io_panel = QFrame()
        io_panel.setObjectName("SubPanel")
        io_layout = QVBoxLayout(io_panel)
        io_layout.setContentsMargins(14, 10, 14, 10)
        io_layout.setSpacing(8)

        dest_row = QHBoxLayout()
        lbl_dest = QLabel("Destino:")
        lbl_dest.setFixedWidth(72)
        self.edit_dest = QLineEdit(self.config.destination_root)
        self.edit_dest.textChanged.connect(self._on_dest_changed)
        btn_browse_dest = QPushButton("Cambiar…")
        btn_browse_dest.clicked.connect(self._browse_dest)
        dest_row.addWidget(lbl_dest)
        dest_row.addWidget(self.edit_dest, stretch=1)
        dest_row.addWidget(btn_browse_dest)
        io_layout.addLayout(dest_row)

        opts_row = QHBoxLayout()
        opts_row.addWidget(QLabel("Corte madrugada:"))
        self.spin_cutoff = QSpinBox()
        self.spin_cutoff.setRange(0, 12)
        self.spin_cutoff.setSuffix(" h")
        self.spin_cutoff.setValue(self.config.cutoff_hour)
        self.spin_cutoff.setToolTip(
            "Las fotos tomadas antes de esta hora se agrupan con la noche/día anterior (0 h desactiva el corte)."
        )
        self.spin_cutoff.valueChanged.connect(self._on_cutoff_changed)
        opts_row.addWidget(self.spin_cutoff)

        opts_row.addSpacing(18)
        self.chk_clear_sd = QCheckBox("Vaciar SD tras verificar la copia")
        self.chk_clear_sd.setChecked(self.config.clear_sd_after_transfer)
        self.chk_clear_sd.toggled.connect(self._on_clear_sd_toggled)
        opts_row.addWidget(self.chk_clear_sd)

        opts_row.addStretch()

        self.btn_merge = QPushButton("Agrupar seleccionados (0)")
        self.btn_merge.setEnabled(False)
        self.btn_merge.clicked.connect(self._merge_selected)
        opts_row.addWidget(self.btn_merge)

        self.btn_rescan = QPushButton("Volver a escanear")
        self.btn_rescan.clicked.connect(self.rescan_current_source)
        opts_row.addWidget(self.btn_rescan)

        io_layout.addLayout(opts_row)
        layout.addWidget(io_panel)

        # Estado / resumen rápido del escaneo
        self.lbl_scan_status = QLabel("Conecta la tarjeta SD o selecciona una carpeta para comenzar.")
        self.lbl_scan_status.setObjectName("MutedText")
        layout.addWidget(self.lbl_scan_status)

        # Lista desplazable de tarjetas
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 6, 0)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch()
        self.scroll.setWidget(self.cards_container)
        layout.addWidget(self.scroll, stretch=1)

        # Panel de progreso (oculto hasta transferir)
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

        # Barra inferior de acción
        bottom_row = QHBoxLayout()
        self.lbl_selection_summary = QLabel("")
        self.lbl_selection_summary.setObjectName("MutedText")
        bottom_row.addWidget(self.lbl_selection_summary, stretch=1)

        self.btn_open_dest = QPushButton("Abrir destino")
        self.btn_open_dest.clicked.connect(self._open_destination)
        bottom_row.addWidget(self.btn_open_dest)

        self.btn_share_last = QPushButton("Compartir última carpeta…")
        self.btn_share_last.setVisible(False)
        self.btn_share_last.clicked.connect(self._emit_share_last)
        bottom_row.addWidget(self.btn_share_last)

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setObjectName("DangerButton")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_transfer)
        bottom_row.addWidget(self.btn_cancel)

        self.btn_transfer = QPushButton("Procesar y mover")
        self.btn_transfer.setObjectName("PrimaryButton")
        self.btn_transfer.setEnabled(False)
        self.btn_transfer.clicked.connect(self._start_transfer)
        bottom_row.addWidget(self.btn_transfer)

        layout.addLayout(bottom_row)

    def apply_config(self, config: AppConfig) -> None:
        self.config = config
        self.edit_dest.blockSignals(True)
        self.edit_dest.setText(config.destination_root)
        self.edit_dest.blockSignals(False)
        self.spin_cutoff.blockSignals(True)
        self.spin_cutoff.setValue(config.cutoff_hour)
        self.spin_cutoff.blockSignals(False)
        self.chk_clear_sd.blockSignals(True)
        self.chk_clear_sd.setChecked(config.clear_sd_after_transfer)
        self.chk_clear_sd.blockSignals(False)
        self._update_dest_previews()

    def load_source(self, source_root: Path) -> None:
        self._source_root = source_root
        self._stop_thumbnails()
        self.lbl_scan_status.setText(f"Escaneando {source_root}…")
        self.btn_transfer.setEnabled(False)
        self.btn_rescan.setEnabled(False)

        self._scan_worker = ScanWorker(
            source_root, ffprobe_path=self.config.ffprobe_path, parent=self
        )
        self._scan_worker.finished_scan.connect(self._on_scan_finished)
        self._scan_worker.start()

    def rescan_current_source(self) -> None:
        if self._source_root and self._source_root.exists():
            self.load_source(self._source_root)

    def _on_scan_finished(self, result: ScanResult) -> None:
        self._scan_result = result
        self.btn_rescan.setEnabled(True)
        self._selected_ids.clear()

        if result.errors and not result.media_files:
            self.lbl_scan_status.setText(f"Error al escanear: {result.errors[0]}")
            self._groups = []
            self._render_cards()
            return

        if not result.media_files:
            thm_note = f" ({len(result.thm_files)} miniaturas .THM ignoradas)" if result.thm_files else ""
            self.lbl_scan_status.setText(f"No se encontraron fotos ni vídeos en {result.source_root}{thm_note}.")
            self._groups = []
            self._render_cards()
            return

        self._groups = group_media_by_day(result.media_files, cutoff_hour=self.config.cutoff_hour)
        thm_note = f" · {len(result.thm_files)} .THM para limpiar" if result.thm_files else ""
        self.lbl_scan_status.setText(
            f"Encontrados {result.image_count} fotos y {result.video_count} vídeos "
            f"({format_bytes(result.total_size_bytes)}) en {len(self._groups)} día(s){thm_note}."
        )
        self._render_cards()
        self._start_thumbnails()

    def _stop_thumbnails(self) -> None:
        if self._thumb_worker and self._thumb_worker.isRunning():
            self._thumb_worker.cancel()
            self._thumb_worker.wait(1000)
        self._thumb_worker = None

    def _start_thumbnails(self) -> None:
        self._stop_thumbnails()
        if not self._groups:
            return
        self._thumb_worker = ThumbnailWorker(
            self._groups, ffmpeg_path=self.config.ffmpeg_path, parent=self
        )
        self._thumb_worker.thumbnail_ready.connect(self._on_thumbnail_ready)
        self._thumb_worker.start()

    def _on_thumbnail_ready(self, group_id: str, qimg: QImage) -> None:
        card = self._cards.get(group_id)
        if card is not None:
            card.add_thumbnail(qimg)

    def _render_cards(self) -> None:
        self._cards.clear()
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        dest_root = Path(self.edit_dest.text().strip() or self.config.destination_root)
        for group in self._groups:
            card = DayGroupCard(group, dest_root=dest_root)
            card.selection_changed.connect(self._on_card_selection_changed)
            card.included_changed.connect(self._on_card_included_changed)
            card.split_requested.connect(self._on_split_requested)
            self._cards[group.group_id] = card
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)

        self._update_merge_button()
        self._update_selection_summary()

    def _on_card_selection_changed(self, group_id: str, checked: bool) -> None:
        if checked:
            self._selected_ids.add(group_id)
        else:
            self._selected_ids.discard(group_id)
        self._update_merge_button()

    def _on_card_included_changed(self, group_id: str, checked: bool) -> None:
        for g in self._groups:
            if g.group_id == group_id:
                g.included = checked
                break
        self._update_selection_summary()

    def _on_split_requested(self, group_id: str) -> None:
        self._groups = split_group(self._groups, group_id, cutoff_hour=self.config.cutoff_hour)
        self._selected_ids.clear()
        self._render_cards()
        self._start_thumbnails()

    def _merge_selected(self) -> None:
        if len(self._selected_ids) < 2:
            return
        self._groups = merge_groups(self._groups, list(self._selected_ids))
        self._selected_ids.clear()
        self._render_cards()
        self._start_thumbnails()

    def _update_merge_button(self) -> None:
        n = len(self._selected_ids)
        self.btn_merge.setText(f"Agrupar seleccionados ({n})")
        self.btn_merge.setEnabled(n >= 2)

    def _update_selection_summary(self) -> None:
        included = [g for g in self._groups if g.included and g.files]
        total_files = sum(len(g.files) for g in included)
        total_bytes = sum(g.total_size_bytes for g in included)
        if total_files:
            self.lbl_selection_summary.setText(
                f"Listo: {total_files} archivo(s) en {len(included)} carpeta(s) · {format_bytes(total_bytes)} originales"
            )
            self.btn_transfer.setEnabled(self._transfer_worker is None or not self._transfer_worker.isRunning())
        else:
            self.lbl_selection_summary.setText("No hay archivos seleccionados.")
            self.btn_transfer.setEnabled(False)

    def _on_dest_changed(self, text: str) -> None:
        self.config.destination_root = text.strip()
        self._update_dest_previews()

    def _update_dest_previews(self) -> None:
        dest_root = Path(self.edit_dest.text().strip() or self.config.destination_root)
        for card in self._cards.values():
            card.set_dest_root(dest_root)

    def _browse_dest(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Seleccionar carpeta destino", self.edit_dest.text() or str(Path.home())
        )
        if folder:
            self.edit_dest.setText(folder)
            self.config.destination_root = folder
            save_config(self.config)

    def _on_cutoff_changed(self, value: int) -> None:
        self.config.cutoff_hour = value
        save_config(self.config)
        if self._scan_result and self._scan_result.media_files:
            self._groups = group_media_by_day(self._scan_result.media_files, cutoff_hour=value)
            self._selected_ids.clear()
            self._render_cards()
            self._start_thumbnails()

    def _on_clear_sd_toggled(self, checked: bool) -> None:
        self.config.clear_sd_after_transfer = checked
        save_config(self.config)

    def _start_transfer(self) -> None:
        dest_text = self.edit_dest.text().strip()
        if not dest_text:
            QMessageBox.warning(self, "Destino vacío", "Elige una carpeta destino antes de continuar.")
            return

        plan = build_transfer_plan(self._groups, dest_text)
        if not plan:
            return

        clear_sd = self.chk_clear_sd.isChecked()
        thm_files = self._scan_result.thm_files if (self._scan_result and clear_sd) else []

        self.progress_panel.setVisible(True)
        self.log_box.clear()
        self.progress_bar.setValue(0)
        self.btn_transfer.setEnabled(False)
        self.btn_rescan.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self.btn_share_last.setVisible(False)
        self._stop_thumbnails()

        self._transfer_worker = TransferWorker(
            plan,
            self.config.to_compression_settings(),
            clear_source=clear_sd,
            thm_files_to_clean=thm_files,
            skip_existing=True,
            parent=self,
        )
        self._transfer_worker.progress_changed.connect(self._on_progress_changed)
        self._transfer_worker.log_message.connect(self.log_box.appendPlainText)
        self._transfer_worker.finished_transfer.connect(self._on_transfer_finished)
        self._transfer_worker.start()

    def _cancel_transfer(self) -> None:
        if self._transfer_worker and self._transfer_worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self._transfer_worker.cancel()

    def _on_progress_changed(self, idx: int, total: int, filename: str, fraction: float) -> None:
        self.lbl_progress_file.setText(f"Procesando: {filename}")
        self.lbl_progress_count.setText(f"{idx} / {total}")
        overall = ((idx - 1) + fraction) / max(1, total)
        self.progress_bar.setValue(int(overall * 1000))

    def _on_transfer_finished(self, summary: TransferSummary) -> None:
        self._last_summary = summary
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_rescan.setEnabled(True)
        self.progress_bar.setValue(1000 if not summary.cancelled else self.progress_bar.value())

        if summary.created_folders:
            self.btn_share_last.setVisible(True)

        if summary.cancelled:
            self.lbl_progress_file.setText("Transferencia cancelada (la SD no se ha vaciado).")
            QMessageBox.information(
                self, "Cancelado", "Transferencia cancelada. Los archivos originales permanecen en la SD."
            )
        else:
            saved_txt = format_bytes(max(0, summary.saved_bytes))
            self.lbl_progress_file.setText(
                f"Completado: {summary.processed_count} archivo(s) · Ahorrado {saved_txt} ({summary.saved_percent:.1f}%)"
            )
            msg = (
                f"Archivos procesados: {summary.processed_count}\n"
                f"Omitidos (ya existían): {summary.skipped_count}\n"
                f"Errores: {summary.error_count}\n\n"
                f"Peso original: {format_bytes(summary.total_original_bytes)}\n"
                f"Peso final: {format_bytes(summary.total_output_bytes)}\n"
                f"Espacio ahorrado: {saved_txt} ({summary.saved_percent:.1f}%)"
            )
            if summary.cleaned_source_files or summary.cleaned_thm_files:
                msg += (
                    f"\n\nSD limpiada: {summary.cleaned_source_files} archivos y "
                    f"{summary.cleaned_thm_files} miniaturas .THM eliminados."
                )
            QMessageBox.information(self, "Importación completada", msg)

        self.rescan_current_source()

    def _open_destination(self) -> None:
        dest = Path(self.edit_dest.text().strip() or self.config.destination_root)
        if dest.exists() and os.name == "nt":
            os.startfile(str(dest))  # type: ignore[attr-defined]

    def _emit_share_last(self) -> None:
        if self._last_summary and self._last_summary.created_folders:
            self.share_folder_requested.emit(str(self._last_summary.created_folders[-1]))
