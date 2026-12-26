"""Modelos de dominio compartidos en RollSync."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from pathlib import Path


class MediaType(str, Enum):
    IMAGE = "image"
    VIDEO = "video"


class ImageOutputFormat(str, Enum):
    ORIGINAL = "original"
    JPEG = "jpg"
    WEBP = "webp"
    PNG = "png"


class VideoOutputFormat(str, Enum):
    ORIGINAL = "original"
    MP4_H264 = "mp4"
    MOV_H264 = "mov"
    MKV_H264 = "mkv"
    WEBM_VP9 = "webm"


class VideoQualityPreset(str, Enum):
    HIGH = "high"         # CRF 19
    BALANCED = "balanced" # CRF 22
    COMPACT = "compact"   # CRF 26

    @property
    def crf(self) -> int:
        return {
            VideoQualityPreset.HIGH: 19,
            VideoQualityPreset.BALANCED: 22,
            VideoQualityPreset.COMPACT: 26,
        }[self]

    @property
    def label(self) -> str:
        return {
            VideoQualityPreset.HIGH: "Alta calidad (CRF 19)",
            VideoQualityPreset.BALANCED: "Equilibrada (CRF 22)",
            VideoQualityPreset.COMPACT: "Máximo ahorro (CRF 26)",
        }[self]


@dataclass(slots=True)
class DriveInfo:
    """Información de una unidad extraíble detectada en Windows."""

    letter: str  # Ej: "D:\\"
    label: str
    filesystem: str
    total_bytes: int
    free_bytes: int
    is_camera_sd: bool = False
    has_dcim: bool = False
    has_mp_root: bool = False

    @property
    def used_bytes(self) -> int:
        return max(0, self.total_bytes - self.free_bytes)

    @property
    def display_name(self) -> str:
        drive_short = self.letter.rstrip("\\")
        if self.label:
            return f"{self.label} ({drive_short})"
        return drive_short


@dataclass(slots=True)
class MediaFile:
    """Representa una foto o vídeo encontrado en la SD o en una carpeta."""

    path: Path
    media_type: MediaType
    size_bytes: int
    captured_at: datetime
    extension: str
    date_source: str = "mtime"  # "exif", "ffprobe", "mtime"

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(slots=True)
class ScanResult:
    """Resultado completo de escanear una tarjeta SD o carpeta."""

    source_root: Path
    media_files: list[MediaFile] = field(default_factory=list)
    thm_files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def total_size_bytes(self) -> int:
        return sum(f.size_bytes for f in self.media_files)

    @property
    def image_count(self) -> int:
        return sum(1 for f in self.media_files if f.media_type == MediaType.IMAGE)

    @property
    def video_count(self) -> int:
        return sum(1 for f in self.media_files if f.media_type == MediaType.VIDEO)


@dataclass(slots=True)
class ExistingFolder:
    """Carpeta de día o evento ya existente en el destino (ej. Google Drive)."""

    path: Path
    folder_name: str
    year: int
    start_date: date
    end_date: date
    event_name: str = ""
    file_stems: set[str] = field(default_factory=set)

    @property
    def is_multi_day(self) -> bool:
        return self.start_date != self.end_date

    @property
    def file_count(self) -> int:
        return len(self.file_stems)

    def covers_date(self, target: date) -> bool:
        return self.start_date <= target <= self.end_date


@dataclass(slots=True)
class FolderMatch:
    """Resultado de emparejar un EventGroup con una carpeta ya existente."""

    existing: ExistingFolder
    matched_files: int
    total_files: int
    reason: str  # "files", "range", "date"

    @property
    def new_files(self) -> int:
        return max(0, self.total_files - self.matched_files)

    @property
    def is_complete(self) -> bool:
        return self.total_files > 0 and self.matched_files >= self.total_files


@dataclass(slots=True)
class EventGroup:
    """Grupo de archivos que irán a una misma carpeta destino (un día o varios días)."""

    group_id: str
    dates: list[date]
    files: list[MediaFile]
    name: str = ""
    included: bool = True
    matched_folder: FolderMatch | None = None

    @property
    def start_date(self) -> date:
        return min(self.dates)

    @property
    def end_date(self) -> date:
        return max(self.dates)

    @property
    def year(self) -> int:
        return self.start_date.year

    @property
    def is_multi_day(self) -> bool:
        return len(set(self.dates)) > 1

    @property
    def image_count(self) -> int:
        return sum(1 for f in self.files if f.media_type == MediaType.IMAGE)

    @property
    def video_count(self) -> int:
        return sum(1 for f in self.files if f.media_type == MediaType.VIDEO)

    @property
    def total_size_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)


@dataclass(slots=True)
class PlannedFolder:
    """Plan resuelto de una carpeta destino para un EventGroup."""

    group: EventGroup
    folder_name: str
    target_dir: Path
    already_exists: bool


@dataclass(slots=True)
class CompressionSettings:
    """Ajustes de compresión y conversión multimedia (manteniendo resolución original)."""

    image_format: ImageOutputFormat = ImageOutputFormat.JPEG
    jpeg_quality: int = 84
    webp_quality: int = 82
    video_format: VideoOutputFormat = VideoOutputFormat.MP4_H264
    video_preset: VideoQualityPreset = VideoQualityPreset.BALANCED
    video_audio_bitrate: str = "128k"
    ffmpeg_path: str = ""
    ffprobe_path: str = ""


@dataclass(slots=True)
class FileTransferOutcome:
    """Resultado de procesar y transferir un archivo individual."""

    source: Path
    destination: Path | None
    original_bytes: int
    output_bytes: int
    status: str  # "ok", "skipped", "error"
    message: str = ""


@dataclass(slots=True)
class TransferSummary:
    """Resumen global de una ejecución de transferencia."""

    outcomes: list[FileTransferOutcome] = field(default_factory=list)
    created_folders: list[Path] = field(default_factory=list)
    cleaned_source_files: int = 0
    cleaned_thm_files: int = 0
    cancelled: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def processed_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "ok")

    @property
    def skipped_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "skipped")

    @property
    def error_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "error")

    @property
    def total_original_bytes(self) -> int:
        return sum(o.original_bytes for o in self.outcomes if o.status == "ok")

    @property
    def total_output_bytes(self) -> int:
        return sum(o.output_bytes for o in self.outcomes if o.status == "ok")

    @property
    def saved_bytes(self) -> int:
        return self.total_original_bytes - self.total_output_bytes

    @property
    def saved_percent(self) -> float:
        if self.total_original_bytes <= 0:
            return 0.0
        return (self.saved_bytes / self.total_original_bytes) * 100.0


@dataclass(slots=True)
class CleanupResult:
    """Resultado de borrar de la SD archivos ya verificados en Google Drive."""

    deleted_files: int = 0
    deleted_thm_files: int = 0
    freed_bytes: int = 0
    skipped_files: int = 0
    errors: list[str] = field(default_factory=list)
