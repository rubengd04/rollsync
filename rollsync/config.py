"""Gestión de configuración persistente para RollSync."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rollsync.models import (
    CompressionSettings,
    ImageOutputFormat,
    VideoOutputFormat,
    VideoQualityPreset,
)

APP_NAME = "RollSync"
FOLDER_SEPARATOR = " · "


def get_config_dir() -> Path:
    """Devuelve la carpeta de configuración en %APPDATA%/RollSync."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_NAME
    return Path.home() / f".{APP_NAME.lower()}"


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


@dataclass
class ShareConfig:
    """Configuración para la Fase 2 (Google Drive API + correo/WhatsApp)."""

    drive_root_marker: str = r"G:\Mi unidad"
    credentials_file: str = ""
    token_file: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    recipient_email: str = ""


@dataclass
class AppConfig:
    """Configuración principal de RollSync."""

    destination_root: str = r"G:\Mi unidad\Camarita"
    sd_volume_label: str = "SDCAMARA"
    cutoff_hour: int = 6
    folder_separator: str = FOLDER_SEPARATOR
    clear_sd_after_transfer: bool = True
    skip_existing_files: bool = True
    auto_compress_on_import: bool = True
    minimize_to_tray_on_close: bool = False
    auto_open_on_sd_insert: bool = True
    start_with_windows: bool = False

    image_format: str = ImageOutputFormat.JPEG.value
    jpeg_quality: int = 84
    webp_quality: int = 82

    video_format: str = VideoOutputFormat.MP4_H264.value
    video_preset: str = VideoQualityPreset.BALANCED.value
    video_audio_bitrate: str = "128k"

    ffmpeg_path: str = ""
    ffprobe_path: str = ""

    share: ShareConfig = field(default_factory=ShareConfig)

    def to_compression_settings(self, force_auto_flag: bool = True) -> CompressionSettings:
        """Convierte los campos de compresión a un CompressionSettings tipado."""
        if force_auto_flag and not self.auto_compress_on_import:
            return CompressionSettings(
                image_format=ImageOutputFormat.ORIGINAL,
                jpeg_quality=max(10, min(100, int(self.jpeg_quality))),
                webp_quality=max(10, min(100, int(self.webp_quality))),
                video_format=VideoOutputFormat.ORIGINAL,
                video_preset=_safe_enum(VideoQualityPreset, self.video_preset, VideoQualityPreset.BALANCED),
                video_audio_bitrate=self.video_audio_bitrate or "128k",
                ffmpeg_path=self.ffmpeg_path.strip(),
                ffprobe_path=self.ffprobe_path.strip(),
            )
        return CompressionSettings(
            image_format=_safe_enum(ImageOutputFormat, self.image_format, ImageOutputFormat.JPEG),
            jpeg_quality=max(10, min(100, int(self.jpeg_quality))),
            webp_quality=max(10, min(100, int(self.webp_quality))),
            video_format=_safe_enum(VideoOutputFormat, self.video_format, VideoOutputFormat.MP4_H264),
            video_preset=_safe_enum(VideoQualityPreset, self.video_preset, VideoQualityPreset.BALANCED),
            video_audio_bitrate=self.video_audio_bitrate or "128k",
            ffmpeg_path=self.ffmpeg_path.strip(),
            ffprobe_path=self.ffprobe_path.strip(),
        )

    def compression_summary_label(self) -> str:
        """Resumen corto del perfil de compresión automática activo."""
        if not self.auto_compress_on_import:
            return "Sin compresión automática (copia directa)"
        img_fmt = _safe_enum(ImageOutputFormat, self.image_format, ImageOutputFormat.JPEG)
        vid_fmt = _safe_enum(VideoOutputFormat, self.video_format, VideoOutputFormat.MP4_H264)
        vid_preset = _safe_enum(VideoQualityPreset, self.video_preset, VideoQualityPreset.BALANCED)

        if img_fmt == ImageOutputFormat.JPEG:
            img_part = f"JPG {self.jpeg_quality}%"
        elif img_fmt == ImageOutputFormat.WEBP:
            img_part = f"WebP {self.webp_quality}%"
        elif img_fmt == ImageOutputFormat.PNG:
            img_part = "PNG"
        else:
            img_part = "Fotos original"

        if vid_fmt == VideoOutputFormat.MP4_H264:
            vid_part = f"MP4 H.264 (CRF {vid_preset.crf})"
        elif vid_fmt == VideoOutputFormat.MOV_H264:
            vid_part = f"MOV H.264 (CRF {vid_preset.crf})"
        elif vid_fmt == VideoOutputFormat.MKV_H264:
            vid_part = f"MKV H.264 (CRF {vid_preset.crf})"
        elif vid_fmt == VideoOutputFormat.WEBM_VP9:
            vid_part = f"WebM VP9 (CRF {min(40, vid_preset.crf + 8)})"
        else:
            vid_part = "Vídeos original"

        return f"{img_part} · {vid_part}"


def _safe_enum(enum_cls, value: str, default):
    try:
        return enum_cls(value)
    except Exception:
        return default


def load_config(path: Path | None = None) -> AppConfig:
    """Carga la configuración desde disco o devuelve valores por defecto."""
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        return AppConfig()

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
    except Exception:
        return AppConfig()

    share_raw = raw.pop("share", {})
    share = ShareConfig(
        **{k: v for k, v in share_raw.items() if k in ShareConfig.__dataclass_fields__}
    ) if isinstance(share_raw, dict) else ShareConfig()

    valid_fields = {k: v for k, v in raw.items() if k in AppConfig.__dataclass_fields__}
    cfg = AppConfig(**valid_fields, share=share)
    cfg.cutoff_hour = max(0, min(12, int(cfg.cutoff_hour)))
    cfg.folder_separator = FOLDER_SEPARATOR
    return cfg


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """Guarda la configuración en disco de forma atómica."""
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".tmp")
    tmp_path.write_text(
        json.dumps(asdict(config), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp_path, cfg_path)
    return cfg_path
