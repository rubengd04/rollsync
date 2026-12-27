"""Hilos de trabajo (QThread) para escaneo, miniaturas y transferencia."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QImage, QPixmap

from rollsync.media_processor import generate_video_thumbnail
from rollsync.models import (
    CompressionSettings,
    EventGroup,
    MediaFile,
    MediaType,
    PlannedFolder,
    ScanResult,
    TransferSummary,
)
from rollsync.scanner import scan_media_source
from rollsync.transfer import compress_folders_in_place, execute_transfer_plan


class ScanWorker(QThread):
    """Escanea una SD o carpeta sin congelar la interfaz."""

    finished_scan = Signal(object)  # ScanResult

    def __init__(self, source_root: Path, ffprobe_path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.source_root = source_root
        self.ffprobe_path = ffprobe_path

    def run(self) -> None:
        result = scan_media_source(self.source_root, ffprobe_path=self.ffprobe_path)
        self.finished_scan.emit(result)


class ThumbnailWorker(QThread):
    """Genera miniaturas asíncronas para las tarjetas de cada día."""

    thumbnail_ready = Signal(str, QImage)  # group_id, QImage

    def __init__(
        self,
        groups: list[EventGroup],
        ffmpeg_path: str = "",
        max_per_group: int = 3,
        size: tuple[int, int] = (128, 96),
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.groups = list(groups)
        self.ffmpeg_path = ffmpeg_path
        self.max_per_group = max_per_group
        self.size = size
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        for group in self.groups:
            if self._cancelled:
                return
            samples = _pick_sample_files(group.files, self.max_per_group)
            for mf in samples:
                if self._cancelled:
                    return
                qimg = _load_thumbnail_qimage(mf, self.ffmpeg_path, self.size)
                if qimg is not None and not qimg.isNull():
                    self.thumbnail_ready.emit(group.group_id, qimg)


def _pick_sample_files(files: list[MediaFile], limit: int) -> list[MediaFile]:
    if len(files) <= limit:
        return files
    step = len(files) / float(limit)
    return [files[int(i * step)] for i in range(limit)]


def _load_thumbnail_qimage(
    media: MediaFile,
    ffmpeg_path: str,
    size: tuple[int, int],
) -> QImage | None:
    try:
        if media.media_type == MediaType.IMAGE:
            with Image.open(media.path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(size)
                rgb = img.convert("RGB")
                data = rgb.tobytes("raw", "RGB")
                qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
                return qimg.copy()
        else:
            raw_jpg = generate_video_thumbnail(media.path, ffmpeg_path=ffmpeg_path, max_size=size)
            if raw_jpg:
                qimg = QImage.fromData(raw_jpg, "JPG")
                return qimg.copy() if not qimg.isNull() else None
    except Exception:
        return None
    return None


class TransferWorker(QThread):
    """Ejecuta el pipeline de transferencia/compresión en segundo plano."""

    progress_changed = Signal(int, int, str, float)  # idx, total, filename, file_fraction
    log_message = Signal(str)
    finished_transfer = Signal(object)  # TransferSummary

    def __init__(
        self,
        plan: list[PlannedFolder],
        settings: CompressionSettings,
        *,
        clear_source: bool,
        thm_files_to_clean: list[Path] | None = None,
        skip_existing: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.plan = plan
        self.settings = settings
        self.clear_source = clear_source
        self.thm_files_to_clean = thm_files_to_clean or []
        self.skip_existing = skip_existing
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        summary = execute_transfer_plan(
            self.plan,
            self.settings,
            clear_source=self.clear_source,
            thm_files_to_clean=self.thm_files_to_clean,
            skip_existing=self.skip_existing,
            file_progress_cb=lambda idx, total, name, frac: self.progress_changed.emit(
                idx, total, name, frac
            ),
            log_cb=lambda msg: self.log_message.emit(msg),
            cancel_check=lambda: self._cancelled,
        )
        self.finished_transfer.emit(summary)


class InPlaceCompressWorker(QThread):
    """Comprime fotos y vídeos directamente dentro de las carpetas seleccionadas."""

    progress_changed = Signal(int, int, str, float)
    log_message = Signal(str)
    finished_compress = Signal(object)  # TransferSummary

    def __init__(
        self,
        folders: list[Path],
        settings: CompressionSettings,
        *,
        ffprobe_path: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.folders = list(folders)
        self.settings = settings
        self.ffprobe_path = ffprobe_path
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        summary = compress_folders_in_place(
            self.folders,
            self.settings,
            ffprobe_path=self.ffprobe_path,
            file_progress_cb=lambda idx, total, name, frac: self.progress_changed.emit(
                idx, total, name, frac
            ),
            log_cb=lambda msg: self.log_message.emit(msg),
            cancel_check=lambda: self._cancelled,
        )
        self.finished_compress.emit(summary)


def qimage_to_pixmap(qimg: QImage, width: int = 84, height: int = 63) -> QPixmap:
    pix = QPixmap.fromImage(qimg)
    return pix.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
